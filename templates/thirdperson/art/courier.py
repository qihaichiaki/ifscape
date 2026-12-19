"""The courier faces local -Z. Build the moving parts around model-space pivots."""

from math import acos, atan2, cos, degrees, hypot, pi, sin, tau

from toolchain.assets import Rig, SurfaceMesh


MILK, TEAL, INK, GOLD, RED = "fff1ce", "19898a", "183548", "f5ae42", "ed5036"


def courier():
    m, r = SurfaceMesh("Courier"), Rig()
    joints = {}

    def bone(name, pivot, parent=None):
        joints[name] = m.joint = r.bone(name, pivot, joints.get(parent))
        m.mat = "clay"

    # A rounded coat, brass belt and a working satchel. The envelope is
    # visible from the chase camera, the eyes from the arrival camera.
    bone("pelvis", (0, 0, 0))
    m.ellipsoid((0, 0.655, 0), (0.215, 0.128, 0.195), INK)
    bone("coat", (0, 0.64, 0), "pelvis")
    m.lathe(
        (0, 0.64, 0), [(0, 0.24), (0.04, 0.285), (0.29, 0.25), (0.37, 0.235), (0.43, 0.17)], TEAL, 16, stretch=(1, 0.9)
    )
    m.mat = "brass"
    m.lathe((0, 0.65, 0), [(0, 0.257), (0.038, 0.293)], GOLD, 16, stretch=(1, 0.9))
    m.post((0, 0.95, 0), (0, 1.23, 0), 0.112, INK, sides=12)
    # Satchel strap, a little post horn pin and double rows of buttons.
    m.beam((-0.2, 0.701, -0.169), (0.157, 1.057, -0.143), 0.069, "864930", 0.044)
    m.beam((-0.122, 0.785, -0.24), (0.078, 0.987, -0.212), 0.073, "ad6535", 0.046)
    m.beam((-0.155, 0.741, -0.19), (-0.102, 0.807, -0.229), 0.068, "ad6535", 0.045)
    m.beam((0.061, 0.973, -0.213), (0.157, 1.057, -0.145), 0.068, "ad6535", 0.041)
    for y, z in ((0.764, -0.219), (0.855, -0.213), (0.946, -0.207)):
        m.post((0.114, y, z + 0.024), (0.114, y, z - 0.017), 0.02, GOLD, sides=9)
    m.post((-0.116, 0.97, -0.18), (-0.116, 0.97, -0.215), 0.046, GOLD, sides=9)
    m.hoop((-0.116, 0.97, -0.217), (0, 0, 1), 0.032, 0.006, MILK, 11, 4)
    m.box((0, 0.862, 0.226), (0.425, 0.385, 0.22), "994435")
    m.box((0, 0.997, 0.231), (0.444, 0.128, 0.238), "cf6b3a")
    for s in (-1, 1):
        m.box((s * 0.169, 0.868, 0.343), (0.041, 0.341, 0.025), INK)
        m.box((s * 0.169, 0.844, 0.362), (0.057, 0.065, 0.018), GOLD)
    m.mat = "clay"
    m.box((0, 0.877, 0.344), (0.256, 0.173, 0.024), MILK)
    for s in (-1, 1):
        m.beam((s * 0.127, 0.958, 0.359), (0, 0.87, 0.359), 0.012, "b47b5c", 0.009)
    m.post((0, 0.87, 0.353), (0, 0.87, 0.372), 0.033, RED, sides=12)
    m.mat = "lamp"
    m.box((0, 0.713, 0.343), (0.127, 0.02, 0.015), "dafbff")

    bone("helmet", (0, 1.17, 0), "coat")
    m.ellipsoid((0, 1.408, 0), (0.366, 0.329, 0.354), MILK, 24, 14)
    m.mat = "glass"
    m.ellipsoid((0, 1.407, -0.19), (0.339, 0.233, 0.225), "122b3d", 24, 14)
    m.mat = "brass"
    m.lathe((0, 1.614, 0), [(0, 0.305), (0.019, 0.31), (0.046, 0.272)], GOLD, 22)
    m.ellipsoid((0, 1.634, -0.015), (0.296, 0.13, 0.305), TEAL, 20, 8)
    m.post((0, 1.633, -0.292), (0, 1.633, -0.338), 0.073, GOLD, sides=10)
    m.post((0, 1.633, -0.334), (0, 1.633, -0.342), 0.054, INK, sides=10)
    for s in (-1, 1):
        m.beam((s * 0.039, 1.646, -0.347), (0, 1.617, -0.347), 0.019, MILK, 0.012)
        m.beam((s * 0.069, 1.632, -0.31), (s * 0.137, 1.661, -0.293), 0.021, GOLD, 0.028)
    for side in (-1, 1):
        m.lathe(
            (side * 0.313, 1.397, 0),
            [(0, 0.149), (0.056, 0.149), (0.088, 0.121, MILK), (0.099, 0.088, INK)],
            GOLD,
            16,
            direction=(side, 0, 0),
        )
        m.mat = "lamp"
        m.post((side * 0.408, 1.397, 0), (side * 0.419, 1.397, 0), 0.061, "d8ffed", sides=12)
        m.mat = "clay"
        for i in range(2):
            m.beam(
                (side * 0.37, 1.438 - i * 0.052, 0.075),
                (side * (0.5 - i * 0.025), 1.638 - i * 0.102, 0.29),
                0.07,
                MILK,
                0.04,
                radial=(1, 0, 0),
            )
        m.mat = "brass"
    bone("eyes", (0, 1.412, -0.402), "helmet")
    m.mat = "lamp"
    for side in (-1, 1):
        m.ellipsoid((side * 0.109, 1.412, -0.398), (0.031, 0.06, 0.022), "9efdf2", 10, 6)
    bone("antenna", (0, 1.7, 0.043), "helmet")
    m.post((0, 1.723, 0.05), (0, 1.889, 0.129), 0.014, INK, sides=7)
    m.mat = "sun"
    m.ellipsoid((0, 1.9, 0.134), (0.044, 0.044, 0.044), GOLD, 10, 6)
    bone("scarf", (0, 1.085, 0.144), "coat")
    m.ellipsoid((0, 1.112, 0.005), (0.269, 0.087, 0.269), RED)
    m.beam((-0.111, 1.107, 0.139), (-0.166, 1.105, 0.489), 0.135, RED, 0.04, radial=(0, 1, 0))
    bone("ribbon", (-0.166, 1.105, 0.48), "scarf")
    m.beam((-0.166, 1.105, 0.47), (-0.205, 1.102, 0.775), 0.138, RED, 0.036, radial=(0, 1, 0))
    m.box((-0.196, 1.104, 0.713), (0.139, 0.041, 0.029), GOLD)

    for side, suffix in ((-1, "L"), (1, "R")):
        x = side * 0.148
        bone("thigh" + suffix, (x, 0.665, 0), "pelvis")
        m.post((x, 0.665, 0), (x, 0.395, 0), 0.076, INK, sides=10)
        m.ellipsoid((x, 0.414, 0), (0.088, 0.109, 0.093), TEAL, 12, 7)
        bone("shin" + suffix, (x, 0.395, 0), "thigh" + suffix)
        m.post((x, 0.395, 0), (x, 0.14, 0), 0.06, GOLD, sides=9)
        m.lathe((x, 0.14, 0), [(0.035, 0.081), (0.122, 0.099), (0.178, 0.084)], MILK, 12)
        bone("boot" + suffix, (x, 0.14, 0), "shin" + suffix)
        m.ellipsoid((x, 0.126, -0.046), (0.122, 0.12, 0.173), INK)
        m.lathe((x, 0.006, -0.051), [(0, 0.102), (0.04, 0.122), (0.064, 0.117, GOLD)], "101f35", 12, stretch=(1, 1.41))
        x = side * 0.266
        bone("arm" + suffix, (x, 0.975, 0), "coat")
        m.ellipsoid((x, 0.97, 0), (0.117, 0.123, 0.123), TEAL, 14, 8)
        m.post((x, 0.97, 0), (x, 0.754, 0), 0.074, INK, sides=10)
        bone("mitt" + suffix, (x, 0.756, 0), "arm" + suffix)
        m.lathe((x, 0.751, 0), [(-0.164, 0.079), (-0.139, 0.099, GOLD), (-0.061, 0.104), (0.024, 0.066)], MILK, 12)
        m.ellipsoid((x, 0.546, 0), (0.093, 0.101, 0.098), INK, 12, 8)
        m.ellipsoid((x, 0.56, -0.082), (0.043, 0.059, 0.05), "32556b", 9, 5)
    animate(r, joints)
    return m, r


