"""阿栎, the bell courier. Forward is -Z. Units are metres."""

from math import cos, sin, tau

from gltf import Rig, export
from mesh import ZERO, Mesh, mul, sub, unit

FUR, PAW, CHEEK, EAR = "e97837", "7b3d38", "fff0ce", "5a2f37"
COAT, INK, TRIM = "2b9698", "1c3a50", "54d6b3"
SCARF, EDGE, HAT = "ef4333", "ffa13e", "cd2b30"
BRASS, LIGHT, GOLD = "e8a047", "ffe48b", "f7b642"
LEATHER, DARK = "a54b2b", "5a3040"


def head(m, rig, torso):
    skull = rig.bone("Head", (0, 1.04, 0), torso)
    m.joint = skull
    m.oval((0, 1.265, 0), (0.4, 0.34, 0.345), FUR, 12, 8)
    for side in (-1, 1):
        # Polar cream cheek patches and a little tuft on either side.
        m.oval((0.18 * side, 1.186, -0.197), (0.193, 0.13, 0.132), CHEEK, 8, 5)
        m.post((0.31 * side, 1.2, -0.1), (0.467 * side, 1.237, -0.1), 0.095, CHEEK, 0)
        m.post((0.298 * side, 1.243, -0.07), (0.435 * side, 1.304, -0.09), 0.095, FUR, 0)
        m.oval((0.16 * side, 1.293, -0.306), (0.039, 0.061, 0.035), INK, 8, 6)
        m.oval((0.16 * side - 0.007, 1.317, -0.334), (0.015, 0.015, 0.014), CHEEK, 6, 3)
        m.oval((0.243 * side, 1.226, -0.316), (0.041, 0.023, 0.014), "ff977a", 6, 4)
        m.post((0.12 * side, 1.38, -0.298), (0.19 * side, 1.377, -0.277), 0.011, CHEEK)
    m.oval((0, 1.196, -0.317), (0.149, 0.104, 0.105), CHEEK, 9, 5)
    m.oval((0, 1.238, -0.416), (0.055, 0.038, 0.032), INK, 8, 5)
    for side in (-1, 1):
        m.beam((0, 1.176, -0.416), (0.048 * side, 1.186, -0.409), 0.009, DARK)

    # A lacquered red travelling cap, yellow piping and a crescent seal.
    m.lathe(
        (0, 1.385, 0),
        [
            (-0.015, 0.409),
            (0.006, 0.447, HAT),
            (0.027, 0.438, EDGE),
            (0.041, 0.376),
            (0.119, 0.302),
            (0.167, 0.189),
            (0.177, 0.082),
        ],
        SCARF,
        12,
        stretch=(1, 0.93),
    )
    m.post((0, 1.568, 0), (0, 1.61, 0), 0.063, BRASS, 0.041, 8)
    m.post((0, 1.466, -0.342), (0, 1.466, -0.378), 0.074, BRASS, 0.062, 10)
    m.oval((0, 1.466, -0.378), (0.032, 0.032, 0.022), COAT, 6, 4)
    m.lathe((0, 1.411, 0.003), [(0, 0.408), (0.045, 0.366)], HAT, 12, stretch=(1, 0.93))

    ears = []
    for side in (-1, 1):
        base = (0.22 * side, 1.435, 0.012)
        m.joint = rig.bone(f"Ear{side}", base, skull)
        ears.append(m.joint)
        tip = (0.344 * side, 1.846, 0.023)
        mid = (0.315 * side, 1.735, 0.017)
        m.post(base, mid, 0.142, FUR, 0.059, 6)
        m.post(mid, tip, 0.059, EAR, 0)
        m.face(
            [(0.197 * side, 1.532, -0.103), (0.324 * side, 1.532, -0.103), (0.307 * side, 1.703, -0.052)],
            "fa8066",
            reverse=side > 0,
        )
    # A wind-carved feather against the cap's silhouette.
    m.joint = skull
    m.post((0, 1.554, 0.02), (-0.242, 1.762, 0.208), 0.016, LIGHT, 0.006)
    m.oval((-0.139, 1.686, 0.139), (0.058, 0.167, 0.032), TRIM, 5, 4, direction=unit((-0.25, 0.208, 0.188)))
    return skull, ears


