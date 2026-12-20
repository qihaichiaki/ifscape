"""An observer may look far outside the game's loaded terrain partition."""

from dataclasses import dataclass
from functools import lru_cache
from math import radians, tan

import numpy as np

from toolchain.assets.terrain import tile_region
from toolchain.assets.terrain_mesh import pack
from toolchain.assets.terrain_surface import encode


@dataclass(frozen=True)
class Block:
    x: int
    z: int
    side: int
    stride: int

    def region(self, s):
        first = s.tile * self.z, s.tile * self.x
        return tuple(slice(i, min(n, i + self.side * s.tile + 1)) for i, n in zip(first, s.height.shape))

    def includes(self, x, z):
        return self.x <= x < self.x + self.side and self.z <= z < self.z + self.side


@lru_cache(maxsize=24)
def faces(nx, nz):
    """Use the same alternating diagonals as the terrain's finest bintree cut."""
    z, x = np.mgrid[:nz, :nx].astype(np.int32)
    a = z * (nx + 1) + x
    b, c, d = a + 1, a + nx + 1, a + nx + 2
    first = np.stack([a, d, b, d, a, c], axis=-1)
    other = np.stack([c, b, a, b, c, d], axis=-1)
    return np.where(((x + z) % 2)[:, :, None] == 0, first, other).reshape(-1, 3)


