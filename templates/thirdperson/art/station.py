"""Modular stonework, navigation marks and plants for the harbour."""

from math import cos, pi, sin, tau
from random import Random

from toolchain.assets import SurfaceMesh
from toolchain.assets.mesh import add, rotate_y, tint


IVORY, STONE, WAY, SEA, IRON, GOLD, FIRE = "fff3d6", "d2bea1", "1e787b", "225467", "192e43", "efaa45", "dc4934"
Y, Z = (0, 1, 0), (0, 0, 1)


def panel(m, center, width, height, depth, bevel, color):
    """Octagonal slab with clipped corners."""
    x, y, z = center
    w, d, b = width / 2, depth / 2, bevel
    edge = [(w - b, d), (-w + b, d), (-w, d - b), (-w, -d + b), (-w + b, -d), (w - b, -d), (w, -d + b), (w, d - b)]
    bottom = [(x + i, y - height / 2, z + j) for i, j in edge]
    top = [(x + i, y + height / 2, z + j) for i, j in edge]
    m.face(bottom, color)
    m.join(bottom, top, color)
    m.face(top, color, reverse=True)


def deck(ferry=False):
    # A six-metre tile is scaled in X and Z by each scene instance.
    m = SurfaceMesh("Skiff" if ferry else "Limestone")
    panel(m, (0, -0.47, 0), 5.61, 0.26, 5.61, 0.38, IRON)
    panel(m, (0, -0.294, 0), 5.86, 0.232, 5.86, 0.21, WAY)
    panel(m, (0, -0.194, 0), 5.94, 0.068, 5.94, 0.2, GOLD)
    panel(m, (0, -0.084, 0), 6, 0.155, 6, 0.17, SEA if ferry else STONE)
    tones = ("388489", "418a8d", "32828a") if ferry else ("e6d7be", "f2e6cb", "fbedd1")
    for x in range(6):
        for z in range(6):
            m.box(
                ((x - 2.5) * 0.91, -0.028, (z - 2.5) * 0.91),
                (0.899, 0.056, 0.899),
                tones[(x * 4 + z + z * x) % len(tones)],
                bottom=False,
            )
            if x in (0, 5) and not ferry:
                m.box(((x - 2.5) * 0.96, 0.006, (z - 2.5) * 0.91), (0.157, 0.01, 0.157), STONE, pi / 4)
                m.box(((x - 2.5) * 0.96, 0.011, (z - 2.5) * 0.91), (0.076, 0.013, 0.076), WAY, pi / 4)
    for side in (-1, 1):
        for x, z in ((side, 0), (0, side)):
            m.box((2.83 * x, 0.001, 2.83 * z), (5.58 if z else 0.137, 0.019, 5.58 if x else 0.137), GOLD)
            m.box((2.935 * x, 0.002, 2.935 * z), (5.54 if z else 0.035, 0.013, 5.54 if x else 0.035), IRON)
            m.mat = "lamp" if ferry else "clay"
            m.box((2.815 * x, -0.44, 2.815 * z), (2.33 if z else 0.045, 0.079, 2.33 if x else 0.045), IVORY)
            m.mat = "clay"
        for other in (-1, 1):
            m.box((2.8 * side, 0.018, 2.8 * other), (0.22, 0.025, 0.22), IRON, pi / 4)
            m.box((2.8 * side, 0.034, 2.8 * other), (0.125, 0.022, 0.125), GOLD, pi / 4)
        if not ferry:
            for tint_x, width, color in ((2.14, 0.031, WAY), (2.08, 0.025, GOLD)):
                m.box((side * tint_x, 0.006, 0), (width, 0.012, 5.4), color)
    if ferry:
        for radius in (1.7, 1.87):
            m.hoop((0, 0.008, 0), Y, radius, 0.03, IVORY, 32, 4)
        for i in range(8):
            m.box(rotate_y((0, 0.02, -1.78), i * pi / 4), (0.15, 0.022, 0.15), GOLD, i * pi / 4 + pi / 4)
        for side in (-1, 1):
            m.beam((0, 0.018, -0.88), (side * 0.57, 0.018, 0.34), 0.12, IVORY, 0.027, radial=Y)
            m.beam((0, 0.018, -0.04), (side * 0.57, 0.018, 0.34), 0.09, IVORY, 0.027, radial=Y)
    return m


