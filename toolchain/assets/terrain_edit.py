"""Repeatable world-space brush paths over a private editable Landscape."""

from dataclasses import dataclass
from hashlib import blake2b

import numpy as np

from .terrain import tile_region, tile_center
from .terrain_mesh import lattice, normals
from .terrain_surface import fail, fields, scalar

MAX_STROKES = 512
MAX_POINTS = 8192
MAX_CELLS = 16 * 1024**2
MAX_VISITS = 64 * 1024**2
TOOLS = {"raise": "amount", "lower": "amount", "smooth": "", "flatten": "height", "paint": "layer", "erase": ""}


def expand(region, shape, margin=1):
    return tuple(slice(max(0, p.start - margin), min(n, p.stop + margin)) for p, n in zip(region, shape))


def within(region, outer):
    return tuple(slice(a.start - b.start, a.stop - b.start) for a, b in zip(region, outer))


def area(region):
    y, x = region
    return (y.stop - y.start) * (x.stop - x.start)


def limits(s, lo, hi, r):
    return tuple(
        slice(int(np.searchsorted(axis, a - r)), int(np.searchsorted(axis, b + r, side="right")))
        for axis, a, b in zip((s.z, s.x), lo[::-1], hi[::-1])
    )


@dataclass
class Stroke:
    kind: str
    radius: float
    strength: float
    hardness: float
    value: float | int | None
    box: tuple
    segments: list
    points: int

    @property
    def paints(self):
        return self.kind in ("paint", "erase")


def strokes(s, items):
    if not isinstance(items, list) or len(items) > MAX_STROKES:
        fail("/strokes", f"expected up to {MAX_STROKES} strokes")
    result = []
    count = pixels = visits = 0
    for i, brush in enumerate(items):
        path = f"/strokes/{i}"
        kind = brush.get("tool") if isinstance(brush, dict) else None
        if not isinstance(kind, str) or kind not in TOOLS:
            fail(path + "/tool", "expected raise, lower, flatten, smooth, paint or erase")
        fields(brush, path, "tool radius strength hardness points " + TOOLS[kind])
        radius = scalar(brush.get("radius"), path + "/radius", 0.001, 100000)
        strength = scalar(brush.get("strength", 1), path + "/strength", 0, 1)
        hardness = scalar(brush.get("hardness", 0.4), path + "/hardness", 0, 1)
        value = None
        if kind == "paint":
            if brush.get("layer") not in s.layers:
                fail(path + "/layer", "select a material layer by name")
            value = s.layers.index(brush["layer"])
        elif kind != "erase":
            if s.size[1] == 0:
                fail(path, "set a nonzero height span in the terrain recipe before sculpting")
            if kind in ("raise", "lower"):
                value = scalar(brush.get("amount", 1), path + "/amount", 0, 100000)
            if kind == "flatten" and "height" in brush:
                value = scalar(brush["height"], path + "/height", s.origin[1], s.origin[1] + s.size[1])
        points = brush.get("points")
        if not isinstance(points, list) or not points:
            fail(path + "/points", "expected a nonempty path of world [x,z] pairs")
        count += len(points)
        if count > MAX_POINTS:
            fail(path + "/points", f"at most {MAX_POINTS} points per draft")
        for j, point in enumerate(points):
            if not isinstance(point, list) or len(point) != 2:
                fail(f"{path}/points/{j}", "expected world [x,z]")
            for v, k in zip(point, (0, 2)):
                scalar(v, f"{path}/points/{j}", s.origin[k], s.origin[k] + s.size[k])
        bounds = limits(s, list(map(min, zip(*points))), list(map(max, zip(*points))), radius)
        if area(bounds) > 1024**2:
            fail(path, "one brush covers over a million samples, split it into shorter paths")
        pixels += area(bounds)
        if pixels > MAX_CELLS:
            fail(path, "stroke footprint exceeds the draft limit, use shorter paths or publish this draft first")
        if not area(bounds):
            fail(path, "the brush misses every vertex, increase radius")
        segments = []
        for a, b in zip(points, points[1:] or points):
            region = limits(s, [min(x, y) for x, y in zip(a, b)], [max(x, y) for x, y in zip(a, b)], radius)
            visits += area(region)
            if visits > MAX_VISITS:
                fail(path, "too many overlapping brush segments, reduce radius or sample a shorter path")
            segments.append((tuple(a), tuple(b), region))
        result.append(Stroke(kind, radius, strength, hardness, value, bounds, segments, len(points)))
    return result


