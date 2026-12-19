"""The postal service also delivers by air. Motion is built into both glTF files."""

from math import cos, pi, sin, tau

from toolchain.assets import Rig, SurfaceMesh
from station import FIRE, GOLD, IRON, IVORY, SEA, WAY, crest


def packet():
    m, rig = SurfaceMesh("Airmail"), Rig()
    root = rig.bone("envelope", (0, 0, 0))
    axis = (1, 0, 0)
    profile = [
        (-4.2, 0.38),
        (-3.92, 0.62),
        (-3.47, 0.93),
        (-2.59, 1.24),
        (-2.32, 1.35),
        (-1.71, 1.52),
        (-1.55, 1.54),
        (-0.7, 1.64),
        (0.85, 1.67),
        (1.16, 1.65),
        (1.37, 1.62),
        (2.31, 1.49),
        (2.5, 1.42),
        (3.18, 1.14),
        (3.54, 0.84),
        (3.77, 0.54),
        (3.88, 0.09),
    ]
    bands = {1: WAY, 4: GOLD, 5: FIRE, 6: GOLD, 9: WAY, 10: GOLD, 12: GOLD, 13: FIRE, 14: FIRE, 15: FIRE, 16: GOLD}
    previous = None
    for i, (x, r) in enumerate(profile):
        ring = m.ring((x, 0, 0), r, 20, direction=axis, stretch=(1, 0.83))
        if previous:
            band = bands.get(i)
            m.join(previous, ring, IVORY, shades=[band] if band else ["fff5d8", "f5d59d"])
        previous = ring
    for i in (4, 8, 12):
        x, r = profile[i]
        for z in (-1, 1):
            m.post((x, -0.29, r * 0.79 * z), (x * 0.65, -2.27, 0.63 * z), 0.032, IRON)
    m.post((-4.14, 0, 0), (-4.81, 0, 0), 0.32, SEA, 0.19, 12)
    for s in (-1, 1):
        fin = [(-3, 0.62 * s, 0), (-3.81, 1.79 * s, 0), (-4.79, 1.79 * s, 0), (-4.02, 0, 0)]
        for points in (fin, [(x, z, y) for x, y, z in fin]):
            m.face(points, WAY)
            m.face(points, WAY, reverse=True)
        crest(m, (-0.17, 0.05, 1.42 * s), 0.632, s)
    m.lathe(
        (0.08, -3.13, 0),
        [(0, 0.36), (0.18, 0.58), (0.69, 0.64, SEA), (0.78, 0.69, GOLD), (0.86, 0.69)],
        IRON,
        12,
        stretch=(3.03, 1),
    )
    m.box((0.76, -2.13, 0), (1.21, 0.48, 1.019), IVORY)
    m.box((0.76, -1.88, 0), (1.32, 0.09, 1.12), FIRE)
    for x in (-1.25, -0.84, -0.41, 0, 0.41, 0.84, 1.25):
        for s in (-1, 1):
            z = 0.63 * s * (1 - (x / 1.92) ** 2) ** 0.5
            m.post((x, -2.64, z * 0.76), (x, -2.64, z * 1.06), 0.096, GOLD, sides=8)
    for x in (-1.31, -0.47):
        m.box((x, -2.19, 0), (0.64, 0.62, 0.79), "b0673d")
        m.box((x, -2.16, 0), (0.16, 0.58, 0.83), GOLD)
    hub = rig.bone("propeller", (-4.83, 0, 0), root)
    m.joint = hub
    for a in (0, pi * 0.667, pi * 1.333):
        m.post((-4.83, 0, 0), (-4.83, sin(a) * 1.19, cos(a) * 1.19), 0.045, FIRE, 0.128, 7)
    m.ellipsoid((-4.84, 0, 0), (0.26, 0.21, 0.21), GOLD, 10, 6)
    times = [i * 0.125 for i in range(97)]
    rig.channel("cruise", hub, "rotation", times, [(90 * i, 0, 0) for i in range(97)])
    rig.channel(
        "cruise",
        root,
        "translation",
        times,
        [(2.9 * sin(t * tau / 12), 0.53 * sin(t * tau / 6), 0.91 * cos(t * tau / 12)) for t in times],
    )
    rig.channel("cruise", root, "rotation", times, [(0, 6 * cos(t * tau / 12), 3 * sin(t * tau / 6)) for t in times])
    return m, rig


def gull():
    m, rig = SurfaceMesh("Gull"), Rig()
    root = rig.bone("body", (0, 0, 0))
    m.oval((0, 0, 0), (0.076, 0.069, 0.297), IVORY, 7, 4)
    m.oval((0, 0.041, -0.21), (0.073, 0.088, 0.124), IVORY, 8, 5)
    m.post((0, 0.02, -0.288), (0, 0.005, -0.44), 0.043, GOLD, 0, 6)
    times = [i / 24 for i in range(25)]
    for s in (-1, 1):
        joint = rig.bone("wingL" if s < 0 else "wingR", (s * 0.069, 0, 0), root)
        m.joint = joint
        m.beam((s * 0.037, 0.013, 0), (s * 0.412, 0.136, -0.083), 0.201, IVORY, 0.034, radial=(0, 1, 0))
        m.beam((s * 0.391, 0.135, -0.069), (s * 0.758, 0.075, 0.019), 0.152, "f6ead2", 0.035, radial=(0, 1, 0))
        m.beam((s * 0.727, 0.078, 0.017), (s * 0.941, 0.021, 0.121), 0.094, IRON, 0.029, radial=(0, 1, 0))
        rig.channel("soar", joint, "rotation", times, [(0, 0, s * (12 + 23 * sin(t * tau))) for t in times])
    return m, rig