def pack(m):
    """Rolled map, little leather straps, clasp and compass visible to the player."""
    m.box((0, 0.761, 0.238), (0.4, 0.366, 0.184), DARK)
    m.box((0, 0.78, 0.268), (0.384, 0.319, 0.178), LEATHER)
    m.box((0, 0.826, 0.367), (0.39, 0.133, 0.036), "cb7240")
    for side in (-1, 1):
        x = 0.152 * side
        m.box((x, 0.754, 0.385), (0.041, 0.289, 0.03), DARK)
        m.box((x, 0.744, 0.405), (0.059, 0.061, 0.016), BRASS)
    m.post((-0.259, 0.966, 0.318), (0.259, 0.966, 0.318), 0.069, CHEEK, sides=9)
    for side in (-1, 1):
        m.post((side * 0.118, 0.966, 0.318), (side * 0.171, 0.966, 0.318), 0.073, LEATHER, sides=9)
        m.post((side * 0.258, 0.966, 0.318), (side * 0.268, 0.966, 0.318), 0.046, BRASS, sides=9)
    m.post((0, 0.767, 0.38), (0, 0.767, 0.412), 0.108, BRASS, 0.102, 10)
    m.post((0, 0.767, 0.412), (0, 0.767, 0.42), 0.074, COAT, sides=10)
    m.quad((0, 0.707, 0.423), (0.029, 0.768, 0.423), (0, 0.836, 0.423), (-0.029, 0.768, 0.423), LIGHT)


def body(m, rig, root):
    m.joint = torso = rig.bone("Coat", (0, 0.548, 0), root)
    m.lathe(
        (0, 0.55, 0),
        [
            (-0.124, 0.282),
            (-0.096, 0.311, INK),
            (-0.057, 0.303, TRIM),
            (0.033, 0.262),
            (0.227, 0.251),
            (0.333, 0.284),
            (0.408, 0.233),
            (0.447, 0.143),
        ],
        COAT,
        10,
        stretch=(1, 0.82),
    )
    m.lathe((0, 0.651, 0), [(0, 0.266), (0.067, 0.265)], DARK, 10, stretch=(1, 0.84))
    m.box((0, 0.678, -0.219), (0.12, 0.093, 0.028), BRASS)
    for side in (-1, 1):
        x = side * 0.145
        m.beam((x, 0.942, 0.131), (x, 0.918, -0.168), 0.049, LEATHER)
        m.beam((x, 0.916, -0.161), (x * 0.74, 0.711, -0.208), 0.049, LEATHER)
        m.box((x * 0.84, 0.797, -0.202), (0.057, 0.063, 0.035), BRASS)
    pack(m)
    m.lathe(
        (0, 0.922, 0),
        [(0.0, 0.25), (0.047, 0.311, HAT), (0.102, 0.315), (0.124, 0.289, EDGE), (0.168, 0.247)],
        SCARF,
        10,
        stretch=(1, 0.9),
    )
    m.oval((0.253, 1.017, 0.121), (0.114, 0.096, 0.096), HAT, 7, 4)
    m.post((0.032, 1.002, -0.251), (0.032, 0.891, -0.291), 0.043, BRASS, 0.06, 8)
    m.oval((0.032, 0.887, -0.291), (0.021, 0.031, 0.021), LIGHT, 5, 3)

    ribbons = []
    for i in range(2):
        base, mid, end = (
            (0.25, 1.019, 0.138),
            (0.497, 0.952 - i * 0.071, 0.344),
            (0.822, 0.977 - i * 0.164, 0.55 + i * 0.112),
        )
        m.joint = rig.bone(f"Scarf{i}", base, torso)
        ribbons.append(m.joint)
        m.beam(base, mid, 0.134, SCARF if i == 0 else HAT, 0.026, radial=(1, 0, -1))
        m.beam(mid, end, 0.131, SCARF if i == 0 else HAT, 0.026, radial=(1, 0, -1))
        delta = mul(unit(sub(end, mid)), 0.044)
        m.beam(sub(end, mul(delta, 2)), sub(end, delta), 0.135, EDGE, 0.029, radial=(1, 0, -1))
    return torso, ribbons


