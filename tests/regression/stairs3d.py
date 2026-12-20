"""Run the template over five risers at three pitches and over four continuous inclines."""

import argparse
import math
from pathlib import Path
import shutil
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.support.cli import cli
from tests.support.host import require
from toolchain.inspection.pose import summarize
from toolchain.paths import ROOT
from toolchain.projects.project import read_object, write_json

SAMPLE = ROOT / "templates/locomotion"
STAIRS = [(0.12, 0.72), (0.22, 0.72), (0.27, 0.56)]
ANGLES = (15, -15, 25, -25)
DRIVE = """
local drive, pose = require("drive"), require("pose")
local index,t = 0,0
return {update=function(c) end, afterPhysics=function(c,dt)
    local s=c.state
    if t==0 then
        index=index+1
        local case=c.config.cases[index]
        for i=s.constraints or 0,1,-1 do c.constraint3D("actor",i,false) end
        c.animationGraph3D("actor",false)
        c.set("actor",{position=case.start,rotation={0,case.down and 0 or 180,0}})
        drive.start(c,s)
        pose.start(c,s)
    end
    local case=c.config.cases[index]
    local v=case.speed/c.config.motion.speed
    s.input={move={0,case.down and v or -v}}
    local platform=drive.step(c,s,dt)
    pose.step(c,s,dt,platform)
    t=(t+1)%case.frames
end}
"""


def populate(project):
    shutil.copytree(SAMPLE, project, dirs_exist_ok=True)
    (project / "assets/scripts/main.lua").write_text(DRIVE, encoding="utf-8")
    stage = read_object(SAMPLE / "scenes/main.json")
    entities = stage["entities"] = [e for e in stage["entities"] if e["id"] == "actor"]

    def slab(i, name, top, start, end):
        size = [5, 0.5, start - end]
        entities.append(
            dict(
                id=f"s{i}_{name}",
                position=[8 * i, top - 0.25, (start + end) / 2],
                scale=size,
                prefab="deck",
                body3d={"size": size},
            )
        )

    for i, (height, depth) in enumerate(STAIRS):
        slab(i, "start", 0, 8, 0)
        for n in range(4):
            slab(i, n + 1, (n + 1) * height, -n * depth, -(n + 1) * depth)
        slab(i, "end", 5 * height, -4 * depth, -4 * depth - 10)
    for i, angle in enumerate(ANGLES, len(STAIRS)):
        r = math.radians(angle)
        size = [5, 0.60, 66]
        entities.append(
            dict(
                id=f"s{i}_end",
                prefab="deck",
                scale=size,
                rotation=[angle, 0, 0],
                position=[8 * i, -0.3 * math.cos(r), -0.3 * math.sin(r)],
                body3d={"size": size},
            )
        )
    write_json(project / "scenes/main.json", stage)


def route(i, speed, down):
    height, depth = STAIRS[i]
    frames = math.ceil((4 * depth + 3.35) * 60 / speed + speed / 32 * 30)
    y, z = (5 * height, -4 * depth - 1.55) if down else (0, 1.55)
    return dict(lane=i, start=[8 * i, y + 0.002, z], frames=frames, speed=speed, down=down)


def inclined(i, angle, speed):
    r = math.radians(angle)
    y = -4 * math.tan(r) + 0.35 * (1 / math.cos(r) - 1)
    return dict(lane=i, start=[8 * i, y + 0.002, 4], frames=106, speed=speed, angle=angle, down=False)


def assess(case, rows):
    # Ignore initialization and the move to a different lane.
    part = rows[6:]
    data = summarize({"pose": {"entity": "actor"}, "rows": part, "every": 1, "truncated": False})
    i = case["lane"]
    require(part[-1]["values"]["/state/actor/floorId"] == f"s{i}_{'start' if case['down'] else 'end'}", case)
    feet = data["contacts"].values()
    # Pool both knees and toes to give one P95 change for this entire run.
    changes = []
    for node in data["joints"]:
        points = [r["pose"]["joints"][node]["local"] for r in part]
        for a, b, c in zip(points, points[1:], points[2:]):
            changes.append(math.hypot(*(x - 2 * y + z for x, y, z in zip(a, b, c))))
    result = {
        **case,
        "peak": data["peakChange"],
        "changeP95": sorted(changes)[math.ceil(0.95 * len(changes)) - 1],
        "near": data["markerNear"],
        "markers": data["markerCount"],
        "gap": min(f["lowest"]["gap"] for f in feet),
        "slide": max(f["slide"]["p95"] or 0 for f in feet),
        "contacts": sum(f["near"] for f in feet),
    }
    require(result["gap"] > -0.005 and result["contacts"] > 8 and result["peak"]["metres"] < 0.34, result)
    if "angle" in case:
        require(result["near"] == result["markers"] and result["markers"] >= 3, result)
    return result


def run(work, reports, jobs):
    project = work / "routes"
    populate(project)
    game = read_object(project / "game.json")
    results = []
    for name, speeds, directions in (
        ("walk-up", [0.98172], [False]),
        ("walk-down", [0.98172], [True]),
        ("run", [5.86, 8.83], [False, True]),
        ("incline", [5.86, 8.83], []),
    ):
        if name == "incline":
            cases = [inclined(i, angle, v) for i, angle in enumerate(ANGLES, len(STAIRS)) for v in speeds]
        else:
            cases = [route(i, speed, down) for speed in speeds for down in directions for i in range(len(STAIRS))]
        game["config"]["cases"] = cases
        write_json(project / "game.json", game)
        ticks = sum(c["frames"] for c in cases)
        report = reports / f"{name}.json"
        d = cli(
            "inspect",
            project,
            "--platform",
            "windows",
            "--jobs",
            jobs,
            "--frames",
            ticks,
            "--report",
            report,
            "--pose",
            "actor",
            "--joint",
            "calf_l",
            "--joint",
            "calf_r",
            "--joint",
            "ball_l",
            "--joint",
            "ball_r",
            "--trace",
            "/state/actor/floorId",
        )
        rows = d["trace"]["rows"]
        require(len(rows) == ticks and d["pose"]["coverage"] == "complete", d["pose"])
        start = 0
        for case in cases:
            end = start + case["frames"]
            results.append(assess(case, rows[start:end]))
            start = end
    write_json(reports / "stairs.json", results)
    near = sum(r["near"] for r in results)
    markers = sum(r["markers"] for r in results)
    require(near >= 95 and markers == 104, results)
    print(
        f"{len(results)} routes, {near}/{markers} markers near support, peak change {max(r['peak']['metres'] for r in results):.3f} m"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--reports", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=2)
    args = parser.parse_args()
    run(args.work.resolve(), args.reports.resolve(), args.jobs)
