"""Check the six contact steps after real controller jumps in the locomotion template."""

import argparse
import json
import math
from pathlib import Path
import shutil
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.support.cli import cli
from tests.support.host import require
from toolchain.paths import ROOT
from toolchain.projects.project import write_json

SAMPLE = ROOT / "templates/locomotion"
SCRIPT = """
local drive,pose=require("drive"),require("pose")
local traces={}
local landed
local function sole(c,side)
    local function point(node,y,z)
        local q=c.socket("actor",node..side)
        local p=q.position
        for i=1,3 do p[i]=p[i]+q.y[i]*y+q.z[i]*z end
        return p
    end
    return {point("foot_",.006,.117),point("foot_",.181,.013),point("ball_",.064,-.015)}
end
return {update=function(c)end, afterPhysics=function(c,dt)
    local s=c.state
    local tick=s.tick or 0
    local index=tick//100+1
    local t=tick%100+1
    local test=c.config.cases[index]
    if t==1 then
        for i=s.constraints or 0,1,-1 do c.constraint3D("actor",i,false) end
        c.animationGraph3D("actor",false)
        c.set("actor",{position=test.start,rotation={0,180,0}})
        drive.start(c,s)
        pose.start(c,s)
        landed=nil
        traces[index]={}
    end
    s.tick=tick+1
    local speed=test.speed/c.config.motion.speed
    local angle=t>=test.tick and math.rad(test.turn) or 0
    s.input={move={math.sin(angle)*speed,-math.cos(angle)*speed},jump=t==35,jumpHeld=t>=35 and t<35+test.hold}
    local platform=drive.step(c,s,dt)
    pose.step(c,s,dt,platform)
    if s.actor.landed and t>=35 then landed=t end
    if t>=35 and (not landed or t<=landed+(test.turn~=0 and 18 or 6)) then
        local a,r=s.actor,traces[index]
        r[#r+1]={jump=a.jumped,land=a.landed,state=s.motion,steps=s.steps,vx=a.velocity[1],vz=a.velocity[3],yaw=s.yaw,
                 feet={sole(c,"l"),sole(c,"r")}}
    end
    if index==#c.config.cases and t==100 then s.traces=traces end
end}
"""


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def measure(test, rows):
    landing = next((i for i, row in enumerate(rows) if row["land"]), 0)
    settle = 18 if test["turn"] else 6
    require(rows[0]["jump"] and 6 < landing < len(rows) - settle, test)
    require(rows[landing - 1]["state"] == "approach", test)
    require(all(row["state"] == "move" for row in rows[landing : landing + 7]), test)
    require(rows[landing - 1]["steps"] == rows[landing + 6]["steps"], test)
    target = math.radians(test["turn"])
    end = rows[landing + 6]
    speed = end["vx"] * math.sin(target) - end["vz"] * math.cos(target)
    yaw_error = abs((rows[landing + settle]["yaw"] + test["turn"]) % 360 - 180)
    require(speed > 0.9 * test["speed"] and yaw_error < 6, test)

    def gap(point):
        return point[1] + point[2] * math.tan(math.radians(test["angle"]))

    def clearance(row):
        return min(gap(p) for foot in row["feet"] for p in foot)

    low = min(clearance(row) for row in rows[landing - 6 : landing + 7])
    # Compare the same material point across a pair of frames. Changing
    # from heel to toe during the roll would count a boot length as slip.
    slips = []
    for i in range(landing, landing + 6):
        for before, after in zip(rows[i]["feet"], rows[i + 1]["feet"]):
            a, b = min(zip(before, after), key=lambda pair: max(map(gap, pair)))
            if max(gap(a), gap(b)) < 0.035:
                slips.append(math.hypot(a[0] - b[0], a[2] - b[2]))
    report = dict(
        test,
        airTicks=landing,
        contacts=len(slips),
        low=low,
        touch=clearance(rows[landing]),
        highest=max(map(clearance, rows[landing : landing + 7])),
        peak=max(slips, default=0),
        forwardSpeed=speed,
        yawError=yaw_error,
    )
    require(low > -0.005 and report["touch"] < 0.035 and len(slips) >= 4, report)
    limit = 0.012
    if test["turn"]:
        # Walking should retain support throughout the pivot. The
        # straight sprint is already in its next flight by tick six.
        require(report["highest"] < 0.035, report)
        limit = 0.025 if test["turn"] == 180 and test["hold"] > 1 else 0.065
    require(report["peak"] < limit, report)
    return report


def run(work, reports, jobs):
    project = work / "project"
    shutil.copytree(SAMPLE, project, dirs_exist_ok=True)
    (project / "assets/scripts/main.lua").write_text(SCRIPT, encoding="utf-8")
    game, scene = project / "game.json", project / "scenes/main.json"
    data, stage = read(game), read(scene)
    speeds = [clip["speed"] for clip in read(project / "assets/gait.motion.json")["clips"]]
    walk, jog, sprint = speeds[1], speeds[2], speeds[-1]
    stage["entities"] = [entry for entry in stage["entities"] if entry["id"] == "actor"]
    cases = data["config"]["cases"] = []
    for angle, speed, hold, tick, turn in (
        (0, walk, 1, 0, 0),
        (0, jog, 40, 0, 0),
        (0, sprint, 1, 0, 0),
        (0, sprint, 40, 0, 0),
        (-25, jog, 40, 0, 0),
        (25, jog, 40, 0, 0),
        (0, 1.3, 40, 0, 0),
        (0, 3.2, 40, 0, 0),
        # Walk lands at 69. Include reversals braking through zero at
        # touchdown, with an already reversed velocity, and a tick later.
        *((0, walk, 40, tick, 180) for tick in range(64, 71)),
        (-25, walk, 40, 66, 180),
        (25, walk, 40, 66, 180),
        (0, walk, 40, 67, -135),
        (0, walk, 40, 67, 135),
        (0, 0.4, 1, 48, 180),
        (0, 1.4, 1, 48, 180),
    ):
        index = len(cases)
        x = 8 * index
        r = math.radians(angle)
        size = [6, 0.6, 48]
        stage["entities"].append(
            dict(
                id=f"lane{index}",
                prefab="deck",
                scale=size,
                rotation=[angle, 0, 0],
                position=[x, -0.3 * math.cos(r), -0.3 * math.sin(r)],
                body3d=dict(size=size),
            )
        )
        y = -8 * math.tan(r) + data["config"]["motion"]["radius"] * (1 / math.cos(r) - 1)
        cases.append(dict(angle=angle, speed=speed, hold=hold, tick=tick, turn=turn, start=[x, y + 0.002, 8]))
    write_json(game, data)
    write_json(scene, stage)
    replay = project / "tests/landing.json"
    write_json(replay, dict(steps=[dict(op="advance", frames=100 * len(cases))]))
    report = reports / "report.json"
    cli(
        "inspect",
        project,
        "--platform",
        "windows",
        "--script",
        replay,
        "--out",
        reports,
        "--report",
        report,
        "--select",
        "/state/tick",
        "--jobs",
        jobs,
    )
    traces = read(report)["final"]["state"]["traces"]
    require(len(traces) == len(cases), len(traces))
    results = [measure(test, rows) for test, rows in zip(cases, traces)]
    write_json(reports / "contacts.json", results)
    print("Peak landing slip (mm)", [round(row["peak"] * 1000, 2) for row in results])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--reports", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=2)
    args = parser.parse_args()
    run(args.work.resolve(), args.reports.resolve(), args.jobs)
