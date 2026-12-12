"""Broad canopies, sculptural pines and weathered stones along the route."""

from math import cos, sin, tau
from random import Random

from gltf import export
from layout import ISLANDS, TREES, pavement_distance
from mesh import Mesh, add, mix, rotate_y

BARK = ("5d3850", "6f4144", "86503d", "9d6448")
LEAVES = {
    "leaf": ("c45b29", "e58124", "ffab22", "ffcc39", "ffd853"),
    "maple": ("943a3f", "cb4026", "ef5129", "ff762b", "ffa635"),
    "jade": ("147460", "179565", "42b45b", "8dcc48", "d1da45"),
    "pine": ("18564e", "176455", "237456", "389056", "61a956"),
    "frost": ("215c68", "34777a", "5f958a", "92beb1", "e9fcf0"),
}


def boulder(m, p, s, rng, *, colors=("5f6774", "797d81", "9b948a"), moss="95b45a"):
    n = rng.randint(5, 7)
    phase = rng.random() * tau
    lo = m.ring(p, 0.85 * s, n, phase)
    mid = m.ring(add(p, (0.07 * s, 0.39 * s, -0.042 * s)), s, n, phase + 0.06)
    high = m.ring(add(p, (-0.065 * s, 0.88 * s, 0.03 * s)), s * 0.63, n, phase - 0.03)
    high = [add(v, (0, s * 0.14 * sin(phase + i * tau / n), 0)) for i, v in enumerate(high)]
    m.join(lo, mid, colors[0])
    m.join(mid, high, colors[1], shades=[rng.choice(colors[1:]) for _ in range(n)])
    m.face(high, moss if rng.random() < 0.42 else colors[2], reverse=True)


def crown(m, p, size, palette, rng):
    """A sculpted volume made from three broken contour rings."""
    w, h, d = size
    n = rng.randint(6, 8)
    a = rng.random() * tau
    lo = m.ring(add(p, (0, -0.48 * h, 0)), 0.76, n, a, stretch=(w, d))
    mid = m.ring(p, 1, n, a + 0.045, stretch=(w, d))
    hi = m.ring(add(p, (0, 0.66 * h, 0)), 0.65, n, a + 0.18, stretch=(w, d))
    mid = [add(v, (0, rng.uniform(-0.14, 0.16) * h, 0)) for v in mid]
    apex = add(p, (rng.uniform(-0.23, 0.23) * w, h, rng.uniform(-0.2, 0.2) * d))
    low = add(p, (0, -0.72 * h, 0))
    m.join([low] * n, lo, palette[0])
    for i in range(n):
        j = (i + 1) % n
        m.quad(lo[i], mid[i], mid[j], lo[j], rng.choice(palette[:2]))
        m.face((mid[i], hi[i], hi[j]), rng.choice(palette[2:4]))
        m.face((mid[i], hi[j], mid[j]), rng.choice(palette[1:3]))
        m.face((hi[i], apex, hi[j]), rng.choice(palette[3:]))


def broadleaf(m, p, s, kind, rng):
    def local(x, y, z):
        return add(p, (s * x, s * y, s * z))

    bend = rng.uniform(-0.31, 0.31)
    base, fork, shoulder, tip = p, local(-0.11, 1.4, 0.03), local(bend, 2.5, -0.16), local(-bend, 4.02, 0.11)
    m.post(base, fork, 0.326 * s, BARK[0], 0.202 * s, 7, shades=BARK, caps=False)
    m.post(fork, shoulder, 0.228 * s, BARK[1], 0.177 * s, 7, shades=BARK)
    m.post(shoulder, tip, 0.181 * s, BARK[1], 0.051 * s, 6)
    for i in range(4):
        v = rotate_y((0.71 * s, 0, 0), i * tau / 4 + bend)
        m.post(add(p, v), mix(p, fork, 0.53), 0, BARK[1], 0.161 * s, 5)
    phase = rng.random() * tau
    tones = LEAVES[kind]
    for i in range(5):
        a = phase + i * tau / 5
        length = rng.uniform(1.24, 1.95)
        h = rng.uniform(2.46, 3.56)
        attach = mix(fork, shoulder, 0.21 * i)
        elbow = local(0.81 * cos(a), h - 0.82, 0.81 * sin(a))
        end = local(length * cos(a), h, length * sin(a))
        m.post(attach, elbow, 0.136 * s, rng.choice(BARK), 0.091 * s, 5, caps=False)
        m.post(elbow, end, 0.091 * s, BARK[2], 0.045 * s, 4)
        m.post(elbow, add(end, (0.29 * s, -0.11 * s, -0.42 * s)), 0.082 * s, BARK[1], 0.021 * s, 4)
        w = rng.uniform(0.83, 1.25) * s
        crown(m, add(end, (0, 0.31 * s, 0)), (w, 0.78 * w, w * 0.95), tones, rng)
        if i % 2 == 0:
            off = rotate_y((0.41 * s, -0.12 * s, 0.78 * s), a)
            crown(m, add(end, off), (0.62 * w, 0.54 * w, 0.52 * w), tones, rng)
    crown(m, local(0, 3.99, 0.1), (1.66 * s, 1.36 * s, 1.61 * s), tones, rng)
    crown(m, local(0.83, 4.53, 0.35), (1.08 * s, 1.12 * s, 1.11 * s), tones, rng)


