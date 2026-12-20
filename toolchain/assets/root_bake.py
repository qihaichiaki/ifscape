"""Separate the world-up twist and selected travel axes of a glTF motion root."""

import numpy as np

from toolchain.projects.project import Problem
from .retarget_io import library, Writer
from .retarget_pose import Body, inverse, product, rotate, unit
from .root_motion import FIELD, KEY_LIMIT


def fail(reason, **where):
    raise Problem("root_motion", reason, **where)


def timeline(rig, name, nodes):
    """Keep original key times and bound the duration of new linear segments."""
    duration = rig.length(name)
    if not 0 < duration <= (KEY_LIMIT - 1) / 60:
        fail("Trim the clip to 1..16383 intervals at 60 Hz.", clip=name)
    clip = rig.clips[name]
    clocks = set()
    for channel in clip["channels"]:
        target = channel["target"]
        if target["node"] not in nodes or target["path"] == "weights":
            continue
        sampler = clip["samplers"][channel["sampler"]]
        if sampler.get("interpolation") == "STEP":
            fail("Bake discontinuous motion-root tracks to continuous keys first.", clip=name)
        clocks.add(sampler["input"])
    knots = [np.array([0, duration])]
    for index in sorted(clocks):
        if rig.doc["accessors"][index]["count"] > KEY_LIMIT:
            fail("Too many motion-root keys. Trim the clip.", clip=name)
        knots.append(rig._rows(index, "SCALAR")[:, 0])
    keys = np.unique(np.concatenate(knots))
    counts = np.maximum(1, np.ceil(np.diff(keys) * 60 - 1.0e-4).astype(int))
    if counts.sum() >= KEY_LIMIT:
        fail("Too many motion-root keys. Trim the clip.", clip=name)
    # Casting before sampling keeps both trajectories on the glTF float clock.
    sections = [np.linspace(a, b, n, endpoint=False) for a, b, n in zip(keys, keys[1:], counts)]
    return np.unique(np.concatenate([*sections, keys[-1:]]).astype("<f4")).astype(float)


def replace_track(writer, clip, root, path, times, values):
    channel = next(
        (item for item in clip["channels"] if item["target"]["node"] == root and item["target"]["path"] == path), None
    )
    if channel is None:
        channel = {"target": {"node": root, "path": path}}
        clip["channels"].append(channel)
        sampler = {}
    else:
        sampler = dict(clip["samplers"][channel["sampler"]])
    if path == "rotation":
        signs = np.where(np.sum(values[:-1] * values[1:], axis=1) < 0, -1, 1)
        values = values * np.cumprod(np.r_[1, signs])[:, None]
    if np.max(np.abs(values - values[0])) < 1.0e-7:
        times, values = times[[0, -1]], values[[0, -1]]
    # Other targets may share the old sampler or its source accessors.
    sampler.update(input=writer.accessor(times), output=writer.accessor(values), interpolation="LINEAR")
    channel["sampler"] = len(clip["samplers"])
    clip["samplers"].append(sampler)


def decompose(rig, body, root, name, yaw, times, origin, vertical):
    local = rig.sample(name, times, transform_nodes=set(body.order))
    pose = body.fk(local, len(times))
    joint = pose[root]
    start = joint.p[0].copy()
    offset = start - body.neutral[root].p[0]
    axes = [0, 1, 2] if vertical else [0, 2]
    if origin == "bind":
        start[axes] -= offset[axes]
        joint.p[:, axes] -= offset[axes]
    angles = np.zeros(len(times))
    if yaw:
        rotation = np.broadcast_to(joint.q, (len(times), 4))
        relative = product(rotation, inverse(rotation[0]))
        # Project the quaternion onto its twist around model +Y. A pure
        # 180-degree swing has no unique twist and needs an authoring choice.
        if np.min(np.hypot(relative[:, 1], relative[:, 3])) < 1.0e-6:
            fail("Ambiguous motion-root twist. Remove --yaw or choose an upright motion root.", clip=name)
        angles = np.unwrap(2 * np.arctan2(relative[:, 1], relative[:, 3]))
        angles -= angles[0]
    turn = np.zeros((len(times), 4))
    turn[:, 1] = np.sin(angles / 2)
    turn[:, 3] = np.cos(angles / 2)
    # P(t) = travel(t) * inPlace(t). Turning can carry an off-center origin.
    travel = joint.p - rotate(turn, start)
    keys = np.column_stack((times / times[-1], travel[:, axes], np.degrees(angles)))
    keys[0] = 0
    joint.p[:, axes] = start[axes]
    if yaw:
        joint.q = unit(product(inverse(turn), rotation))
    body.write(local, pose, [root], [root])
    return keys, local[root, "translation"], local[root, "rotation"], offset[axes]


