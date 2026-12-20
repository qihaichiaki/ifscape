"""Keep scene-space anchors attached across whole assembly edits and copies."""

from math import dist, isclose

from toolchain.projects.project import Problem
from .transforms import UNITS, matrix, mul, rotation


def remap(joint, origin, target, turn, factor):
    """Transform a constraint's geometry, preserving authored physical tuning."""
    row = dict(joint)
    if origin == target and turn == UNITS and factor == 1:
        return row
    offset = [x - y for x, y in zip(row["anchor"], origin)]
    row["anchor"] = [round(p + factor * d, 8) for p, d in zip(target, mul(turn, offset))]
    if row["type"] in ("hinge", "slider") and turn != UNITS:
        axis = row.get("axis", UNITS[1])
        rotated = mul(turn, axis)
        if dist(axis, rotated) > 1e-10:
            row["axis"] = [float(f"{v:.12g}") for v in rotated]
    if row["type"] == "slider" and factor != 1 and "limits" in row:
        row["limits"] = [v * factor for v in row["limits"]]
    return row


def moved(joint, entities, changes):
    """A root may pivot in place. Both ends must see one positive similarity."""
    result = []
    for key in (joint["a"], joint["b"]):
        old = entities[key]
        new = {**old, **changes[key]}
        if any(abs(x) < 1e-12 for x in old["scale"]):
            raise Problem("joint_transform", "关节两端的缩放不能为零。", id=joint["id"])
        zoom = [x / y for x, y in zip(new["scale"], old["scale"])]
        turn = UNITS
        if old["rotation"] != new["rotation"]:
            turn = matrix(rotation(new["rotation"]), list(zip(*rotation(old["rotation"]))))
        result.append((old["position"], new["position"], turn, zoom))
    p, q, turn, zoom = result[0]
    a, b, other, scales = result[1]
    ratio = zoom[0]
    valid_scale = ratio > 0 and all(isclose(v, ratio, rel_tol=1e-5, abs_tol=1e-7) for v in [*zoom, *scales])
    valid_turn = all(dist(v, w) <= 2e-6 for v, w in zip(turn, other))
    offset = mul(turn, [x - y for x, y in zip(a, p)])
    predicted = [x + ratio * y for x, y in zip(q, offset)]
    if not valid_scale or not valid_turn or dist(predicted, b) > 1e-5 * max(1, dist(a, p)):
        raise Problem(
            "joint_transform",
            "关节两端需一起平移、旋转或等比缩放。独立调整时请分开编辑，或一并指定关节锚点与轴。",
            id=joint["id"],
        )
    return remap(joint, p, q, turn, ratio)


def follow(doc, transforms, after):
    joints = doc.docs[doc.scene].get("joints3d")
    if not joints or len(transforms) < 2:
        return
    edits = {}
    for path, (key, field, old) in transforms.items():
        edits.setdefault(key, {})[field] = after.get(path, old)
    if len(edits) < 2:
        return
    entities = doc.current["entities"]
    updated = [moved(row, entities, edits) if row["a"] in edits and row["b"] in edits else row for row in joints]
    if updated != joints:
        stage(doc, after, updated)


def stage(doc, after, rows):
    initial = doc.first[doc.scene].get("joints3d")
    value = rows or ([] if initial is not None else None)
    if value == initial:
        after.pop("/joints3d", None)
    else:
        after["/joints3d"] = value