def conifer(m, p, s, kind, rng):
    base = add(p, (0, -0.07, 0))
    top = add(base, (rng.uniform(-0.19, 0.19) * s, 5.64 * s, rng.uniform(-0.19, 0.19) * s))
    tones = LEAVES[kind]
    m.post(base, top, 0.198 * s, BARK[1], 0.068 * s, 7, shades=BARK)
    for j in range(5):
        a = tau * j / 5
        root = add(base, (0.55 * s * cos(a), 0, 0.55 * s * sin(a)))
        m.post(root, mix(base, top, 0.125), 0.02 * s, BARK[1], 0.093 * s, 4)
    for i in range(5):
        w = (1.44 - 0.199 * i) * s
        q = mix(base, top, 0.19 + i * 0.147)
        a = rng.random() * tau
        n = 8
        ring = m.ring(q, w, n, a)
        ring = [add(v, (0, rng.uniform(-0.24, 0.045) * s, 0)) for v in ring]
        hi = m.ring(add(q, (0, 0.63 * s, 0)), w * 0.58, n, a)
        peak = add(q, (0, (1.98 - 0.063 * i) * s, 0))
        low = m.ring(add(q, (0, -0.11 * s, 0)), w * 0.46, n, a + 0.09)
        m.face(low, tones[0])
        m.join(low, ring, tones[0])
        m.join(ring, hi, tones[1], shades=[tones[rng.randint(1, 3)] for _ in range(n)])
        m.join(hi, [peak] * n, tones[3], shades=([tones[4]] * n if kind == "frost" else list(tones[2:])))
        if kind == "frost":
            for j in range(0, n, 2):
                u = add(ring[j], (0, 0.058 * s, 0))
                v = add(hi[j], (0, 0.047 * s, 0))
                t = add(hi[j + 1], (0, 0.047 * s, 0))
                m.face((u, v, t), tones[4])


def make():
    rng = Random(903613)
    m = Mesh("groves")
    for x, z, s, kind in TREES:
        p = (x, -0.059, z)
        if kind in ("pine", "frost"):
            conifer(m, p, s, kind, rng)
        else:
            broadleaf(m, p, s, kind, rng)
        for j in range(5):
            angle = rng.random() * tau
            q = add(p, (1.26 * s * cos(angle), 0.23, 1.26 * s * sin(angle)))
            if j % 2:
                w = rng.uniform(0.28, 0.62)
                crown(m, q, (w, w * 0.74, w * 0.83), LEAVES["jade"], rng)
            else:
                boulder(m, add(q, (0, -0.249, 0)), rng.uniform(0.24, 0.67), rng)
    for land in ISLANDS:
        for _ in range(42):
            a = rng.random() * tau
            radius = land.radius * rng.uniform(0.81, 1.015)
            x, z = radius * cos(a), radius * sin(a)
            if pavement_distance(land, x, z) < 1.93:
                continue
            p = (x + land.x, -0.132, z + land.z)
            w = rng.uniform(0.25, 0.85)
            if rng.random() < 0.66:
                boulder(m, p, w, rng, moss=land.grass[1])
            else:
                crown(m, add(p, (0, 0.198, 0)), (w, w * 0.8, w * 0.91), LEAVES[rng.choice(("jade", "pine"))], rng)
    export(m)


if __name__ == "__main__":
    make()
