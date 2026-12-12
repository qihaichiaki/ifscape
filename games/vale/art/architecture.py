"""Curved lacquered roofs, hanging lanterns and a braided wind-gate."""

from math import cos, pi, sin, tau
from random import Random

from gltf import export
from layout import BRIDGE_LENGTH, BRIDGE_WIDTH
from mesh import FRONT, Mesh, add, mix

INK, WOOD, RED = "432f41", "7e3e32", "b9472c"
OCHRE, BAN, CLOTH = "c57b43", "dfb85f", "ed5432"
GOLD, BRIGHT, PAPER = "f5a33c", "ffda6d", "ffebb7"
JADE, TILE, COBALT = "247a75", "27505b", "24324e"


def ribbon(m, a, b, sag, width, color, steps, flags=False):
    def path(t):
        return add(mix(a, b, t), (0, -sag * 4 * t * (1 - t), 0))

    palette = [CLOTH, BRIGHT, "55c4be", PAPER, "ff8339"]
    for i in range(steps):
        p, q = path(i / steps), path((i + 1) / steps)
        m.post(p, q, width, color, sides=4, caps=False)
        if flags:
            r, s = mix(p, q, 0.116), mix(p, q, 0.87)
            tip = add(mix(p, q, 0.47), (0.081, -0.41 - (i % 3) * 0.06, 0.137))
            palette_index = (i * 3 + 1) % len(palette)
            block = palette[palette_index]
            m.face((r, s, tip), block)
            m.face((r, tip, s), block)


def lantern(m, x, y, z, hue=CLOTH, scale=1):
    for base in (-0.334, 0.341):
        m.post((x, y + base * scale, z), (x, y + (base + 0.044) * scale, z), 0.127 * scale, INK, sides=8)
    shell = [
        (-0.29, 0.131, INK),
        (-0.201, 0.23, hue),
        (0.021, 0.255, hue),
        (0.211, 0.23, hue),
        (0.341, 0.132, hue),
    ]
    m.lathe((x, y, z), [(h * scale, r * scale, c) for h, r, c in shell], hue, 8)
    m.post((x, y - 0.054 * scale, z), (x, y + 0.041 * scale, z), 0.259 * scale, BRIGHT, sides=8, caps=False)
    m.post((x, y - 0.386 * scale, z), (x, y - 0.332 * scale, z), 0.047 * scale, GOLD, sides=5)
    m.post((x, y - 0.62 * scale, z), (x, y - 0.38 * scale, z), 0.059 * scale, hue, 0.026 * scale, 6)


def curve_roof(m, y, width, depth, height):
    """Upturned tiled ridges on a timber frame. The long ridge runs along +X."""
    eaves = [
        # height, width, depth, upturn, material
        (0, 0.95, 0.93, 0.29, WOOD),
        (0.087, 1, 1, 0.31, INK),
        (0.167, 1, 1, 0.31, BRIGHT),
        (0.252, 1.003, 0.988, 0.30, TILE),
        (0.355, 0.942, 0.82, 0.22, JADE),
        (0.788, 0.795, 0.24, 0.121, TILE),
        (0.941, 0.761, 0.096, 0.12, JADE),
    ]

    def sample(e, u, v):
        h, w, d, b, _ = e
        return (u * w * width, y + (h + b * abs(u) ** 3.6) * height, v * d * depth)

    corners = []
    for i in range(10):
        corners.append((1 - i * 0.2, 1))
    corners.append((-1, 1))
    corners.append((-1, 0))
    for i in range(10):
        corners.append((-1 + i * 0.2, -1))
    corners.append((1, -1))
    corners.append((1, 0))
    loops = [[sample(e, u, v) for u, v in corners] for e in eaves]
    for i in range(1, len(loops)):
        m.join(loops[i - 1], loops[i], eaves[i][4])
    # Under the eaves and along the narrow ridge.
    for j in (0, -1):
        mid = (0, y + (0 if j == 0 else height), 0)
        for i, p in enumerate(loops[j]):
            m.face((mid, p, loops[j][(i + 1) % len(corners)]), INK if j == 0 else JADE, reverse=j != 0)
    for s in (-1, 1):
        for i in range(-7, 8):
            u = i / 7
            points = [sample(e, u, s) for e in reversed(eaves[3:])]
            for a, b in zip(points, points[1:]):
                m.post(a, b, 0.032 * height, BRIGHT if abs(i) == 7 else JADE, sides=5, caps=False)
        a = sample(eaves[-1], 0.98 * s, 0)
        up = add(a, (0.39 * s, 0.17, 0))
        m.beam(a, up, 0.105, GOLD)
        m.oval(up, (0.091, 0.158, 0.091), BRIGHT, 6, 3)
    m.box((0, y + 0.972 * height, 0), (width * 1.53, 0.16, 0.19), TILE)
    m.box((0, y + 1.05 * height, 0), (width * 1.53, 0.048, 0.21), BRIGHT)


