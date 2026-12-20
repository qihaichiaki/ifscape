"""Column-vector TRS in the same Rz * Ry * Rx convention as glm::quat(euler)."""
from __future__ import annotations

from math import atan2, cos, degrees, hypot, isfinite, prod, radians, sin
from toolchain.projects.project import Problem

UNITS = [[1, 0, 0], [0, 1, 0], [0, 0, 1]]


def dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def cross(a, b):
    x, y, z = a
    i, j, k = b
    return [y*k-z*j, z*i-x*k, x*j-y*i]


def mul(m, v):
    return [dot(r, v) for r in zip(*m)]


def matrix(a, b):
    return [mul(a, v) for v in b]


def rotation(euler):
    x, y, z = map(radians, euler)
    a, b, c = cos(x), cos(y), cos(z)
    i, j, k = sin(x), sin(y), sin(z)
    return [[c*b, k*b, -j], [c*j*i-k*a, k*j*i+c*a, b*i], [c*j*a+k*i, k*j*a-c*i, b*a]]


def angles(axes):
    x, y, z = axes
    d = hypot(x[0], x[1])
    if d < 1e-8:
        return [degrees(atan2(-z[1], y[1])), degrees(atan2(-x[2], d)), 0]
    return list(map(degrees, (atan2(y[2], z[2]), atan2(-x[2], d), atan2(x[1], x[0]))))


def node_pose(parent, columns):
    origin, axes, orientation = parent

    # A glTF node may include scale, shear or a mirrored basis. Keep the
    # complete affine matrix for positions and derive a right-handed gizmo
    # orientation separately, matching geometry.js.
    def unit(v):
        length = hypot(*v) or 1
        return [x / length for x in v]

    x = unit(columns[0])
    z = unit(cross(x, columns[1]))
    basis = [x, cross(z, x), z]
    point = [x + y for x, y in zip(origin, mul(axes, columns[3]))]
    return point, matrix(axes, columns[:3]), matrix(orientation, basis)


def parent_pose(entities, row, cache):
    parent = pose(entities, row.get("parent"), cache)
    if not row.get("parentNode"):
        return parent
    if "parentNodeFrame" not in row:
        raise Problem("attachment_frame", "请在已载入本场景的 Windows 工作台中采样骨骼姿态。", node=row["parentNode"])
    return node_pose(parent, row["parentNodeFrame"])


def pose(entities, key, cache):
    if not key:
        return [0, 0, 0], UNITS, UNITS
    if key not in cache:
        e = entities[key]
        origin, parent, orientation = parent_pose(entities, e, cache)
        pos = [a+b for a, b in zip(origin, mul(parent, e["position"]))]
        turn = rotation(e["rotation"])
        rotated = matrix(parent, turn)
        axes = [[x * scale for x in axis] for axis, scale in zip(rotated, e["scale"])]
        # Both matrices are the identity for a root. Keep the full parent
        # basis and the unscaled orientation separate for nested transforms.
        cache[key] = pos, axes, rotated if parent is orientation else matrix(orientation, turn)
    return cache[key]


def world_field(entities, key, cache):
    e = entities[key]
    try:
        pos, axes, turn = pose(entities, key, cache)
    except Problem as error:
        if error.code != "attachment_frame":
            raise
        return {"unavailable": error.code}
    return {
        "position": pos,
        "rotation": angles(turn) if e.get("parent") else e["rotation"],
        "scale": [hypot(*v) * (-1 if s < 0 else 1) for v, s in zip(axes, e["scale"])],
        "axes": axes,
        "orientation": turn,
    }


def world_fields(entities, *, changed=None, children_only=False):
    if changed is not None and not changed:
        return {}
    cache = {}
    result = {}
    affected = {}

    def moved(key):
        # Includes descendants whose local pose did not change. Parents can
        # appear after their children in the source file.
        if key not in affected:
            parent = entities[key].get("parent")
            affected[key] = key in changed or bool(parent and moved(parent))
        return affected[key]

    for key, e in entities.items():
        # The inspector already has exact TRS values for scene roots. A
        # parent needed to evaluate a child is still resolved by pose().
        if children_only and not e.get("parent"):
            continue
        if changed is not None and not moved(key):
            continue
        result[key] = world_field(entities, key, cache)
    return result


def determinant(axes):
    det = dot(axes[0], cross(axes[1], axes[2]))
    volume = prod(hypot(*axis) for axis in axes)
    if not isfinite(det) or abs(det) <= 1e-10 * volume:
        raise Problem("singular_parent", "父级变换不可逆，无法转换为局部值。")
    return det


def coordinates(axes, vector, det):
    return [dot(vector, cross(axes[i - 2], axes[i - 1])) / det for i in range(3)]


def to_local(entities, key, name, value, cache=None):
    e = entities[key]
    if not e.get("parent"):
        return value
    origin, axes, turn = parent_pose(entities, e, {} if cache is None else cache)
    det = determinant(axes)
    if name == "position":
        delta = [a-b for a, b in zip(value, origin)]
        return coordinates(axes, delta, det)
    if name == "rotation":
        return angles(matrix(list(zip(*turn)), rotation(value)))
    if name == "scale":
        basis = matrix(axes, rotation(e["rotation"]))
        return [v / hypot(*axis) for v, axis in zip(value, basis)]
    raise Problem("invalid_edit", "该字段没有世界坐标。")


def local_batch(entities, changes):
    """Resolve a simultaneous world edit against its final parent transforms."""
    by_id = {}
    for path, (key, field, value, _) in changes.items():
        by_id.setdefault(key, {})[field] = (path, value)
    order = {"": 0}

    def depth(key):
        if key not in order:
            order[key] = depth(entities[key].get("parent") or "") + 1
        return order[key]

    objects = dict(entities)
    cache = {}
    for key in sorted(by_id, key=depth):
        row = objects[key] = dict(objects[key])
        # Nonuniform parent scale changes the effective length of each
        # rotated axis. Establish orientation before solving scale.
        for field in ("position", "rotation", "scale"):
            if field in by_id[key]:
                path, value = by_id[key][field]
                local = to_local(objects, key, field, value, cache)
                row[field] = [round(x, 8) for x in local]
                yield path, row[field]
