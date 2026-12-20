"""Check the same cloud bank seen directly, in water, in motion, and on the ground."""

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

W, H = 801, 448
SCRIPT = """
return {
    update=function(c)
        if c.config.slice then
            local depth=({80,700,1120,1800,3200,6400,15300})[c.frame]
            if depth then c.set("screen",{position={0,100,-depth-.5}})
            else c.set("screen",{visible=false}) end
            return
        end
        if c.frame==1 then c.environment({clouds=0}) end
        if c.frame==2 then c.environment({clouds=.61,cloudSpeed=0}) end
        if c.frame==120 then
            c.environment({cloudSpeed=1})
            if c.ocean() then
                c.camera3D({eye={17.4,.3,4.6},target={17.4,.3,-.4}})
            end
        end
    end
}
"""


def fixture(root):
    file = root / "assets/scripts/main.lua"
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(SCRIPT, encoding="utf-8")
    write_json(
        root / "game.json",
        dict(
            id="clouds",
            title="Clouds",
            width=W,
            height=H,
            scene="scenes/horizon.json",
            config=dict(slice=False),
            script="assets/scripts/main.lua",
        ),
    )
    sky = dict(
        ambient="#ffffff",
        sky="#000000",
        ground="#000000",
        horizon="#000000",
        intensity=0,
        clouds=0.61,
        cloudSpeed=1,
        shadows=False,
        fogStart=8000,
        fogEnd=20000,
        bloom=0,
        samples=1,
        fxaa=False,
        ambientOcclusion=0,
        vignette=0,
    )
    camera = dict(eye=[0, 0.3, 0], target=[0, 0.3, -5], fov=60, near=0.05, far=18000)
    ocean = dict(waveHeight=0, reflection=1, foamWidth=0, deep="#000000", shallow="#000000")
    write_json(
        root / "scenes/horizon.json", dict(name="horizon", camera3d=camera, environment=sky, ocean=ocean, entities=[])
    )
    # A black unlit screen retreats into and through the cloud bank.
    # With no other source of light, each pixel records only the part
    # of the cloud that is actually in front of it.
    screen = dict(
        id="screen",
        position=[0, 100, -80.5],
        scale=[62000, 62000, 1],
        mesh=dict(model="@cube", color="#000000", unlit=True),
    )
    volume = dict(sky, clouds=0.68, cloudSpeed=0, fogStart=20000, fogEnd=24000)
    view = dict(eye=[0, 100, 0], target=[0, 100.165, -1], near=0.2, far=26000, fov=55)
    write_json(root / "scenes/slice.json", dict(name="slice", camera3d=view, environment=volume, entities=[screen]))
    sky.update(ambient="#000000", sun="#ffffff", direction=[0, 1, 0], shadows=True, shadowSoftness=0, intensity=1)
    camera.update(eye=[0, 420, 0], target=[0, 0, 0], up=[0, 0, -1], height=1500, ortho=True)
    land = dict(
        id="land", position=[0, -1, 0], scale=[3200, 2, 2400], mesh=dict(model="@cube", color="#dddddd", roughness=1)
    )
    write_json(root / "scenes/hill.json", dict(name="hill", camera3d=camera, environment=sky, entities=[land]))
    return Project.load(str(root))