def leg(y, z):
    """Two-link sagittal IK from ankle position, with the knee pointing forward."""
    a, b = 0.27, 0.255
    distance = max(abs(a - b), min(a + b, hypot(y, z)))
    knee = -acos(max(-1, min(1, (distance * distance - a * a - b * b) / (2 * a * b))))
    hip = atan2(-z, y) + atan2(-b * sin(knee), a + b * cos(knee))
    return degrees(hip), degrees(knee)


def animate(rig, joints):
    # Keys are local rotations. Pelvis translation is relative to the bind pose.
    for clip, seconds, count in (
        ("idle", 3.2, 36),
        ("run", 0.38, 24),
        ("jump", 0.31, 10),
        ("fall", 0.42, 12),
        ("land", 0.18, 8),
        ("wave", 1.8, 24),
    ):
        times = [i * seconds / count for i in range(count + 1)]
        tracks = {}
        for i in range(count + 1):
            t = i / count
            beat = sin(tau * t)
            running, flying = clip == "run", clip in ("jump", "fall")
            wave = clip == "wave"
            bob = -0.023 + 0.009 * beat
            if running:
                bob = -0.069 - 0.035 * cos(2 * tau * (t - 0.12))
            elif flying:
                bob = 0
            elif clip == "land":
                bob -= 0.127 * sin(pi * t)

            def key(name, xyz, path="rotation"):
                tracks.setdefault((joints[name], path), []).append(xyz)

            key("pelvis", (0, bob, 0), "translation")
            lean = -12 if running else -5 if flying else 45 * bob
            key("coat", (lean, 8 * beat if running else 0, 2 * beat))
            key("helmet", (-lean * 0.7, 9 * beat if not running else 0, -5 if wave else 0))
            key("eyes", (1, 0.08 if clip == "idle" and i == 27 or wave and i == 16 else 1, 1), "scale")
            key("antenna", (6 * beat - 6, 0, 9 * cos(tau * t)))
            key("scarf", (5 + 5 * beat if running else 10 + 4 * beat, -5 + 9 * beat, 0))
            key("ribbon", (13 + 9 * cos(tau * t), 7 * beat, 0))
            for side, suffix in ((-1, "L"), (1, "R")):
                phase = (t + (0.5 if side == 1 else 0)) % 1
                ankle, z = 0.14, 0
                if running:
                    # One foot plants while the body travels over it. Lift
                    # the other through the return arc to clear the pavement.
                    if phase < 0.24:
                        z = -0.245 + 0.49 * phase / 0.24
                    else:
                        u = (phase - 0.24) / 0.76
                        z = 0.245 * cos(pi * u)
                        ankle += 0.205 * sin(pi * u) ** 1.6
                elif flying:
                    z = side * 0.21
                    ankle += (0.22 if side == -1 else 0.1) * (1 if clip == "jump" else 1 - 0.7 * t)
                hip, knee = leg(0.665 + bob - ankle, z)
                key("thigh" + suffix, (hip, 0, 0))
                key("shin" + suffix, (knee, 0, 0))
                key("boot" + suffix, (-hip - knee - 15 * max(0, z * 4), 0, 0))
                swing = 38 * z / 0.245 if running else 0
                spread = 68 if flying else 13
                if wave and side == 1:
                    spread = 141 + 21 * sin(tau * 3 * t)
                key("arm" + suffix, (swing - 16, 0, side * spread))
                key("mitt" + suffix, (46 if running else 20, 0, 0))
        for (joint, path), samples in tracks.items():
            rig.channel(clip, joint, path, times, samples)