def refine(rig, body, root, name, yaw, origin, vertical):
    """Bound midpoint error after interpolation, including turns around an offset pivot."""
    times = timeline(rig, name, set(body.order))
    # The local source translation is scaled by the root's parent in model space.
    parent_scale = body.neutral[root].scale / body.bind[root].scale
    for _ in range(12):
        samples = np.empty(2 * len(times) - 1)
        samples[::2] = times
        samples[1::2] = (times[:-1] + times[1:]) / 2
        curve, position, rotation, offset = decompose(rig, body, root, name, yaw, samples, origin, vertical)

        def deviation(values):
            mid = (values[:-1:2] + values[2::2]) / 2
            return np.linalg.norm(values[1::2] - mid, axis=1)

        error = deviation(curve[:, 1:-1]) + parent_scale * deviation(position)
        if yaw:
            a, b = rotation[:-1:2], rotation[2::2]
            mid = unit(a + np.where(np.sum(a * b, axis=1, keepdims=True) < 0, -b, b))
            dot = np.abs(np.sum(mid * rotation[1::2], axis=1))
            angle = 2 * np.arccos(np.minimum(1.0, dot)) + np.radians(deviation(curve[:, -1:]))
            error += angle * max(1.0, np.linalg.norm(body.neutral[root].p[0]))
        refine_at = error > 5.0e-5
        if not refine_at.any():
            return times, curve[::2], position[::2], rotation[::2], offset
        extra = samples[1::2][refine_at].astype("<f4").astype(float)
        updated = np.unique(np.concatenate((times, extra)))
        if len(updated) > KEY_LIMIT or len(updated) == len(times):
            break
        times = updated
    fail("Root motion needs too many samples. Trim the clip or simplify the motion root.", clip=name)


def split(writer, rig, body, root, name, yaw, origin, vertical):
    clip = rig.clips[name]
    extras = clip.setdefault("extras", {})
    if not isinstance(extras, dict):
        fail("The clip already uses non-object extras. Preserve those in a named field first.", clip=name)
    if FIELD in extras:
        fail("Clip already contains root motion. Use the original before extracting again.", clip=name)
    times, keys, position, rotation, offset = refine(rig, body, root, name, yaw, origin, vertical)
    linear = keys[:, 0:1] * keys[-1, 1:]
    if np.max(np.abs(keys[:, 1:] - linear)) < 1.0e-6:
        keys = keys[[0, -1]]
    extras[FIELD] = {"version": 2 if vertical else 1, "node": rig.label(root), "keys": keys.tolist()}
    replace_track(writer, clip, root, "translation", times, position)
    if yaw:
        replace_track(writer, clip, root, "rotation", times, rotation)
    return offset


def bake(source, staged, node, clips, yaw, origin, vertical=False):
    with library(source) as rig, np.errstate(invalid="raise", over="raise", divide="raise"):
        if len(rig.names.get(node, [])) != 1:
            fail("Choose a unique motion root.", node=node)
        root = rig.node(node)
        if "matrix" in rig.nodes[root]:
            fail("Use TRS on the animated motion root.", node=node)
        if not rig.visible(root):
            fail("The motion root must drive a visible mesh.", node=node)
        for i in rig.active:
            item = rig.nodes[i]
            if "mesh" not in item:
                continue
            joints = rig.doc["skins"][item["skin"]]["joints"] if "skin" in item else [i]
            if not all(rig.under(joint, root) for joint in joints):
                fail("Choose a common ancestor of the visible meshes and skin joints.", node=node)
        if not rig.clips:
            fail("The GLB contains no animation clips.")
        selected = clips or list(rig.clips)
        for name in selected:
            if name not in rig.clips:
                fail("Unknown animation clip.", clip=name, available=list(rig.clips))
        body = Body(rig, [root], None)
        writer = Writer(rig)
        offsets = {}
        try:
            for name in selected:
                offset = split(writer, rig, body, root, name, yaw, origin, vertical)
                if np.linalg.norm(offset) > 1.0e-5:
                    offsets[name] = offset.tolist()
            writer.save(staged)
            return offsets
        except FloatingPointError as exc:
            raise Problem("root_motion", "Check motion-root values and transforms for numerical overflow.") from exc