def influence(s, stroke):
    """Take the shortest distance to the entire polyline, not a succession
    of overlapping stamps. Extra pointer events cannot deepen a straight pass."""
    box = stroke.box
    field = np.full(tuple(p.stop - p.start for p in box), np.inf, dtype="f")
    for (x0, z0), (x1, z1), region in stroke.segments:
        zx, xx = region
        x = s.x[xx].astype(float)[None, :] - x0
        z = s.z[zx].astype(float)[:, None] - z0
        dx, dz = x1 - x0, z1 - z0
        along = np.clip((x * dx + z * dz) / (dx * dx + dz * dz or 1), 0, 1)
        d2 = (x - dx * along) ** 2 + (z - dz * along) ** 2
        out = field[within(region, box)]
        np.minimum(out, d2, out=out)
    radius = stroke.radius
    if stroke.hardness == 1:
        return (field <= radius * radius).astype("f") * stroke.strength
    t = np.clip((radius - np.sqrt(field)) / (radius * (1 - stroke.hardness)), 0, 1)
    return stroke.strength * t * t * (3 - 2 * t)


def paint(old, alpha, index):
    old_alpha = old[:, :, 3].astype("f") / 255
    remain = old_alpha * (1 - alpha)
    new = old.copy()
    if index is None:
        new[:, :, 3] = np.rint(255 * remain)
        new[(new[:, :, 3] == 0) & (alpha > 0)] = 0
        return new
    total = remain + alpha
    contribution = old[:, :, :3] * remain[:, :, None]
    if index:
        contribution[:, :, index - 1] += alpha * 255
    rgb = np.rint(contribution / np.maximum(total, 1e-20)[:, :, None]).astype("u1")
    # Independent rounding of three normalized weights can exceed one by
    # one code. Subtract it from the largest channel to leave valid input.
    excess = rgb.sum(axis=2, dtype="u2") > 255
    if np.any(excess):
        z, x = np.nonzero(excess)
        rgb[z, x, rgb[z, x].argmax(axis=1)] -= 1
    new[:, :, :3] = rgb
    new[:, :, 3] = np.rint(255 * total)
    new[alpha == 0] = old[alpha == 0]
    return new


def blur(s, box, radius):
    """Separable box filter with a halo at the brush boundary."""
    widths = [max(1, min(32, int(0.35 * radius / step))) for step in reversed(s.step)]
    full = expand(box, s.height.shape, max(widths))
    values = s.samples[full]
    for axis, w in enumerate(widths):
        rows = np.moveaxis(values, axis, 0)
        totals = np.pad(rows, ((w + 1, w), (0, 0)), mode="edge").cumsum(axis=0, dtype=np.float64)
        n = 2 * w + 1
        values = np.moveaxis((totals[n:] - totals[:-n]) / n, 0, axis)
    return values[within(box, full)].astype("f")


def data_stamp(s, x, z, *, source=False):
    digest = blake2b(digest_size=16)
    region = tile_region(s, x, z)
    if not source:
        height = s.height[region]
        center = tile_center(s, x, z, float(height.min()), float(height.max()))
        digest.update(float(center[1]).hex().encode())
    for value in (s.samples, s.paint) if source else (s.height, s.normal, s.weights):
        digest.update(value[region].tobytes())
    return digest.digest()


