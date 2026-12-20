"""Check DXR refractive caustics against slab displacement and spherical optics."""

from __future__ import annotations
import argparse
from math import asin, cos, radians, sin
from pathlib import Path
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tests.support.host import require
from tests.visual.material_layers import sphere
from toolchain.projects.project import Project, build, write_json
from toolchain.sessions.runner import execute
from toolchain.inspection.surfaces import _read
from toolchain.assets import BinaryScene, SurfaceMesh
import numpy as np

tint = [0.25, 0.5, 0.81]


def fixture(root):
    assets = root / "assets"
    (assets / "scripts").mkdir(parents=True, exist_ok=True)
    (assets / "scripts/main.lua").write_text("return {update=function() end}\n", encoding="utf8")
    write_json(
        root / "game.json",
        dict(
            id="optics",
            title="Optics",
            width=720,
            height=480,
            scene="scenes/slab.json",
            script="assets/scripts/main.lua",
        ),
    )
    # 150 pixels per metre vertically, 90 on the tilted horizontal axis.
    camera = dict(eye=[8, 0, 6], target=[0, 0, 0], ortho=True, height=3.2, near=0.1, far=50)
    focus = dict(at=[0, 0, 1], radius=2, resolution=512)
    env = dict(
        direction=[0, 0, 1],
        intensity=1,
        sun="#ffffff",
        sky="#000000",
        ambient="#000000",
        horizon="#000000",
        ground="#000000",
        shadows=True,
        shadowSoftness=0,
        samples=1,
        ambientOcclusion=0,
        haze=0,
        bloom=0,
        vignette=0,
        fxaa=False,
        temporalAA=False,
        caustics=focus,
    )

    cube = SurfaceMesh("block")
    cube.mat = "glass"
    cube.box((0, 0, 0), (1, 1, 1), "ffffff")
    cube.box_uv("glass", 1)
    clear = dict(refraction=1, thickness=1, ior=1.5, roughness=0)
    for key, material in [
        ("screen", dict(ior=1, metallic=0, roughness=1)),
        ("plate", clear),
        ("filter", dict(clear, attenuationDistance=0.4, attenuationColor=tint)),
    ]:
        (assets / f"{key}.glb").write_bytes(BinaryScene(cube, materials={"glass": material}).bytes())
    (assets / "lens.glb").write_bytes(BinaryScene(sphere(), materials={"satin": dict(clear, ior=1.2)}).bytes())

    def block(name, model, pos, size, angle=0, **mesh):
        return dict(
            id=name,
            position=pos,
            scale=size,
            rotation=[0, angle, 0],
            mesh=dict(model="assets/" + model + ".glb", **mesh),
        )

    screen = block("screen", "screen", [0, 0, -0.05], [10, 8, 0.1])

    def scene(name, items, settings=env, receiver=screen):
        write_json(
            root / "scenes" / (name + ".json"),
            dict(name=name, camera3d=camera, environment=settings, entities=[receiver, *items]),
        )

    plate = block("slab", "filter", [0, 0, 1.5], [1, 1, 0.4])
    lens = block("lens", "lens", [0, 0, 1.14], [0.38 / 0.87] * 3)
    scene("slab", [plate])
    scene("straight", [plate], dict(env, caustics=False))
    scene("idle", [])
    scene("roof", [plate, block("roof", "screen", [0, 0, 3.5], [1.4, 1.4, 0.1])])
    scene("lens", [lens])
    slit = [block("prism", "plate", [0, 0, 1.58], [1.4, 1, 0.36], 35)]
    for j, s in enumerate([-1, 1]):
        slit.append(block("shade" + str(j), "screen", [s * 1.2, 0, 2.4], [2, 2, 0.1]))
    scene("wedge", slit)
    scene("wedgeOff", slit, dict(env, caustics=False))
    scene("etched", [dict(lens, mesh=dict(model="assets/lens.glb", materials={"satin": dict(roughness=0.66)}))])
    scene("soft", [lens], dict(env, sunSize=3, shadowSoftness=1))
    scene("nocast", [dict(lens, mesh=dict(model="assets/lens.glb", castShadow=False))])
    scene("stage", [lens, block("block", "screen", [0, 0, 0.3], [0.38, 0.38, 0.1])])
    scene("diagonal", [plate], receiver=dict(screen, rotation=[0, 45, 0]))
    scene("boundary", [plate], dict(env, caustics=dict(focus, at=[0, 0, 1 + 1 / 128])))
    for i in (0, 2, 4):
        scene(
            "phase" + str(i),
            [dict(lens, position=[(i / 8) * (4 / 128), 0, 1.14])],
            dict(env, caustics=dict(focus, resolution=256)),
        )
    return Project.load(str(root))


