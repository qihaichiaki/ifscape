"""Numerically check native temporal reconstruction against high-resolution coverage."""

from __future__ import annotations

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
    local f=c.frame
    if c.held("U") then
        -- Both the water and its bed are still. Only the submerged gold
        -- slats move. The blue bed must reappear between them on each tick.
        if f==1 then
            c.camera3D({eye={0,7,.08},target={0,0,0}})
            c.environment({temporalAA=not c.held("N"),samples=2})
            c.ocean({height=0,waveHeight=0,reflection=0,clarity=2,foamWidth=0})
            c.set("wall",{position={0,-.45,0},scale={12,.1,8},color="#174d66"})
        end
        for i=0,67 do
            c.set("bar"..i,{position={-3.32+i*.073+f*.044,-.105,0},
                  scale={.035,.085,1.91},rotation={0,17,0},color="#ffcc22"})
        end
        return
    end
    if c.held("R") then
        if f==1 then c.environment({renderScale=.667}) end
        if f==52 then c.environment({renderScale=.5}) end
        if f==53 then c.environment({renderScale=1}) end
    end
    if c.held("L") then
        -- The distant, subpixel highlight can only be seen on part of the
        -- jitter pattern. The wall's synchronized pulses must stay sharp.
        if f==1 then
            for i=0,67 do c.set("bar"..i,{visible=false}) end
            c.set("slider",{visible=true,color="#ffffff",position={.0078125,0,.025},scale={.007,1.7,.01}})
        end
        c.set("wall",{color=(f>=21 and f<29 and f%2==1) and "#aaaaaa" or "#191919"})
        if f==33 then c.set("slider",{visible=false}) end
        return
    end
    if f==1 and c.held("M") then c.environment({samples=4}) end
    if f==1 and c.held("G") then
        for i=0,67 do c.set("bar"..i,{color="#b4b4b490"}) end
    end
    if f>=27 and f<=44 then
        local x=(f-26)*.008
        c.camera3D({eye={x,0,8},target={x,0,0}})
        c.set("slider",{position={-1.65+.24*(f-27),0,1},visible=f<40})
    end
    if f==46 then c.camera3D({eye={6,0,8},target={6,0,0}}) end
    if f==47 then c.camera3D({ortho=false,eye={0,0,8},target={0,0,0}}) end
    if f==52 then c.environment({temporalAA=false}) end
    if f==53 then c.environment({temporalAA=true}) end
    if f==61 then c.camera3D({eye={0,2,8},aperture=2,focus=8}) c.ocean({height=-1,reflection=.2}) end
    if f==63 then c.environment({samples=1}) end
    if f==65 then c.environment({samples=2}) end
    if f==67 then c.ocean(false) c.environment({samples=4}) end
  end,
  draw=function(c)
    c.rect(7,4,16,5,c.frame%2==0 and "#00ff00" or "#0000ff",0)
  end
}
"""


def fixture(root):
    script = root / "assets/scripts/main.lua"
    script.parent.mkdir(parents=True, exist_ok=True)
    script.write_text(SCRIPT, encoding="utf-8")
    write_json(
        root / "game.json",
        dict(
            id="temporal",
            title="TAA",
            width=448,
            height=288,
            scene="scenes/slats.json",
            script="assets/scripts/main.lua",
        ),
    )
    camera = dict(eye=[0, 0, 8], target=[0, 0, 0], ortho=True, height=4.5, near=0.1, far=40)
    env = dict(
        shadows=False,
        bloom=0,
        ambientOcclusion=0,
        fxaa=False,
        vignette=0,
        samples=1,
        fogStart=30,
        fogEnd=55,
        temporalAA=True,
        temporalSharpness=0,
    )

    def model(color):
        return dict(model="@cube", color=color, unlit=True)

    entities = [
        dict(id="wall", position=[0, 0, -0.1], scale=[24, 14, 0.2], mesh=model("#191919")),
        dict(id="slider", position=[-2, 0, 1], visible=False, scale=[0.76, 1.7, 0.1], mesh=model("#bf1010")),
    ]
    entities.extend(
        dict(
            id=f"bar{i}",
            position=[-2.72 + i * 0.081, 0, 0.3],
            scale=[0.012, 3.1, 0.023],
            rotation=[0, 0, 11.57],
            mesh=model("#b4b4b4"),
        )
        for i in range(68)
    )
    write_json(root / "scenes/slats.json", dict(name="slats", camera3d=camera, environment=env, entities=entities))
    return Project.load(str(root))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--reports", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--renderer", choices=("gl43", "d3d12"), default="d3d12")
    args = parser.parse_args()
    work, reports = args.work.absolute(), args.reports.absolute()
    project = fixture(work / "map")
    binary = build(project, "windows", work / "build", clean=False, no_build=False, quiet=True, jobs=args.jobs)

    def run(key, steps, history=None, backend=args.renderer):
        script = dict(steps=steps, windowsRenderer=backend)
        if history:
            script["renderHistory"] = history
        report = execute(project, "windows", binary, script, reports / key, render=True, timeout=90)
        write_json(reports / key / "run.json", report)
        require(report["ok"] and not any(report["released"].values()), report.get("errors"))
        return report

    def capture(f):
        return dict(op="capture", name=f"f{f}", gameOnly=True)

    def advance(n):
        return dict(op="advance", frames=n)

    def image(key, f):
        with Image.open(reports / key / f"f{f}.png") as im:
            return np.asarray(im.convert("RGB"), dtype=np.float32)

    def stages(report):
        return {shot["frame"]: shot["state"]["resources"]["gpu"]["stage"] for shot in report["snapshots"]}

    plain = run("single", [advance(24), capture(24)])
    require(not plain["final"]["resources"]["gpu"]["stage"]["temporal"]["enabled"], "isolated image changed")
    steps = []
    last = 0
    for f in (*range(48), 51, 52, 53, 60):
        if f > last:
            steps.append(advance(f - last))
        steps.extend([capture(f), dict(op="snapshot", name=str(f))])
        last = f
    steps.append(capture("repeat"))
    full = run("full", steps, 1)
    # An exception after a reset must still publish exactly the earlier
    # frames, with the same pixels as uninterrupted temporal playback.
    partial = dict(
        steps=[capture(0), advance(1), capture(1), dict(op="reset"),
               dict(op="set", path="/bad", value=1), capture(2)],
        windowsRenderer=args.renderer, renderHistory=1,
    )
    failed = execute(project, "windows", binary, partial, reports / "partial", render=True, timeout=90)
    require(not failed["ok"] and "step 4:" in str(failed["errors"]), failed["errors"])
    require([c["sha256"] for c in failed["captures"]] == [c["sha256"] for c in full["captures"][:2]],
            "lost or reordered earlier captures on failure")
    stage = stages(full)
    require(stage[24]["temporal"]["samples"] == 25, stage[24])
    if args.renderer == "d3d12":
        require(stage[24]["indirectPasses"] == 1 and stage[24]["drawCandidates"] == 69, stage[24])
    else:
        require(stage[24]["savedDraws"] >= 66, stage[24])
    require(stage[33]["temporal"]["moving"] == 1 and stage[33]["temporal"]["tracked"] == 70, stage[33])
    require(stage[46]["temporal"]["reset"] == stage[47]["temporal"]["reset"] == "camera", stage[46])
    # 59 is the requested warm-up draw after a six-tick gap. It is
    # the first centered frame, and the capture at 60 is the second.
    require(stage[60]["temporal"]["samples"] == 2, stage[60])
    require(not stage[52]["temporal"]["enabled"] and stage[53]["temporal"]["samples"] == 1, stage[53])
    if args.renderer == "d3d12":
        inactive = stage[52]["temporal"]
        require(not inactive["upscaling"] and inactive["inputSize"] == inactive["outputSize"] == [448, 288], inactive)
        # Fixed simulation, four distinct display instants in tick 30.
        # Slider and camera advance by .24 m and .008 m respectively.
        phases = [advance(30)]
        for i in (1, 2, 3, 4, 5):
            phases.extend([dict(capture(i), subframe=min(i, 4) / 4), dict(op="snapshot", name=str(i))])
        phases.extend([advance(16), dict(capture(6), subframe=.25), dict(op="snapshot", name="cut")])
        smooth = run("subframe", phases, 2)
        shots = [s["state"]["resources"]["gpu"]["stage"] for s in smooth["snapshots"]]
        require([s["temporal"]["samples"] for s in shots] == [3, 4, 5, 6, 6, 1], "subframe temporal history")
        require([s["displayDelayTicks"] for s in shots] == [.75, .5, .25, 0, 0, 0], "display timing or cut")
        require(smooth["captures"][3]["sha256"] == smooth["captures"][4]["sha256"], "subframe repeat")
        centers = []
        for i in range(1, 5):
            frame = image("subframe", i)
            centers.append(np.where(frame[100:180, :, 0] - frame[100:180, :, 1] > 90)[1].mean())
        require(np.allclose(np.diff(centers), 64 * (.24 - .008) / 4, atol=.85), centers)
    require(full["captures"][-1]["sha256"] == full["captures"][-2]["sha256"], "repeat modified history")
    mixed_steps = [dict(op="key", key="M", down=True), *steps]
    for f in range(61, 69):
        mixed_steps.extend([advance(1), capture(f), dict(op="snapshot", name=str(f))])
    mixed = run("hybrid", mixed_steps, 1)
    combined = stages(mixed)
    if combined[1]["samples"] > 1:
        for f in (1, 24, 32, 47, 60, 61, 62, 68):
            row = combined[f]
            require(row["temporal"]["coverage"] == row["samples"] > 1, (f, row))
        require(combined[1]["temporal"]["reset"] == combined[63]["temporal"]["reset"] == "coverage", combined[63])
        require(combined[63]["samples"] == 1 and combined[64]["temporal"]["samples"] == 2, combined[64])
        require(combined[24]["targetBytes"] > stage[24]["targetBytes"], combined[24])
        require(
            mixed["captures"][len(full["captures"]) - 1]["sha256"]
            == mixed["captures"][len(full["captures"]) - 2]["sha256"],
            "repeated hybrid capture changed",
        )
        require(not np.array_equal(image("hybrid", 61), image("hybrid", 68)), "sea was not composited")
        require(abs(image("hybrid", 40)[:, :, 0] - image("hybrid", 40)[:, :, 1])[20:, :].max() <= 1, "hybrid ghost")
    sparse = run(
        "sparse",
        [
            advance(22),
            dict(op="tap", key="SPACE"),
            capture(24),
            dict(op="pause", value=True),
            advance(99),
            dict(op="step", frames=2),
            capture(26),
        ],
        24,
    )
    require(sparse["renderHistory"] == dict(previous=24, warmupDraws=25), sparse.get("renderHistory"))
    for f in (24, 26):
        require(np.array_equal(image("full", f), image("sparse", f)), ("wrong sampling clock", f))
    for f in (27, 28, 39, 40, 46):
        im = image("full", f)
        require(im[6, 10, 1 + f % 2] == 255 and im[6, 10, 2 - f % 2] == 0, ("HUD blended", f))
        if f >= 40:
            require(abs(im[:, :, 0] - im[:, :, 1])[20:, :].max() <= 1, ("trailing red", f))
    # Compare reconstructed coverage with 16 subpixel samples from a 4x
    # larger unfiltered native render. Exclude the HUD and slat end caps.
    pan = [advance(24), capture(24), advance(2)]
    for f in range(27, 45):
        pan.extend([advance(1), capture(f)])
    run("raw", pan)
    if args.renderer == "d3d12":
        lower = [dict(op="key", key="R", down=True), *steps]
        reconstructed = run("upscale", lower, 1)
        scales = stages(reconstructed)
        for f, dim in ((24, [299, 192]), (52, [224, 144]), (53, [448, 288])):
            row = scales[f]["temporal"]
            require(row["inputSize"] == dim and row["outputSize"] == [448, 288], row)
            require(row["upscaling"] == (f != 53), row)
            if f >= 52:
                require(row["samples"] == 1 and row["reset"] == "resize", row)
        for f in (24, 31, 39, 40):
            require(np.array_equal(image("upscale", f)[4:9, 7:23], image("full", f)[4:9, 7:23]), f)
        vanished = image("upscale", 40)[20:]
        require(abs(vanished[:, :, 0] - vanished[:, :, 1]).max() <= 1, "upscaled red trail")
        if combined[1]["samples"] > 1:
            run("upscaleMS", [lower[0], mixed_steps[0], *pan], 12)
            cleared = image("upscaleMS", 40)[20:]
            require(abs(cleared[:, :, 0] - cleared[:, :, 1]).max() <= 1, "multisample red trail")
        flashes = [dict(op="key", key="L", down=True), advance(8)]
        for frame in range(9, 42):
            flashes.extend([advance(1), capture(frame)])
        run("flashes", flashes, 8)
        row = [image("flashes", i)[144] for i in range(9, 42)]
        line = [round(float(a[224, 0])) for a in row]
        wall = [round(float(a[124, 0])) for a in row]
        require(min(line[:12]) > 120 and np.ptp(line[:12]) <= 38, ("unstable thin glint", line))
        pulses = [25] * 12 + [170, 25] * 4 + [25] * 13
        require(np.max(np.abs(np.subtract(wall, pulses))) <= 1, ("muted strobe", wall))
        require(max(line[-3:]) <= 26, ("vanished glint persisted", line))
        # The same slats while fading into the scene. Keep their edges
        # multisampled without feeding the glass back into temporal history.
        glass = [dict(op="key", key="G", down=True), advance(24), capture(24)]
        glass4 = [dict(op="key", key="M", down=True), *glass]
        run("glass", glass)
        run("glass4", glass4)
        run("glassHistory", glass4, 12)
        water = [dict(op="key", key="U", down=True), advance(16), capture(16)]
        for f in range(17, 22):
            water.extend([advance(1), capture(f)])
        run("submerged", water, 12)
        run("submergedRaw", [dict(op="key", key="N", down=True), *water])
    game = project.game.copy()
    game.update(width=448 * 4, height=288 * 4)
    write_json(binary / "data/game.json", game)
    run("supersample", pan)
    if args.renderer == "d3d12":
        run("glassGold", glass)

    def linear(im):
        return ((im[:, :, 0] / 255 + 0.055) / 1.055) ** 2.4

    gold = linear(image("supersample", 24)).reshape(288, 4, 448, 4).mean(axis=(1, 3))
    area = np.s_[64:224, 90:358]

    def error(im):
        return float(np.abs((linear(im) - gold)[area]).mean())

    raw = error(image("single", 24))
    filtered = [error(image("full", f)) for f in range(16, 27)]

    # Compare the change in residual over time, not the absolute change
    # of consecutive frames (the camera and foreground really did move).
    def pan_errors(key):
        residual = []
        for f in range(27, 45):
            reference = linear(image("supersample", f)).reshape(288, 4, 448, 4).mean(axis=(1, 3))
            residual.append((linear(image(key, f)) - reference)[area])
        return dict(error=float(np.abs(residual).mean()), flicker=float(np.abs(np.diff(residual, axis=0)).mean()))

    unfiltered = pan_errors("raw")
    temporal = pan_errors("full")
    summary = dict(raw=raw, filtered=filtered, ratio=max(filtered) / raw, panRaw=unfiltered, panTemporal=temporal)
    if args.renderer == "d3d12":
        # The raw reference is aliased, but it never carries colour from
        # a previous position. A blank water-only image must also fail.
        wet = np.s_[76:212, 60:380]
        diff = []
        for f in range(16, 22):
            ref = image("submergedRaw", f)[wet]
            require(np.std(ref[..., 0]) > 60, "missing refracted stripes")
            diff.append(np.abs(image("submerged", f)[wet] - ref))
        summary["submergedMeanError"] = float(np.mean(diff))
        require(summary["submergedMeanError"] < 17, "stale history through water")
        scaledStill = error(image("upscale", 24))
        scaledPan = pan_errors("upscale")
        summary.update(upscaledStill=scaledStill, upscaledMoving=scaledPan)
        require(scaledStill < 0.025 and scaledPan["flicker"] < unfiltered["flicker"], summary)
        if combined[1]["samples"] > 1:
            hardware = pan_errors("upscaleMS")
            stationary = error(image("upscaleMS", 24))
            summary.update(upscaledMSStill=stationary, upscaledMSMoving=hardware)
            require(stationary < scaledStill and hardware["error"] < scaledPan["error"], summary)
            require(hardware["flicker"] < scaledPan["flicker"], summary)
        glass_ref = linear(image("glassGold", 24)).reshape(288, 4, 448, 4).mean(axis=(1, 3))
        glass_errors = {
            key: float(np.abs((linear(image(key, 24)) - glass_ref)[area]).mean())
            for key in ("glass", "glass4", "glassHistory")
        }
        summary["translucent"] = glass_errors
        require(
            glass_errors["glass"] > 0.01
            and max(glass_errors["glass4"], glass_errors["glassHistory"]) < 0.6 * glass_errors["glass"],
            glass_errors,
        )
    if combined[1]["samples"] > 1:
        hybrid = pan_errors("hybrid")
        summary.update(hybrid=hybrid, hybridStill=error(image("hybrid", 24)))
        require(summary["hybridStill"] < raw * 0.55, "lost stationary hybrid coverage")
        require(hybrid["error"] < unfiltered["error"] and hybrid["flicker"] < unfiltered["flicker"], hybrid)
    print(summary, flush=True)
    write_json(reports / "coverage.json", summary)
    require(max(filtered) < raw * 0.55, "insufficient thin-edge coverage")
    require(temporal["error"] < unfiltered["error"] * 0.90, "moving edges lost detail")
    require(temporal["flicker"] < unfiltered["flicker"] * 0.85, "moving edges flicker")


if __name__ == "__main__":
    main()