def run(work, reports, jobs):
    p = fixture(work / "game")
    binary = build(
        p, "windows", p.build_dir("windows", None, True), clean=False, no_build=False, quiet=True, jobs=jobs, dev=True
    )

    def trial(name):
        folder = reports / name
        steps = []
        last = 0
        frames = [0, 1, 2, 120, 720]
        for f in frames:
            if f > last:
                steps.append(dict(op="advance", frames=f - last))
            last = f
            steps.extend([dict(op="capture", name=f"f{f}", gameOnly=True), dict(op="snapshot", name=str(f))])
        script = dict(scene=f"scenes/{name}.json", windowsRenderer="d3d12", steps=steps)
        report = execute(p, "windows", binary, script, folder, render=True, timeout=180)
        write_json(folder / "run.json", report)
        require(report["ok"] and not any(report["released"].values()), report.get("errors"))
        shots = []
        for s in report["snapshots"]:
            f = s["frame"]
            info = s["state"]["resources"]["gpu"]["stage"]["clouds"]
            require(info["enabled"] == (f != 1) and (info["bytes"] > 0) == (f != 1), info)
            require((info["shadowSize"] > 0) == (name == "hill" and f != 1), info)
            require((info["waterWidth"] > 0) == (name == "horizon" and f != 1), info)
            with Image.open(folder / f"f{f}.png") as img:
                shots.append(np.asarray(img.convert("RGB"), dtype=float)[..., 0])
        return shots

    sky, off, still, sail, drift = trial("horizon")

    def error(x, y):
        return float(np.abs(x - y).mean())

    print("sky", sky.std(), off.max(), error(sky, still), error(sky, sail), error(sail, drift), flush=True)
    require(sky.std() > 45 and off.max() < 2 and np.array_equal(sky, still), "cloud disposal or paused motion")
    # The smallest erosion cells evolve within a moving cloud bank.
    # A camera riding the wind should still remove most of the change.
    require(
        error(sail, drift) > 2 and error(sky, sail) < error(sail, drift) * 0.1, "cloud wind does not follow world space"
    )

    # Undo the flat sea's Fresnel response to compare density at the
    # same sky direction. Ignore the first few pixels on the horizon.
    def decode(x):
        return np.where(x > 10, ((x / 255 + 0.055) / 1.055) ** 2.4, x / (255 * 12.92))

    yy, xx = np.indices((H // 2, W))
    scale = 0.5 * H / np.tan(np.deg2rad(30))
    cosine = (yy + 0.5) / np.sqrt((yy + 0.5) ** 2 + (xx - W // 2) ** 2 + scale**2)
    reflected = decode(sky[H // 2 :]) / (0.02037 + 0.97963 * (1 - cosine) ** 5)
    direct = decode(sky[: H // 2][::-1])
    region = np.s_[30:-2, 15:-15]
    corr = np.corrcoef(reflected[region].flatten(), direct[region].flatten())[0, 1]
    print("clouds over still water", corr, flush=True)
    require(corr > 0.9, "reflected sky does not match camera projection")
    shade, clear, rest, _, wind = trial("hill")
    print(
        "shadow", shade.min(), clear.min(), clear.max(), shade.max(), error(shade, rest), error(wind, rest), flush=True
    )
    require(
        clear.std() < 1 and clear.mean() - shade.min() > 17 and shade.std() > 3 and np.array_equal(shade, rest),
        "shadow strength",
    )
    require(error(wind, rest) > 0.4, "stationary shadow")

    steps = [dict(op="set", path="/config/slice", value=True)]
    for frame in range(1, 9):
        steps.extend([dict(op="advance", frames=1), dict(op="capture", name=f"z{frame}", gameOnly=True)])
    folder = reports / "slice"
    script = dict(scene="scenes/slice.json", windowsRenderer="d3d12", steps=steps)
    report = execute(p, "windows", binary, script, folder, render=True, timeout=120)
    require(report["ok"] and not any(report["released"].values()), report.get("errors"))
    layers = []
    for frame in range(1, 9):
        with Image.open(folder / f"z{frame}.png") as img:
            layers.append(np.asarray(img.convert("L"), dtype=float))
    averages = [image.mean() for image in layers]
    print("cloud depth", np.round(averages, 2), flush=True)
    require(not layers[0].any() and min(np.diff(averages[:-1])) > 1, averages)
    require(averages[-1] > 40 and error(*layers[-2:]) < 0.15, "cloud clipping at distant geometry")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--reports", type=Path, required=True)
    parser.add_argument("--jobs", "-j", type=int, default=3)
    args = parser.parse_args()
    run(args.work.resolve(), args.reports.resolve(), args.jobs)