def coarse(editor, block, *, original):
    """Join adjacent cells under one material and one temporary draw.

    Every block in a view uses the same decimation stride, including at
    rectangular boundaries; their border positions agree bit for bit.
    """
    s = editor.surface
    region = block.region(s)
    if original:
        height, normal, weights = editor.baseline(region)
    else:
        height, normal, weights = (v[region] for v in (s.height, s.normal, s.weights))
    step = block.stride
    x, z = s.x[region[1]][::step], s.z[region[0]][::step]
    height = height[::step, ::step]
    normal = normal[::step, ::step]
    texel = max(1, step // 2)
    weights = encode(weights[::texel, ::texel])
    center = [float(x[len(x) // 2]), float(height[height.shape[0] // 2, height.shape[1] // 2]), float(z[len(z) // 2])]
    material = s.material(region[1].start, region[0].start)
    material["extras"]["ifscapeGround"]["span"] = [(len(x) - 1) * step * s.step[0], (len(z) - 1) * step * s.step[1]]
    indices = faces(len(x) - 1, len(z) - 1)
    return center, pack(height - center[1], normal, indices, (x - center[0], z - center[2]), material, weights)


class Camera:
    def __init__(self, camera, width, height):
        self.eye = np.asarray(camera["eye"], float)

        def unit(v):
            return v / np.linalg.norm(v)

        self.front = unit(camera["target"] - self.eye)
        self.right = unit(np.cross(self.front, camera["up"]))
        self.up = np.cross(self.right, self.front)
        self.near, self.far = camera["near"], camera["far"]
        self.orthographic = camera["ortho"]
        self.extent = camera["height"] * 0.5 if self.orthographic else tan(radians(camera["fov"] * 0.5))
        self.width, self.height = width, height

    def visible(self, centers, extents):
        # A conservative plane test keeps every tile intersecting the view,
        # including tiles containing the camera or visible only at a corner.
        dy = self.extent
        dx = dy * self.width / self.height
        sides = np.array([self.right, -self.right, self.up, -self.up])
        sizes = np.array([dx, dx, dy, dy])
        if not self.orthographic:
            sides += sizes[:, None] * self.front
            sizes.fill(0)
        planes = np.vstack([self.front, -self.front, sides]).T
        constants = np.r_[-self.near, self.far, sizes]
        return np.flatnonzero(
            ((centers - self.eye) @ planes + extents @ np.abs(planes) + constants >= -0.002).all(axis=1)
        )

    def trace(self, s, points, stride=1):
        """Intersect intermediate screen samples with this view's displayed grid.

        The GPU checks actual objects at both ends. Between them, a brush is
        intentionally projected onto the ground, even through foliage.
        """
        xy = np.floor(np.asarray(points, float)) + 0.5
        uv = (xy - [self.width * 0.5, self.height * 0.5]) * (2 * self.extent / self.height)
        offset = uv[:, :1] * self.right - uv[:, 1:] * self.up
        if self.orthographic:
            origin, ray = self.eye + offset, np.broadcast_to(self.front, offset.shape)
        else:
            origin, ray = np.broadcast_to(self.eye, offset.shape), self.front + offset
        # Slab clipping limits work to actual terrain crossings. A top
        # view needs no triangle solve because X and Z are constant.
        lo = np.array([s.x[0], s.origin[1] - 0.02, s.z[0]])
        hi = np.array([s.x[-1], s.origin[1] + s.size[1] + 0.02, s.z[-1]])
        parallel = np.abs(ray) < 1e-12
        if np.any(parallel & ((origin < lo) | (origin > hi))):
            return None
        inv = 1 / np.where(parallel, 1, ray)
        a, b = (lo - origin) * inv, (hi - origin) * inv
        start = np.maximum(self.near, np.where(parallel, -np.inf, np.minimum(a, b)).max(axis=1))
        end = np.minimum(self.far, np.where(parallel, np.inf, np.maximum(a, b)).min(axis=1))
        if np.any(end < start):
            return None
        if np.all(parallel[:, [0, 2]]):
            hits = origin[:, [0, 2]]
        else:
            x, z = s.x[::stride].astype(float), s.z[::stride].astype(float)
            height = s.height[::stride, ::stride]
            hits = []
            for i in range(0, len(origin), 32):
                rows = slice(i, i + 32)
                part = intersect(x, z, height, origin[rows], ray[rows], start[rows], end[rows])
                if part is None:
                    return None
                hits.append(part)
            hits = np.vstack(hits)
        corner = np.array(s.origin)[[0, 2]]
        return np.clip(hits, corner, corner + np.array(s.size)[[0, 2]]).tolist()


def planes(height, i, j):
    """Two local planes in each cell, with the same diagonal as terrain_mesh.cells."""
    tl, tr, bl, br = [height[j + v, i + u].astype(float) for u, v in ((0, 0), (1, 0), (0, 1), (1, 1))]
    odd = (i + j) % 2 != 0
    return odd, (
        (tl, tr - tl, np.where(odd, bl - tl, br - tr)),
        (np.where(odd, tr + bl - br, tl), br - bl, np.where(odd, br - tr, bl - tl)),
    )


def heights(s, x, z):
    i = np.clip(np.searchsorted(s.x, x) - 1, 0, len(s.x) - 2)
    j = np.clip(np.searchsorted(s.z, z) - 1, 0, len(s.z) - 2)
    u = (x - s.x[i]) / (s.x[i + 1] - s.x[i])
    v = (z - s.z[j]) / (s.z[j + 1] - s.z[j])
    odd, pair = planes(s.height, i, j)
    return np.where(np.where(odd, 1 - u - v, u - v) >= 0, *(base + gx * u + gz * v for base, gx, gz in pair))


def intersect(x, z, height, origins, rays, begin, end):
    """Traverse crossed cells in front-to-back order and solve both planes.

    Splitting rays only at X/Z grid lines avoids stepping over a narrow
    ridge, including when the segment enters and exits on the same slope.
    """
    split = [begin[:, None], end[:, None]]
    for axis, values in ((0, x), (2, z)):
        o = origins[:, axis : axis + 1]
        v = rays[:, axis : axis + 1]
        bounds = o + v * np.stack([begin, end], axis=1)
        left, right = np.searchsorted(values, [bounds.min(), bounds.max()])
        if left < right:
            times = (values[left:right] - o) / np.where(np.abs(v) > 1e-12, v, np.inf)
            split.append(np.clip(times, begin[:, None], end[:, None]))
    t = np.sort(np.concatenate(split, axis=1), axis=1)
    r, k = np.nonzero(np.diff(t, axis=1) > 1e-10)
    a, b = t[r, k], t[r, k + 1]
    o, d = origins[r], rays[r]
    mid = o + (0.5 * (a + b))[:, None] * d
    i = np.clip(np.searchsorted(x, mid[:, 0]) - 1, 0, len(x) - 2)
    j = np.clip(np.searchsorted(z, mid[:, 2]) - 1, 0, len(z) - 2)
    dx = x[i + 1] - x[i]
    dz = z[j + 1] - z[j]
    ax, az = (o[:, 0] - x[i]) / dx, (o[:, 2] - z[j]) / dz
    vx, vz = d[:, 0] / dx, d[:, 2] / dz
    odd, pair = planes(height, i, j)
    dist = np.full(len(origins), np.inf)
    for first, (base, gx, gz) in zip((True, False), pair):
        den = d[:, 1] - gx * vx - gz * vz
        time = (base + gx * ax + gz * az - o[:, 1]) / np.where(np.abs(den) > 1e-12, den, np.nan)
        u, v = ax + vx * time, az + vz * time
        side = np.where(odd, 1 - u - v, u - v)
        keep = (time >= a - 1e-7) & (time <= b + 1e-7) & ((side >= -1e-7) if first else (side <= 1e-7))
        np.minimum.at(dist, r[keep], time[keep])
    if not np.isfinite(dist).all():
        return None
    return origins[:, [0, 2]] + rays[:, [0, 2]] * dist[:, None]


class Window:
    """Track only height bounds changed since the last completed stroke."""

    def __init__(self, grid):
        self.grid = grid
        s = grid.surface
        self.nx = s.cols // s.tile
        self.nz = s.rows // s.tile
        centers = []
        extents = []
        for x, z in grid.tiles:
            lo, hi = grid.ranges[x, z]
            u, v = x * s.tile, z * s.tile
            a = np.array([s.x[u], lo, s.z[v]], float)
            b = np.array([s.x[u + s.tile], hi, s.z[v + s.tile]], float)
            centers.append((a + b) * 0.5)
            extents.append((b - a) * 0.5)
        self.centers = np.array(centers)
        self.extents = np.array(extents)
        self.update(grid.editor.dirty)

    def update(self, tiles):
        s = self.grid.surface
        for x, z in tiles:
            values = s.height[tile_region(s, x, z)]
            lo, hi = self.grid.ranges[x, z]
            lo, hi = min(lo, float(values.min())), max(hi, float(values.max()))
            i = z * self.nx + x
            self.centers[i, 1] = (lo + hi) * 0.5
            self.extents[i, 1] = (hi - lo) * 0.5

    def select(self, camera, loaded, *, slots=64):
        active = self.grid.editor.dirty
        if not self.grid.partitioned and len(active) <= slots:
            return set(), []
        visible = {self.grid.tiles[i] for i in camera.visible(self.centers, self.extents)}
        missing = visible - loaded.keys()
        if len(missing) + len(active & loaded.keys()) <= slots:
            return missing, []
        # Native observe has 64 visual slots. Preserve as much detail as
        # possible in that budget, never cull the remote end of a brush.
        side = 2
        while True:
            offsets = {(x // side * side, z // side * side) for x, z in visible}
            if len(offsets) <= slots:
                break
            side *= 2
        tile = self.grid.surface.tile
        cells = sum(min(self.nx - x, side) * min(self.nz - z, side) for x, z in offsets) * tile**2
        stride = 1
        while (cells > 320000 * stride**2 or tile * side > 128 * stride) and stride < tile:
            stride *= 2
        return missing, [Block(x, z, side, stride) for x, z in sorted(offsets)]
