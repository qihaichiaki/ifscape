"""Measure Snell refraction, reflected silhouettes and agreement with waterAt."""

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

W, H = 801, 501
SCRIPT = """
return {
    update=function(c) end,
    afterPhysics=function(c)
        local o=c.ocean()
        if not o or o.waveHeight==0 then return end
        for u=-5,5 do
            for v=-4,4 do
                for k=0,1 do
                    local x=u*.6+k*.08
                    local z=v*.53
                    local h=c.waterAt(x,z).height
                    c.set("p"..u.."x"..v.."x"..k, {position={x,h+(.002*k-.001)-.001,z}})
                end
            end
        end
    end
}
"""


def fixture(root):
    path = root / "assets/scripts/main.lua"
    path.parent.mkdir(exist_ok=True, parents=True)
    path.write_text(SCRIPT, encoding="utf-8")
    write_json(
        root / "game.json",
        dict(
            id="waterline",
            title="Waterline",
            width=W,
            height=H,
            scene="scenes/bed.json",
            script="assets/scripts/main.lua",
        ),
    )
    camera = dict(eye=[0, 3, 4], target=[0, 0, 0], fov=42, near=0.05, far=55, height=4)
    env = dict(
        ambient="#000000",
        sky="#000000",
        ground="#000000",
        horizon="#000000",
        shadows=False,
        intensity=0,
        fogStart=44,
        fogEnd=55,
        bloom=0,
        samples=1,
        fxaa=False,
        ambientOcclusion=0,
        vignette=0,
        temporalAA=True,
    )
    ocean = dict(waveHeight=0, reflection=0, foamWidth=0, deep="#000000", shallow="#000000", clarity=60)

    def box(key, pos, size, color):
        return dict(
            id=key, position=pos, scale=size, mesh=dict(model="@cube", castShadow=False, unlit=True, color=color)
        )

    def scene(name, items):
        write_json(
            root / f"scenes/{name}.json", dict(name=name, camera3d=camera, environment=env, entities=items, ocean=ocean)
        )

    bars = [
        box(f"slat{j}", [(j + 0.5) * 0.46, -2.05, 0], [0.46, 0.1, 45], ("#df0000", "#00df00")[j % 2])
        for j in range(-32, 32)
    ]
    for ortho in (False, True):
        camera["ortho"] = ortho
        scene("parallel" if ortho else "bed", bars)
    camera["ortho"] = False
    ocean["reflection"] = 1
    scene("mirror", [box("sail", [0, 3, -4], [2, 1.5, 0.02], "#ff0000")])
    scene("empty", [])
    ocean.update(reflection=0, clarity=0.001, waveHeight=0.48, speed=1.6, waveScale=0.84)
    camera.update(ortho=True, eye=[0, 6, 0], up=[0, 0, -1], height=H * 0.01)
    stakes = [
        box(f"p{u}x{v}x{k}", [0, 0, 0], [0.014, 0.002, 0.014], "#ffffff")
        for u in range(-5, 6)
        for v in range(-4, 5)
        for k in (0, 1)
    ]
    scene("buoys", stakes)
    ocean.update(deep="#ffffff", shallow="#ffffff", waveHeight=0)
    env.update(shadows=True, intensity=2, sun="#ffffff", direction=[2, 1, 0], sunSize=1.5, shadowSoftness=0)
    panel = [box("panel", [4, 2, 0], [0.68, 0.002, 2], "#000000")]
    panel[0]["mesh"]["castShadow"] = True
    scene("umbra", panel)
    env["shadowSoftness"] = 1
    scene("penumbra", panel)
    return Project.load(str(root))


