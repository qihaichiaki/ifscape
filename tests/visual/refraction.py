"""Optical transmission in real D3D12 draws, before the display transform."""

from __future__ import annotations
import argparse
from math import asin, cos, radians, sin
from pathlib import Path
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tests.support.host import require
from tests.visual.material_layers import texture, sphere
from toolchain.projects.project import Project, build, write_json
from toolchain.sessions.runner import execute
from toolchain.inspection.surfaces import _read
from toolchain.assets import BinaryScene, Mesh, SurfaceMesh
import numpy as np

tint = [0.25, 0.5, 0.81]
angle = 42
span = 1.3


def fixture(root):
    assets = root / "assets"
    (assets / "scripts").mkdir(parents=True, exist_ok=True)
    (assets / "scripts/main.lua").write_text("return {update=function() end}\n", encoding="utf8")
    write_json(
        root / "game.json",
        dict(
            id="prism",
            title="Prism",
            width=1000,
            height=600,
            scene="scenes/slabs.json",
            script="assets/scripts/main.lua",
        ),
    )
    camera = dict(eye=[0, 0, 9], target=[0, 0, 0], ortho=True, height=6, near=0.1, far=50)
    env = dict(
        direction=[0, 0, 1],
        intensity=0,
        sun="#ffffff",
        sky="#000000",
        ambient="#000000",
        horizon="#000000",
        ground="#000000",
        shadows=False,
        shadowSoftness=0,
        samples=1,
        ambientOcclusion=0,
        haze=0,
        bloom=0,
        vignette=0,
        fxaa=False,
        temporalAA=False,
    )

    def scene(name, entities, settings=env):
        write_json(
            root / "scenes" / (name + ".json"),
            dict(name=name, camera3d=camera, environment=settings, entities=entities),
        )

    cube = SurfaceMesh("block")
    cube.mat = "glass"
    cube.box((0, 0, 0), (1, 1, 1), "ffffff")
    cube.box_uv("glass", 1)
    sheet = Mesh("pane")
    sheet.mat = "glass"
    sheet.quad(
        (-0.5, -0.5, 0), (0.5, -0.5, 0), (0.5, 0.5, 0), (-0.5, 0.5, 0), "ffffff", uv=[(0, 0), (1, 0), (1, 1), (0, 1)]
    )

    def material(key, parameters, mesh=cube):
        path = "assets/" + key + ".glb"
        (root / path).write_bytes(BinaryScene(mesh, materials={"glass": parameters}).bytes())
        return path

    def block(key, path, x, y, z, sx, sy, sz, **slot):
        mesh = dict(model=path)
        if slot:
            mesh["materials"] = {"glass": slot}
        return dict(id=key, position=[x, y, z], scale=[sx, sy, sz], mesh=mesh)

    lamp = material("white", dict(unlit=True))
    clear = dict(refraction=1, thickness=1, ior=1, roughness=0)
    glass = material("glass", clear)
    smoked = material(
        "smoked",
        dict(clear, thickness=0.17, attenuationColor=tint, attenuationDistance=0.5, thicknessMap=texture(255, 0, 0)),
    )
    mask = material("mask", dict(clear, refractionMap=texture(128, 255, 0)))
    thin = material("thin", dict(clear, thickness=0, ior=1.5), sheet)
    values = [
        (glass, 0.25, {}),
        (smoked, 0.25, {}),
        (smoked, 0.5, {}),
        (smoked, 1, {}),
        (mask, 0.5, {}),
        (glass, 0.5, dict(metallic=1)),
        (glass, 0.5, dict(ior=1.5)),
        (thin, 1, {}),
        (smoked, -0.5, {}),
        (smoked, 0.25, {}),
        (glass, 0.5, dict(refraction=0.16)),
        (glass, 0.5, dict(attenuationColor=tint, attenuationDistance=0.5)),
        (glass, 0.5, dict(roughness=0.6)),
        (glass, 0.5, dict(ior=2)),
        (glass, 0.5, dict(source="assets/pane.material.json")),
    ]
    (assets / "weight.png").write_bytes(texture(95, 1, 17))
    write_json(assets / "pane.material.json", dict(refraction=1, refractionMap="assets/weight.png"))
    slabs = [block("white", lamp, 0, 0, -3, 10, 6, 0.1)]
    for i, (model, z, slot) in enumerate(values):
        x = (i % 5 - 2) * 2
        y = (1 - i // 5) * 2
        slabs.append(block(f"slab{i}", model, x, y, 0, 1.8, 1.8, z, **slot))
    slabs.append(block("stack", smoked, 4, 0, -1, 1.8, 1.8, 0.25))
    scene("slabs", slabs)
    ruler = [block("rule", lamp, 0, 0, -4, 0.1, 6, 0.08)]
    for y, model, rough in [(2, thin, 0), (0, glass, 0), (-2, glass, 0.55)]:
        ruler.append(
            dict(block(f"optics{y}", model, 0, y, 0, 6, 1.86, span, ior=1.5, roughness=rough), rotation=[0, angle, 0])
        )
    scene("ruler", ruler)
    matte = material("chalk", dict(ior=1, roughness=1))
    room = [
        block("receiver", matte, 0, 0, -0.05, 10, 6, 0.1),
        block("filter", smoked, 1.5, 1.5, 2, 1.5, 2.5, 0.5),
        block("metal", glass, 1.5, -1.5, 2, 1.5, 2.5, 0.5, metallic=1),
    ]
    scene("wall", room, dict(env, direction=[0.6, 0, 0.8], intensity=2, shadows=True))
    panes = [slabs[0]]
    for i, mm in enumerate([0.5, 1, 2, 5, 10]):
        for j, z in enumerate([0, 2, -2]):
            panes.append(
                block(
                    f"pane{i}_{j}",
                    smoked,
                    2 * (i - 2),
                    2 * (1 - j),
                    z,
                    1.8,
                    1.8,
                    mm * 0.001,
                    attenuationDistance=mm * 0.001,
                )
            )
    scene("windows", panes)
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
    out = args.reports.resolve()

    def observe(name):
        plan = dict(
            scene=f"scenes/{name}.json",
            windowsRenderer="d3d12",
            steps=[dict(op="advance", frames=1), dict(op="capture", gameOnly=True, name=name)],
        )

        def load(item, temp):
            meta, planes = _read(item, temp, 0)
            require(all(np.all(np.isfinite(x)) for x in planes), "nonfinite material")
            write_json(out / (name + ".json"), meta)
            return planes

        result = execute(project, "windows", binary, plan, out, timeout=90, render=True, surface_sink=load)
        require(result["ok"] and not any(result["released"].values()), result.get("errors"))
        return result["captures"][0]["surfaces"]

    raw = observe("slabs")
    samples = raw[5][100::200, 100::200, :3].reshape(-1, 3).astype(float)
    print("slabs", samples.round(5).tolist(), flush=True)
    ruler = observe("ruler")[5][100::200, :, 0].astype(float)
    axis = np.arange(1000) + 0.5 - 500
    center = ruler @ axis / np.maximum(ruler.sum(axis=1), 0.001)
    angle2 = asin(sin(radians(angle)) / 1.5)
    prediction = 100 * span * sin(radians(angle) - angle2) / cos(angle2)
    print(
        "ruler",
        center.round(3).tolist(),
        "expected",
        round(prediction, 4),
        "peak",
        ruler.max(axis=1),
        "total",
        ruler.sum(axis=1),
        flush=True,
    )
    wall = observe("wall")[4].astype(float)
    expected = np.power(tint, 1.25)
    ratio = wall[150, 500, :3] / wall[150, 200, :3]
    print("wall", ratio.round(4), "expected", expected.round(4), "blocked", wall[450, 500, :3], flush=True)
    require(np.max(abs(expected - ratio)) < 0.002 and wall[450, 500, :3].max() == 0, ratio)
    solid = 0.96**2
    all_values = [
        1,
        np.sqrt(tint),
        tint,
        np.square(tint),
        128 / 255,
        0,
        solid,
        0.96,
        tint,
        tint,
        0.16,
        tint,
        1,
        (8 / 9) ** 2,
        95 / 255,
    ]
    require(
        max(np.max(abs(sample - value)) for sample, value in zip(samples, all_values, strict=True)) < 0.0008, samples
    )
    require(abs(center[0]) < 0.1 and max(abs(center[1:] - prediction)) < 0.6, center)
    require(ruler[2].max() < 0.5 * ruler[1].max() and abs(ruler[1].sum() - ruler[2].sum()) < 0.04, ruler.max(axis=1))
    panes = observe("windows")[5][100::200, 100::200, :3].astype(float)
    print("0.5..10 mm depth", panes[:, :, 0].round(5), "peak error", np.max(abs(panes - tint)), flush=True)
    require(np.max(abs(panes - tint)) < 0.002, panes)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--work", type=Path, required=True)
    p.add_argument("--reports", type=Path, required=True)
    p.add_argument("--jobs", type=int, default=4)
    run(p.parse_args())
