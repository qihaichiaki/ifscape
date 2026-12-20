"""Measure collision proxies from the dominant skin influences in a biped's default pose."""

from __future__ import annotations

import math

import numpy as np

from toolchain.projects.project import Problem
from .lod_glb import geometry
from .retarget_pose import inverse, rotate, unit
from .skin_pose import node_matrices, skin_positions


def envelopes(rig, selected):
    """Fold small auxiliary, finger and twist joints into their closest proxy."""
    primitives = []
    total = 0
    for i in sorted(rig.active):
        node = rig.nodes[i]
        if "skin" not in node or "mesh" not in node:
            continue
        owners = []
        for j in rig.doc["skins"][node["skin"]]["joints"]:
            owners.append(next((n for n in (j, *rig.ancestors(j)) if n in selected), -1))
        if max(owners) < 0:
            continue
        for idx, prim in enumerate(rig.doc["meshes"][node["mesh"]]["primitives"]):
            total += rig.doc["accessors"][prim["attributes"]["POSITION"]]["count"]
            primitives.append((i, idx, prim, np.array(owners)))
    if not primitives:
        raise Problem("ragdoll_skin", "The selected skeleton does not drive an active skinned mesh.")
    # Bound the temporary skin matrices per character, keeping a stable
    # sampling interval across meshes instead of skipping small body parts.
    step = max(1, math.ceil(total / 131072))
    transforms = node_matrices(rig, {}, 0)
    points, winners = [], []
    for i, idx, prim, owners in primitives:
        path = f"/meshes/{rig.nodes[i]['mesh']}/primitives/{idx}"
        attrs, morphs, *_ = geometry(rig.streams, prim, path)
        attrs = {key: attrs[key][::step] for key in ("POSITION", "JOINTS_0", "WEIGHTS_0")}
        slots = [k for k, target in enumerate(prim.get("targets", [])) if "POSITION" in target]
        deltas = [(k, v[::step]) for k, v in zip(slots, morphs)]
        points.append(skin_positions(rig, {}, 0, i, transforms, attrs, deltas))
        indices = attrs["JOINTS_0"]
        winners.append(owners[indices[np.arange(len(indices)), np.argmax(attrs["WEIGHTS_0"], axis=1)]])
    owner = np.concatenate(winners)
    verts = np.concatenate(points)
    if np.all(owner < 0) or not np.all(np.isfinite(verts)):
        raise Problem("ragdoll_skin", "Check skin weights and inverse bind matrices on this character.")
    return {name: verts[owner == j] for j, name in selected.items()}


# Relative masses provide a stable starting point. Blend in measured
# volume so a large stylized head or boots have a visible physical effect.
MASS = {
    "pelvis": 14.0,
    "spine": 17.0,
    "head": 4.8,
    "upperArm": 2.3,
    "lowerArm": 1.13,
    "hand": 0.57,
    "thigh": 7.0,
    "calf": 4.0,
    "foot": 1.2,
}
LIMIT = {"spine": 40, "head": 45, "upperArm": 110, "lowerArm": 105, "thigh": 100, "calf": 100}
WIDTH = {
    "pelvis": 0.50,
    "spine": 0.48,
    "head": 0.47,
    "upperArm": 0.21,
    "lowerArm": 0.19,
    "hand": 0.29,
    "thigh": 0.22,
    "calf": 0.16,
    "foot": 0.33,
}


def length(v):
    return float(np.linalg.norm(v))


