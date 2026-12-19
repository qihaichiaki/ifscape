"""Bake a floor plan, carry a pursuer through a moving link and compare every step."""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.support.host import require
from tests.support.cli import cli
from toolchain.inspection.compare import differences
from toolchain.projects.project import Project, VERSION, build, read_object, write_json
from toolchain.projects.validate import validate
from toolchain.sessions.runner import execute


GUARD = """-- B exports baked geometry for offline use. L follows a live bake instead.
local hall="hall"
local destination={22,4.5,0}
local guardSpeed=5.25
local function prepare(c)
    local link={id="ferry",from={11.75,2,0},to={19.25,4.5,0},bidirectional=false}
    if c.held("B") or c.held("L") then
        c.navBake3D(hall,{mask=1},{link})
    else
        c.navLoad3D(hall,"assets/hall.nav.json")
    end
    local s=c.state
    local start={-11,0,0}
    local path=c.navPath3D(hall,start,destination)
    assert(path.status=="ready" and path.length>33)
    assert(c.navNearest3D(hall,{1,4,0})==nil)
    assert(math.abs(c.navNearest3D(hall,{7.5,1.5,0})[2]-1.5)<.1)
    c.navLink3D(hall,"ferry",false)
    assert(c.navPath3D(hall,start,destination).status=="partial")
    s.revision=c.navLink3D(hall,"ferry",true)
    if c.held("B") then
        s.layers=c.navSave3D(hall)
        c.navLoad3D("copy",s.layers)
        s.inspection=c.navInspect3D("copy")
        local page=c.navInspect3D("copy",2,3)
        assert(#page.polygons==3 and page.first==2 and page.polygonCount==#s.inspection.polygons)
        s.direct=c.navPath3D("copy",start,destination)
        local shape={center={-2.5,1.3,0},size={.5,2.6,2.5}}
        c.navBlock3D("copy","portcullis",shape)
        s.detour=c.navPath3D("copy",start,destination)
        s.closed=c.navInspect3D("copy")
        assert(s.detour.length>s.direct.length+1)
        -- Terrain vertices are world points, Lua triangle indices start at one.
        local terrain={vertices={{-6,-2,-3},{-6,-2,3},{6,2,3},{6,2,-3}},indices={1,2,3,3,4,1}}
        c.navBake3D("hill",{mask=0},{},terrain)
        assert(c.navPath3D("hill",{-5,-1.67,0},{5,1.67,0}).status=="ready")
        return
    end
    s.a={feet=start}
    s.b={feet={-3.8,0,0}}
    s.replans=0
    s.phase="chase"
end
local function update(c)
    local s=c.state
    if c.frame==1 then prepare(c) end
    if c.frame==48 or c.frame==195 then
        local down=c.frame==48
        c.set("gate",{position={-2.5,down and 1.3 or 5,0}})
        local shape={center={-2.5,1.3,0},size={.5,2.6,2.5}}
        s.revision=c.navBlock3D(hall,"portcullis",down and shape or nil)
    end
    if s.phase=="ride" then
        local t=math.min(1,(c.frame-s.rideStart)/72)
        t=t*t*(3-2*t)
        c.set("ferry",{position={13.5+4*t,1.82+2.5*t,0}})
        if t>=1 then s.phase="leave" end
    end
end
local function afterPhysics(c)
    local s=c.state
    if c.held("B") then return end
    local a,b=s.a,s.b
    local step=c.navSteer3D(hall,"porter",b,{-11,0,0},{speed=4.5},{a})
    s.b=c.character3D(b,{move=step.move},{speed=4.5})
    local move={0,0}
    if s.phase=="chase" then
        local target={22,4.5,c.frame<360 and .6*math.sin(c.frame*.02) or 0}
        local guard=c.navSteer3D(hall,"guard",a,target,{speed=guardSpeed},{b})
        s.status=guard.status
        if guard.replanned then s.replans=s.replans+1 end
        assert(guard.status~="partial" and guard.status~="offMesh" and guard.status~="limit")
        if guard.status=="link" then
            assert(guard.link=="ferry" and guard.target[1]==19.25)
            s.phase="board"
        else move=guard.move end
    end
    if s.phase=="board" then
        if a.feet[1]<13.35 then move={.62,0}
        else
            assert(a.floorId=="ferry")
            s.phase="ride"
            s.rideStart=c.frame
        end
    elseif s.phase=="leave" then
        if a.feet[1]<19.15 then move={.62,0}
        else
            assert(a.floorId=="east" and c.navReset3D(hall,"guard"))
            s.phase="chase"
        end
    end
    s.a=c.character3D(a,{move=move},{speed=guardSpeed})
    for i,actor in ipairs({s.a,s.b}) do
        local p=actor.feet
        c.set("actor"..i,{position={p[1],p[2]+.7,p[3]}})
    end
    local p=s.a.feet
    c.camera3D({eye={p[1]-4.6,p[2]+7.8,p[3]+8.3},target={p[1]+1.8,p[2]+.75,p[3]}})
end
return {update=update,afterPhysics=afterPhysics}
"""


