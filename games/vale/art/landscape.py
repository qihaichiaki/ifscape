"""Wind-cut floating cliffs, tessellated meadow, path inlays and wildflowers."""

from math import cos, hypot, radians, sin, tau
from random import Random

from gltf import export
from layout import HOME, ISLANDS, TREES, pavement_distance
from mesh import Mesh, UP, add, rotate_y, srgb, sub, tint

SLATE = ("414b61", "494e61", "57576a", "605e72", "656575")
SAND = ("e8c77f", "e7c583", "f1d190", "eecb85", "efd090")
STONE = ("f3ddac", "f8e5b9", "f2d899", "efd49a")


def blend(a, b, t):
    t = max(0, min(1, t))
    return "".join(f"{round(x * (1 - t) + y * t):02x}" for x, y in zip(srgb(a), srgb(b)))


def disc(m, p, rx, rz, color, sides=8, yaw=0):
    ring = m.ring(p, 1, sides, stretch=(rx, rz))
    if yaw:
        ring = [add(p, rotate_y(sub(q, p), yaw)) for q in ring]
    m.face(ring, color, reverse=True)


def inlay(m, p, r, w, color, n=24):
    outer, inner = (m.ring(p, radius, n) for radius in (r, r - w))
    for i in range(n):
        m.quad(outer[i], inner[i], inner[i - 1], outer[i - 1], color, reverse=True)


def bluff(m, land, rng):
    levels = 9 if land == HOME else 7
    count = 40 if land == HOME else 26
    radii = [land.radius + rng.uniform(-0.08, 0.39) for _ in range(count)]
    headings = [tau * i / count for i in range(count)]
    base = (land.x, -0.021, land.z)
    previous = [base] * count
    previous_colors = [land.grass[1]] * count

    # Large ground facets use shared vertex colors, punctuated by small triangular strokes.
    for band in range(1, levels + 1):
        ring, colors = [], []
        for i, a in enumerate(headings):
            radius = radii[i] * (band / levels)
            theta = a + rng.uniform(-0.035, 0.035) if band < levels else a
            x, z = radius * cos(theta), radius * sin(theta)
            h = -0.029 + rng.random() * 0.013
            if band == levels:
                h += rng.uniform(-0.11, 0.028)
            p = (land.x + x, h, land.z + z)
            ring.append(p)
            wave = 0.55 * sin(x * 0.6 + z * 0.47) + 0.33 * cos(z * 0.83 - x * 0.23) + rng.uniform(-0.28, 0.28)
            shade = (
                land.grass[1]
                if abs(wave) < 0.1
                else blend(land.grass[1], land.grass[0 if wave < 0 else 2], abs(wave))
            )
            for tx, tz, s, _ in TREES:
                d = hypot(tx - p[0], tz - p[2])
                if d < 2.15 * s:
                    shade = blend(shade, "437e67", (0.75 * (1 - d / (2.15 * s))))
            colors.append(tint(shade, rng.uniform(0.95, 1.025)))
        for i in range(count):
            j = (i + 1) % count
            pts = (previous[i], previous[j], ring[j], ring[i])
            shades = (previous_colors[i], previous_colors[j], colors[j], colors[i])
            if band == 1:
                m.face(pts[1:], None, colors=shades[1:], normal=UP)
            else:
                m.face(pts, None, colors=shades, normal=UP)
        previous, previous_colors = ring, colors

    # Silhouette built from narrowing bands, with irregular erosion and exposed dark rock.
    for depth, scale, diff, palette in [
        (-0.37, 1.0, 0.16, ("79a557", "94ac51", "a9b55b")),
        (-0.56, 0.97, 0.18, ("886553", "9e734e", "ab8249")),
        (-1.53, 0.98, 0.25, ("877069", "9c7d6b", "847066")),
        (-3.75, 0.89, 1.05, SLATE),
        (-6.95, 0.68, 1.34, SLATE),
        (-11.1, 0.39, 1.44, ("3b455b", "414c61", "4a515f")),
        (-16, 0.26, 0.62, SLATE),
    ]:
        low = []
        for i, theta in enumerate(headings):
            r = radii[i] * scale * rng.uniform(0.971, 1.015)
            low.append((land.x + cos(theta) * r, depth + rng.uniform(-diff, diff), land.z + sin(theta) * r))
        for i in range(count):
            j = (i + 1) % count
            color = rng.choice(palette)
            m.face((low[i], previous[i], previous[j]), color)
            m.face((low[i], previous[j], low[j]), tint(color, rng.uniform(0.88, 1.05)))
        previous = low

    for i, a in enumerate(headings):
        if rng.random() < 0.57:
            continue
        r = radii[i] * 0.926
        pos = (land.x + cos(a) * r, 0, land.z + sin(a) * r)
        m.lathe(
            pos,
            [(-rng.uniform(4.8, 8.1), 0.13), (-3.9, 0.68), (-1.7, 0.84), (-0.94, 0.63, "958475")],
            rng.choice(SLATE),
            5,
        )
        for _ in range(3):
            angle, length = a + rng.uniform(-0.09, 0.09), rng.uniform(0.57, 2.75)
            location = (land.x + cos(angle) * (radii[i] + 0.06), -0.34, land.z + sin(angle) * (radii[i] + 0.06))
            end = add(location, (rng.uniform(-0.15, 0.15), -length, rng.uniform(-0.15, 0.15)))
            m.post(end, location, 0.035, rng.choice(("417d54", "3c725c", "599053")), 0.145, 4, caps=False)