def dimensions(key, line, points, up, forward):
    size = length(line)
    if not 0.0002 < size < 100:
        raise Problem("ragdoll_scale", "Check bone lengths and export in metres.", role=key, length=size)
    t = points @ line / size**2
    middle = points[(t >= 0.1) & (t <= 0.9)]
    radial = np.linalg.norm(np.cross(middle, line / size), axis=1)
    method = "lengthFallback" if len(radial) < 8 else "skin"
    width = WIDTH[key] * size if method == "lengthFallback" else float(np.quantile(radial, 0.75))
    ratio = 1.15 if key in ("spine", "pelvis") else 0.88
    radius = max(0.065 * size, min(ratio * size, width))
    if width != radius:
        method = "clampedSkin"
    if key in ("head", "hand") and len(points) >= 8:
        # The runtime trims 0.7 radii off each end of the capsule
        # before adding the hemispheres.
        line = line / size * max(0.65 * size, size - 0.3 * radius)
    if key == "foot" and len(points) >= 8:
        direction = line - up * np.dot(line, up)
        direction = unit(direction) if length(direction) > 0.02 * size else forward
        depth = max(0.05 * size, float(np.quantile(points @ -up, 0.95)))
        radius = max(0.80 * depth, min(0.85 * depth, radius))
        reach = max(0.6 * size, min(1.65 * size, float(np.quantile(points @ direction, 0.95)) - 0.55 * radius))
        drop = (depth - radius) / max(0.45, 1 - 0.7 * radius / reach)
        line = direction * reach - up * min(0.8 * size, drop)
    if not 0.001 <= radius <= 10 or not 0.0002 < length(line) < 100:
        raise Problem("ragdoll_scale", "Check model size in metres.", role=key, radius=radius)
    return (
        line,
        radius,
        {
            "vertices": len(points),
            "radialSamples": len(radial),
            "method": method,
            "rawRadius": round(width, 6),
            "radius": round(radius, 6),
        },
    )


def fit_bodies(neutral, preview, joints, labels, segments, surfaces, mass):
    def bind(role):
        return neutral[joints[role]].p[0]

    torso = length(bind("head") - bind("pelvis"))
    facing = np.cross(bind("left.upperArm") - bind("right.upperArm"), bind("head") - bind("pelvis"))
    if torso < 0.0002 or length(facing) < 1.0e-7:
        raise Problem("ragdoll_chain", "Check the head, pelvis and shoulder positions in the bind pose.")
    up = unit(bind("head") - bind("pelvis"))
    forward = unit(facing)
    rows, report, volumes, baseline = {}, {}, {}, {}
    for role, target in segments.items():
        key = role.split(".")[-1]
        points = surfaces[role] - bind(role)
        if target:
            line = bind(target) - bind(role)
        elif key == "head":
            height = float(np.quantile(points @ up, 0.95)) if len(points) >= 8 else 0.33 * torso
            line = up * max(0.12 * torso, min(1.4 * torso, height))
        elif key == "hand":
            arm = bind(role) - bind(role[:-4] + "lowerArm")
            axis = unit(arm)
            reach = float(np.quantile(points @ axis, 0.95)) if len(points) >= 8 else 0.58 * length(arm)
            line = axis * max(0.25 * length(arm), min(0.90 * length(arm), reach))
        else:
            line = (forward - 0.42 * up) * 0.23 * torso
        line, radius, shape = dimensions(key, line, points, up, forward)
        # Offsets are expressed in model metres along the bone's normalized
        # local basis. Import node scales have already been applied in FK.
        offset = rotate(inverse(neutral[joints[role]].q), line)
        tip = offset.round(6).tolist() if key in ("head", "foot", "hand") else labels[target]
        row = dict(node=labels[role], tip=tip, radius=round(radius, 6))
        if key in LIMIT:
            row["limit"] = LIMIT[key]
        elif key in ("hand", "foot"):
            row["joint"] = "fixed"
        baseline[role] = MASS[key]
        volumes[role] = radius**2 * (max(0.0, length(line) - 1.4 * radius) + 4 * radius / 3)
        rows[role] = row
        frame = preview[joints[role]]
        start = frame.p[0]
        orientation = frame.q[0] if frame.q.ndim == 2 else frame.q
        end = preview[joints[target]].p[0] if isinstance(tip, str) else start + rotate(orientation, offset)
        if length(end - start) < 0.0002:
            raise Problem("ragdoll_chain", "Collapsed proxy in reference pose.", role=role)
        report[role] = dict(
            node=labels[role],
            start=start.round(6).tolist(),
            end=end.round(6).tolist(),
            direction=unit(end - start).round(6).tolist(),
            length=round(length(end - start), 6),
            **shape,
            estimate=shape["method"] != "skin" or key == "foot" and target is None,
        )
    for key, row in rows.items():
        share = 0.75 * baseline[key] / sum(baseline.values()) + 0.25 * volumes[key] / sum(volumes.values())
        row["mass"] = round(mass * share, 6)
    return rows, report
