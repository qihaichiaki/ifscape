"""Calibrate upright characters in shoulder space, independent of exporter pivot conventions."""

from math import hypot
from toolchain.projects.project import Problem
from . import collision_mesh
from .document import require, valid_value, ZERO
from .transforms import cross, dot, determinant, coordinates, mul, matrix, UNITS


def add(a, b):
    return [x + y for x, y in zip(a, b)]


def sub(a, b):
    return [x - y for x, y in zip(a, b)]


def axes(across):
    up = [0, 1, 0]
    return [across, up, cross(across, up)]


def measure(session, rig):
    """Estimate the back at the upper torso, not the most distant scarf tip.

    Sample at most 12k raw bind vertices in the active scene. This estimate
    is for initial placement only, never for collision or pose evaluation.
    """
    left, right, hips, other = (
        rig.roles.get(k, []) for k in ("left.upperArm", "right.upperArm", "left.thigh", "right.thigh")
    )
    if any(len(pair) != 1 for pair in (left, right, hips, other)):
        return None
    l, r, a, b = (rig.position(pair[0]) for pair in (left, right, hips, other))
    at = [(x + y) / 2 for x, y in zip(l, r)]
    torso = at[1] - (a[1] + b[1]) / 2
    direction = sub(l, r)
    direction[1] = 0
    width = hypot(*direction)
    if width < 1.0e-5 or torso < 1.0e-5:
        return None
    across = [v / width for v in direction]
    if dot(across, sub(a, b)) <= 0:
        return None
    forward = axes(across)[2]

    def sample():
        source = collision_mesh.Source(session, rig.model)
        primitives = []
        for i in rig.order:
            if "mesh" not in rig.nodes[i]:
                continue
            for part in source.doc["meshes"][rig.nodes[i]["mesh"]]["primitives"]:
                index = part["attributes"]["POSITION"]
                accessor = collision_mesh.ref(source.accessors, index, "POSITION")
                primitives.append((i, index, collision_mesh.integer(accessor["count"], 1)))
                if len(primitives) > 1024:
                    return None
        step = max(1, (sum(k for _, _, k in primitives) + 11999) // 12000)
        back, height = [], 0
        for i, index, count in primitives:
            get = source.accessor(index, True)
            # Joint palettes already include skin placement in the bind space.
            origin, columns = (ZERO, UNITS) if "skin" in rig.nodes[i] else rig.frame(i)
            for j in range(0, count, step):
                p = sub(add(origin, mul(columns, get(j))), at)
                height = max(height, -p[1])
                if -0.55 * torso <= p[1] <= 0.08 * torso and abs(dot(across, p)) <= 0.48 * width:
                    back.append(-dot(p, forward))
        if len(back) < 8 or height <= torso:
            return None
        back.sort()
        rear = back[round((len(back) - 1) * 0.98)]
        result = dict(shoulders=at, across=across, width=width, height=height, torso=torso, rear=rear)
        return result if valid(result) and rear <= width * 1.5 else None

    try:
        return collision_mesh.read_mesh(rig.model, sample)
    except Problem as exc:
        if exc.code in ("mesh_preview_limit", "invalid_collision_mesh"):
            return None
        raise


def valid(body):
    return (
        isinstance(body, dict)
        and valid_value(body.get("shoulders"), ZERO)
        and valid_value(body.get("across"), ZERO)
        and abs(hypot(*body["across"]) - 1) < 1e-6
        and abs(body["across"][1]) < 1e-6
        and all(
            type(body.get(k)) in (float, int) and 1.0e-7 < body[k] < 1.0e6 for k in ("width", "height", "torso", "rear")
        )
    )


class Fit:
    def __init__(self, source, dest, specs, rig):
        require(valid(source) and valid(dest), "需要有效的双肩、髋部和躯干轮廓。可改用初始姿势或局部挂点。", "body_fit")
        self.rig, self.specs = rig, specs
        self.source, self.dest = source, dest
        self.before, self.after = axes(source["across"]), axes(dest["across"])
        self.turn = matrix(self.after, list(zip(*self.before)))
        self.width = dest["width"] / source["width"]
        self.height = dest["height"] / source["height"]
        self.torso = dest["torso"] / source["torso"]

    def report(self):
        return dict(
            widthScale=self.width,
            heightScale=self.height,
            torsoScale=self.torso,
            back=self.dest["rear"],
            shoulders=self.dest["shoulders"],
            forward=self.after[2],
        )

    def place(self, key, offset, target, height):
        spec = self.specs[key]
        require(valid_value(spec.get("origin"), ZERO), "方案缺少源骨骼位置，请重新提取。", node=key)
        point = add(spec["origin"], mul(spec["bind"], offset))
        x, y, z = [dot(axis, sub(point, self.source["shoulders"])) for axis in self.before]
        # Preserve the gap to the surface. A mail bag is not part of the
        # skeletal hierarchy but can be thicker than the entire source torso.
        z = (z + self.source["rear"]) * self.width - self.dest["rear"]
        new = add(self.dest["shoulders"], mul(self.after, [x * self.width, y * height, z]))
        i = self.rig.resolve(target)
        cols = self.rig.bind(i)
        return coordinates(cols, sub(new, self.rig.position(i)), determinant(cols))

    def drape(self, original, part):
        def spine(key):
            return self.specs.get(key, {}).get("role") in ("spine", "pelvis", "neck")

        parent = original["parentNode"]
        if not spine(parent):
            return
        part["position"] = self.place(parent, original["position"], part["parentNode"], self.height)
        part["scale"] = [x * r for x, r in zip(part["scale"], [self.width, self.height, self.width])]
        for old, new in zip(original.get("capsules", []), part.get("capsules", [])):
            a = old.get("nodeA", "")
            b = old.get("nodeB", a)
            if spine(a):
                if "b" not in old and b != a:
                    new.setdefault("b", new["a"])
                new["a"] = self.place(a, old["a"], new["nodeA"], self.torso)
            if spine(b) and (b != a or "b" in old):
                new["b"] = self.place(b, old.get("b", old["a"]), new.get("nodeB", new.get("nodeA")), self.torso)
            new["radius"] *= self.width