def road(m, land, sign, rng, track):
    origin = (land.x, 0, land.z)
    n = round((land.radius - 1.33) / 0.83)
    previous = None
    for i in range(n + 1):
        span = 1.55 + (land.radius - 1.55) * i / n
        width = 1.21 + rng.uniform(-0.11, 0.14)
        corners = []
        for s in (-1, 1):
            x = s * (width + rng.uniform(-0.063, 0.063))
            point = rotate_y((x, 0.002 + track * 0.0006, span), radians(sign))
            corners.append(add(origin, point))
        if previous:
            m.quad(previous[0], corners[0], corners[1], previous[1], rng.choice(SAND))
        previous = corners
        for j in range(2):
            x = (-1) ** j * rng.uniform(1.045, 1.46)
            point = add(origin, rotate_y((x, 0.008, span), radians(sign)))
            disc(
                m,
                point,
                rng.uniform(0.12, 0.36),
                rng.uniform(0.08, 0.27),
                rng.choice(SAND),
                5,
                radians(sign) + rng.uniform(-0.3, 0.3),
            )
        for j in range(4):
            x = rng.uniform(-1, 1)
            point = add(origin, rotate_y((x, 0.008, span + rng.uniform(-0.27, 0.27)), radians(sign)))
            disc(
                m,
                point,
                rng.uniform(0.045, 0.128),
                rng.uniform(0.031, 0.081),
                rng.choice(("d5b175", "f6d899")),
                5,
            )
        if i % 2 == 0 and span > 2.5:
            point = add(origin, rotate_y((rng.uniform(-0.57, 0.57), 0.011, span - 0.16), radians(sign)))
            disc(m, point, 0.49, 0.27, rng.choice(STONE), 6, radians(sign) + rng.uniform(-0.48, 0.48))


def plaza(m, x, z, radius, star=False):
    disc(m, (x, 0.014, z), radius, radius, "ca8752", 32)
    disc(m, (x, 0.017, z), radius - 0.075, radius - 0.075, "f9d996", 32)
    inlay(m, (x, 0.019, z), radius - 0.21, 0.044, "cd975f", 32)
    if star:
        for i in range(8):
            a = tau * i / 8
            r = radius - 0.33 if i % 2 == 0 else 1.25
            starpoints = [(0, 0.024, r), (-0.185, 0.024, 0.62), (0, 0.024, 0.37), (0.185, 0.024, 0.62)]
            m.face([add((x, 0, z), rotate_y(p, a)) for p in starpoints], "dd9a55", reverse=True)
        inlay(m, (x, 0.025, z), 0.93, 0.036, "f9e9b1")
        inlay(m, (x, 0.025, z), 0.36, 0.064, "cd9355")


