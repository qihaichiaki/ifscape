"""Column-vector TRS in the same Rz * Ry * Rx convention as glm::quat(euler)."""
from __future__ import annotations

from math import atan2, cos, degrees, hypot, radians, sin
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


def pose(entities, key, cache):
    if not key:
        return [0, 0, 0], UNITS, UNITS
    if key not in cache:
        e = entities[key]
        origin, parent, orientation = pose(entities, e.get("parent"), cache)
        pos = [a+b for a, b in zip(origin, mul(parent, e["position"]))]
        turn = rotation(e["rotation"])
        axes = [[x * scale for x in axis] for axis, scale in zip(matrix(parent, turn), e["scale"])]
        cache[key] = pos, axes, matrix(orientation, turn)
    return cache[key]


def world_fields(entities):
    cache = {}
    result = {}
    for key, e in entities.items():
        pos, axes, turn = pose(entities, key, cache)
        result[key] = {"position": pos, "rotation": angles(turn) if e.get("parent") else e["rotation"],
                       "scale": [hypot(*v) * (-1 if s < 0 else 1) for v, s in zip(axes, e["scale"])],
                       "axes": axes, "orientation": turn}
    return result


def to_local(entities, key, name, value):
    e = entities[key]
    if not e.get("parent"):
        return value
    origin, axes, turn = pose(entities, e["parent"], {})
    det = dot(axes[0], cross(axes[1], axes[2]))
    if abs(det) < 1e-10:
        raise Problem("singular_parent", "父级变换不可逆，无法转换为局部值。")
    if name == "position":
        delta = [a-b for a, b in zip(value, origin)]
        return [dot(delta, cross(axes[i-2], axes[i-1])) / det for i in range(3)]
    if name == "rotation":
        return angles(matrix(list(zip(*turn)), rotation(value)))
    if name == "scale":
        basis = matrix(axes, rotation(e["rotation"]))
        return [v / hypot(*axis) for v, axis in zip(value, basis)]
    raise Problem("invalid_edit", "该字段没有世界坐标。")