def changed_tiles(s, box):
    # Both tiles own border samples. Normal changes can extend by one
    # more sample than the height edit on either side of a shared edge.
    z, x = box

    def tiles(p, maximum):
        return range(max(0, (p.start - 1) // s.tile), min(maximum // s.tile, (p.stop - 1) // s.tile + 1))

    return {(i, j) for j in tiles(z, s.rows) for i in tiles(x, s.cols)}


class Editor:
    """Undo exact raster deltas. Derive masks, normals and geometry on demand."""

    def __init__(self, landscape):
        self.surface = landscape
        self.initial_unit = landscape.qy
        self.history = []
        self.base = {}
        self.original = {}
        self.authored = set()
        self.dirty = set()
        self.updated = set()
        self.global_unit = False

    def world_y(self, values):
        s = self.surface
        height = values.astype("f") / 65535
        height *= s.size[1]
        height += s.origin[1]
        return height

    def baseline(self, region):
        """Reconstruct one clean window for A/B, without an extra full landscape."""
        s = self.surface
        halo = expand(region, s.height.shape)
        samples = s.samples[halo].copy()
        paint = s.paint[halo].copy()
        for stroke, old, changed in reversed(self.history):
            overlap = tuple(slice(max(a.start, b.start), min(a.stop, b.stop)) for a, b in zip(halo, stroke.box))
            if changed and all(p.stop > p.start for p in overlap):
                target = paint if stroke.paints else samples
                target[within(overlap, halo)] = old[within(overlap, stroke.box)]
        values = self.world_y(samples)
        if self.initial_unit:
            values = np.rint(values / self.initial_unit) * self.initial_unit
        local = within(region, halo)
        normal = normals(values, s.x[halo[1]].astype(float), s.z[halo[0]].astype(float))[local]
        height = values[local]
        return height, normal, s.mix(region, snapshot=(height, normal, paint[local]))

    def replace(self, samples, stroke, patch):
        # A painted override may match today's automatic weights exactly.
        # The source change still matters on the next slope adjustment.
        tiles = changed_tiles(self.surface, stroke.box)
        for pair in tiles - self.original.keys():
            self.original[pair] = data_stamp(self.surface, *pair, source=True)
        samples[stroke.box] = patch
        for pair in tiles:
            if data_stamp(self.surface, *pair, source=True) != self.original[pair]:
                self.authored.add(pair)
            else:
                self.authored.discard(pair)
        self.refresh(stroke.box, stroke.paints)

    def refresh(self, box, paints):
        s = self.surface
        if not paints:
            unit = lattice(self.world_y(np.array([s.samples.min(), s.samples.max()])))[1]
            if unit != s.qy:
                # Quantization must agree everywhere. A power-of-two boundary
                # crossing is the only height edit that needs the whole grid.
                box = tuple(slice(0, v) for v in s.height.shape)
                self.global_unit = True
        changed = box if paints else expand(box, s.height.shape)
        tiles = changed_tiles(s, changed)
        for x, z in tiles - self.base.keys():
            self.base[x, z] = data_stamp(s, x, z)
        if not paints:
            s.qy = unit
            values = self.world_y(s.samples[box])
            s.height[box] = np.rint(values / unit) * unit if unit else values
            halo = expand(changed, s.height.shape)
            n = normals(s.height[halo], s.x[halo[1]].astype(float), s.z[halo[0]].astype(float))
            s.normal[changed] = n[within(changed, halo)]
        s.weights[changed] = s.mix(changed)
        for pair in tiles:
            if data_stamp(s, *pair) != self.base[pair]:
                self.dirty.add(pair)
            else:
                self.dirty.discard(pair)
        self.updated.update(tiles)

    def apply(self, stroke):
        s = self.surface
        box = stroke.box
        alpha = influence(s, stroke)
        samples = s.paint if stroke.paints else s.samples
        old = samples[box].copy()
        if stroke.paints:
            new = paint(old, alpha, stroke.value)
        else:
            raw = old.astype("f")
            if stroke.kind == "smooth":
                delta = blur(s, box, stroke.radius) - raw
            elif stroke.kind == "flatten":
                y = stroke.value
                if y is None:
                    y = s.sample(*stroke.segments[0][0])["position"][1]
                delta = (y - s.origin[1]) * (65535 / s.size[1]) - raw
            else:
                delta = stroke.value * (65535 / s.size[1]) * (1 if stroke.kind == "raise" else -1)
            new = np.clip(np.rint(raw + alpha * delta), 0, 65535).astype("<u2")
        changed = int(np.count_nonzero(np.any(new != old, axis=2) if stroke.paints else new != old))
        self.history.append((stroke, old, changed))
        if changed:
            self.replace(samples, stroke, new)

    def set(self, items):
        proposed = strokes(self.surface, items)
        self.global_unit = False
        self.updated.clear()
        keep = 0
        for stroke, (existing, _, _) in zip(proposed, self.history):
            if stroke != existing:
                break
            keep += 1
        while len(self.history) > keep:
            stroke, old, changed = self.history.pop()
            if changed:
                samples = self.surface.paint if stroke.paints else self.surface.samples
                self.replace(samples, stroke, old)
        for stroke in proposed[keep:]:
            self.apply(stroke)
