"""Exercise physical recovery in the unmodified locomotion controller and inspect actual bone paths."""

import argparse
import json
from pathlib import Path
import shutil
import sys
import tempfile

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.support.cli import cli
from tests.support.host import require
from toolchain.paths import ROOT
from toolchain.projects.project import write_json

SAMPLE = ROOT / "templates/locomotion"
SCRIPT = """
local game=require("main")
local r={gap=0,blend=0,play=0,handoff=0,blocked=0,head=10,feet=0,impact=false}
local names,prev,previous
local function update(c,dt)
    game.update(c,dt)
    -- Only bring the ceiling down after the character has fallen.
    if c.config.blocked then
        if c.frame==71 then c.set("beam",{position={0,1.24,8}}) end
        if c.frame==160 then c.set("beam",{position={0,20,8}}) end
    end
end
local function observe(c,dt)
    game.afterPhysics(c,dt)
    local s=c.state
    local f=s.fall
    if f and f.proxies then
        if not names then
            names={}
            for id in pairs(f.proxies) do
                assert(c.entity(id))
                names[#names+1]=id
            end
            r.count=#names
        end
        r.impact=r.impact or f.soundAt>0
        r.gap=math.max(r.gap,f.gap)
        r.head=math.min(r.head,c.socket("actor","Head").position[2])
        if f.retry then r.blocked=r.blocked+1 end
    elseif names and not r.release then
        r.release=c.frame
        for _,id in ipairs(names) do assert(not c.entity(id)) end
    end
    if f and f.fit then r.clip=f.fit.clip end
    if not f and previous=="rise" then r.stand=c.frame end
    if f or r.stand and c.frame<=r.stand+4 then
        local p={}
        for _,node in ipairs({"Head","hand_l","hand_r","calf_l","calf_r","ball_l","ball_r"}) do
            local b=c.socket("actor",node).position
            p[node]=b
            if prev and (s.motion=="rise" or r.stand) then
                local a=prev[node]
                local d=math.sqrt((a[1]-b[1])^2+(a[2]-b[2])^2+(a[3]-b[3])^2)
                local phase=not f and "handoff" or f.play and "play" or "blend"
                r[phase]=math.max(r[phase],d)
                if phase=="play" and node:sub(1,4)=="ball" then
                    r.feet=math.max(r.feet,math.abs(a[2]-b[2]))
                end
            end
        end
        prev=p
    end
    if c.frame==c.config.finish then s.result=r end
    previous=s.motion
end
return {start=game.start,update=update,afterPhysics=observe}
"""


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def inspect(project, reports, jobs, name, before, blocked, count=13):
    def key(button, down=True):
        return dict(op="key", key=button, down=down)

    def advance(count):
        return dict(op="advance", frames=count)

    replay = project / "tests/hit.json"
    steps = []
    if blocked:
        # Resetting during simulation used to apply all thirteen controls
        # a second time in the closing scene's final afterPhysics callback.
        steps.extend([advance(1), key("G"), advance(29), key("G", False), key("R"), advance(1), key("R", False)])
    else:
        steps.append(key("W"))
    steps.append(advance(before))
    steps.extend([key("G"), advance(1), key("G", False)])
    if not blocked:
        steps.append(key("W", False))
    steps.extend([advance(360 - before - 1), key("D"), advance(18)])
    write_json(replay, dict(steps=steps))
    game = project / "game.json"
    data = read(game)
    data["config"].update(blocked=blocked, finish=378)
    data["script"] = "assets/scripts/measure.lua"
    write_json(game, data)
    report = reports / name / "report.json"
    cli(
        "inspect",
        project,
        "--platform",
        "windows",
        "--script",
        replay,
        "--out",
        report.parent,
        "--report",
        report,
        "--select",
        "/state/motion",
        "--jobs",
        jobs,
    )
    s = read(report)["final"]["state"]
    r = s["result"]
    require(r["count"] == count and r["impact"] and r["gap"] < 0.045, r)
    require(r["head"] < (0.6 if blocked else 1.6), r)
    require(45 <= r["release"] - before < 200 and r["release"] < r["stand"] < 350, r)
    if blocked:
        require(r["blocked"] > 30 and r["release"] >= 160, r)
    require(s["motion"] == "move" and s["speed"] > 1 and not s.get("fall"), s)
    require(r["blend"] < 0.15 and r["play"] < 0.14 and r["feet"] < 0.08 and r["handoff"] < 0.02, r)
    return r


def run(work, reports, jobs):
    project = work / "project"
    shutil.copytree(SAMPLE, project, dirs_exist_ok=True)
    (project / "assets/scripts/measure.lua").write_text(SCRIPT, encoding="utf-8")
    scene = project / "scenes/main.json"
    stage = read(scene)
    stage["entities"].append(dict(id="beam", position=[0, 20, 8], body3d=dict(size=[6, 0.2, 6])))
    write_json(scene, stage)
    results = {
        "ceiling": inspect(project, reports, jobs, "ceiling", 5, True),
        "steps": inspect(project, reports, jobs, "steps", 55, False),
        # The ceiling and first tread can both lead to a crawling recovery.
        # A hit on the upper landing also exercises a seated rise.
        "landing": inspect(project, reports, jobs, "landing", 80, False),
    }
    require({r["clip"] for r in results.values()} == {"GroundSit_Exit", "Crawl_Exit"}, results)
    # Swap a complete actor by changing just the scene's prefab source.
    # No attack layer here. Two extra palms leave one spare recovery slot.
    with tempfile.TemporaryDirectory(dir=project / "assets", prefix="fit-") as tmp:
        generated = cli(
            "asset",
            "actor",
            project,
            "assets/models/actor.glb",
            "--idle",
            "Idle_Loop",
            "--clip",
            "Walk",
            "--clip",
            "Jog",
            "--clip",
            "Sprint",
            "--jump",
            "Jump_Loop",
            "--rise",
            "Crawl_Exit",
            "--rise",
            "GroundSit_Exit",
            "--out",
            "assets/" + Path(tmp).name + "/actor",
        )
        binding = stage["prefabs"]["actor"]
        original = binding["source"]
        try:
            binding["source"] = generated["entry"]
            write_json(scene, stage)
            results["generated"] = inspect(project, reports, jobs, "generated", 55, False, count=15)
        finally:
            binding["source"] = original
            write_json(scene, stage)
    write_json(reports / "recovery.json", results)
    print("Recovery", results)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--reports", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=2)
    args = parser.parse_args()
    run(args.work.resolve(), args.reports.resolve(), args.jobs)