def meadows(m, land, rng):
    # Flower heads and golden blade silhouettes repeat in natural clumps.
    clusters = 380 if land == HOME else 164
    for _ in range(clusters):
        angle, rad = rng.random() * tau, land.radius * rng.random() ** 0.5
        x, z = cos(angle) * rad, sin(angle) * rad
        if rad < 2.2 or pavement_distance(land, x, z) < 1.36:
            continue
        p = (x + land.x, -0.043, z + land.z)
        height = rng.uniform(0.12, 0.49)
        if rad > land.radius - 0.79:
            height *= 1.29
        flower = rng.random() < 0.28
        if flower:
            bud = rng.choice(("fdf6cd", "ff924b", "ff634a", "ffcb41", "faeee4"))
        shade = rng.choice(("a1bd4d", "cbd05d", "91b35d", "eec858", "659962"))
        if land.foliage in ("snow", "jade"):
            shade = rng.choice(("7ab863", "9bd272", "519b72", "a4d897"))
        for _ in range(rng.randint(3, 7)):
            theta = rng.random() * tau
            axis = rotate_y((0.056 * rng.uniform(0.65, 1.39), 0, 0), theta)
            u = add(p, (rng.uniform(-0.22, 0.22), 0, rng.uniform(-0.22, 0.22)))
            v = add(u, rotate_y((0, rng.uniform(0.52, 1) * height, 0.156), theta))
            blade = (sub(u, axis), add(u, axis), v)
            colors = [tint(shade, 0.76)] * 2 + [tint(shade, 1.08)]
            m.face(blade, None, normal=UP, colors=colors)
            m.face(blade[::-1], None, normal=UP, colors=colors[::-1])
        if flower:
            for j in range(rng.randint(2, 5)):
                u = add(p, (rng.uniform(-0.19, 0.19), height * rng.uniform(0.65, 1.12), rng.uniform(-0.19, 0.19)))
                stem = (add(u, (-0.014, -height * 1.17, 0.004)), add(u, (0.014, -height * 1.17, -0.004)), u)
                m.face(stem, "76a553")
                m.face(stem, "76a553", reverse=True)
                m.post(add(u, (0, -0.041, 0)), u, 0.017, bud, rng.uniform(0.045, 0.078), 4, caps=False)
                disc(m, u, 0.061, 0.061, bud, 4, rng.random() * tau)
    # Bare ground strokes break up large triangles while adding little geometry.
    for _ in range(clusters):
        a, r = rng.random() * tau, land.radius * rng.random() ** 0.5
        x, z = cos(a) * r, sin(a) * r
        if r < 2.28 or pavement_distance(land, x, z) < 1.47:
            continue
        q = (x + land.x, -0.012, z + land.z)
        disc(
            m,
            q,
            rng.uniform(0.085, 0.31),
            rng.uniform(0.048, 0.122),
            tint(rng.choice(land.grass), rng.uniform(0.91, 1.06)),
            4,
            rng.uniform(-0.7, 0.7),
        )


def make():
    terrain, garden = Mesh("meadows"), Mesh("wildflowers")
    rng = Random(81005)
    for land in ISLANDS:
        bluff(terrain, land, rng)
        for i, angle in enumerate([0, 90, 180, -90] if land == HOME else [land.yaw]):
            road(terrain, land, angle, rng, i)
        plaza(terrain, land.x, land.z, 2.14, land == HOME)
        meadows(garden, land, rng)
    export(terrain)
    export(garden)


if __name__ == "__main__":
    make()