def scene():
    entities = []

    def box(name, point, size, color, *, body="static", **values):
        item = {
            "id": name,
            "position": point,
            "scale": size,
            **values,
            "mesh": {"model": "@cube", "color": color, "roughness": 0.7},
        }
        if body:
            item["body3d"] = {"type": body, "size": size}
        entities.append(item)

    box("west", [-5.25, -0.18, 0], [15.5, 0.36, 11], "#c4d2c8")
    box("south", [-2.5, 1.3, 3.375], [0.6, 2.6, 4.25], "#48657a")
    box("north", [-2.5, 1.3, -2.225], [0.6, 2.6, 1.95], "#48657a")
    box("gate", [-2.5, 5, 0], [0.5, 2.6, 2.5], "#f78546", body="kinematic")
    for i in range(4):
        box(f"step{i}", [2.875 + 0.75 * i, 0.25 * (i + 1) - 0.18, 0], [0.75, 0.36, 4], "#f0c68f")
    angle = math.atan(0.25)
    box(
        "ramp",
        [7.5 + 0.18 * math.sin(angle), 1.5 - 0.18 * math.cos(angle), 0],
        [math.hypot(4, 1), 0.36, 4],
        "#b2c7ce",
        rotation=[0, 0, math.degrees(angle)],
    )
    box("pier", [11, 1.82, 0], [3, 0.36, 4], "#c4d2c8")
    box("ferry", [13.5, 1.82, 0], [2, 0.36, 3.2], "#38ac9b", body="kinematic")
    box("east", [21, 4.32, 0], [5, 0.36, 5], "#c4d2c8")
    for i, color in enumerate(("#e04f32", "#3974c6"), 1):
        box(f"actor{i}", [0, 0, 0], [0.65, 1.4, 0.65], color, body=None)
        box(f"crown{i}", [0, 0.5, 0], [1.1, 0.1, 1.1], "#ffd670", body=None, parent=f"actor{i}")
    return {
        "name": "locks",
        "entities": entities,
        "camera3d": {"eye": [-15, 9, 8], "target": [-7, 1, 0], "fov": 46},
        "ocean": {"height": -2.5, "deep": "#276785", "shallow": "#63c8be", "waveHeight": 0.12},
        "environment": {
            "sky": "#599cc1",
            "horizon": "#ffdfae",
            "ground": "#86bdd1",
            "clouds": 0.26,
            "fogStart": 18,
            "fogEnd": 48,
            "ambient": "#adc3cd",
            "direction": [-0.7, 1, 0.5],
            "shadowSize": 17,
        },
    }


def replay(live=False, render=True):
    steps = [{"op": "key", "key": "L", "down": True}] if live else []
    last = 0
    for tick in (43, 89, 181, 253, 343, 430, 520):
        steps.append({"op": "advance", "frames": tick - last})
        if render:
            steps.append({"op": "capture", "name": f"tick{tick}"})
        last = tick
    return {
        "steps": steps,
        "trace": {
            "paths": ["/state/a", "/state/b", "/state/status", "/state/phase", "/state/replans", "/state/revision"],
            "changes": False,
            "limit": 520,
        },
    }


def fixture(folder):
    (folder / "assets/scripts").mkdir(parents=True, exist_ok=True)
    write_json(
        folder / "game.json",
        {
            "id": "nav3d",
            "title": "Lock keepers",
            "width": 960,
            "height": 540,
            "scene": "scenes/main.json",
            "script": "assets/scripts/main.lua",
        },
    )
    write_json(folder / "scenes/main.json", scene())
    write_json(
        folder / "scenes/other.json",
        {"name": "other", "entities": [{"id": "base", "position": [0, -0.5, 0], "body3d": {"size": [8, 1, 8]}}]},
    )
    write_json(folder / "tests/chase.json", replay())
    (folder / "assets/scripts/main.lua").write_text(GUARD, encoding="utf-8")
    return Project.load(str(folder))


def offline(project, binary, folder, filename="hall.nav.json"):
    step = {
        "op": "navBake3D",
        "settings": {"mask": 1},
        "links": [{"id": "ferry", "from": [11.75, 2, 0], "to": [19.25, 4.5, 0], "bidirectional": False}],
        "blockers": [{"id": "gate", "center": [-2.5, 1.3, 0], "size": [0.5, 2.6, 2.5]}],
        "routes": [{"from": [-11, 0, 0], "to": [22, 4.5, 0]}],
        "inspect": True,
    }
    common = ("inspect", project.path, "--build-dir", binary.parent, "--no-build")
    script = {"steps": [step]}
    write_json(folder / "request.json", script)
    options = (*common, "--script", "-", "--nav-out", filename, "--report", folder / "report.json")
    case = cli(*options, stdin=json.dumps(script))
    result = case["navigation"]
    require(result["routes"][0]["status"] == "ready" and result["routes"][0]["length"] > 34.5, result)
    report = read_object(folder / "report.json")["navigation"]
    require(len(report["inspection"]["blockers"]) == 1, report["inspection"])
    layers = read_object(project.path / "assets" / filename)
    require(layers == report["map"] and "blockers" not in layers, "dynamic obstacles leaked into the static asset")
    error = cli(*options, stdin=json.dumps(script), expected=1)["error"]
    require(error["code"] == "exists", error)
    error = cli(*common, "--nav-out", "../escape.nav.json", expected=1)["error"]
    require(error["code"] == "bad_navigation", error)
    for bad in ({"settings": {"mask": -1}}, {"settings": {"mask": 65536}}, {"inspect": {"limit": 2049}}):
        error = cli(*common, "--script", "-", stdin=json.dumps({"steps": [step | bad]}), expected=1)["error"]
        require(error["code"] == "invalid_script", error)
    other = cli(
        *common, "--scene", "scenes/other.json", "--nav-out", "other-" + filename, "--report", folder / "other.json"
    )
    require(other["navigation"]["scene"] == "scenes/other.json" and other["navigation"]["tiles"] == 4, other)
    return layers


