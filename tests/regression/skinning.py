"""Compare exact shared poses against per-actor evaluation, including LOD fades, shadows and history."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import shutil
import statistics
import sys
import tempfile

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tests.support.cli import cli
from tests.support.host import require
from toolchain.paths import ROOT, TOOLS
from toolchain.projects.project import Project, build, write_json
from toolchain.projects.validate import validate
from toolchain.sessions.runner import execute

sys.path.insert(0, str(TOOLS / "python"))
from PIL import Image
import numpy as np


SCRIPT = """
return {
  update=function(c)
    if c.frame==1 then
      -- A valid zero-weight overlay forces an independent evaluation
      -- without changing any pose. Keep one active overlay in both modes.
      for i=1,32 do
        if i==1 or c.held("R") then
          c.layer3D("actor"..i,1,{animation="Punch_Jab",root="spine_01",time=.17,weight=i==1 and .8 or 0})
        end
      end
    end
    -- Split and rejoin identical current poses on consecutive frames.
    -- A shared current palette does not imply equal motion history.
    if c.frame==3 or c.frame==4 or c.frame==31 or c.frame==32 then
      for i=2,32 do
        c.animate("actor"..i,"Jog",{time=c.frame%2==1 and .015*i or .12})
      end
    end
    if c.frame==5 then c.set("actor4",{position={-.68,0,-2.6}}) end
    if c.frame==6 then c.set("actor4",{position={-.68,0,2.4}}) end
    local x=.19*math.sin(.33*c.frame)
    c.set("actor5",{position={.68+x,0,2.4}})
    c.camera3D({eye={x,5.25,9.4},target={.32*x,.78,0},fov=c.frame<7 and 43 or 56})
    c.state.hand=c.socket("actor2","hand_r").position
    c.state.distant=c.socket("actor24","hand_r").position
    c.state.crossing=c.socket("actor4","hand_r").position
  end
}
"""


def fixture(root):
    sample = ROOT / "templates/locomotion"
    assets = root / "assets"
    (assets / "scripts").mkdir(parents=True, exist_ok=True)
    shutil.copyfile(sample / "NOTICE.txt", root / "NOTICE.txt")
    for name in ("near", "full"):
        shutil.copyfile(sample / "assets/models/actor.glb", assets / f"{name}.glb")
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        level = Path(tmp) / "level.glb"
        detail = cli(
            "asset", "lod", assets / "near.glb", "--out", level, "--clip", "Jog", "--max-pose-deviation", 0.021
        )
        require(detail["ratio"] == 0.5 and detail["sourceTriangles"] == 13744, detail)
        shutil.copyfile(level, assets / "far.glb")
    (assets / "scripts/main.lua").write_text(SCRIPT, encoding="utf-8")
    write_json(
        root / "game.json",
        dict(
            id="skinprobe",
            title="Pose reuse",
            width=792,
            height=432,
            scene="scenes/field.json",
            script="assets/scripts/main.lua",
        ),
    )
    actors = []
    for i in range(32):
        row, column = divmod(i, 8)
        actors.append(
            dict(
                id=f"actor{i + 1}",
                position=[(column - 3.5) * 1.36, 0, 2.4 - row * 1.6],
                rotation=[0, 12 * column - 42, 0],
                mesh=dict(
                    model="assets/near.glb",
                    lodModel="assets/far.glb",
                    lodDistance=11,
                    fadeDistance=1.8,
                    animation="Jog",
                    time=0,
                    loop=True,
                    speed=1,
                    color=("#ffebba", "#b9f4ff", "#fad4ff", "#cfebff")[i % 4],
                ),
            )
        )
    floor = dict(id="ground", position=[0, -0.05, 0], scale=[70, 0.1, 70], mesh=dict(model="@cube", color="#678198"))
    environment = json.loads((sample / "scenes/main.json").read_text(encoding="utf-8"))["environment"]
    environment.update(shadowCascades=1, shadowSize=13, temporalSharpness=0, fxaa=False, samples=1)
    camera = dict(eye=[0, 5.25, 9.4], target=[0, 0.78, 0], fov=43)
    for scene, temporal in (("field", False), ("history", True), ("hybrid", True), ("full", False)):
        if scene == "full":
            for actor in actors:
                actor["mesh"]["lodModel"] = "assets/full.glb"
        write_json(
            root / f"scenes/{scene}.json",
            dict(
                name=scene,
                camera3d=camera,
                environment=dict(environment, temporalAA=temporal, samples=4 if scene == "hybrid" else 1),
                entities=[*actors, floor],
            ),
        )
    return Project.load(str(root)), detail


def compare_level(project, binary, plan, reduced, folder, summary):
    full_folder = folder.parent / "full-shared"
    full = execute(
        project, "windows", binary, dict(plan, scene="scenes/full.json"), full_folder, render=True, timeout=210
    )
    write_json(full_folder / "run.json", full)
    require(full["ok"] and not any(full["released"].values()), full.get("errors"))
    for high, low in zip(full["snapshots"], reduced["snapshots"], strict=True):
        require(high["frame"] == low["frame"] and high["state"]["state"] == low["state"]["state"], high["frame"])
        a, b = (s["state"]["resources"]["gpu"]["stage"] for s in (high, low))
        original, actual = (r["drawnTrianglesWithShadows"] for r in (a, b))
        require(a["skinning"]["lodRequests"] == b["skinning"]["lodRequests"] and actual < original, high["frame"])
        name = f"frame{high['frame']}.png"
        with Image.open(full_folder / name) as src, Image.open(folder / name) as dst:
            diff = np.abs(
                np.asarray(src.convert("RGB"), dtype=np.int16) - np.asarray(dst.convert("RGB"), dtype=np.int16)
            )
        row = dict(
            fullTriangles=original,
            drawnTriangles=actual,
            mean=float(diff.mean()),
            over32=int((diff.max(axis=2) > 32).sum()),
        )
        summary[f"level-{high['frame']}"] = row
        require(row["mean"] < 0.58 and row["over32"] < 1800, row)
    print("level", row, flush=True)


def run(work, reports, jobs):
    project, level = fixture(work / "project")
    check = validate(project)
    require(check["ok"], check["issues"][:3])
    binary = build(project, "windows", work / "windows", clean=False, no_build=False, quiet=True, jobs=jobs)
    summary = {"level": level}
    for scene in ("field", "history", "hybrid"):
        cases = []
        ticks = list(range(1, 9))
        if scene != "field":
            ticks.extend((31, 32, 33, 34))
        for reference in (True, False):
            key = scene + ("-control" if reference else "-shared")
            folder = reports / key
            steps = [dict(op="key", key="R", down=True)] if reference else []
            previous = 0
            for tick in ticks:
                steps.extend(
                    (
                        dict(op="advance", frames=tick - previous),
                        dict(op="capture", name=f"frame{tick}", gameOnly=True),
                        dict(op="snapshot", name=str(tick)),
                    )
                )
                previous = tick
            if scene == "field":
                steps.append(dict(op="benchmark", frames=24, warmup=6, profile=True, render=True))
            steps.append(dict(op="capture", name="end", gameOnly=True))
            plan = dict(steps=steps, scene=f"scenes/{scene}.json")
            if scene != "field":
                plan["renderHistory"] = 32
            result = execute(project, "windows", binary, plan, folder, render=True, timeout=210)
            write_json(folder / "run.json", result)
            require(result["ok"] and not any(result["released"].values()), result.get("errors"))
            stage = result["final"]["resources"]["gpu"]["stage"]
            tracks = result["final"]["resources"]["animationTracks"]
            require(
                tracks["sets"] == 1 and tracks["keyBytes"] > 0 and tracks["keyBytes"] == tracks["sharedBytes"], tracks
            )
            summary["tracks"] = tracks
            skin = stage["skinning"]
            frames = {s["frame"]: s["state"]["resources"]["gpu"]["stage"] for s in result["snapshots"]}
            if not reference:
                require(frames[2]["skinning"]["shared"] > 0 and frames[3]["skinning"]["shared"] == 0, key)
                require(frames[4]["skinning"]["shared"] > 0, key)
            summary[key] = dict(skin)
            if scene == "field":
                rows = result["frameProfile"]["rows"]
                summary[key]["gatherMs"] = round(statistics.median(row["phases"]["gather"][0] for row in rows), 4)
                if not reference:
                    compare_level(project, binary, plan, result, folder, summary)
            else:
                require(result["captures"][-2]["sha256"] == result["captures"][-1]["sha256"], key)
                if stage["temporal"]["supported"]:
                    moments = {i: row["temporal"] for i, row in frames.items()}
                    require(moments[7]["reset"] == "camera" and moments[8]["samples"] == 2, key)
                    require(moments[5]["invalid"] > 0 and moments[6]["invalid"] > 0, key)
                    if not reference:
                        for join in (4, 32):
                            require(
                                moments[join]["paletteSplits"] > 0 and moments[join + 1]["paletteSplits"] == 0, moments
                            )
                            require(moments[join + 1]["paletteUploads"] < moments[join]["paletteUploads"], moments)
                            require(moments[join]["paletteSnapshots"] < moments[join - 1]["paletteSnapshots"], moments)
            cases.append((folder, stage, skin, result["final"]["state"]["hand"]))
            print(key, summary[key], flush=True)
        (control, prior, before, hand), (shared, current, after, point) = cases
        require(hand == point and before["requests"] == after["requests"] and before["shared"] == 0, cases[0][2])
        require(after["evaluated"] < before["evaluated"] / 2 and after["independent"] > 0, after)
        require(after["lodShared"] > 0 and after["lodRequests"] < after["requests"], after)
        require(after["paletteBytes"] < before["paletteBytes"] and after["savedDraws"] > 0, after)
        require(prior["drawnTrianglesWithShadows"] == current["drawnTrianglesWithShadows"], after)
        if scene != "field" and current["temporal"]["supported"]:
            require(current["temporal"]["moving"] > 0, current["temporal"])
            require(prior["temporal"]["skinned"] == current["temporal"]["skinned"], current["temporal"])
            require(current["temporal"]["paletteBytes"] < prior["temporal"]["paletteBytes"], current["temporal"])
            require(current["temporal"]["paletteSnapshots"] == after["evaluated"], current["temporal"])
        for tick in (*(f"frame{i}" for i in ticks), "end"):

            def rgb(folder):
                with Image.open(folder / f"{tick}.png") as im:
                    return np.asarray(im.convert("RGB"), dtype=np.float32)

            image = rgb(control)
            require(np.std(image) > 12, "empty crowd")
            error = np.abs(image - rgb(shared))
            summary[f"{scene}-{tick}"] = dict(
                mean=float(error.mean()), peak=int(error.max()), bad=int((error.max(axis=2) > 4).sum())
            )
            require(
                error.mean() < 0.01 and (error.max(axis=2) > 4).sum() < 100, (scene, tick, summary[f"{scene}-{tick}"])
            )
    write_json(reports / "comparison.json", summary)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--reports", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=2)
    args = parser.parse_args()
    run(args.work.resolve(), args.reports.resolve(), args.jobs)