def pillar(m, p, h):
    m.lathe(
        p,
        [
            (-0.13, 0.58),
            (0.24, 0.58, "695661"),
            (0.37, 0.49, "b2835f"),
            (0.478, 0.49, "eed19b"),
            (0.535, 0.38, "795047"),
            (0.735, 0.342, INK),
            (0.824, 0.346, GOLD),
            (0.926, 0.286, WOOD),
            (h - 0.66, 0.251, RED),
            (h - 0.55, 0.268, GOLD),
            (h - 0.39, 0.31, WOOD),
            (h - 0.24, 0.385, INK),
            (h - 0.164, 0.406, GOLD),
            (h, 0.436, RED),
        ],
        WOOD,
        8,
        phase=pi / 8,
    )
    for i in (-1, 1):
        m.box(add(p, (0, 0.275, i * 0.507)), (0.188, 0.152, 0.065), GOLD)
        m.box(add(p, (0, 1.45, i * 0.262)), (0.061, 0.947, 0.022), GOLD)
        for s in (-1, 1):
            a = add(p, (0, h - 0.755, 0.116 * i))
            b = add(p, (s * 0.854, h - 0.062, 0.116 * i))
            m.beam(a, b, 0.143, RED)
            m.beam(add(a, (0, 0.236, 0)), add(b, (0, 0.082, 0)), 0.061, GOLD)


def gate():
    m = Mesh("gate")
    # Supported by two carved posts that leave an unobstructed central flight lane.
    for side in (-1, 1):
        x = 2.46 * side
        pillar(m, (x, 0, 0), 4.69)
        m.box((x, 4.521, 0), (0.77, 0.23, 1.37), WOOD)
        m.box((x, 4.66, 0), (0.84, 0.077, 1.48), GOLD)
        for j in (-1, 1):
            m.box((x, 4.021, 0.332 * j), (0.58, 0.228, 0.165), RED)
            m.box((x, 4.01, 0.43 * j), (0.278, 0.155, 0.022), BRIGHT)
        # Emerald seal, tassel and knotted cord on each outer wing.
        m.post((side * 3.42, 3.8, 0), (side * 3.42, 4.972, 0), 0.031, INK, sides=5)
        lantern(m, side * 3.42, 3.54, 0, scale=1.22)
        for s in (-1, 1):
            m.box((x + s * 0.34, 0.203, 0), (0.521, 0.404, 0.622), "8f7262")
    for z in (-0.31, 0.31):
        m.box((0, 4.492, z), (6.633, 0.33, 0.224), RED)
        m.box((0, 4.357, z), (6.79, 0.065, 0.24), GOLD)
    m.box((0, 4.73, 0), (7.02, 0.266, 1.014), INK)
    curve_roof(m, 4.752, 4.44, 1.205, 1.076)
    m.post((0, 5.873, 0), (0, 6.211, 0), 0.064, GOLD, sides=8)
    m.hoop((0, 6.35, 0), FRONT, 0.314, 0.052, BRIGHT, 14, 5)
    m.oval((0, 6.35, 0), (0.119, 0.184, 0.116), GOLD, 8, 4)
    for side in (-1, 1):
        m.box((0, 4.48, side * 0.436), (1.431, 0.611, 0.137), INK)
        m.box((0, 4.456, side * 0.511), (1.314, 0.498, 0.025), GOLD)
        m.box((0, 4.456, side * 0.531), (1.208, 0.425, 0.026), JADE)
        # Sun and rays on the lintel.
        cap = (0, 4.46, side * 0.567)
        m.post(cap, add(cap, (0, 0, 0.042 * side)), 0.134, BRIGHT, sides=10)
        for sx in (-1, 1):
            px = sx * 0.327
            m.quad(
                (px - 0.149, 4.46, side * 0.573),
                (px, 4.408, side * 0.573),
                (px + 0.149, 4.46, side * 0.573),
                (px, 4.512, side * 0.573),
                BRIGHT,
                reverse=side < 0,
            )
    ribbon(m, (-2.621, 4.15, 0.214), (2.621, 4.15, 0.214), 0.32, 0.043, BAN, 13, flags=True)
    export(m)