def compass():
    """A ground inlay. The origin is the centre of the compass rose."""
    m = SurfaceMesh("WindRose")
    for radius, width, color in ((1.03, 0.018, WAY), (1.218, 0.012, GOLD), (1.27, 0.015, SEA)):
        m.hoop((0, 0.008, 0), Y, radius, width, color, 36, 4)
    for i in range(8):
        a = i * pi / 4
        size = 0.93 if i % 2 == 0 else 0.62
        top = rotate_y((0, 0.01, -size), a)
        base = (0, 0.01, 0)
        for s in (-1, 1):
            edge = rotate_y((s * 0.114, 0.01, -0.265), a)
            m.face([base, top, edge], GOLD if s < 0 else WAY, reverse=s > 0)
        tick = rotate_y((0, 0.012, -1.127), a)
        m.box(tick, (0.096, 0.009, 0.096), FIRE if i == 0 else SEA, a + pi / 4)
    for y, r, color in ((0.015, 0.17, SEA), (0.018, 0.12, GOLD), (0.021, 0.073, IVORY)):
        m.post((0, y - 0.01, 0), (0, y, 0), r, color, sides=8, phase=pi / 8)
    return m


def garden():
    """Wind-swept planters at the edge of the landings."""
    m = SurfaceMesh("HarbourGarden")
    panel(m, (0, 0.104, 0), 0.72, 0.208, 1.67, 0.18, SEA)
    panel(m, (0, 0.281, 0), 0.773, 0.27, 1.76, 0.19, IVORY)
    panel(m, (0, 0.379, 0), 0.81, 0.054, 1.78, 0.17, GOLD)
    panel(m, (0, 0.41, 0), 0.74, 0.044, 1.68, 0.19, "744b2c")
    rng = Random(83)
    for i in range(20):
        x, z = rng.uniform(-0.24, 0.24), rng.uniform(-0.71, 0.71)
        h = rng.uniform(0.15, 0.55)
        c = rng.choice(("2a8878", "337f60", "80a246", "62aa61", "588845"))
        p = (x, 0.41 + h * 0.53, z)
        m.oval(p, (0.17, h * 0.65, 0.159), c, 6, 3, direction=(x, 0.55, z * 0.4))
        if i % 3 == 0:
            end = (x + 0.12, 0.53 + h, z - 0.08)
            m.post(p, end, 0.012, "49763d", 0.009, 4)
            m.oval(end, (0.112, 0.081, 0.108), (IVORY, FIRE, "ffae34")[(i // 3) % 3], 7, 4)
            m.oval(add(end, (0, 0.055, 0)), (0.049, 0.043, 0.049), GOLD, 6, 3)
    return m


def cords():
    """A two-metre length of rail, stretched between bollards along local Z."""
    m = SurfaceMesh("MooringLine")
    for side in (-1, 1):
        m.lathe(
            (0, 0, side),
            [
                (0, 0.115),
                (0.061, 0.123),
                (0.09, 0.074),
                (0.718, 0.081, SEA),
                (0.751, 0.104, GOLD),
                (0.865, 0.094, WAY),
                (0.926, 0.037, GOLD),
            ],
            IRON,
            8,
        )
    for y in (0.52, 0.75):
        a = (0, y, -1)
        for i in range(1, 11):
            b = (0, y - 0.21 * sin(pi * i / 10), -1 + i / 5)
            m.post(a, b, 0.022, "b87c45" if i % 2 else "a56e40", sides=5, caps=False)
            a = b
    return m


def pier():
    m = SurfaceMesh("Pier")
    m.lathe(
        (0, 0, 0),
        [
            (-14, 1.28),
            (-2.6, 1.18),
            (-2.4, 1.45),
            (-2.15, 1.45, SEA),
            (-2, 1.3, GOLD),
            (-1.45, 1.51),
            (-0.8, 2.3),
            (-0.52, 2.3, STONE),
        ],
        "b5a38c",
        12,
    )
    for i in range(8):
        a = i * pi / 4
        m.beam(rotate_y((0, -2.36, 1.2), a), rotate_y((0, -0.54, 2.7), a), 0.24, SEA, 0.32, radial=Y)
        m.post(rotate_y((0, -11, 1.13), a), rotate_y((0, -2.36, 1.13), a), 0.107, STONE)
    return m


def lamp():
    m = SurfaceMesh("Lantern")
    m.lathe(
        (0, 0, 0),
        [(0, 0.18), (0.08, 0.18), (0.18, 0.12), (0.68, 0.095, SEA), (0.74, 0.166, GOLD), (0.8, 0.166, IRON)],
        STONE,
        8,
    )
    m.mat = "sun"
    m.post((0, 0.8, 0), (0, 1.08, 0), 0.123, IVORY, sides=8)
    m.mat = "brass"
    m.lathe((0, 1.085, 0), [(0, 0.189), (0.047, 0.19), (0.16, 0.045, WAY), (0.21, 0.037)], GOLD, 8)
    for x in (-0.085, 0.085):
        for z in (-0.085, 0.085):
            m.post((x, 0.78, z), (x, 1.1, z), 0.014, IRON, sides=5)
    return m


def crest(m, center, radius, front=1):
    m.mat = "brass"
    m.hoop(center, Z, radius, radius * 0.107, GOLD, 20, 6)
    for side in (-1, 1):
        for i in range(3):
            start = add(center, (side * radius * 0.87, (0.36 - i * 0.39) * radius, 0))
            finish = add(center, (side * radius * (1.89 - i * 0.28), (0.82 - i * 0.56) * radius, 0))
            m.beam(start, finish, 0.26 * radius, GOLD if i == 0 else IVORY, 0.128 * radius)
    m.mat = "sun"
    m.post(
        add(center, (0, 0, -0.13 * radius)),
        add(center, (0, 0, 0.13 * radius)),
        0.76 * radius,
        "ffe595",
        sides=8,
        phase=pi / 8,
    )
    m.mat = "clay"
    for side in (-1, 1):
        m.beam(
            add(center, (side * 0.46 * radius, 0.32 * radius, front * 0.139 * radius)),
            add(center, (0, -0.13 * radius, front * 0.139 * radius)),
            0.128 * radius,
            FIRE,
            0.07 * radius,
        )


def stamp():
    m = SurfaceMesh("SunLetter")
    crest(m, (0, 0, 0), 0.271)
    return m


def launch():
    """A pair of golden chevrons on the safe takeoff strip."""
    m = SurfaceMesh("Crossing")
    for s in (-1, 1):
        m.box((s * 1.31, 0.007, 0), (1.47, 0.014, 0.16), WAY)
        m.box((s * 1.31, 0.015, 0), (1.46, 0.01, 0.081), GOLD)
        for i in (-1, 1):
            m.beam((0, 0.018, i * 0.145 - 0.2), (s * 0.384, 0.018, i * 0.145 + 0.08), 0.153, SEA, 0.024, radial=Y)
            m.beam((0, 0.034, i * 0.145 - 0.2), (s * 0.38, 0.034, i * 0.145 + 0.08), 0.073, GOLD, 0.009, radial=Y)
    return m


def paper():
    """A tiny one-material mesh to instance as tumbling mail confetti."""
    m = SurfaceMesh("Letter")
    m.box((0, 0, 0), (1, 0.68, 0.061), IVORY)
    for s in (-1, 1):
        m.beam((s * 0.49, 0.319, 0.034), (0, -0.054, 0.034), 0.043, "bb7042", 0.014)
        m.beam((s * 0.48, -0.32, 0.035), (s * 0.13, 0.03, 0.035), 0.018, "dba57e", 0.013)
    m.post((0, -0.043, 0.032), (0, -0.043, 0.063), 0.103, FIRE, sides=9)
    m.box((0.313, 0.153, -0.034), (0.187, 0.198, 0.018), WAY)
    return m


def bell():
    m = SurfaceMesh("Signal")
    m.lathe(
        (0, 0, 0),
        [(0, 0.49), (0.12, 0.49), (0.18, 0.376), (0.71, 0.297, WAY), (0.76, 0.4, GOLD), (0.82, 0.398)],
        STONE,
        12,
    )
    m.lathe((0, 0.79, 0), [(0, 0.188), (0.146, 0.195), (0.16, 0.3, IRON)], IRON, 14)
    m.mat = "brass"
    m.lathe(
        (0, 0.935, 0),
        [(0, 0.329), (0.039, 0.329), (0.058, 0.27), (0.13, 0.222), (0.286, 0.193), (0.344, 0.145), (0.392, 0.033)],
        GOLD,
        18,
    )
    m.mat = "lamp"
    m.ellipsoid((0, 1.366, 0), (0.087,) * 3, "affff6")
    m.mat = "clay"
    crest(m, (0, 0.49, 0.337), 0.141)
    return m


def pillar():
    m = SurfaceMesh("ArchSupport")
    m.lathe(
        (0, 0, 0),
        [
            (0, 0.62),
            (0.13, 0.62),
            (0.29, 0.471),
            (2.59, 0.358),
            (2.73, 0.423, SEA),
            (2.83, 0.53, GOLD),
            (3, 0.54, WAY),
            (3.18, 0.462),
            (3.33, 0.43, IVORY),
            (3.46, 0.3, SEA),
        ],
        STONE,
        8,
        phase=pi / 8,
    )
    m.mat = "brass"
    for s in (-1, 1):
        m.box((s * 0.275, 1.46, 0.285), (0.063, 2.23, 0.063), GOLD, pi / 4)
    for z in (-0.26, 0.26):
        m.post((0, 3.28, z), (0, 6.8, z), 0.096, SEA, sides=7)
    m.lathe(
        (0, 6.65, 0), [(0, 0.395), (0.14, 0.389), (0.25, 0.43, GOLD), (0.51, 0.32, WAY), (0.56, 0.16, GOLD)], SEA, 8
    )
    return m


def winch():
    m = SurfaceMesh("Winch")
    m.box((0, 6.836, 0), (5.6, 0.29, 0.73), SEA)
    m.box((0, 7.011, 0), (5.6, 0.068, 0.68), GOLD)
    for x in (-1.86, 1.86):
        m.post((x, 6.75, 0.262), (x, 6.75, 0.482), 0.348, IRON, sides=14)
        m.post((x, 6.75, 0.46), (x, 6.75, 0.494), 0.215, GOLD, sides=14)
    for i in range(19):
        m.box((-0.97 + i * 0.108, 6.57, 0.069), (0.074, 0.31, 0.24), GOLD if i % 3 == 0 else WAY)
    return m


def cables():
    m = SurfaceMesh("Hoist")
    for x in (-1.86, 1.86):
        for z in (-0.153, 0.153):
            m.post((x, -1, z), (x, 0, z), 0.038, "835138")
    return m


def gate():
    m = SurfaceMesh("Wings")
    for edge in (-1, 1):
        m.box((0, 1.52 + edge * 1.414, 0), (5.92, 0.16, 0.38), SEA)
        m.box((0, 1.52 + edge * 1.321, 0.172), (5.87, 0.052, 0.06), GOLD)
    for i in range(-8, 9):
        x = i * 0.327
        m.box((x, 1.52, 0), (0.109, 2.704, 0.121), WAY)
        m.box((x, 1.52, 0), (0.104, 0.104, 0.18), GOLD, pi / 4)
    m.post((0, 1.52, 0.01), (0, 1.52, 0.14), 0.759, IRON, sides=16)
    crest(m, (0, 1.52, 0.21), 0.58)
    return m


def postbox():
    m = SurfaceMesh("Postbox")
    panel(m, (0, 0.063, 0.09), 1.38, 0.126, 1.32, 0.15, STONE)
    panel(m, (0, 0.163, 0.09), 1.25, 0.074, 1.21, 0.11, GOLD)
    panel(m, (0, 0.53, 0), 0.723, 0.66, 0.56, 0.082, SEA)
    panel(m, (0, 0.803, 0), 1.18, 0.12, 0.84, 0.12, GOLD)
    panel(m, (0, 1.391, 0), 1.042, 1.064, 0.75, 0.097, FIRE)
    panel(m, (0, 1.896, 0), 1.19, 0.139, 0.837, 0.14, IRON)
    panel(m, (0, 1.99, 0), 1.059, 0.084, 0.74, 0.12, GOLD)
    m.box((0, 1.636, 0.391), (0.766, 0.141, 0.042), IRON)
    m.box((0, 1.74, 0.43), (0.801, 0.064, 0.139), GOLD)
    crest(m, (0, 1.21, 0.391), 0.201)
    return m


def pennant():
    m = SurfaceMesh("MailFlag")
    m.post((0, 0, 0), (0, 3.19, 0), 0.05, IRON, sides=8)
    m.post((-0.087, 2.97, 0), (0.923, 2.97, 0), 0.038, GOLD, sides=7)
    m.ellipsoid((0, 3.22, 0), (0.096,) * 3, GOLD, 9, 5)
    m.mat = "flag"
    levels = [0, 0.049, 0.119, 0.23, 0.34, 0.45, 0.56, 0.67, 0.78, 0.82, 0.91, 1]
    for row, (a, b) in enumerate(zip(levels, levels[1:])):

        def at(u, v):
            return (0.13 + u * 0.72, 2.938 - v * (1.31 + 0.24 * abs(2 * u - 1)), 0.06 * sin(tau * v) * u)

        for i in range(4):
            u, v = i / 4, (i + 1) / 4
            coords = ((u, a), (u, b), (v, b), (v, a))
            color = GOLD if row in (1, 8) else IVORY if row == 4 and i in (1, 2) else FIRE
            m.face([at(*p) for p in coords], color, uv=coords)
    return m


def tower():
    m = SurfaceMesh("PostLighthouse")
    m.lathe(
        (0, 0, 0),
        [
            (0, 2),
            (0.33, 2),
            (0.51, 1.7),
            (1.08, 1.62, WAY),
            (1.22, 1.72, GOLD),
            (3.43, 1.54, IVORY),
            (3.52, 1.73, SEA),
            (3.62, 1.74, GOLD),
            (4.17, 1.2, WAY),
            (5.63, 1, IVORY),
            (5.73, 1.361, SEA),
            (5.91, 1.36, GOLD),
            (6, 0.834, IRON),
        ],
        STONE,
        16,
    )
    m.mat = "lamp"
    m.post((0, 6, 0), (0, 7.33, 0), 0.798, "d3fbff", sides=16)
    m.mat = "brass"
    m.lathe((0, 7.32, 0), [(0, 1.23), (0.09, 1.25), (0.48, 0.63, WAY), (0.99, 0.18, SEA), (1.27, 0.094)], GOLD, 16)
    m.ellipsoid((0, 8.65, 0), (0.15,) * 3, GOLD, 12, 7)
    for i in range(12):
        a = i * tau / 12
        m.post(rotate_y((0, 5.73, 0.78), a), rotate_y((0, 7.33, 0.78), a), 0.065, SEA, sides=6)
        m.post(rotate_y((0, 5.88, 1.256), a), rotate_y((0, 6.36, 1.256), a), 0.037, IRON, sides=5)
        m.box(rotate_y((0, 2.35, 1.606), a), (0.34, 1.12, 0.16), SEA, a)
        m.box(rotate_y((0, 2.35, 1.695), a), (0.174, 0.952, 0.024), GOLD, a)
    m.hoop((0, 6.38, 0), Y, 1.254, 0.036, GOLD, 24)
    crest(m, (0, 4.93, 1.19), 0.513)
    return m


def rock():
    """Wind-cut stacks and salt-tolerant vegetation, repeated offshore."""
    m = SurfaceMesh("Needles")
    rng = Random(730)
    for x, z, radius, height in ((0, 0, 2.6, 5.3), (2, 0.9, 1.19, 3.4), (-1.8, 1.1, 1.3, 2.63), (0.75, 2.16, 0.9, 1.4)):
        ring = [(0.89 + rng.random() * 0.22, rng.random() * 0.37, j * tau / 9) for j in range(9)]
        last = None
        for y, scale, color in (
            (-1.1, 1.03, SEA),
            (0.64, 1, "47646a"),
            (0.81, 0.958, "607e7b"),
            (0.86, 0.91, "be9774"),
            (0.94, 0.86, "bfa479"),
            (1, 0.8, "779550"),
        ):
            points = [
                (x + radius * scale * k * cos(a), height * y + noise, z + radius * scale * k * sin(a))
                for k, noise, a in ring
            ]
            if last:
                m.join(last, points, color, shades=[tint(color, 0.87 + i * 0.035) for i in (2, 1, 6, 3, 5)])
            last = points
        m.face(last, "a6b257", reverse=True)
        for j in range(5):
            a = (j + 0.4) * tau / 5
            reach = radius * rng.uniform(0.52, 0.84)
            center = (x + reach * cos(a), height + 0.16, z + reach * sin(a))
            r = radius * rng.uniform(0.11, 0.29)
            m.oval(center, (r, r * 0.83, r * 0.87), rng.choice(("49864d", "83a83d", "7abe4c", "479167")), 6, 3)
            if j % 2:
                m.oval(add(center, (0.071, r * 0.69, 0.062)), (0.091,) * 3, "f7b241", 6, 3)
        for k in (1, 3, 6, 7):
            h = height * (0.21 + 0.34 * rng.random())
            x0, y0, z0 = last[k]
            start = (x + (x0 - x) * 1.21, y0 - 0.21, z + (z0 - z) * 1.21)
            end = (x + (x0 - x) * 1.32, y0 - h, z + (z0 - z) * 1.32)
            m.post(start, end, 0.083, "43805c", 0.021, 4)
            for j in range(3):
                t = 0.14 + j * 0.36
                p = tuple(a + (b - a) * t for a, b in zip(start, end))
                m.oval(p, (0.16, 0.21, 0.16), ("509b4d", "72a653", "4a9564")[j], 5, 3)
    for x, z, h in ((-0.9, -0.75, 2.3), (0.48, 0.3, 1.89), (1, -0.58, 1.36)):
        m.post((x, 5.1, z), (x, 5.3 + h * 0.78, z), 0.12, "764530", 0.07)
        for i in range(3):
            m.oval(
                (x + 0.16 * i, 5.28 + h * (0.56 + i * 0.18), z),
                (0.78 - 0.13 * i, 0.59, 0.68 - 0.08 * i),
                ("175e57", "30816a", "7db75b")[i],
                9,
                4,
            )
    return m
