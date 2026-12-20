"""Quantile metering, asymmetric adaptation, cuts and exposure-independent UI."""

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

W, H = 768, 432
TICKS = [7, 8, 13, 19, 20, 31, 32, 37, 38, 43, 44, 45]
SCRIPT = """
return {
 update=function(c)
   local f=c.frame
   if c.held("T") then
     if f==8 or f==38 then c.set("light",{position={0,0,1}}) end
     if f==20 then c.set("light",{position={32,0,1}}) end
     if f==32 then c.set("black",{position={0,0,2}}) end
     if f==38 then
       c.set("black",{position={32,0,2}})
       c.camera3D({eye={4,0,6},target={4,0,0}})
     end
     if f==44 then c.environment({autoExposure=false}) end
     if f==45 then c.environment({autoExposure={minEV=-.5,maxEV=.5}}) end
   end
 end,
 draw=function(c)
   c.rect(0,0,768,176,"#ffffff")
 end
}
"""


def rectangle(name, x, z, width, color):
    return dict(id=name, position=[x, 0, z], scale=[width, 12, 0.1], mesh=dict(model="@cube", unlit=True, color=color))


def fixture(root):
    script = root / "assets/scripts/main.lua"
    script.parent.mkdir(parents=True, exist_ok=True)
    script.write_text(SCRIPT, encoding="utf8")
    write_json(
        root / "game.json",
        dict(id="eyetest", title="Eye", width=W, height=H, scene="scenes/timed.json", script="assets/scripts/main.lua"),
    )
    camera = dict(eye=[0, 0, 6], target=[0, 0, 0], ortho=True, height=4.32, near=0.05, far=50)
    base = rectangle("dark", 0, 0, 24, "#404040")
    moving = [base, rectangle("light", 32, 1, 24, "#d0d0d0"), rectangle("black", 32, 2, 24, "#000000")]
    flash = [base, rectangle("flash", 0, 1, 0.38, "#ffffff")]
    split = [base, rectangle("band", 0, 1, 3.84, "#d0d0d0")]
    settings = dict(
        ambient="#000000",
        sky="#000000",
        ground="#000000",
        horizon="#000000",
        intensity=0,
        shadows=False,
        bloom=0,
        fxaa=False,
        vignette=0,
        ambientOcclusion=0,
        samples=1,
        fogStart=40,
        fogEnd=50,
    )
    timed = dict(toLight=0.1, toDark=0.2)
    for name, entities, meter, extra in [
        ("timed", moving, timed, {}),
        ("scaled", moving, timed, dict(samples=4, renderScale=0.67)),
        ("flash", flash, dict(center=0), {}),
        ("uniform", split, dict(center=0, low=0, high=1), {}),
        ("center", split, dict(center=1, low=0, high=1), {}),
        ("trim", moving, timed, dict(exposure=-1)),
        ("fixed", moving, False, dict(exposure=1)),
    ]:
        write_json(
            root / f"scenes/{name}.json",
            dict(
                name=name, camera3d=camera, entities=entities, environment=dict(settings, autoExposure=meter, **extra)
            ),
        )
    return Project.load(str(root))


def run(work, reports, jobs):
    project = fixture(work / "game")
    binary = build(project, "windows", work / "windows", clean=False, no_build=False, quiet=True, jobs=jobs, dev=True)
    for mode in ("timed", "scaled", "flash", "uniform", "center", "trim", "fixed"):
        timed = mode in ("timed", "scaled")
        ticks = TICKS if timed else [7]
        out = reports / mode
        steps = [dict(op="key", key="T", down=True)] if timed else []
        last = 0
        for tick in ticks:
            steps.append(dict(op="advance", frames=tick - last))
            steps.append(dict(op="capture", name=f"f{tick}", gameOnly=True))
            steps.append(dict(op="snapshot", name=str(tick)))
            if tick == 13:
                steps.append(dict(op="capture", name="again", gameOnly=True))
            last = tick
        script = dict(windowsRenderer="d3d12", scene=f"scenes/{mode}.json", renderHistory=16, steps=steps)
        report = execute(project, "windows", binary, script, out, render=True, timeout=90)
        write_json(out / "run.json", report)
        require(report["ok"] and not any(report["released"].values()), report["errors"])
        measure(mode, out, report, ticks)


def grey(code):
    return ((code / 255 + 0.055) / 1.055) ** 2.4


def expected_code(light):
    if light > 0.63:
        h = light - 0.63
        light = 0.63 + 0.37 * h / (0.37 + h)
    return (1.055 * light ** (1 / 2.4) - 0.055) * 255 if light > 0.0031308 else light * 12.92 * 255


def measure(mode, out, report, ticks):
    dark = np.log2(0.18 / grey(64))
    light = np.log2(0.18 / grey(208))
    start = light + (dark - light) * 0.25
    holds = dark + (start - dark) * 0.5
    errors = []
    for tick, snap in zip(ticks, report["snapshots"], strict=True):
        meter = snap["state"]["resources"]["gpu"]["stage"]["post"]["meter"]
        image = np.asarray(Image.open(out / f"f{tick}.png").convert("RGB"))
        require(image[1:175].min() == 255, (mode, tick, "canvas changed"))
        brightness = grey(64)
        expected = dark
        if mode in ("timed", "scaled"):
            if 8 <= tick < 20:
                expected = light + (dark - light) * 2 ** (-(tick - 7) / 6)
                brightness = grey(208)
            elif 20 <= tick < 32:
                expected = dark + (start - dark) * 2 ** (-(tick - 19) / 12)
            elif 32 <= tick < 38:
                brightness = 0
                expected = holds
                require(meter["luminance"] == 0, (mode, "blackout", meter))
            elif tick >= 38:
                brightness = grey(208)
                expected = {44: 0, 45: -0.5}.get(tick, light)
            if tick == 13:
                duplicate = np.asarray(Image.open(out / "again.png").convert("RGB"))
                require(np.array_equal(image, duplicate), (mode, "repeated exposure"))
            if tick in (38, 45):
                require(meter["reset"], (mode, "no reset", meter))
        elif mode in ("uniform", "center"):
            # The inner half is bright. Integrate the analytic weight along
            # x (the product's vertical factor cancels).
            x = (np.arange(512) + 0.5) / 256 - 1
            weights = np.exp2(-3 * x * x) if mode == "center" else np.ones_like(x)
            ratio = weights[np.abs(x) < 0.5].sum() / weights.sum()
            expected = light * ratio + dark * (1 - ratio)
        elif mode == "fixed":
            expected = 0
        enabled = mode != "fixed" and tick != 44
        require(meter["enabled"] == enabled, (mode, tick, meter))
        if enabled:
            require(meter["frame"] == tick, (mode, tick, meter))
            errors.append(abs(meter["ev"] - expected))
            require(errors[-1] < 0.006, (mode, tick, expected, meter))
        trim = {"fixed": 1, "trim": -1}.get(mode, 0)
        wanted = expected_code(brightness * 2 ** (expected + trim))
        actual = float(image[200:300, 80:160, 0].mean())
        require(abs(actual - wanted) < 1, (mode, tick, wanted, actual))
    print(f"{mode}: {len(ticks)} frames, worst EV error {max(errors, default=0):.5f}", flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--work", type=Path, required=True)
    p.add_argument("--reports", type=Path, required=True)
    p.add_argument("--jobs", "-j", type=int, default=4)
    args = p.parse_args()
    run(args.work.resolve(), args.reports.resolve(), args.jobs)
