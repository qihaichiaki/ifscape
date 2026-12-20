"""Native reflection quality, lighting replacement and temporal integration."""

import argparse
from pathlib import Path
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.support.host import require
from toolchain.paths import TOOLS
from toolchain.projects.project import Project, build, write_json
from toolchain.sessions.runner import execute

sys.path.insert(0, str(TOOLS / "python"))
import numpy as np
from PIL import Image

SCRIPT = """
return {
    update=function(c)
        if c.config.fixed then return end
        if c.frame>=12 then c.set("light1",{position={(c.frame-12)*.1,1,-1}}) end
        if c.frame==32 then c.environment({reflections=0}) end
        if c.frame==34 then c.environment({reflections=1}) end
    end
}
"""


def fixture(root):
    lua = root / "assets/scripts/main.lua"
    lua.parent.mkdir(parents=True, exist_ok=True)
    lua.write_text(SCRIPT, encoding="utf-8")
    write_json(
        root / "game.json",
        dict(
            id="glassworks",
            title="Reflection room",
            width=953,
            height=533,
            scene="scenes/gloss.json",
            script="assets/scripts/main.lua",
        ),
    )

    def shape(key, p, size, color, model="@cube", **opts):
        return dict(id=key, position=p, scale=size, mesh=dict(model=model, color=color, **opts))

    def scene(name, power=1, mirror=0, rough=0.075, samples=1, distance=20, ortho=False):
        camera = dict(eye=[0, 1.75, 6], target=[0, 0.5, 0], fov=42, near=0.08, far=45, ortho=ortho, height=5)
        env = dict(
            ambient="#343f4e",
            horizon="#171b25",
            ground="#231a26",
            intensity=0,
            bloom=0,
            shadows=False,
            samples=samples,
            fxaa=False,
            ambientOcclusion=0,
            vignette=0,
            reflections=power,
            reflectionDistance=distance,
            mirrorScale=1 if mirror else 0,
            temporalAA=True,
        )
        items = [
            shape(
                "floor",
                [0, -0.1, 0],
                [14, 0.2, 20],
                "#dfdbd5",
                metallic=1,
                roughness=rough,
                materials={"*": dict(mirror=mirror)},
            ),
            shape("back", [0, 1.9, -3.5], [20, 4, 0.1], "#414455", unlit=True),
        ]
        for i, (x, color) in enumerate(zip((-2.3, 0, 2.3), ("#ff582b", "#45eced", "#f8dc63"))):
            items.append(shape("light" + str(i), [x, 1, -1], [0.86, 2, 0.19], color, unlit=True))
        if name.startswith("curved"):
            items[0]["mesh"].update(roughness=0.9, metallic=0)
            for index, side in ((2, -1), (4, 1)):
                items[index].update(
                    position=[side * 2.42, 1.18, 0.85], rotation=[0, -side * 59, 0], scale=[1.34, 2.36, 0.2]
                )
            items.append(shape("ball", [0, 1.14, 0.4], [2.28] * 3, "#eeeeee", "@sphere", metallic=1, roughness=0.12))
        if name.startswith("pair"):
            items[3]["mesh"]["color"] = "#ffffff"
            items[3]["scale"][0] = 2.8
            items[0] = shape("left", [-3.5, -0.1, 0], [7, 0.2, 20], "#fd3506", metallic=1, roughness=0.4)
            items.append(shape("right", [3.5, -0.1, 0], [7, 0.2, 20], "#093ffa", metallic=1, roughness=0.4))
        write_json(root / f"scenes/{name}.json", dict(name=name, camera3d=camera, environment=env, entities=items))

    scene("gloss")
    scene("base", 0)
    scene("reference", 0, 1)
    scene("overlap", 1, 1)
    scene("short", distance=0.25)
    scene("rough", rough=0.44)
    scene("matte", rough=0.8)
    scene("dry", power=0, rough=0.8)
    scene("hybrid", samples=4)
    scene("ortho", ortho=True)
    scene("orthoOff", 0, ortho=True)
    scene("curved")
    scene("curvedOff", 0)
    scene("pair")
    return Project.load(str(root))


def reflected_panels():
    # Reference in camera coordinates. A horizontal mirror places the three
    # colored boxes below the floor, at their original x and z.
    y, x = np.mgrid[0:533, 0:953]
    focus = 266.5 / np.tan(np.deg2rad(21))
    sine, cosine = np.array([1.25, 6]) / np.hypot(1.25, 6)
    up = (266 - y) / focus
    ray = np.stack([(x - 476) / focus, -sine + up * cosine, -cosine - up * sine], axis=-1)
    inverse = 1 / np.where(ray == 0, 1e-20, ray)
    occupied = np.zeros(y.shape, dtype=bool)
    for cx in (-2.3, 0, 2.3):
        low = np.array([cx - 0.43, -3.75, -7.095]) * inverse
        high = np.array([cx + 0.43, -1.75, -6.905]) * inverse
        occupied |= np.minimum(low, high).max(axis=-1) < np.maximum(low, high).min(axis=-1)
    return occupied


