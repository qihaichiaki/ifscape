"""Seeded, world-space brush recipes shared by interactive and headless layout."""

from bisect import bisect_right
from math import cos, floor, hypot, pi, sin, sqrt
from random import Random

from . import arrays, surface, terrain_brush
from .collision import UNIT
from .document import require, valid_value
from .transforms import mul, pose

MAX_STROKES = 32
MAX_POINTS = 256
MAX_SEED = 4294967295
FIELDS = {
    "target",
    "targets",
    "surface",
    "layer",
    "invertLayer",
    "minWeight",
    "seed",
    "count",
    "strict",
    "spacing",
    "center",
    "strokes",
    "radius",
    "minSlope",
    "maxSlope",
    "minHeight",
    "maxHeight",
    "align",
    "yaw",
    "scale",
    "anchor",
    "lift",
    "avoid",
}


def number(spec, key, default, low=-1e9, high=1e9):
    value = spec.get(key, default)
    require(valid_value(value, 0) and low <= value <= high, f"{key} 应在 {low} 到 {high} 之间。", field=key)
    return value


def interval(spec, key, default, low, high):
    value = spec.get(key, default)
    require(
        valid_value(value, [0, 0]) and low <= value[0] <= value[1] <= high,
        f"{key} 需要从小到大的两个数，范围 {low} 到 {high}。",
        field=key,
    )
    return value


def anchor_point(session, anchor, ids, keys, cache):
    objects = session.doc.current["entities"]
    pivot = pose(objects, ids[-1], cache)[0]
    if anchor == "pivot":
        return pivot, anchor
    boxes = {f["path"]: f["box"] for f in session.files if f.get("box")}
    lo, hi = [float("inf")] * 3, [float("-inf")] * 3
    for key in keys:
        item = objects[key]
        model = item.get("mesh", {}).get("model")
        if not model or not item.get("visible", True):
            continue
        box = UNIT if model in ("@cube", "@sphere") else boxes.get(model)
        require(box, f"{key} 的模型缺少边界。请使用原点对齐。", "missing_bounds", id=key)
        origin, axes, _ = pose(objects, key, cache)
        middle = mul(axes, [(a + b) * 0.5 for a, b in zip(*box)])
        half = [(b - a) * 0.5 for a, b in zip(*box)]
        for i, row in enumerate(zip(*axes)):
            extent = hypot(*row) * 0.5 if model == "@sphere" else sum(abs(a * b) for a, b in zip(row, half))
            p = origin[i] + middle[i]
            lo[i], hi[i] = min(lo[i], p - extent), max(hi[i], p + extent)
    if lo[1] > hi[1]:
        return pivot, "pivot"
    return [(lo[0] + hi[0]) / 2, lo[1], (lo[2] + hi[2]) / 2], anchor


def strokes_of(spec):
    require(("center" in spec) != ("strokes" in spec), "请提供 center 圆心或 strokes 笔画，二选一。")
    strokes = [[spec["center"]]] if "center" in spec else spec["strokes"]
    require(
        isinstance(strokes, list)
        and len(strokes) <= MAX_STROKES
        and all(isinstance(line, list) and line for line in strokes)
        and sum(map(len, strokes)) <= MAX_POINTS,
        f"最多 {MAX_STROKES} 笔，每笔至少 1 个点，合计不超过 {MAX_POINTS} 个点。",
    )
    for line in strokes:
        for point in line:
            require(valid_value(point, [0, 0]), "笔画坐标为世界空间 [X,Z]。", field="strokes")
    return strokes


def sampler(strokes, radius, rng):
    """Sample the union of round strokes without favouring corners or retraced lines.

    Choose a capsule by its area. Where two overlap, only the first segment
    owns the point. This also works for very distant, disconnected islands.
    """
    spans, areas, boxes, overlaps = [], [], [], []
    circle = pi * radius * radius
    total = 0.0
    seen = set()
    for line in strokes:
        for (x, z), (u, v) in zip(line, line[1:] or line):
            key = tuple(sorted(((x, z), (u, v))))
            if key in seen:
                continue
            seen.add(key)
            length = hypot(u - x, v - z)
            dx, dz = ((u - x) / length, (v - z) / length) if length else (1.0, 0.0)
            area = length * 2 * radius + circle
            # Only nearby stroke segments can own the same point. Compute
            # this once for at most 256 segments, not once per candidate.
            left, right = min(x, u) - radius, max(x, u) + radius
            near, far = min(z, v) - radius, max(z, v) + radius
            overlaps.append(
                [
                    spans[j]
                    for j, (a, b, c, d) in enumerate(boxes)
                    if left <= b and a <= right and near <= d and c <= far
                ]
            )
            boxes.append((left, right, near, far))
            spans.append((x, z, dx, dz, length, area))
            total += area
            areas.append(total)

    def sample():
        i = min(len(spans) - 1, bisect_right(areas, rng.random() * total))
        x, z, dx, dz, length, area = spans[i]
        if rng.random() * area < circle:
            angle, r = rng.random() * 2 * pi, radius * sqrt(rng.random())
            a, b = cos(angle) * r, sin(angle) * r
            if a > 0:
                a += length
        else:
            a, b = rng.random() * length, (2 * rng.random() - 1) * radius
        u, v = x + a * dx - b * dz, z + a * dz + b * dx
        for x, z, dx, dz, length, _ in overlaps[i]:
            along = min(length, max(0, (u - x) * dx + (v - z) * dz))
            if (u - x - along * dx) ** 2 + (v - z - along * dz) ** 2 <= radius * radius:
                return None
        return u, v

    return sample


