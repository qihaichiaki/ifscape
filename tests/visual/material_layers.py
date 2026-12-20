"""Measure layered materials on the GPU before fog and display transforms."""

from __future__ import annotations
import argparse
from io import BytesIO
from math import pi
from pathlib import Path
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tests.support.host import require
from toolchain.paths import TOOLS
from toolchain.projects.project import Project, build, write_json
from toolchain.sessions.runner import execute
from toolchain.inspection.surfaces import _read

sys.path.insert(0, str(TOOLS / "python"))
from toolchain.assets import BinaryScene, Mesh
from toolchain.assets import ibl, sheen_table
from toolchain.assets.mesh import Part
import numpy as np
from PIL import Image


def sphere():
    # Split the longitudinal seam. Pole vertices get the tangent of the
    # last ring they approach instead of sharing one ill-defined chart.
    m = Mesh("lathe")
    rows, cols = 96, 192
    v, u = np.mgrid[: rows + 1, : cols + 1].reshape(2, -1)
    u, v = u / cols, v / rows
    theta, phi = (u - 0.5) * 2 * pi, (v - 0.5) * (pi - 0.0001)
    n = np.stack([np.sin(theta) * np.cos(phi), np.sin(phi), np.cos(theta) * np.cos(phi)], axis=1)
    base = np.arange(len(n)).reshape(rows + 1, cols + 1)[:-1, :-1].reshape(-1, 1)
    indices = base + [0, 1, cols + 2, 0, cols + 2, cols + 1]
    m.parts["satin"] = Part(
        position=(0.87 * n).tolist(),
        normal=n.tolist(),
        uvs=np.stack([u, v], axis=1).tolist(),
        color=[[255] * 4] * len(n),
        indices=indices.ravel().tolist(),
    )
    return m


def texture(r, g, b, a=255):
    stream = BytesIO()
    Image.new("RGBA", (8, 8), (r, g, b, a)).save(stream, "PNG")
    return stream.getvalue()