def bridge():
    m = Mesh("bridge")
    rng = Random(2917)
    side = BRIDGE_WIDTH / 2
    end = BRIDGE_LENGTH / 2
    planks = 19
    for i in range(planks):
        z = (i + 0.5) * BRIDGE_LENGTH / planks - end
        width = BRIDGE_WIDTH + rng.uniform(-0.065, 0.083)
        m.box(
            (0, 0.005, z),
            (width, 0.114, BRIDGE_LENGTH / planks - 0.013),
            rng.choice(("c9804c", "d18e52", "d79b62", "dfa96f", "e0a165")),
        )
        for s in (-1, 1):
            m.box((s * 1.204, 0.065, z), (0.066, 0.012, 0.068), WOOD)
    for s in (-1, 1):
        x = s * (side - 0.129)
        m.box((s * 0.97, -0.194, 0), (0.28, 0.35, BRIDGE_LENGTH + 0.471), WOOD)
        m.box((x, 0.145, 0), (0.121, 0.156, BRIDGE_LENGTH), WOOD)
        m.box((x, 0.806, 0), (0.146, 0.111, BRIDGE_LENGTH), RED)
        m.box((x, 0.873, 0), (0.154, 0.027, BRIDGE_LENGTH), BAN)
        for i in range(-2, 3):
            z = (end - 0.061) * i / 2
            h = 1.13 if abs(i) == 2 else 0.96
            m.box((x, h * 0.5, z), (0.171, h, 0.183), RED)
            m.box((x, h, z), (0.213, 0.094, 0.227), GOLD)
            m.post((x, h + 0.032, z), (x, h + 0.242, z), 0.141, JADE, 0, 4, phase=pi / 4)
            if i > -2:
                ribbon(m, (x, 0.65, z - (end - 0.061) / 2), (x, 0.65, z), 0.156, 0.027, OCHRE, 5)
        for d in (-1, 1):
            m.beam((x, -1.26, d * end), (x, -0.114, d * 0.64), 0.23, INK)
            m.beam((x, -1.26, d * end), (x, 0.695, d * end), 0.195, WOOD)
    export(m)


def waystone():
    m = Mesh("waystone")
    m.lathe(
        (0, 0, 0),
        [
            (-0.156, 0.267),
            (0.14, 0.263, "746370"),
            (0.23, 0.211, "af9373"),
            (0.3, 0.173, WOOD),
            (0.818, 0.134, RED),
            (0.879, 0.167, GOLD),
            (0.942, 0.21, WOOD),
        ],
        INK,
        6,
    )
    m.mat = "glow"
    m.post((0, 0.94, 0), (0, 1.29, 0), 0.181, PAPER, sides=6)
    m.mat = "clay"
    m.lathe(
        (0, 1.286, 0),
        [(0, 0.243), (0.059, 0.319, BAN), (0.116, 0.287, JADE), (0.238, 0.112, TILE), (0.296, 0.062, GOLD)],
        INK,
        6,
    )
    for i in range(6):
        a = i * tau / 6
        x, z = 0.18 * cos(a), 0.18 * sin(a)
        m.post((x, 0.91, z), (x, 1.316, z), 0.024, INK, sides=4, caps=False)
    export(m)


def make():
    gate()
    bridge()
    waystone()


if __name__ == "__main__":
    make()