def separation(session, ids, origin, avoid, spacing, cache):
    objects = session.doc.current["entities"]
    require(
        isinstance(avoid, list)
        and len(avoid) <= arrays.MAX_NODES
        and all(isinstance(key, str) and key in objects for key in avoid),
        "avoid 为需要避让的场景对象 ID 列表。",
    )
    bins = {}

    def add(x, z, test=True):
        if not spacing:
            return True
        i, j = floor(x / spacing), floor(z / spacing)
        if test:
            for a in range(i - 1, i + 2):
                for b in range(j - 1, j + 2):
                    for u, v in bins.get((a, b), ()):
                        if (x - u) ** 2 + (z - v) ** 2 < spacing**2:
                            return False
        bins.setdefault((i, j), []).append((x, z))
        return True

    if spacing:
        add(origin[0], origin[2], False)
        # Existing instances of a single source prefab should remain clear
        # when an artist adds more strokes in a later transaction.
        blocked = set(avoid)
        if len(ids) == 1 and (name := session.doc.rows.get(ids[0], {}).get("prefab")):
            blocked.update(key for key, row in session.doc.rows.items() if row.get("prefab") == name)
        for key in blocked:
            x, _, z = pose(objects, key, cache)[0]
            add(x, z, False)
    return add


def generate(session, spec, ids, keys, rows, cache, *, terrain=None):
    require(isinstance(spec, dict) and spec.keys() <= FIELDS, "请检查散布参数。")
    count, seed = spec.get("count", 32), spec.get("seed", 1)
    require(type(count) is int and count > 0, "散布数量应为正整数。", field="count")
    arrays.check_size(count, len(rows), len(keys))
    require(type(seed) is int and 0 <= seed <= MAX_SEED, f"随机种子应为 0 到 {MAX_SEED} 的整数。", field="seed")
    strict, align, anchor = spec.get("strict", False), spec.get("align", False), spec.get("anchor", "base")
    require(type(strict) is bool and type(align) is bool and anchor in ("base", "pivot"), "请检查对齐方式和数量约束。")
    radius = number(spec, "radius", None, arrays.EPS)
    spacing = number(spec, "spacing", 1, 0)
    require(not spacing or spacing >= arrays.EPS, "间距至少 0.000001 米。输入 0 关闭避让。")
    lift = number(spec, "lift", 0)
    low = number(spec, "minHeight", -1e9)
    high = number(spec, "maxHeight", 1e9, low)
    shallow = number(spec, "minSlope", 0, 0, 90)
    steep = number(spec, "maxSlope", 90, shallow, 90)
    yaw = interval(spec, "yaw", [0, 360], -360, 360)
    scale = interval(spec, "scale", [1, 1], 0.001, 1000)
    strokes = strokes_of(spec)
    origin, anchor = anchor_point(session, anchor, ids, keys, cache)
    reserve = separation(session, ids, origin, spec.get("avoid", []), spacing, cache)
    if spec.get("surface") == "terrain":
        index, info = terrain_brush.load(session, spec, keys, cache, terrain=terrain)
    else:
        require(
            not {"targets", "layer", "invertLayer", "minWeight"} & spec.keys(),
            "请切换到地形投影，再使用地块或图层设置。",
            "invalid_surface",
        )
        index, info = surface.load(session, spec, keys, cache)
    project = index.projector()
    # Restyling the group never moves the already planted sites.
    sample = sampler(strokes, radius, Random(seed))
    style = Random(seed + MAX_SEED + 1)
    masked = "layer" in spec
    if masked:
        density = Random(seed + 2 * (MAX_SEED + 1))
        invert = spec.get("invertLayer", False)
        require(type(invert) is bool, "invertLayer 须为开关。", "invalid_layer")
        minimum = number(spec, "minWeight", 0, 0, 1)
        info.update(layer=spec["layer"], invertLayer=invert, minWeight=minimum)
    sites, normals = [], []
    rejected = dict(overlap=0, surface=0, height=0, slope=0, spacing=0)
    if masked:
        rejected["layer"] = 0
    attempts = 0
    budget = min(32768, 256 + count * 48) if strokes else 0
    while len(sites) < count and attempts < budget:
        attempts += 1
        point = sample()
        if point is None:
            rejected["overlap"] += 1
            continue
        x, z = point
        hit = project(x, z)
        if hit is None:
            rejected["surface"] += 1
            continue
        if masked:
            weight = 1 - hit[3] if invert else hit[3]
            if density.random() >= weight or weight + 1e-12 < minimum:
                rejected["layer"] += 1
                continue
        y, normal, slope = hit[:3]
        if not low <= y <= high:
            rejected["height"] += 1
        elif not shallow <= slope <= steep:
            rejected["slope"] += 1
        elif not reserve(x, z):
            rejected["spacing"] += 1
        else:
            sites.append(([x, y + lift, z], style.uniform(*yaw), normal if align else None, style.uniform(*scale)))
            normals.append([round(t, 8) for t in normal])
    pattern = dict(
        kind="scatter",
        surface=info,
        requested=count,
        seed=seed,
        strict=strict,
        anchor=anchor,
        spacing=spacing,
        attempts=attempts,
        rejected=rejected,
        shortfall=count - len(sites),
    )
    return origin, sites, pattern, normals
