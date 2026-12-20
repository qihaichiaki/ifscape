"""Vertical projection onto one authored, static surface, independent of the player."""

from math import acos, degrees, hypot, isqrt

from . import collision_mesh
from .collision import center
from .document import require
from .transforms import cross, matrix, mul, pose

MAX_TRIANGLES = 131072
MAX_REFERENCES = 1048576
MAX_TESTS = 4000000


def limit(ok):
    require(ok, "表面过密或重叠过多。请拆分地块或改用低模网格碰撞体。", "surface_limit")


def transformed(origin, axes, point):
    p = tuple(a + b for a, b in zip(origin, mul(axes, point)))
    require(all(abs(v) <= 1e9 for v in p), "表面顶点超出世界范围。", "invalid_surface")
    return p


def cube(origin, axes):
    corners = [transformed(origin, axes, [0.5 if i & bit else -0.5 for bit in (1, 2, 4)]) for i in range(8)]
    for a, b, c in ((1, 2, 4), (2, 4, 1), (4, 1, 2)):
        for i in (0, c):
            yield corners[i], corners[i + a], corners[i + a + b]
            yield corners[i], corners[i + a + b], corners[i + b]


def triangles(source, origin, axes, rules):
    for total, count, _, _, (offset, local), part in source.parts(rules):
        limit(total <= MAX_TRIANGLES)
        positions = source.accessor(part["attributes"]["POSITION"], True)
        indices = source.accessor(part["indices"], False) if "indices" in part else None
        base, basis = transformed(origin, axes, offset), matrix(axes, local)
        points = {}
        for first in range(0, 3 * count, 3):
            face = []
            for n in range(first, first + 3):
                i = indices(n)[0] if indices else n
                if i not in points:
                    points[i] = transformed(base, basis, positions(i))
                face.append(points[i])
            yield face


class Surface:
    """One triangle table with a bounded XZ index, retained across brush strokes."""

    def __init__(self, key, faces, files):
        self.key, self.files = key, files
        lo, hi = [float("inf")] * 3, [float("-inf")] * 3
        pending = []
        for p, q, r in faces:
            u = [a - b for a, b in zip(q, p)]
            v = [a - b for a, b in zip(r, p)]
            n = cross(u, v)
            length = hypot(*n)
            if abs(n[1]) <= length * 1e-10:
                continue
            # Surface normals always point out of the upper envelope, even for
            # inconsistent source winding and negative instance scales.
            normal = [a / (length if n[1] > 0 else -length) for a in n]
            slope = degrees(acos(min(1, normal[1])))
            d = -n[1]
            face = (*p, v[2] / d, -v[0] / d, -u[2] / d, u[0] / d, u[1], v[1], normal, slope)
            lower, upper = list(map(min, p, q, r)), list(map(max, p, q, r))
            lo, hi = list(map(min, lo, lower)), list(map(max, hi, upper))
            pending.append((lower, upper, face))
        require(pending, "该表面没有可向下投影的三角面。请选择非竖直网格。", "invalid_surface")
        self.box = [lo, hi]
        self.count = len(pending)
        self.width = w = min(128, max(1, isqrt(self.count) // 2))
        self.dx, self.dz = w / (hi[0] - lo[0]), w / (hi[2] - lo[2])
        self.bins = [[] for _ in range(w * w)]
        references = 0
        for lower, upper, face in pending:
            left, near = self.cell(lower[0], lower[2])
            right, far = self.cell(upper[0], upper[2])
            references += (right - left + 1) * (far - near + 1)
            limit(references <= MAX_REFERENCES)
            for row in range(near, far + 1):
                for col in range(left, right + 1):
                    self.bins[row * w + col].append(face)

    def cell(self, x, z):
        lo = self.box[0]
        return min(int((x - lo[0]) * self.dx), self.width - 1), min(int((z - lo[2]) * self.dz), self.width - 1)

    def projector(self):
        remaining = MAX_TESTS

        def project(x, z):
            nonlocal remaining
            lo, hi = self.box
            if not (lo[0] <= x <= hi[0] and lo[2] <= z <= hi[2]):
                return None
            col, row = self.cell(x, z)
            candidates = self.bins[row * self.width + col]
            remaining -= len(candidates)
            limit(remaining >= 0)
            best = None
            for x0, y0, z0, ax, az, bx, bz, ay, by, normal, slope in candidates:
                a = (x - x0) * ax + (z - z0) * az
                b = (x - x0) * bx + (z - z0) * bz
                if a >= -1e-9 and b >= -1e-9 and a + b <= 1 + 1e-9:
                    y = y0 + a * ay + b * by
                    if best is None or y > best[0]:
                        best = y, normal, slope
            return best

        return project


def load(session, spec, keys, cache):
    objects = session.doc.current["entities"]
    target, kind = spec.get("target"), spec.get("surface", "model")
    require(
        isinstance(target, str) and target in objects and target not in keys,
        "请选择当前场景中未随布景复制的目标。",
        "invalid_surface",
    )
    require(kind in ("model", "collider"), "请选择可见模型 model 或网格碰撞体 collider。")
    entity = objects[target]
    origin, axes, _ = pose(objects, target, cache)
    mesh = entity.get("mesh", {})
    model, rules = mesh.get("model", ""), mesh.get("nodes", {})
    body = entity.get("body3d") or {}
    require(body.get("type", "static") == "static", "请指定静态表面。", "invalid_surface")
    if kind == "collider":
        require(body.get("shape") == "mesh", "该对象没有网格碰撞体。", "invalid_surface")
        origin = center(entity, body)
        rules = body.get("nodes") or ({} if body.get("model") else rules)
        model = body.get("model") or model
    else:
        require(not mesh.get("instances"), "成组实例表面请指定独立碰撞代理。", "invalid_surface")
    require(
        model == "@cube" or model.lower().endswith((".gltf", ".glb")),
        "请选择方块或静态 glTF、GLB 三角网格。",
        "invalid_surface",
    )
    key = (session.project.path, model, tuple(sorted(rules.items())), origin, axes)

    def build():
        old = getattr(session, "_scatter_surface", None)
        if old and old.key == key and old.files.items() <= session.versions["resources"].items():
            # Never let a cached index mask a source change between plan and compose.
            for name in old.files:
                collision_mesh.mounted_bytes(session, name, collision_mesh.MAX_BYTES)
            return old
        if model == "@cube":
            return Surface(key, cube(origin, axes), {})
        source = collision_mesh.Source(session, model)
        return Surface(key, triangles(source, origin, axes, rules), source.files)

    session._scatter_surface = index = collision_mesh.read_mesh(model, build)
    return index, {
        "target": target,
        "kind": kind,
        "model": model,
        "nodes": rules,
        "box": index.box,
        "faces": index.count,
    }