def limbs(m, rig, root, torso):
    thighs, calves, arms = [], [], []
    for side in (-1, 1):
        x = 0.115 * side
        m.joint = rig.bone(f"Thigh{side}", (x, 0.531, 0), root)
        thighs.append(m.joint)
        m.post((x, 0.226, -0.024), (x, 0.55, 0), 0.068, INK, 0.105, 8)
        m.joint = rig.bone(f"Knee{side}", (x, 0.241, -0.025), m.joint)
        calves.append(m.joint)
        m.post((x, 0.091, -0.004), (x, 0.243, -0.023), 0.069, DARK, 0.078, 7)
        m.post((x, 0.192, -0.017), (x, 0.235, -0.023), 0.093, LEATHER, 0.101, 8)
        m.oval((x, 0.08, -0.038), (0.096, 0.079, 0.156), LEATHER, 8, 4)
        m.lathe((x, 0.042, -0.043), [(-0.03, 0.089), (0.008, 0.099)], INK, 8, stretch=(1, 1.58))
        base = (side * 0.249, 0.878, 0)
        end = (side * 0.349, 0.623, -0.048)
        m.joint = rig.bone(f"Arm{side}", base, torso)
        arms.append(m.joint)
        m.post(base, end, 0.097, COAT, 0.117, 7)
        m.oval(base, (0.097, 0.104, 0.097), COAT, 7, 3)
        m.post(end, (side * 0.339, 0.66, -0.04), 0.119, TRIM, 0.119, 7)
        m.oval((side * 0.361, 0.564, -0.069), (0.069, 0.092, 0.08), PAW, 7, 4)
    return thighs, calves, arms


def tail(m, rig, root):
    m.joint = joint = rig.bone("Brush", (0, 0.501, 0.141), root)
    p0, p1, p2, p3, p4 = (
        (0, 0.476, 0.144),
        (-0.113, 0.334, 0.49),
        (-0.234, 0.345, 0.698),
        (-0.354, 0.481, 0.868),
        (-0.478, 0.713, 0.957),
    )
    a = m.ring(p0, 0.067, 9, direction=sub(p1, p0))
    b = m.ring(p1, 0.138, 9, direction=sub(p2, p0))
    c = m.ring(p2, 0.169, 9, direction=sub(p3, p1))
    d = m.ring(p3, 0.143, 9, direction=sub(p4, p2))
    e = m.ring(p4, 0, 9, direction=sub(p4, p3))
    m.join(a, b, FUR)
    m.join(b, c, FUR)
    tip = rig.bone("BrushTip", p2, joint)
    m.joint = tip
    # The lower rim of the tip stays bound to the parent to keep the seam closed.
    part = m.parts[m.mat]
    rim_start = len(part.position)
    m.join(c, d, FUR)
    for i in range(rim_start, len(part.position), 4):
        part.joints[i] = part.joints[i + 3] = joint
    m.join(d, e, CHEEK)
    return joint, tip