def run(work, reports, jobs, renderer="gl43"):
    project = fixture(work / "game")
    binary = build(project, "windows", work / "windows", clean=False, no_build=False, quiet=True, jobs=jobs)

    ray = renderer == "d3d12"

    def trial(name, ticks=(0,), history=False):
        folder = reports / (renderer + "-" + name)
        steps = []
        last = 0
        for f in ticks:
            if f != last:
                steps.append(dict(op="advance", frames=f - last))
            last = f
            steps.extend([dict(op="capture", name=f"f{f}", gameOnly=True), dict(op="snapshot", name=str(f))])
        script = dict(scene=f"scenes/{name}.json", windowsRenderer=renderer, steps=steps)
        if history:
            script["renderHistory"] = 16
        report = execute(project, "windows", binary, script, folder, render=True, timeout=90)
        write_json(folder / "run.json", report)
        require(report["ok"] and not any(report["released"].values()), report.get("errors"))
        stages = [s["state"]["resources"]["gpu"]["stage"] for s in report["snapshots"]]
        print(name, renderer, stages[0]["reflections"], flush=True)
        return stages

    def rgb(scene, tick=0):
        with Image.open(reports / (renderer + "-" + scene) / f"f{tick}.png") as image:
            return np.asarray(image.convert("RGB"), dtype=np.float32)

    gloss = trial("gloss")[0]["reflections"]
    method = "dxr" if ray else "screen"
    require(gloss["method"] == method, gloss)
    if not gloss["supported"]:
        require(not gloss["enabled"], gloss)
        return
    require(gloss["enabled"] and gloss["targetBytes"] > 0, gloss)
    for name in (
        "base",
        "reference",
        "overlap",
        "short",
        "rough",
        "matte",
        "dry",
        "ortho",
        "orthoOff",
        "curved",
        "curvedOff",
        "pair",
    ):
        trial(name)
    hybrid = trial("hybrid", ticks=(0, 10, 23, 32, 34, 44), history=True)
    require(hybrid[2]["temporal"]["enabled"] and (ray or hybrid[2]["samples"] > 1), hybrid[2])
    require(hybrid[3]["reflections"]["method"] == method and hybrid[3]["reflections"]["targetBytes"] == 0, hybrid[3])
    require(hybrid[4]["reflections"]["enabled"] and (ray or hybrid[4]["temporal"]["samples"] == 1), hybrid[4])
    # Compare the overlapping visible part with an independent reflected
    # camera. Exclude the sky and wall that are outside the main frustum.
    floor = np.s_[298:480, 174:779]
    reference = rgb("reference")[floor]
    reflected = rgb("gloss")[floor]
    pixels = lambda im: np.ptp(im, axis=2) > 58
    truth = reflected_panels()[floor] if ray else pixels(reference)
    actual = pixels(reflected)
    common = truth & actual
    union = truth | actual
    iou = float(common.sum() / union.sum())
    mae = float(np.abs(reference - reflected)[union].mean())
    require(truth.sum() > 41000 and iou > 0.973 and mae < 3, (iou, mae))
    require(pixels(rgb("short")[floor]).sum() < 0.055 * truth.sum(), "reflection distance")
    require(np.abs(rgb("overlap") - rgb("reference")).mean() < 0.1, "overbright planar mirror")
    require(np.abs(rgb("matte") - rgb("dry")).mean() < 0.1, "roughness cutoff")
    require(np.abs(rgb("base")[:239] - rgb("gloss")[:239]).mean() < 0.1, "unlit geometry changed")
    require(np.abs(rgb("ortho") - rgb("orthoOff")).mean() > 4, "missing orthographic image")
    curve = np.max(np.abs(rgb("curved") - rgb("curvedOff")), axis=-1)
    require((curve[65:338, 332:620] > 28).sum() > 1500, "missing curved image")
    pair = rgb("pair")[371]
    require(
        pair[474, 0] - pair[474, 2] > 100 and pair[478, 2] - pair[478, 0] > 100, "color crossed a material boundary"
    )
    edge = rgb("rough")[374, 395:558, 1]
    step = float(abs(np.diff(edge)).max())
    require(float(edge.max() - edge.min()) > 65 and step < 18, ("unfiltered or missing rough reflection", step))
    for tick, x in ((10, 476), (23, 579), (32, None), (44, 777)):
        strip = rgb("hybrid", tick)[310:456]
        cyan = np.where((strip[:, :, 1] - strip[:, :, 0] > 70) & (strip[:, :, 2] - strip[:, :, 0] > 70))[1]
        if x is None:
            require(len(cyan) == 0, "stale image after turning off")
        else:
            require(len(cyan) > 9600 and abs(cyan.mean() - x) < 4, ("moving reflection", tick))
    write_json(reports / "quality.json", dict(iou=iou, mae=mae, roughStep=step, resources=gloss))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--reports", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=3)
    parser.add_argument("--renderer", choices=("gl43", "d3d12"), default="gl43")
    args = parser.parse_args()
    run(args.work.resolve(), args.reports.resolve(), args.jobs, args.renderer)
