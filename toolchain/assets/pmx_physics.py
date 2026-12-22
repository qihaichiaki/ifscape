"""Compile PMX 2.0 rigid-body dynamics for an Ifscape skinned actor.

Keep the simulation in authored length units. Only bone targets, wind and
world obstacles cross the uniform metre conversion at runtime.
"""

import numpy as np

from .pmx_glb import PmxScene


def animation_appends(scene: PmxScene, receivers):
    """Transfer ordinary PMX append links to glTF helpers evaluated after IK.

    Only select helpers whose inputs are animation-owned and whose inherited
    components have not been baked into their own tracks. PMX local-append
    (0x80) uses a different space. Physics appends belong to rigid_profile.
    """
    bones = scene.model.skeleton
    dynamic = {b.bone for b in scene.model.rigid_bodies if b.mode}
    links = {}
    for index in receivers:
        if not isinstance(index, (int, np.integer)) or not 0 <= index < len(bones):
            raise ValueError("Invalid PMX append receiver")
        bone = bones[index]
        if (bone.flags & 0x80 or not bone.flags & 0x300 or not 0 <= bone.inherit < len(bones)
                or not 0 < abs(bone.factor) <= 10 or index in dynamic or bone.inherit in dynamic):
            raise ValueError(f"Expected an ordinary animation append at #{index}")
        if index in links or "ifscapeAppend" in scene.nodes[index].get("extras", {}):
            raise ValueError(f"Duplicate PMX append at #{index}")
        links[index] = dict(source=f"#{bone.inherit}", shift=bone.factor if bone.flags & 0x200 else 0.,
                            turn=bone.factor if bone.flags & 0x100 else 0.)
    done = set()
    for i in links:
        path = set()
        while i in links and i not in done:
            if i in path:
                raise ValueError("Cyclic PMX append")
            path.add(i)
            i = bones[i].inherit
        done.update(path)
    for index, link in links.items():
        scene.nodes[index].setdefault("extras", {})["ifscapeAppend"] = link


def rigid_profile(scene: PmxScene, *, substeps=2, iterations=10, warmup=30, coupled_iterations=18):
    """Build a spring3D profile from the original rigid bodies and 6-DOF joints.

    The GLB skeleton already contains the animation-side IK and grants. Export
    only grants that depend on physics, so twists are never applied twice.
    """
    model = scene.model
    unit = float(scene.axis[0])
    if not model.rigid_bodies or not np.allclose(scene.axis, [unit, unit, -unit]) or unit <= 0:
        raise ValueError("Expected rigid bodies and a uniformly scaled, Z-reflected PMX scene")
    flip = np.array([1., 1., -1.])
    origin = scene.bind[0] / unit - model.skeleton[0].position * flip

    def frame(item):
        # MMD rotation order is Y X Z. Reflection reverses the X and Y angles.
        return dict(center=(item.position * flip + origin).tolist(), yxz=(-flip * item.rotation).tolist())

    def node(index):
        if not 0 <= index < len(model.skeleton):
            raise ValueError(f"Invalid PMX bone index {index}")
        return f"#{index}"

    bodies, joints, grants = [], [], []
    drivers, coupled = set(), set()
    for body in model.rigid_bodies:
        if body.shape not in range(3) or body.mode not in range(3):
            raise ValueError("Unsupported PMX shape or body mode")
        if body.bone < -1 or not 0 <= body.group < 16:
            raise ValueError("Invalid PMX body bone or collision group")
        bodies.append(dict(
            **frame(body), node=node(body.bone) if body.bone != -1 else None,
            mode=body.mode, group=body.group, mask=body.collision_mask, shape=body.shape, size=list(body.size),
            mass=body.mass, drag=body.move_damping, spin=body.spin_damping,
            friction=body.friction, restitution=body.restitution,
        ))
        if body.mode and body.bone >= 0:
            drivers.add(body.bone)
    for j in model.joints:
        if j.kind != 0 or not (0 <= j.a < len(bodies) and 0 <= j.b < len(bodies)):
            raise ValueError(f"Invalid or unsupported PMX joint {j.name!r}")
        # In Bullet's generic 6-DOF convention the XYZ angle extraction uses
        # the transpose of A^-1 B. Its sign and the axial reflection cancel
        # on X and Y. On Z both linear and angular bounds reverse. Exchange
        # endpoints even for a free axis (min > max), never sort them.
        def bounds(low, high):
            return [low[0], low[1], -high[2]]

        joints.append(dict(
            **frame(j), a=j.a, b=j.b,
            minTravel=bounds(j.min_translation, j.max_translation),
            maxTravel=bounds(j.max_translation, j.min_translation),
            minAngle=bounds(j.min_rotation, j.max_rotation),
            maxAngle=bounds(j.max_rotation, j.min_rotation),
            spring=list(j.translation_spring), torque=list(j.rotation_spring),
        ))
        # Offset, redundant constraints between two masses driving one bone
        # converge much more slowly than a hanging chain. Jolt takes the max
        # within each connected island, leaving unrelated cloth at base cost.
        a, b = bodies[j.a], bodies[j.b]
        if j.a != j.b and a["mode"] and b["mode"] and a["node"] and a["node"] == b["node"]:
            joints[-1]["iterations"] = max(iterations, coupled_iterations)
            coupled.add(a["node"])
    # In a redundant loop, keeping the attachment to the animated body
    # accurate matters most. Jolt solves higher priorities last on each
    # iteration. Preserve the ordering and identifiers of the PMX joints.
    for joint in joints:
        a, b = bodies[joint["a"]], bodies[joint["b"]]
        if not a["mode"] and b["node"] in coupled or not b["mode"] and a["node"] in coupled:
            joint["priority"] = 1
    for i, bone in enumerate(model.skeleton):
        if bone.inherit in drivers and i not in drivers and bone.flags & 0x300:
            grants.append(dict(node=node(i), source=node(bone.inherit),
                               shift=bone.factor if bone.flags & 0x200 else 0.,
                               turn=bone.factor if bone.flags & 0x100 else 0.))
    return dict(schema="ifscape.rigidRig/1", unit=unit, gravity=[0., -98., 0.],
                substeps=substeps, iterations=iterations, warmup=warmup,
                bodies=bodies, joints=joints, grants=grants)