def rays(parallel):
    yy, xx = np.indices((H, W), dtype=float)
    x = (xx - W // 2)[..., None]
    y = (H // 2 - yy)[..., None]
    plane = x * [1, 0, 0] + y * [0, 0.8, -0.6]
    if parallel:
        origin = [0, 3, 4] + (4 / H) * plane
        direction = np.broadcast_to([0, -0.6, -0.8], plane.shape)
    else:
        origin = np.broadcast_to([0, 3, 4], plane.shape)
        direction = [0, -0.6, -0.8] + (2 / H * np.tan(np.deg2rad(21))) * plane
        direction /= np.linalg.norm(direction, axis=-1, keepdims=True)
    return origin - direction * (origin[..., 1:2] / direction[..., 1:2]), direction


def run(work, reports, jobs):
    project = fixture(work / "game")
    binary = build(project, "windows", work / "windows", clean=False, no_build=False, quiet=True, jobs=jobs, dev=True)

    def trial(name, ticks=(0,), history=0):
        out = reports / name
        steps = []
        last = 0
        for f in ticks:
            if f != last:
                steps.append(dict(op="advance", frames=f - last))
            last = f
            steps.extend([dict(op="capture", name=f"f{f}", gameOnly=True), dict(op="snapshot", name=str(f))])
        script = dict(scene=f"scenes/{name}.json", windowsRenderer="d3d12", steps=steps)
        if history:
            script["renderHistory"] = history
        report = execute(project, "windows", binary, script, out, render=True, timeout=90)
        write_json(out / "run.json", report)
        require(report["ok"] and not any(report["released"].values()), report.get("errors"))
        for sample in report["snapshots"]:
            stats = sample["state"]["resources"]["gpu"]["stage"]["ocean"]
            require(
                stats["enabled"] and stats["rayTracing"] == (name != "empty") and stats["motion"] == bool(history),
                stats,
            )
            require((stats["shadowBytes"] > 0) == (name == "penumbra"), stats)
        images = []
        for f in ticks:
            with Image.open(out / f"f{f}.png") as image:
                images.append(np.asarray(image.convert("RGB"), dtype=float))
        return images

    for parallel in (False, True):
        image = trial("parallel" if parallel else "bed")[0]
        p, d = rays(parallel)
        sine = d[..., (0, 2)] / 1.333
        cosine = np.sqrt(1 - (sine**2).sum(axis=-1))
        u = (p[..., 0] + 2 * sine[..., 0] / cosine) / 0.46
        good = np.abs(u - u.round()) > 0.008
        expect = np.floor(u).astype(int) % 2
        hit = (image[..., 1] > image[..., 0]) == expect
        coverage = hit[good].mean()
        print("parallel" if parallel else "perspective", coverage, image.max(axis=-1).min(), flush=True)
        require(coverage > 0.9999 and image.max(axis=-1).min() > 150, "incorrect refraction")

    mirror = trial("mirror")[0]
    p, d = rays(False)
    d = d * [1, -1, 1]
    with np.errstate(divide="ignore"):
        inv = 1 / d
    low = ([-1, 2.25, -4.01] - p) * inv
    high = ([1, 3.75, -3.99] - p) * inv
    inside = np.minimum(low, high).max(axis=-1) < np.maximum(low, high).min(axis=-1)
    visible = mirror[..., 0] > 14
    print("mirror", int(inside.sum()), int(visible.sum()), int((inside != visible).sum()), flush=True)
    require(inside.sum() > 9000 and (inside != visible).sum() < 20, "incorrect offscreen reflection")
    trial("mirror", (3, 15, 32), 16)
    trial("empty", (0, 9), 8)
    sharp = trial("umbra")[0]
    soft = trial("penumbra", (0, 16), 16)
    for image in (sharp, *soft):
        strip = image[230:270, 320:480, 0].mean(axis=0)
        transition = np.count_nonzero((strip > 22) & (strip < 136))
        print("sun", round(strip[80], 2), round(strip[0], 2), transition, flush=True)
        require(strip[80] < 12 and strip[0] > 142, "shadow did not reach the water")
        require((transition < 3) if image is sharp else (transition > 22), "incorrect penumbra")
    # Orthographic pixel centres are precisely one centimetre apart. The
    # white pins in each pair straddle the CPU water height by 1 mm.
    for image in trial("buoys", (1, 23, 57, 157)):
        yy, xx = np.mgrid[-4:5, -5:6]
        under = image[H // 2 + 53 * yy, W // 2 + 60 * xx, 0]
        above = image[H // 2 + 53 * yy, W // 2 + 60 * xx + 8, 0]
        # With unit radiance and zero scatter we can recover the optical
        # distance to each submerged pin, including the bend of the ray.
        transmitted = ((under / 255 + 0.055) / 1.055) ** 2.4
        millimetres = -np.log(transmitted) / 2.06
        print("surface mm", millimetres.min(), millimetres.max(), above.min(), flush=True)
        require(
            np.abs(millimetres - 1).max() < 0.22 and above.min() > 230, "waterAt and rendered displacement disagree"
        )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--work", type=Path, required=True)
    p.add_argument("--reports", type=Path, required=True)
    p.add_argument("--jobs", "-j", type=int, default=3)
    args = p.parse_args()
    run(args.work.resolve(), args.reports.resolve(), args.jobs)