def fixture(root):
    assets = root / "assets"
    (assets / "scripts").mkdir(parents=True, exist_ok=True)
    (assets / "scripts/main.lua").write_text(
        """
return {update=function(c)
    local before=c.material3D("s9","satin")
    if not before then return end
    assert(before.clearcoatRoughness==0.5 and before.clearcoat==1)
    assert(before.clearcoatMap=="assets/coat.png")
    local reloaded=c.material3D("s9","satin",{source="assets/finish.material.json"})
    assert(reloaded.clearcoatRoughness==0.25)
    c.material3D("s9","satin",{clearcoatRoughness=0.5})
end}
""",
        encoding="utf8",
    )
    write_json(
        root / "game.json",
        dict(
            id="lacquer",
            title="Lacquer",
            width=1100,
            height=440,
            scene="scenes/spheres.json",
            script="assets/scripts/main.lua",
        ),
    )
    surface = sphere()
    plate = Mesh("sample")
    plate.mat = "satin"
    plate.quad(
        (-0.92, -0.92, 0),
        (0.92, -0.92, 0),
        (0.92, 0.92, 0),
        (-0.92, 0.92, 0),
        "ffffff",
        uv=[(0, 0), (1, 0), (1, 1), (0, 1)],
    )
    camera = dict(eye=[0, 0, 9], target=[0, 0, 0], ortho=True, height=4.4, near=0.1, far=30)
    environment = dict(
        direction=[0, 0, 1],
        intensity=1,
        sun="#ffffff",
        ambient="#000000",
        horizon="#000000",
        ground="#000000",
        sky="#000000",
        shadows=True,
        shadowSoftness=0,
        samples=1,
        ambientOcclusion=0,
        haze=0,
        bloom=0,
        vignette=0,
        fxaa=False,
        temporalAA=False,
    )

    def source(mesh, key, parameters):
        path = f"assets/{key}.glb"
        glb = BinaryScene(mesh, materials={"satin": parameters})
        (root / path).write_bytes(glb.bytes())
        return path

    def grid(models):
        return [
            dict(id=f"s{i}", position=[(i % 5 - 2) * 2.2, 1.1 - (i // 5) * 2.2, 0], mesh=dict(model=path))
            for i, path in enumerate(models)
        ]

    metal = dict(factor=[0.93, 0.61, 0.26, 1], metallic=1, roughness=0.27)
    satin = dict(metal, anisotropy=0.68)
    garnet = dict(factor=[0.42, 0.016, 0.04, 1], metallic=0.28, roughness=0.7)
    lacquer = dict(garnet, clearcoat=1, clearcoatRoughness=0.22)
    variants = [
        metal,
        satin,
        dict(satin, anisotropyRotation=pi / 2),
        dict(satin, anisotropyMap=texture(128, 255, 255)),
        dict(satin, anisotropyMap=texture(255, 128, 0)),
        garnet,
        lacquer,
        dict(lacquer, clearcoatRoughness=0.61),
        dict(lacquer, clearcoatNormal=texture(155, 128, 251)),
        dict(lacquer, clearcoatMap=texture(0, 255, 255)),
    ]
    entities = grid([source(surface, f"ball{i}", v) for i, v in enumerate(variants)])
    write_json(
        root / "scenes/spheres.json", dict(name="spheres", camera3d=camera, environment=environment, entities=entities)
    )
    dark = dict(metallic=1, roughness=0.6, factor=[0, 0, 0, 1], emissive=[0.5, 0.25, 0.125])
    shell = dict(dark, clearcoat=1, clearcoatRoughness=0.5)
    dielectric = dict(metallic=0, roughness=0.5, factor=[0, 0, 0, 1])
    panels = [
        dark,
        shell,
        dict(shell, clearcoatMap=texture(128, 255, 255)),
        dict(shell, clearcoatRoughness=1, clearcoatRoughnessMap=texture(255, 128, 255)),
        dict(shell, normal=texture(225, 128, 208)),
        dielectric,
        dict(dielectric, ior=2),
        dict(shell, clearcoatNormal=texture(225, 128, 208)),
        dict(shell, clearcoatNormal=texture(225, 128, 208), clearcoatNormalScale=0),
        dark,
    ]
    entities = grid([source(plate, f"panel{i}", v) for i, v in enumerate(panels)])
    (assets / "coat.png").write_bytes(texture(128, 255, 255))
    write_json(
        assets / "finish.material.json", dict(clearcoat=1, clearcoatRoughness=0.25, clearcoatMap="assets/coat.png")
    )
    entities[-1]["mesh"]["materials"] = {"satin": dict(source="assets/finish.material.json", clearcoatRoughness=0.5)}
    write_json(
        root / "scenes/panels.json", dict(name="panels", camera3d=camera, environment=environment, entities=entities)
    )
    # Turn the plates around and place them behind the orthographic camera.
    # A white metal mirror now sees them through inline ray queries only.
    for entity in entities:
        entity["position"][2] = 11
        entity["rotation"] = [0, 180, 0]
    mirror = source(plate, "mirror", dict(metallic=1, roughness=0.075))
    entities.append(dict(id="mirror", mesh=dict(model=mirror), scale=[6.1, 2.5, 1]))
    reflected = dict(environment, direction=[0, 0, -1], shadows=False, reflections=1, reflectionDistance=20)
    write_json(
        root / "scenes/reflected.json",
        dict(name="reflected", camera3d=camera, environment=reflected, entities=entities),
    )
    # A coaxial light and camera isolate the projected-area term of a
    # grazing sheen layer on a zero-F0 substrate. Compare embedded masks
    # with linear factors and with the same packed image in a library.
    packed = texture(182, 122, 35, 130)
    (assets / "fibers.png").write_bytes(packed)
    write_json(
        assets / "cloth.material.json",
        dict(
            sheenColor=[1, 1, 1],
            sheenRoughness=1,
            sheenColorMap="assets/fibers.png",
            sheenRoughnessMap="assets/fibers.png",
        ),
    )
    black = dict(metallic=1, roughness=0.7, factor=[0, 0, 0, 1])
    weave = dict(black, sheenColor=[1, 1, 1], sheenRoughness=1, sheenColorMap=packed, sheenRoughnessMap=packed)
    solids = [dict(black, sheenColor=[1, 1, 1], sheenRoughness=r) for r in (0.18, 0.35, 0.55, 0.75, 1)]
    linear = [((v / 255 + 0.055) / 1.055) ** 2.4 for v in (182, 122, 35)]
    samples = solids + [
        weave,
        dict(black, sheenColor=linear, sheenRoughness=130 / 255),
        dict(weave, sheenColorMap=texture(0, 0, 0)),
        black,
        dict(weave, clearcoat=1, clearcoatRoughness=0.85),
    ]
    entities = grid([source(plate, f"cloth{i}", v) for i, v in enumerate(samples)])
    entities[8]["mesh"]["materials"] = {"satin": dict(source="assets/cloth.material.json")}
    for e in entities:
        e["rotation"] = [0, 73, 0]

    def store(name, objects, env):
        write_json(root / f"scenes/{name}.json", dict(name=name, camera3d=camera, environment=env, entities=objects))

    store("velvet", entities, environment)
    white = [dict(s, factor=[1, 1, 1, 1]) for s in solids]
    entities = grid([source(plate, f"white{i}", v) for i, v in enumerate(white * 2)])
    for i, e in enumerate(entities):
        e["rotation"] = [0, (46 if i < 5 else 85), 0]
    (assets / "furnace.ibl").write_bytes(ibl.bake(np.ones((16, 32, 3)), min(ibl.SIZES), samples=16))
    sky = dict(environment, intensity=0, ibl="assets/furnace.ibl")
    store("furnace", entities, sky)
    # A second-order spherical polynomial with a different signal in
    # each channel. Its integral can be checked from the lobe moments.
    x, y, z = ibl.directions(256, 128).transpose(2, 0, 1)
    colors = np.stack([0.55 + 0.35 * x, 0.5 + 0.175 * (3 * z * z - 1), 0.5 + 0.48 * y], axis=-1)
    (assets / "bands.ibl").write_bytes(ibl.bake(colors, min(ibl.SIZES), samples=16))
    entities = grid([source(plate, f"bands{i}", v) for i, v in enumerate(solids + [black] * 5)])
    for e in entities:
        e["rotation"] = [0, 63, 0]
    store("bands", entities, dict(sky, ibl="assets/bands.ibl"))
    return Project.load(str(root))


def run(args):
    project = fixture(args.work.resolve() / "project")
    binary = build(
        project,
        "windows",
        project.build_dir("windows", None, dev=True),
        dev=True,
        clean=False,
        no_build=False,
        quiet=True,
        jobs=args.jobs,
    )

    def observe(scene):
        plan = dict(
            scene=f"scenes/{scene}.json",
            windowsRenderer="d3d12",
            steps=[dict(op="advance", frames=1), dict(op="capture", gameOnly=True, name=scene)],
        )
        out = args.reports.resolve()

        def load(item, temp):
            meta, planes = _read(item, temp, 0)
            if scene == "panels":
                sample = next(s for s in meta["draws"] if s.get("entity") == "s9")
                require(sample["maps"]["source"] == "assets/finish.material.json", sample)
                require(
                    sample["maps"]["clearcoat"] == "assets/coat.png" and sample["finish"]["clearcoatRoughness"] == 0.5,
                    sample,
                )
            require(all(np.all(np.isfinite(x)) for x in planes), "nonfinite material")
            write_json(out / (scene + ".json"), meta)
            return planes

        result = execute(project, "windows", binary, plan, out, timeout=90, render=True, surface_sink=load)
        require(result["ok"] and not any(result["released"].values()), result.get("errors"))
        return result["captures"][0]["surfaces"]

    ids, depth, base, normal, direct, indirect, emission, uv = observe("panels")
    values = np.asarray([direct[110 + (i // 5) * 220, 110 + (i % 5) * 220, 0] for i in range(10)], dtype=float)
    glow = emission[110, 110::220, 0].astype(float)
    print("panels", values.round(5).tolist(), "emission", glow.round(5).tolist(), flush=True)
    require(np.allclose(glow, [0.5, 0.48, 0.5 * (1 - 0.04 * 128 / 255), 0.48, 0.48], atol=0.0005), glow)
    expected = 0.04 / (4 * pi * 0.5**4)
    require(
        np.allclose(
            values[[0, 1, 2, 3, 4, 5, 6, 8, 9]],
            [
                0,
                expected,
                expected * 128 / 255,
                0.04 / (4 * pi * (128 / 255) ** 4),
                expected,
                expected,
                1 / (9 * 4 * pi * 0.5**4),
                expected,
                expected * 128 / 255,
            ],
            atol=0.0002,
        ),
        values,
    )
    require(values[7] < expected * 0.03, values)
    expected = (direct[:, :, :3] + emission[:, :, :3]).astype(float)
    reflected = observe("reflected")[5][:, :, :3].astype(float)
    # The uncoated black emitter is a control for the mirror's own BRDF.
    gain = reflected[110, 110, 0] / expected[110, 110, 0]
    centers = np.s_[110::220, 110::220]
    error = np.abs(reflected[centers] - expected[centers] * gain).max()
    print("mirror gain", round(gain, 5), "peak error", round(error, 6), flush=True)
    require(0.94 < gain <= 1.001 and error < 0.0008, reflected[centers])
    planes = observe("spheres")
    image = planes[4][:, :, :3].astype("f4")
    centers = [image[110 + (i // 5) * 220, 110 + (i % 5) * 220, 0] for i in range(10)]
    widths = []
    for i in range(5):
        tile = image[:220, i * 220 : (i + 1) * 220, 0]
        hot = tile > tile.max() * 0.35
        widths.append((int(hot.any(axis=0).sum()), int(hot.any(axis=1).sum())))
    print("lobes", widths, "center", np.round(centers, 4).tolist(), flush=True)
    require(widths[1][0] > 4 * widths[1][1] and widths[2][1] > 4 * widths[2][0], widths)
    require(np.max(np.abs(np.subtract(widths[2], widths[3]))) <= 2, widths)
    require(widths[0] == widths[4] and abs(centers[0] - centers[4]) < 0.1, widths)
    require(centers[6] > centers[5] * 4 and centers[7] < centers[6] * 0.4 and centers[8] < centers[6] * 0.4, centers)
    require(abs(centers[5] - centers[9]) < 0.001, centers)

    def samples(name, layer):
        return observe(name)[layer][110::220, 110::220, :3].astype(float)

    fibers = samples("velvet", 4)
    c = np.cos(np.deg2rad(73))
    rough = np.array([0.18, 0.35, 0.55, 0.75, 1])
    power = rough**-2
    area = np.array([sheen_table.area(np.array(c), p) for p in power])
    exact = (power + 2) * np.sin(np.deg2rad(73)) ** power / (8 * pi * (2 * area - c))
    print("sheen", fibers[:, :, 0].round(6).tolist(), exact.round(6).tolist(), flush=True)
    require(np.allclose(fibers[0], exact[:, None], rtol=0.006, atol=0.0002), fibers)
    require(np.allclose(fibers[1, [1, 3]], fibers[1, 0], atol=0.00025), fibers)
    require(fibers[1, 2].max() < 0.0001 and np.all(fibers[1, 0] > 0.0001), fibers)
    furnace = samples("furnace", 5)
    print("white furnace", furnace.min(), furnace.max(), flush=True)
    require(np.abs(furnace - 1).max() < 0.003, furnace)
    bands = samples("bands", 5)
    c, s = np.cos(np.deg2rad(63)), np.sin(np.deg2rad(63))
    moments = np.stack([sheen_table.row(np.array([c]), r)[0] for r in rough])
    _, energy, mt, mn, tt, nn, tn, _ = moments.T
    mx = s * mn - c * mt
    zz = tt * s * s + nn * c * c + 2 * tn * s * c
    target = np.stack([0.55 * energy + 0.35 * mx, 0.5 * energy + 0.175 * (3 * zz - energy), 0.5 * energy], axis=-1)
    error = np.abs(bands[0] - bands[1] * (1 - energy[:, None]) - target)
    print("environment sheen peak", error.max(), flush=True)
    require(error.max() < 0.002, (error, bands, target))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--work", type=Path, required=True)
    p.add_argument("--reports", type=Path, required=True)
    p.add_argument("--jobs", type=int, default=4)
    run(p.parse_args())