def bake(project, platform, binary, folder):
    request = {
        "steps": [
            {"op": "key", "key": "B", "down": True},
            {"op": "advance", "frames": 1},
            {
                "op": "navBake3D",
                "settings": {"mask": 0},
                "geometry": {
                    "vertices": [[-6, -2, -3], [-6, -2, 3], [6, 2, 3], [6, 2, -3]],
                    "indices": [0, 1, 2, 2, 3, 0],
                },
                "inspect": {"first": 1, "limit": 2},
                "routes": [{"from": [-5, -1.67, 0], "to": [5, 1.67, 0]}],
            },
        ]
    }
    result = execute(project, platform, binary, request, folder, render=False, timeout=90)
    require(result["ok"], result.get("errors"))
    state = result["final"]["state"]
    terrain = result["navigation"]
    require(
        terrain["frame"] == 1
        and terrain["routes"][0]["status"] == "ready"
        and len(terrain["inspection"]["polygons"]) == 2,
        terrain["inspection"],
    )
    write_json(folder / "inspection.json", {k: state[k] for k in ("inspection", "closed", "direct", "detour")})
    return state["layers"]


def run(project, bins, folder, layers):
    check = validate(project)
    require(check["ok"], check["issues"])
    other = bake(project, "web", bins["web"], folder / "web")
    require(other == layers, "Web and native heightfields differ")
    traces = {}
    for name, platform in (("windows", "windows"), ("web", "web"), ("live", "windows")):
        script = replay(live=name == "live", render=name != "live")
        result = execute(project, platform, bins[platform], script, folder / name, render=False, timeout=90)
        require(result["ok"], result.get("errors"))
        rows = result["trace"]["rows"]
        require(len(rows) == 520 and not result["trace"]["truncated"], result["trace"]["coverage"])
        write_json(folder / name / "trace.json", rows)
        values = [r["values"] for r in rows]
        actors = [v["/state/a"] for v in values]
        floors = {a["floorId"] for a in actors}
        require({"west", "step0", "step1", "step2", "step3", "ramp", "pier", "ferry", "east"} <= floors, floors)
        require(not any(a["stuck"] or not a["grounded"] for a in actors), "lost physical footing")
        require({v["/state/phase"] for v in values} == {"chase", "board", "ride", "leave"}, "ferry traversal")
        require(min(a["feet"][2] for a in actors) < -3.5, "blocked gate was not bypassed")
        separation = min(math.dist(v["/state/a"]["feet"], v["/state/b"]["feet"]) for v in values)
        require(separation >= 0.69, f"overlap: {separation}")
        require(values[-1]["/state/status"] == "arrived" and values[-1]["/state/replans"] < 28, values[-1])
        traces[name] = rows
    parity = {name: differences(traces["windows"], traces[name], 0.0002, 10) for name in ("web", "live")}
    require(all(v["ok"] for v in parity.values()), parity)
    write_json(
        folder / "navigation3d.json",
        {"version": VERSION, "comparison": parity, "checksum": layers["checksum"], "tiles": len(layers["layers"])},
    )
    print(
        "Baked layers, moving ferry, pursuit and avoidance verified",
        {k: v["maxAbsoluteDelta"] for k, v in parity.items()},
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True, help="new disposable working directory")
    parser.add_argument("--reports", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=4)
    args = parser.parse_args()
    args.work.mkdir(parents=True, exist_ok=False)
    work = args.work.resolve()
    reports = args.reports.resolve()
    project = fixture(work / "game")

    def compile_for(platform):
        return build(
            project,
            platform,
            work / platform,
            clean=False,
            no_build=False,
            quiet=True,
            jobs=args.jobs,
            tests=False,
        )

    binary = compile_for("windows")
    layers = offline(project, binary, reports / "offline")
    require(bake(project, "windows", binary, reports / "windows") == layers, "CLI and Lua bakes differ")
    run(project, {name: compile_for(name) for name in ("windows", "web")}, reports, layers)


if __name__ == "__main__":
    main()
