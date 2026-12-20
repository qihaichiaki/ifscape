"""Exercise the native painted materials, depth outlines and weather without game assets."""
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
local modes = {"cel", "skin", "face", "hair", "eye", "foliage"}
return {
    update=function(c)
        local f = c.frame
        if f == 1 then
            for i, mode in ipairs(modes) do
                c.material3D(mode, "*", {shading=mode, highlight=.09, rimLight=0,
                    shadeColor="#7a56ba", inkColor="#080519", shadeSoftness=.038})
            end
            c.material3D("face", "*", {shadeMap="assets/threshold.png", shadeThreshold=0})
        elseif f == 2 then
            for _, mode in ipairs(modes) do c.material3D(mode, "*", {inkWidth=4}) end
        elseif f == 3 then
            c.set("face", {rotation={0,180,0}})
        elseif f == 4 then
            c.material3D("cel", "*", {highlight=.94, matcapMap="assets/foil.png", matcapStrength=1.8})
        elseif f == 5 then
            c.environment({samples=2, temporalAA=true})
        elseif f == 6 then
            c.environment({direction={-.12,.15,-1}, intensity=4, shadows=true,
                           samples=1, temporalAA=false})
            c.set("dust", {visible=true})
        elseif f == 7 then
            c.environment({shafts=.56})
        elseif f == 8 then
            c.environment({shafts=0, clouds=.57})
            c.camera3D({ortho=false, eye={0,1.05,6}, target={0,1.12,0}, fov=55, far=350})
            c.ocean({height=-1.3})
        elseif f == 9 then
            c.environment({cloudShade="#c5a1ff", cloudBands=.92})
            c.ocean({waveBands=1})
        elseif f == 10 then
            c.set("dust", {visible=false})
            c.camera3D({ortho=true, height=4, eye={0,0,6}, target={0,0,0}, far=40})
            c.environment({shadows=false, clouds=0, rampPhase=0})
            c.material3D("skin", "*", {shadeRamp="assets/two.png"})
        elseif f == 11 then
            c.environment({rampPhase=1})
        elseif f == 12 then
            c.environment({temporalAA=true, shadows=true, shadowSoftness=.32, shafts=.5,
                           horizonOcclusion=true, ambientOcclusion=.8, adaptiveRays=true})
        elseif f == 14 then
            c.environment({adaptiveRays=false})
        end
    end
}
"""


def fixture(root):
    assets = root / "assets"
    (assets / "scripts").mkdir(parents=True, exist_ok=True)
    (assets / "scripts/main.lua").write_text(SCRIPT, encoding="utf-8")
    Image.new("RGBA", (32, 32), (128, 128, 0, 0)).save(assets / "threshold.png")
    Image.new("RGB", (32, 32), (255, 213, 161)).save(assets / "foil.png")
    ramp = Image.new("RGB", (16, 2), "#ff4545")
    ramp.paste("#4545ff", (0, 1, 16, 2))
    ramp.save(assets / "two.png")
    write_json(root / "game.json", dict(id="pigment", title="Pigment", width=720, height=360,
               scene="scenes/stage.json", script="assets/scripts/main.lua"))
    models = []
    for i, mode in enumerate(("cel", "skin", "face", "hair", "eye", "foliage")):
        models.append(dict(id=mode, position=[(i-2.5)*1.3, 0, 0], scale=[1.12]*3,
                           mesh=dict(model="@sphere", color="#ffc98e", roughness=.55)))
    models.append(dict(id="dust", visible=False, position=[0, 1.5, 1],
                       particles3d=dict(flow=dict(rate=29, life=2, prewarm=True, box=[4, .2, .2], glow=1))))
    write_json(root / "scenes/stage.json", dict(
        name="stage", entities=models,
        camera3d=dict(eye=[0, 0, 6], target=[0, 0, 0], near=.04, far=40, height=4, ortho=True),
        environment=dict(direction=[.78, .61, .5], intensity=3.2, shadows=False, ambientOcclusion=0,
                         samples=1, fxaa=False, bloom=0, vignette=0, fogStart=20, fogEnd=180,
                         horizon="#9ce0fc", sky="#2469d2", ambient="#9fb7d5")))
    return Project.load(str(root))


def run(work, reports, jobs):
    project = fixture(work / "game")
    exe = build(project, "windows", work / "windows", clean=False, no_build=False, quiet=True, jobs=jobs, dev=True)
    steps = []
    for f in range(15):
        if f:
            steps.append(dict(op="advance", frames=1))
        steps.extend((dict(op="capture", name=f"f{f}", gameOnly=True), dict(op="snapshot", name=str(f))))
    report = execute(project, "windows", exe, dict(steps=steps, windowsRenderer="d3d12", renderHistory=2),
                     reports, render=True, timeout=120)
    write_json(reports / "run.json", report)
    require(report["ok"] and not any(report["released"].values()), report.get("errors"))
    stages = [snap["state"]["resources"]["gpu"]["stage"] for snap in report["snapshots"]]
    require(stages[0]["illustratedDraws"] == 0 and not stages[0]["ink"], "PBR default")
    require(stages[1]["illustratedDraws"] == 6 and not stages[1]["ink"], "six painted modes")
    require(stages[2]["ink"] and stages[5]["ink"], "single and multi-sampled outlines")
    require(stages[7]["effects"]["fieldCandidates"] > 0, "missing sorted particles")
    require(stages[12]["adaptiveShadowTaps"] == 0, "new temporal history must start with full sampling")
    require(stages[13]["adaptiveShadowTaps"] == 6, "missing adaptive shadow refinement")
    require(stages[13]["horizonOcclusion"]["raysPerPixel"] == 2, "unexpected AO budget")
    require(stages[13]["post"]["scatteringWidth"] == 360, "small grids must retain half-width sampling")
    require(stages[14]["adaptiveShadowTaps"] == 0, "switching back to fixed sampling must take effect")
    frames = []
    for f in range(12):
        with Image.open(reports / f"f{f}.png") as image:
            frames.append(np.asarray(image.convert("RGB"), np.float32))

    def changed(a, b, y=slice(None), x=slice(None)):
        return np.count_nonzero(abs(frames[a][y, x] - frames[b][y, x]).max(axis=2) > 6)

    checks = [
        ("bands", changed(0, 1), 16000),
        ("ink", changed(1, 2), 1250),
        ("directional face", changed(2, 3, slice(151, 209), slice(274, 329)), 1600),
        ("view capture", changed(3, 4, slice(151, 209), slice(39, 93)), 1400),
        ("sun shafts after GPU particle sort", changed(6, 7), 8000),
        ("painted clouds", changed(8, 9, slice(0, 100)), 15000),
        ("wave bands", changed(8, 9, slice(289, 359)), 800),
        ("ramp phase", changed(10, 11, slice(156, 204), slice(163, 206)), 1750),
    ]
    for name, count, threshold in checks:
        require(count > threshold, f"{name} changed only {count} pixels")
    print("Validated six painted modes, outlines, optical bands, water and scattering over GPU particles.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--reports", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=3)
    args = parser.parse_args()
    run(args.work.resolve(), args.reports.resolve(), args.jobs)
