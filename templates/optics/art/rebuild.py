"""Generate the optics template's meshes, coatings and scene into a new directory."""

import argparse
from math import cos, sin, tau
from pathlib import Path
import sys


def build(root, engine):
    sys.path[:0] = [str(engine), str(engine / ".local" / "tools" / "python")]

    import numpy as np
    from toolchain.assets import SurfaceMesh, BinaryScene, Tile
    from toolchain.assets.texture import blend, smooth, png
    from toolchain.projects.project import write_json

    studio = engine / "toolchain" / "inspection" / "swatches" / "studio.ibl"
    root.mkdir(parents=True, exist_ok=False)
    assets = root / "assets"
    (assets / "coatings").mkdir(parents=True)
    (assets / "softbox.ibl").write_bytes(studio.read_bytes())
    entities = []
    coatings = {"glass": "Jade", "white": "Quartz", "blue": "Cobalt", "honey": "Amber", "ruby": "Garnet"}

    def place(name, pos, mesh, materials, **kw):
        path = "assets/" + mesh.name + ".glb"
        (root / path).write_bytes(BinaryScene(mesh, materials=materials).bytes())
        bindings = {}
        for slot in mesh.parts:
            if slot in coatings:
                source = "assets/coatings/" + coatings[slot] + ".material.json"
                write_json(root / source, materials[slot])
                bindings[slot] = dict(source=source)
        if bindings:
            kw["materials"] = bindings
        entities.append(dict(id=name, position=pos, mesh=dict(model=path, **kw)))

    def lathe(name, profile, mat="glass", seg=144):
        mesh = SurfaceMesh(name)
        mesh.mat = mat
        mesh.revolve([0, 0, 0], profile, "ffffff", sides=seg)
        return mesh

    def round_shape(profile, iterations=2):
        points = np.array(profile)
        for _ in range(iterations):
            start = points[:-1]
            diff = np.diff(points, axis=0)
            points = np.vstack(
                [points[:1], np.stack([start + diff * 0.25, start + diff * 0.75], axis=1).reshape(-1, 2), points[-1:]]
            )
        return points

    glass = dict(
        refraction=1,
        thickness=0.092,
        ior=1.52,
        roughness=0.062,
        attenuationColor=[0.028, 0.69, 0.79],
        attenuationDistance=0.31,
    )
    gold = dict(metallic=1, factor=[0.87, 0.524, 0.222, 1], roughness=0.19, anisotropy=0.39)
    ceramic = dict(metallic=0.09, factor=[0.91, 0.85, 0.77, 1], roughness=0.32, clearcoat=0.98, clearcoatRoughness=0.12)
    aqua = dict(factor=[0.006, 0.053, 0.066, 1], metallic=0.18, roughness=0.21, clearcoat=0.79, clearcoatRoughness=0.18)
    honey = dict(glass, attenuationColor=[0.933, 0.24, 0.032], attenuationDistance=0.233)
    crystal = dict(glass, attenuationColor=[0.51, 0.78, 0.82], attenuationDistance=0.292)
    cobalt = dict(glass, attenuationColor=[0.026, 0.16, 0.76], attenuationDistance=0.33)
    onyx = dict(metallic=0.42, factor=[0.012, 0.014, 0.018, 1], roughness=0.34)
    std = {
        "glass": glass,
        "gold": gold,
        "aqua": aqua,
        "cream": ceramic,
        "black": onyx,
        "honey": honey,
        "white": crystal,
        "blue": cobalt,
    }

    def shell(name, profile, mat="glass", seg=144):
        return lathe(name, round_shape(profile), mat, seg)

    def turn(mesh, mat, section, n=128, *, stretch=(1, 1), crease=65):
        mesh.mat = mat
        mesh.revolve([0, 0, 0], section, "ffffff", n, stretch=stretch, crease=crease)

    def fillet(mesh, mat, y1, y2, r, b=0.004, n=96):
        turn(mesh, mat, round_shape([(y1, 0), (y1, r - b), (y1 + b, r), (y2 - b, r), (y2, r - b), (y2, 0)], 1), n)

    def band(mesh, mat, y, h, r, w=0.008):
        section = [(y, r), (y, r + w), (y + h, r + w), (y + h, r), (y, r)]
        turn(mesh, mat, section, 128)

    def globe(name, r, pos, mat):
        mesh = SurfaceMesh(name)
        mesh.mat = mat
        phi = np.linspace(-tau / 4, tau / 4, 81)
        radii = r * np.cos(phi)
        radii[[0, -1]] = 0
        turn(mesh, mat, np.stack([r * np.sin(phi), radii], -1), 144)
        place(name, pos, mesh, std)

    std["brass"] = {key: value for key, value in gold.items() if key != "anisotropy"}

    jade = shell(
        "Jade",
        [
            (0, 0),
            (0, 0.424),
            (0.012, 0.442),
            (0.045, 0.458),
            (0.088, 0.46),
            (0.116, 0.468),
            (0.158, 0.47),
            (1.14, 0.47),
            (1.217, 0.451),
            (1.269, 0.4),
            (1.36, 0.16),
            (1.41, 0.14),
            (1.44, 0.148),
            (1.46, 0.155),
            (1.516, 0.155),
            (1.52, 0.116),
            (1.42, 0.101),
            (1.34, 0.12),
            (1.216, 0.389),
            (1.166, 0.416),
            (1.12, 0.42),
            (0.23, 0.417),
            (0.178, 0.407),
            (0.159, 0.345),
            (0.148, 0),
        ],
    )
    for y in (0.106, 0.134, 1.138, 1.163):
        band(jade, "gold", y, 0.009, 0.455, 0.02)
    turn(
        jade,
        "gold",
        round_shape(
            [
                (1.404, 0.145),
                (1.412, 0.167),
                (1.423, 0.167),
                (1.431, 0.159),
                (1.47, 0.159),
                (1.475, 0.166),
                (1.491, 0.166),
                (1.494, 0.145),
                (1.404, 0.145),
            ],
            1,
        ),
    )
    fillet(jade, "gold", 1.512, 1.553, 0.186, 0.01)
    fillet(jade, "aqua", 1.55, 1.642, 0.178)
    fillet(jade, "gold", 1.636, 1.651, 0.184)
    cap = [(1.648, 0), (1.654, 0.128), (1.713, 0.174), (1.801, 0.13), (1.85, 0)]
    turn(jade, "white", cap, 18, crease=2)
    # A set of enamel stops turns the two brass bands into a measuring scale.
    jade.mat = "aqua"
    for tick in range(84):
        a = tick * tau / 84
        x, z = 0.472 * cos(a), 0.472 * sin(a)
        jade.post((x, 1.148, z), (x, 1.16 if tick % 7 == 0 else 1.153, z), 0.0025, "ffffff", sides=6)
    place("Jade", [-0.291, 0.123, -0.116], jade, std)

    amber = shell(
        "Amber",
        [
            (0, 0),
            (0, 0.322),
            (0.018, 0.34),
            (0.073, 0.358),
            (0.112, 0.349),
            (0.155, 0.369),
            (0.23, 0.404),
            (0.371, 0.44),
            (0.53, 0.437),
            (0.67, 0.397),
            (0.78, 0.30),
            (0.882, 0.14),
            (0.931, 0.118),
            (1.105, 0.119),
            (1.113, 0.103),
            (0.926, 0.087),
            (0.86, 0.11),
            (0.759, 0.268),
            (0.64, 0.362),
            (0.521, 0.396),
            (0.39, 0.399),
            (0.265, 0.373),
            (0.19, 0.323),
            (0.131, 0.26),
            (0.12, 0.12),
            (0.142, 0),
        ],
        "honey",
    )
    band(amber, "gold", 0.064, 0.018, 0.341, 0.02)
    band(amber, "gold", 0.093, 0.008, 0.34, 0.018)
    fillet(amber, "gold", 0.952, 1.163, 0.138, 0.013)
    for k in range(42):
        a = k * tau / 42
        amber.mat = "brass"
        amber.post(
            [0.138 * cos(a), 0.971, 0.138 * sin(a)], [0.138 * cos(a), 1.14, 0.138 * sin(a)], 0.005, "ffffff", sides=7
        )
    fillet(amber, "gold", 1.16, 1.189, 0.157, 0.008)
    turn(
        amber,
        "black",
        round_shape([(1.185, 0), (1.186, 0.157), (1.195, 0.164), (1.226, 0.164), (1.246, 0.142), (1.249, 0)]),
    )
    ruby = dict(glass, ior=1.36, attenuationColor=[0.877, 0.176, 0.019], attenuationDistance=0.568)
    std["ruby"] = ruby
    turn(
        amber,
        "ruby",
        round_shape(
            [
                (0.151, 0),
                (0.136, 0.135),
                (0.139, 0.253),
                (0.203, 0.315),
                (0.276, 0.366),
                (0.391, 0.391),
                (0.492, 0.388),
                (0.51, 0.388),
                (0.502, 0.381),
                (0.501, 0),
            ]
        ),
        160,
    )
    place("Amber", [0.766, 0.057, 0.305], amber, std)
    globe("Cobalt", 0.284, [-1.118, 0.284, 0.523], "blue")
    globe("Pearl", 0.161, [-0.412, 0.161, 0.809], "cream")
    globe("Ochre", 0.135, [0.126, 0.135, 0.811], "honey")

    plinth = SurfaceMesh("Bases")
    fillet(plinth, "aqua", 0, 0.125, 0.839, 0.02, 144)
    band(plinth, "gold", 0.058, 0.014, 0.83, 0.012)
    place("Bases", [-0.36, 0, -0.243], plinth, std)
    pedestal = SurfaceMesh("Plate")
    fillet(pedestal, "black", 0, 0.06, 0.549, 0.009, 128)
    band(pedestal, "gold", 0.031, 0.018, 0.541, 0.013)
    place("Plate", [0.766, 0, 0.305], pedestal, std)
    for j, (x, y, z, r) in enumerate([(-0.904, 0.003, 0.559, 0.541), (0.716, 0.002, 0.255, 0.693)]):
        m = SurfaceMesh("Circle" + str(j))
        band(m, "gold", y, 0.003, r, 0.007)
        place(m.name, [x, 0, z], m, std)

    # Turned brass seats touch the glass at the latitude of the support.
    for name, x, z, radius, rise in [
        ("SapphireRest", -1.118, 0.523, 0.284, 0.028),
        ("PearlRest", -0.412, 0.809, 0.161, 0.014),
        ("TopazRest", 0.126, 0.811, 0.135, 0.014),
    ]:
        mount = SurfaceMesh(name)
        rim = (2 * radius * rise - rise**2) ** 0.5
        turn(
            mount,
            "gold",
            [
                (0, rim * 0.96),
                (0, rim * 1.19),
                (0.003, rim * 1.21),
                (0.006, rim * 1.21),
                (0.008, rim * 1.1),
                (rise - 0.004, rim * 1.02),
                (rise - 0.002, rim * 1.04),
                (rise, rim),
                (rise - 0.005, rim * 0.96),
                (0, rim * 0.96),
            ],
            96,
        )
        place(name, [x, 0, z], mount, std)

    stone = Tile(512, span=2.9, seed=55)
    warp = stone.noise((3, 5), 3, octaves=5)
    rough = stone.noise(98, 6, octaves=2)
    vein = stone.noise((6, 8), 9, offset=(warp * 0.3 + rough * 0.01, warp * 0.18), octaves=4)
    rock = blend("85796f", "e8dfd0", 0.69 + warp * 0.24 + vein * 0.19)
    rock = blend(rock, "796d62", 0.57 * smooth(0.046, 0, abs(vein - 0.22)))
    rock = blend(rock, "f6ebdf", 0.52 * smooth(0.022, 0, abs(vein + 0.16)))
    slab = stone.material(rock, height=rough * 0.00061 + vein * 0.0015, roughness=0.28 + rough * 0.12 + vein * 0.18)
    floor = SurfaceMesh("Travertine")
    floor.mat = "stone"
    floor.box((0, -0.057, 0), (23, 0.114, 21), "ffffff")
    floor.box_uv("stone", 2.9)
    place("Travertine", [0, 0, 0], floor, dict(stone=slab))

    background = SurfaceMesh("Golden")
    background.mat = "chalk"
    background.box([0, 2, -2.83], [24, 8, 0.06], "ffffff")
    background.mat = "brass"
    background.hoop([-0.185, 1.096, -2.24], [0, 0, 1], 1.307, 0.018, "ffffff", 160, 12)
    background.hoop([-0.185, 1.096, -2.24], [0, 0, 1], 1.338, 0.005, "ffffff", 160, 6)
    for tick in range(96):
        a = tick * tau / 96
        radius = 1.238 if tick % 8 == 0 else 1.272
        outer = 1.337
        background.post(
            [-0.185 + radius * cos(a), 1.096 + radius * sin(a), -2.24],
            [-0.185 + outer * cos(a), 1.096 + outer * sin(a), -2.24],
            0.009 if tick % 8 == 0 else 0.004,
            "ffffff",
            sides=6,
        )
    background.mat = "curtain"
    for k in range(76):
        x = -0.67 + 0.098 * k
        background.post([x, -0.2, -2.435], [x, 4, -2.435], 0.061, "ffffff", sides=24)
    ch = stone.material(
        blend("201a1c", "c18e66", 0.58 + rough * 0.06 + warp * 0.16), height=rough * 0.00063, roughness=0.97
    )
    background.box_uv("chalk", 3)
    place(
        "Golden",
        [0, 0, 0],
        background,
        dict(std, chalk=ch, curtain=dict(metallic=0.12, factor=[0.006, 0.08, 0.106, 1], roughness=0.61)),
    )

    # Narrow softboxes to draw long highlights on curved glass.
    for k, (x, y, z, sx, sy, sz, L) in enumerate(
        [
            (-3.15, 1.9, 0.86, 0.039, 3.74, 0.435, (6.9, 6.31, 5.02)),
            (-3.15, 1.9, 1.29, 0.039, 3.74, 0.251, (5.8, 5.6, 5.1)),
            (3.32, 2.0, 0.549, 0.012, 3.36, 0.361, (3.3, 5.67, 6.84)),
            (0.211, 4.13, -0.879, 3.43, 0.022, 0.51, (5.7, 5.96, 6.1)),
        ]
    ):
        m = SurfaceMesh(f"Strip{k}")
        m.mat = "panel"
        m.box([0, 0, 0], (sx, sy, sz), "ffffff")
        place(m.name, [x, y, z], m, dict(panel=dict(factor=[0, 0, 0, 1], emissive=L, unlit=True)), castShadow=False)
    entities.append(
        dict(id="wash", position=[-0.744, 1.438, -1.5], light=dict(range=2.2, color="#feb074", intensity=5.68))
    )
    entities.append(
        dict(
            id="bounce",
            position=[1.323, 0.721, 1.618],
            light=dict(range=2.589, color="#98c9ff", intensity=1.383, sourceRadius=0.232),
        )
    )

    # Three independently balanced rings share the pivot of the armillary.
    pivot = [-0.291, 0.838, -0.116]
    center = np.zeros(3)
    unit = np.array([0.0, 1.0, 0.0])
    std["opal"] = dict(roughness=0.34, emissive=[2.43, 1.47, 0.336], factor=[1, 0.78, 0.524, 1])

    def dial(angle, roll):
        ry = np.array([[cos(angle), 0, sin(angle)], [0, 1, 0], [-sin(angle), 0, cos(angle)]])
        rz = np.array([[cos(roll), -sin(roll), 0], [sin(roll), cos(roll), 0], [0, 0, 1]])
        return (rz @ ry).T

    def orbit(name, r, angle, roll, planet, at, bead, glints=False):
        halo = SurfaceMesh(name)
        x, y, n = dial(angle, roll)

        def pt(a, dist=1):
            return r * dist * (cos(a) * x + sin(a) * y)

        halo.mat = "brass"
        halo.hoop(center, n, r, 0.0047, "ffffff", 128, 8)
        if glints:
            halo.hoop(center, n, r * 0.923, 0.0031, "ffffff", 128, 8)
            for i in range(72):
                a = i * tau / 72
                halo.post(pt(a, 0.91), pt(a, 1.087 if i % 6 == 0 else 0.99), 0.00225, "ffffff", sides=6)
        halo.mat = planet
        halo.ellipsoid(pt(at), (bead,) * 3, "ffffff", sides=32, layers=20)
        halo.mat = "brass"
        halo.hoop(pt(at), n, bead * 1.25, 0.0019, "ffffff", 36, 6)
        place(name, pivot, halo, std)

    orbit("Meridian", 0.318, 0.72, -0.56, "cream", 0.43, 0.031, True)
    orbit("Ecliptic", 0.208, -0.87, 0.19, "opal", 3.25, 0.014)
    orbit("Equator", 0.257, 1.1, 1.52, "aqua", 2.53, 0.026)
    halo = SurfaceMesh("Axis")
    halo.mat = "brass"
    halo.post(-unit * 0.58, unit * 0.83, 0.0065, "ffffff", sides=16)
    for sign in (1, -1):
        for r, h in ((0.072, 0.418), (0.031, 0.344), (0.042, 0.159), (0.066, 0.115)):
            halo.ellipsoid(h * sign * unit, (r, r * 0.55, r), "ffffff", sides=32, layers=16)
    star = Tile((384, 192), span=0.71, seed=108)
    eddies = star.noise((5, 4), 1, octaves=4)
    cells = star.noise((11, 5), 2, octaves=5, offset=(eddies * 0.085, eddies * 0.16))
    fire = blend("ad3413", "ffda8b", smooth(-0.52, 0.35, cells))
    fire = blend(fire, "fffec6", smooth(0.24, 0.46, cells))
    std["sunstone"] = dict(roughness=0.72, factor=[0.28, 0.068, 0.025, 1], emissive=[2.8, 2.42, 1.47], glow=png(fire))
    phi = np.linspace(-tau / 4, tau / 4, 49)
    profile = np.stack([np.sin(phi), np.cos(phi)], -1) * 0.109
    profile[[0, -1], 1] = 0
    turn(halo, "sunstone", profile, 96)
    place("Axis", pivot, halo, std)

    for key, x, y, z, color, power, reach in [
        ("orb", -0.278, 0.847, -0.112, "#ffda92", 0.485, 1.3),
        ("ember", 0.624, 0.453, -0.511, "#ffa25d", 2.9, 1.65),
        ("fill", -1.064, 0.894, -0.57, "#64eaff", 1.81, 1.78),
        ("ledge", -1.921, 1.47, 1.613, "#ffdfb4", 3.62, 3.27),
        ("silver", 0.294, 2.406, 0.057, "#c3ecff", 0.49, 2.36),
        ("blue", -1.358, 0.45, -0.039, "#76afff", 0.915, 1.25),
    ]:
        entities.append(
            dict(id=key, position=[x, y, z], light=dict(color=color, intensity=power, range=reach, sourceRadius=0.066))
        )

    env = dict(
        caustics=dict(at=[0, 0.52, 0.55], radius=1.98, resolution=512),
        ibl="assets/softbox.ibl",
        iblIntensity=0.65,
        iblRotation=-18,
        iblBackground=1,
        sky="#bde6eb",
        horizon="#c4edff",
        ambient="#aecdea",
        ground="#a68d83",
        direction=[-0.79, 0.61, -0.31],
        intensity=5.92,
        sun="#ffdda8",
        sunSize=1.76,
        shadows=True,
        shadowSoftness=0.67,
        fogStart=7,
        fogEnd=19,
        haze=0,
        bloom=0.243,
        bloomThreshold=1.56,
        contrast=0.955,
        filmic=True,
        exposure=-0.21,
        saturation=0.939,
        samples=4,
        temporalAA=True,
        temporalSharpness=0.065,
        horizonOcclusion=True,
        ambientOcclusion=0.684,
        occlusionRadius=0.164,
        vignette=0.183,
        reflections=0.965,
        reflectionDistance=14,
        reflectionRoughness=0.344,
    )
    camera = dict(
        eye=[0.35, 1.51, 5.22], target=[-0.042, 0.868, 0.11], near=0.021, far=21, fov=29.6, focus=4.89, aperture=32
    )

    write_json(root / "scenes/salon.json", dict(name="星仪陈列室", camera3d=camera, environment=env, entities=entities))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--engine", type=Path, default=Path.cwd(), help="Ifscape source tree")
    p.add_argument("--out", type=Path, required=True, help="new art preview directory")
    args = p.parse_args()
    build(args.out.resolve(), args.engine.resolve())
