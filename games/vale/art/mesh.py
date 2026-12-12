"""Small deterministic flat-shaded geometry kit. Coordinates are right-handed, Y up."""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import lru_cache
from math import cos, sin, sqrt, tau

Vec = tuple[float, float, float]
UP, RIGHT, FRONT = (0, 1, 0), (1, 0, 0), (0, 0, 1)
ZERO = (0, 0, 0)


def add(a, b):
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def mul(a, t):
    return (a[0] * t, a[1] * t, a[2] * t)


def dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def unit(a):
    length = sqrt(dot(a, a))
    return mul(a, 1 / length) if length > 1e-9 else ZERO


def mix(a, b, t):
    return add(mul(a, 1 - t), mul(b, t))


def rotate_y(p, angle):
    x, y, z = p
    c, s = cos(angle), sin(angle)
    return (x * c + z * s, y, z * c - x * s)


def frame(axis):
    y = unit(axis)
    x = unit(cross(y, FRONT if abs(y[2]) < 0.96 else RIGHT))
    return x, y, cross(x, y)


@lru_cache(maxsize=2048)
def srgb(color: str):
    c = color.lstrip("#")
    return tuple(int(c[i : i + 2], 16) for i in range(0, 6, 2))


def tint(color, intensity):
    return "".join("%02x" % min(255, max(0, round(channel * intensity))) for channel in srgb(color))


@lru_cache(maxsize=4096)
def linear(color):
    def byte(x):
        c = x / 255
        return round(255 * (c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4))

    return (*map(byte, srgb(color)), 255)


@dataclass
class Part:
    position: list = field(default_factory=list)
    color: list = field(default_factory=list)
    normal: list = field(default_factory=list)
    indices: list = field(default_factory=list)
    joints: list = field(default_factory=list)
    uvs: list = field(default_factory=list)


class Mesh:
    def __init__(self, name):
        self.name = name
        self.parts: dict[str, Part] = {}
        self.mat = "clay"
        self.joint = 0

    def face(self, points, color, *, normal=None, uv=None, reverse=False, colors=None):
        """Emit one convex polygon. Optional vertex colors are useful for low-cost AO."""
        n = len(points)
        normal = normal or unit(cross(sub(points[1], points[0]), sub(points[2], points[0])))
        if normal == ZERO:
            return
        part = self.parts.setdefault(self.mat, Part())
        start = len(part.position)
        part.position.extend(points)
        part.normal.extend([mul(normal, -1) if reverse else normal] * n)
        part.color.extend(list(map(linear, colors)) if colors else [linear(color)] * n)
        part.joints.extend([self.joint] * n)
        if uv:
            part.uvs.extend(uv)
        for i in range(1, n - 1):
            part.indices.extend(
                (start, start + i + 1, start + i) if reverse else (start, start + i, start + i + 1)
            )

    def quad(self, a, b, c, d, color, **kwargs):
        self.face((a, b, c, d), color, **kwargs)

    def box(self, center, size, color, yaw=0, *, axes=None, bottom=True):
        """Box with full side lengths. Axes are world-space unit vectors."""
        x, y, z = axes or (rotate_y(RIGHT, yaw), UP, rotate_y(FRONT, yaw))
        u, v, w = mul(x, size[0] / 2), mul(y, size[1] / 2), mul(z, size[2] / 2)
        corners = [add(center, add(mul(u, a), mul(w, b))) for a, b in ((1, 1), (-1, 1), (-1, -1), (1, -1))]
        lo, hi = [sub(p, v) for p in corners], [add(p, v) for p in corners]
        self.face(hi, color, reverse=True)
        if bottom:
            self.face(lo, color)
        for i in range(4):
            j = (i + 1) % 4
            self.quad(lo[i], hi[i], hi[j], lo[j], color)

    def beam(self, a, b, width, color, depth=None, *, radial=FRONT):
        direction = sub(b, a)
        y = unit(direction)
        x = unit(cross(y, radial))
        if x == ZERO:
            x = RIGHT
        self.box(
            mix(a, b, 0.5),
            (width, sqrt(dot(direction, direction)), depth or width),
            color,
            axes=(x, y, cross(x, y)),
        )

    def ring(self, center, radius, sides, phase=0, *, direction=UP, stretch=(1, 1)):
        x, _, z = frame(direction)
        points = []
        for i in range(sides):
            a = phase + tau * i / sides
            p = add(mul(x, radius * stretch[0] * cos(a)), mul(z, radius * stretch[1] * sin(a)))
            points.append(add(center, p))
        return points

    def join(self, lo, hi, color, *, shades=None):
        for i in range(len(lo)):
            j = (i + 1) % len(lo)
            if lo[i] == lo[j]:
                points = (lo[i], hi[i], hi[j])
            elif hi[i] == hi[j]:
                points = (lo[i], hi[i], lo[j])
            else:
                points = (lo[i], hi[i], hi[j], lo[j])
            self.face(points, shades[i % len(shades)] if shades else color)

    def post(self, a, b, radius, color, r2=None, sides=6, *, caps=True, phase=0, shades=None):
        r2 = radius if r2 is None else r2
        d = sub(b, a)
        lo = self.ring(a, radius, sides, phase, direction=d)
        hi = self.ring(b, r2, sides, phase, direction=d)
        self.join(lo, hi, color, shades=shades)
        if caps:
            if radius:
                self.face(lo, color)
            if r2:
                self.face(hi, color, reverse=True)

    def lathe(self, center, profile, color, sides=10, *, direction=UP, phase=0, stretch=(1, 1), caps=True):
        """Profile values are (axial distance, radius[, color for preceding segment])."""
        rings = [
            self.ring(add(center, mul(direction, h)), r, sides, phase, direction=direction, stretch=stretch)
            for h, r, *_ in profile
        ]
        for i in range(1, len(rings)):
            self.join(rings[i - 1], rings[i], profile[i][2] if len(profile[i]) == 3 else color)
        if caps:
            if profile[0][1]:
                self.face(rings[0], color)
            if profile[-1][1]:
                self.face(rings[-1], color, reverse=True)

    def oval(self, center, scale, color, sides=8, layers=5, *, direction=UP, phase=0):
        """Faceted spheroid with different radii in X, Y and Z."""
        angles = [i * tau / 2 / layers for i in range(layers + 1)]
        profile = [(-cos(a) * scale[1], 0 if i in (0, layers) else sin(a)) for i, a in enumerate(angles)]
        self.lathe(
            center,
            profile,
            color,
            sides,
            direction=direction,
            phase=phase,
            stretch=(scale[0], scale[2]),
            caps=False,
        )

    def hoop(self, p, axis, radius, width, color, steps=14, sides=5):
        """A closed torus, useful for jewelry, bells and sun dials."""
        x, y, z = frame(axis)
        rings = []
        for i in range(steps):
            radial = add(mul(x, cos(tau * i / steps)), mul(z, sin(tau * i / steps)))
            center = add(p, mul(radial, radius))
            rings.append(
                [
                    add(
                        center,
                        add(mul(radial, width * cos(tau * j / sides)), mul(y, width * sin(tau * j / sides))),
                    )
                    for j in range(sides)
                ]
            )
        for i in range(steps):
            j = (i + 1) % steps
            self.join(rings[j], rings[i], color)

    @property
    def triangles(self):
        return sum(len(p.indices) // 3 for p in self.parts.values())