def animate(rig, root, torso, skull, ears, arms, thighs, calves, ribbons, brush):
    """Keyframe the whole silhouette, including offset motion on ears and scarf."""
    phases = [i * tau / 16 for i in range(17)]

    def rotate(joint, fn):
        rig.channel(name, joint, "rotation", times, [fn(a) for a in phases])

    for name, duration in (("idle", 3.4), ("run", 0.61), ("chime", 1.12), ("celebrate", 1.7)):
        times = [duration * i / 16 for i in range(17)]
        running = name == "run"
        chime = name in ("chime", "celebrate")
        leap = 0.31 if name == "celebrate" else 0.141

        def jump(a):
            return max(0, -cos(a)) ** 1.6

        def height(a):
            if running:
                return 0.025 - 0.046 * cos(2 * a)
            return leap * jump(a) if chime else 0

        rig.channel(name, root, "translation", times, [(0, height(a), 0) for a in phases])
        rig.channel(name, torso, "translation", times, [(0, 0.016 * sin(a), 0) for a in phases])
        rotate(torso, lambda a: (-12 if running else 1.6 * cos(a), (11 if running else 3) * sin(a), 2 * cos(a)))
        rotate(
            skull,
            lambda a: (
                (8 if running else 0) + (10 * jump(a) if chime else 3 * sin(a - 0.5)),
                (-11 if running else 8) * sin(a),
                3 * sin(a),
            ),
        )
        for i, s in enumerate((-1, 1)):
            rotate(ears[i], lambda a: (7 * cos(a * 2 - s * 0.7), 0, s * (4 + 5 * sin(a - s * 0.7))))
            rotate(
                arms[i],
                lambda a: (
                    (46 * s * sin(a) + 8) if running else 5 * s * sin(a),
                    0,
                    s * (8 + 109 * jump(a) if chime else 5 + 3 * sin(a)),
                ),
            )
            rotate(
                thighs[i], lambda a: ((43 * s * sin(a) + 14) if running else 33 * jump(a) if chime else 0, 0, 0)
            )
            rotate(
                calves[i],
                lambda a: ((-18 - 41 * max(0, -s * cos(a))) if running else -27 * jump(a) if chime else 0, 0, 0),
            )
            rotate(
                ribbons[i],
                lambda a: (
                    (-5 if running else 19) + 11 * cos(2 * a - i * 0.72),
                    (-32 if running else 4) + 7 * sin(a - i * 0.56),
                    5 * sin(a),
                ),
            )
        rotate(brush[0], lambda a: (7 * sin(2 * a), (17 if running else 24) * sin(a), 0))
        rotate(brush[1], lambda a: (-11 + 10 * sin(a - 0.71), 12 * sin(a - 0.92), 0))

    name = "glide"
    times = [1.44 * i / 16 for i in range(17)]
    rotate(torso, lambda a: (-24 + 4 * sin(a), 0, 3 * cos(a)))
    rotate(skull, lambda a: (19 - 3 * sin(a - 0.48), 4 * cos(a), 0))
    for i, s in enumerate((-1, 1)):
        rotate(arms[i], lambda a: (0, 8 * s, s * (76 + 5 * cos(a))))
        rotate(thighs[i], lambda a: (-18 + s * 11 * sin(a), 0, 5 * s))
        rotate(calves[i], lambda a: (-33 + s * 14 * cos(a), 0, 0))
        rotate(ears[i], lambda a: (13 + 6 * sin(2 * a - i), 0, 3 * s))
        rotate(ribbons[i], lambda a: (23 + 8 * cos(2 * a - i * 0.54), -29 + 7 * sin(a - i * 0.56), 0))
    rotate(brush[0], lambda a: (7 * sin(a), 17 * sin(a - 0.48), 0))
    rotate(brush[1], lambda a: (-11 + 10 * sin(a - 0.71), 12 * sin(a - 0.92), 0))


def make():
    rig, mesh = Rig(), Mesh("courier")
    root = rig.bone("Root", ZERO)
    torso, ribbons = body(mesh, rig, root)
    skull, ears = head(mesh, rig, torso)
    thighs, calves, arms = limbs(mesh, rig, root, torso)
    brush = tail(mesh, rig, root)
    animate(rig, root, torso, skull, ears, arms, thighs, calves, ribbons, brush)
    export(mesh, rig=rig)


if __name__ == "__main__":
    make()
