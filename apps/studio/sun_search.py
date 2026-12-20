"""Try a small cone of sunlight directions without moving the receiver or editing the scene."""

from math import cos, hypot, pi, radians, sin

from toolchain.projects.validate import number, vector
from .document import require
from .transforms import cross, dot


def directions(direction, degrees):
    # Keep the actual authored vector for the baseline, including its length.
    yield direction
    length = hypot(*direction)
    n = [v / length for v in direction]
    u = cross(n, [1, 0, 0] if abs(n[1]) > 0.95 else [0, 1, 0])
    length = hypot(*u)
    u = [v / length for v in u]
    v = cross(n, u)
    a = radians(degrees)
    for i in range(6):
        b = i * pi / 3
        yield [round(cos(a) * z + sin(a) * (cos(b) * x + sin(b) * y), 8) for x, y, z in zip(u, v, n)]


def patch(point, size):
    x, y = point
    w, h = size
    step = max(1, min(4, round(h / 360)))
    return [
        [i, j]
        for i, j in ((x, y), (x - step, y), (x + step, y), (x, y - step), (x, y + step))
        if 0 <= i < w and 0 <= j < h
    ]


def identity(sample):
    if not sample.get("hit"):
        return None
    surface = sample["surface"]
    return tuple(surface.get(k) for k in ("id", "entity", "model", "nodeIndex", "material")) + (sample.get("instance"),)


def meter(samples, indices, target):
    values = []
    for i in indices:
        sample = samples[i]
        require(identity(sample) == target, "试光期间受光面改变，请重新取样。", "stale_frame")
        require(vector(sample["direct"], 3), "此处直接光无有效读数，请另选受光点。", "bad_light")
        values.append(dot(sample["direct"], [0.2126, 0.7152, 0.0722]))
    center = values[0]
    nearby = sum(values[1:]) / (len(values) - 1)
    return dict(center=center, nearby=nearby, weighted=(center + nearby) * 0.5)


def choose(options, direction, point, size, capture):
    """Measure focus first, then switch to straight light once for up to three finalists."""
    require(isinstance(options, dict) and options.keys() <= {"degrees"}, "请用 searchSun.degrees 指定试光角度。")
    degrees = options.get("degrees", 6)
    require(number(degrees) and 0.5 <= degrees <= 20, "试光角度应为 0.5～20 度。")
    require(vector(direction, 3) and hypot(*direction) > 1e-7, "请指定非零日光方向。")
    points = patch(point, size)
    candidates = []
    for index, axis in enumerate(directions(direction, degrees)):
        shot = capture(axis, True, points)
        samples = shot.samples()
        if index == 0:
            surface = samples[0].get("surface", {})
            require(
                surface.get("receiveShadow") and not surface.get("unlit"),
                "请在能接收阴影的受光表面试光。",
                "bad_receiver",
            )
            target = identity(samples[0])
            indices = [i for i, s in enumerate(samples) if identity(s) == target]
            require(len(indices) >= 2, "请在同一受光面内选择有相邻像素的位置。", "bad_receiver")
        focused = meter(samples, indices, target)
        item = (dict(direction=axis, focused=focused), shot)
        if index == 0:
            first, baseline = item, focused
        elif (
            focused["center"] >= baseline["center"]
            and focused["nearby"] >= baseline["nearby"]
            and focused["weighted"] > baseline["weighted"]
        ):
            candidates.append(item)
            candidates.sort(key=lambda pair: pair[0]["focused"]["weighted"], reverse=True)
            del candidates[2:]

    best, selected = first
    for i, (result, focused) in enumerate([first, *candidates]):
        straight = capture(result["direction"], False, points)
        reference = meter(straight.samples(), indices, target)
        result["straight"] = reference
        result["gain"] = result["focused"]["weighted"] - reference["weighted"]
        result["centerGain"] = result["focused"]["center"] - reference["center"]
        # A brighter patch alone can mean the shadow has simply left the target.
        if i == 0 or (
            result["centerGain"] > 0 and result["gain"] > max(0, best["gain"]) + max(1e-5, abs(best["gain"]) * 0.005)
        ):
            best, selected = result, focused
            selected.before = straight

    initial = first[0]
    changes = [] if best is initial else [dict(path="/environment/direction", value=best["direction"])]
    selected.report["searchSun"] = dict(
        degrees=degrees,
        draws=8 + len(candidates),
        points=[points[i] for i in indices],
        improved=bool(changes),
        initial=initial,
        best=best,
        changes=changes,
    )
    return selected