def energy(radii):
    # Equal-area rings on a ball of index 1.2, radius 0.38 m and centre
    # 1.14 m above the plane. Evaluate both interface transmissions and
    # the landing radius of each ray in the meridional plane.
    u = (np.arange(20000) + 0.5) / 20000
    a = np.arcsin(np.sqrt(u))
    b = np.arcsin(np.sqrt(u) / 1.2)
    x = 0.38 * np.sin(2 * b - a)
    z = 1.14 - 0.38 * np.cos(2 * b - a)
    radius = np.abs(x - np.tan(2 * (a - b)) * z)
    ci, ct = np.cos(a), np.cos(b)
    rs = (ci - 1.2 * ct) / (ci + 1.2 * ct)
    rp = (1.2 * ci - ct) / (1.2 * ci + ct)
    fraction = (1 - 0.5 * (rs * rs + rp * rp)) ** 2
    return np.array([(fraction * (radius <= r)).mean() for r in radii])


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
            steps=[
                dict(op="advance", frames=1),
                dict(op="capture", gameOnly=True, name=name),
                dict(op="snapshot", name=name),
            ],
        )

        def load(item, temp):
            meta, planes = _read(item, temp, 0)
            require(all(np.all(np.isfinite(x)) for x in planes), "nonfinite material")
            write_json(out / (name + ".json"), meta)
            return planes[4].astype(float)

        result = execute(project, "windows", binary, plan, out, timeout=90, render=True, surface_sink=load)
        require(result["ok"] and not any(result["released"].values()), result.get("errors"))
        state = result["snapshots"][0]["state"]["resources"]["gpu"]["stage"].get("caustics")
        active = name not in {"idle", "nocast", "straight", "wedgeOff"}
        require(state["enabled"] == active and bool(state["targetBytes"]) == active, (name, state))
        if active:
            require(state["rays"] == state["resolution"] ** 2 and state["spacing"] == 8 / state["resolution"], state)
        return result["captures"][0]["surfaces"][:, :, :3]

    ref = observe("idle")[240, 360]
    require(np.max(abs(ref - 1 / np.pi)) < 0.001, ref)
    expected = 0.96**2 * np.array(tint)
    for key, cosine in [("slab", 1), ("boundary", 1), ("diagonal", 0.5**0.5), ("straight", 1)]:
        center = observe(key)[220:260, 341:379] / ref
        require(np.max(abs(center - expected * cosine)) < 0.004, (key, center.mean(axis=(0, 1))))
    require(np.allclose(observe("nocast")[240, 360], ref), "non-caster still shadowed")
    for key in ["roof", "stage"]:
        require(observe(key)[235:245, 355:365].max() < 0.001, ("occluder leaked", key))

    def slit(name):
        line = observe(name)[220:260, 300:420, 0].mean(axis=0)
        return -np.dot(line, np.arange(120) - 59.5) / line.sum(), line.sum()

    original, incident = slit("wedgeOff")
    shift, transmitted = slit("wedge")
    a = radians(35)
    b = asin(sin(a) / 1.5)
    prediction = 90 * 0.36 * sin(a - b) / cos(b)
    require(abs(original) < 0.01 and abs(shift - prediction) < 0.15, (original, shift, prediction))
    require(abs(transmitted / incident - 1) < 0.04, ("duplicated or lost power", transmitted, incident))

    y, x = np.mgrid[:480, :720]
    distance = np.hypot((x + 0.5 - 360) / 90, (y + 0.5 - 240) / 150)
    area = np.pi * 0.38**2 * 90 * 150
    radii = [0.08, 0.2, 0.38, 0.5, 0.64]
    lens = observe("lens")[:, :, 0] / ref[0]
    residual = lens - (distance > 0.38)
    measured = np.array([residual[distance < r].sum() / area for r in radii])
    theory = energy(radii)
    require(np.max(abs(measured - theory)) < 0.03, (measured, theory))
    peaks = []
    for name in ("soft", "etched"):
        surface = observe(name)[:, :, 0] / ref[0]
        peaks.append(surface[240, 360])
        total = (surface - (distance > 0.38))[distance < 0.64].sum() / area
        require(abs(total - theory[-1]) < 0.05, (name, total))
    require(1 < peaks[1] < peaks[0] < 0.4 * lens[240, 360], (peaks, lens[240, 360]))
    # Translate by fractions of a receiver cell. Bound the variation of
    # the full distribution as well as the total energy of its core.
    cores = np.array([observe(f"phase{i}")[:, :, 0][distance < 0.24] for i in (0, 2, 4)])
    for values, tol in [(cores.sum(axis=1), 0.01), (np.linalg.norm(cores, axis=1), 0.04)]:
        require(np.ptp(values) < tol * values.mean(), ("pulsing caustic", values))
    print(
        "slit",
        round(shift, 3),
        "expected",
        round(prediction, 3),
        "ball",
        measured.round(4),
        "theory",
        theory.round(4),
        "peaks",
        [lens[240, 360], *peaks],
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--work", type=Path, required=True)
    p.add_argument("--reports", type=Path, required=True)
    p.add_argument("--jobs", type=int, default=4)
    run(p.parse_args())
