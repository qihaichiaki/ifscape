"""Run a playable obstacle course and compare the capsule, pickups and camera every tick."""
from __future__ import annotations

import argparse
import math
from pathlib import Path
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.support.host import require
from toolchain.inspection.compare import differences
from toolchain.projects.project import Project, VERSION, build, write_json
from toolchain.projects.validate import Check, validate
from toolchain.sessions.runner import execute


PLAYER = """-- Walk with WASD or the left stick. Jump with SPACE or PAD:A. R restarts.
local function checkQueries(c)
    -- The tiny post fits between the five rays of the old camera boom.
    local pivot,desired={-2,4,0},{-2,4,6}
    local b=c.cameraBoom(pivot,desired,{radius=.23,mask=8})
    assert(math.abs(b.length-(3-math.sqrt(.27*.27-2*.16*.16)-.001))<.0001)
    local length=b.length
    for i=1,6 do
        length=c.cameraBoom(pivot,desired,{radius=.23,mask=8,ignore="probe",length=length}).length
    end
    assert(math.abs(length-(6+b.length)*.5)<.0001)
    assert(c.raycast(pivot,{0,0,1},6,nil,8)==nil)
    assert(c.raycast({-1.84,4.16,0},{0,0,1},6,nil,8).id=="probe")
    assert(c.sweep3D({center=pivot,radius=.23},{0,0,6},{mask=8}).id=="probe")
    local hits=c.sweepAll3D({a={-2,4,0},b={-2,4.1,0},radius=.23},{0,0,6},{mask=8})
    assert(#hits==1 and hits[1].distance<b.length and hits[1].normal[3]<0)
    local wall=c.overlap3D({feet={20.5,2,0},height=1.8,radius=.35},{mask=1})
    assert(#wall==1 and wall[1].depth>0 and wall[1].id=="wall")
    local pickup=c.overlap3D({center={1.2,.95,0},radius=.1},{mode="sensors"})
    assert(#pickup==1 and pickup[1].sensor and pickup[1].id=="amber1")
    return b.length
end

local function afterPhysics(c)
    local s=c.state
    if c.frame==1 then s.probe=checkQueries(c) end
    local a=c.actions({jump={"SPACE","PAD:A"}})
    local stick=c.gamepad().left
    local function key(k) return c.held(k) and 1 or 0 end
    local actor=c.character3D(s.actor or {feet={0,0,0}},
        {move={stick[1]+key("D")-key("A"),stick[2]+key("S")-key("W")},
         jump=a.jump.pressed,jumpHeld=a.jump.held,cancelled=a.cancelled},{mask=5})
    s.actor=actor
    local x,y,z=actor.feet[1],actor.feet[2],actor.feet[3]
    if y < -7 then c.reset() return end
    s.collected=s.collected or {}
    for _,id in ipairs(actor.sensors) do
        if not s.collected[id] then s.collected[id]=c.frame c.set(id,{visible=false}) end
    end
    local vx,vz=actor.velocity[1],actor.velocity[3]
    local speed=math.sqrt(vx*vx+vz*vz)
    if speed>.1 then s.yaw=math.deg(math.atan(-vz,vx)) end
    c.set("courier",{position=actor.feet,rotation={0,s.yaw or 0,0}})
    s.stride=(s.stride or 0)+speed*.068
    local stride=actor.grounded and math.sin(s.stride)*speed/6 or .75
    c.set("shell",{position={0,.028*math.abs(stride),0}})
    for i=1,2 do
        local side=i==1 and 1 or -1
        local off=side*stride
        c.set("foot"..i,{position={.18*off,.18+.12*math.max(0,-off),.13*side}})
        c.set("arm"..i,{rotation={side*(actor.grounded and -15 or -68),0,-38*off}})
    end
    local boom=c.cameraBoom({x,y+.96,z},{x-2.6,y+3.25,z+5.4},
                            {length=s.length,radius=.20,recovery=.10,mask=3})
    s.length=boom.length
    c.camera3D({eye=boom.eye,target={x+.11*s.length,y+.95,z}})
end
local function update(c)
    if c.pressed("R") then c.reset() end
end
return {update=update,afterPhysics=afterPhysics}
"""


def scene():
    entities = []

    def item(name, point, size, color, *, sphere=False, collision=None, **fields):
        mesh = {"model": "@sphere" if sphere else "@cube", "roughness": .72, "color": color}
        entity = dict(id=name, position=point, scale=size, mesh=mesh, **fields)
        if collision is not None:
            entity["body3d"] = dict(size=size, shape="sphere" if sphere else "box", **collision)
        entities.append(entity)
        return entity

    def floor(name, start, end, y, color="#dbd8c7", **body):
        item(name, [(start + end) / 2, y - .18, 0], [end - start, .36, 3.4], color, collision=body)
        for side in (-1, 1):
            item(f"{name}_rail_{'l' if side == -1 else 'r'}", [0, .37, side*.468],
                 [.99, .31, .04], "#f0a73e", parent=name)

    floor("start", -2, 2, 0)
    for i in range(3):
        floor(f"step{i+1}", 2 + .8*i, 2.8 + .8*i, .28*(i+1))
    tilt = math.atan(.25)
    item("ramp", [6.2 + .18*math.sin(tilt), 1.29 - .18*math.cos(tilt), 0],
         [math.hypot(3.6, .9), .36, 3.4], "#c7d7cb", rotation=[0, 0, math.degrees(tilt)], collision={})
    floor("takeoff", 8, 10.5, 1.74)
    floor("landing", 12.4, 16, 1.74)
    floor("moving", 16, 21, 1.74, "#58b5af", type="kinematic", velocity=[0, 0, .18])
    item("wall", [20.5, 3.54, 0], [.2, 3.6, 3.4], "#264658", collision={})
    for i in (-1, 1):
        item("gate" + str(i+1), [20.37, 3.44, i*1.22], [.08, 3.4, .105], "#ffc362")["mesh"]["emissive"] = .7
    item("sigil", [20.365, 4.52, 0], [.08, .44, .44], "#ffc362", rotation=[45, 0, 0])["mesh"]["emissive"] = .7
    item("column", [3.7, 1.2, 2.7], [.48, 7, .48], "#307073", collision={"category": 2})
    item("probe", [-1.84, 4.16, 3], [.08]*3, "#ffffff", sphere=True, visible=False, collision={"category": 8})
    for i, point in enumerate(([1.2, .95, 0], [6, 2.22, 0], [11.4, 3.78, 0],
                               [15.2, 2.69, 0], [19.2, 2.69, 0]), 1):
        coin = item(f"amber{i}", point, [.46]*3, "#ffb12d", sphere=True, collision={"category": 4, "sensor": True})
        coin["mesh"]["emissive"] = .72
    for i in range(16):
        height = 9 + 3*math.sin(i*.68)
        x, z = i*3-5, -8-3*math.cos(i*4)
        item(f"pier{i}", [x, height/2-6, z], [.7, height, .7], "#39606e")
        item(f"cap{i}", [x, height-6, z], [.84, .12, .84], "#ffd381")
    entities.append({"id": "courier"})
    entities.append({"id": "shell", "parent": "courier"})
    item("suit", [0, .76, 0], [.56, .95, .57], "#087f87", parent="shell", sphere=True)
    item("pack", [-.25, .84, 0], [.18, .48, .42], "#25374b", parent="shell")
    item("charge", [-.35, .88, 0], [.025, .055, .32], "#86ffeb", parent="shell")["mesh"]["emissive"] = .85
    item("collar", [0, 1.11, 0], [.58, .14, .58], "#ffa446", parent="shell", sphere=True)
    item("helmet", [0, 1.44, 0], [.67, .66, .68], "#fff3ce", parent="shell", sphere=True)
    item("visor", [.16, 1.44, 0], [.38, .37, .63], "#233f59", parent="shell", sphere=True)
    for i in (1, 2):
        side = 1 if i == 1 else -1
        item(f"disk{i}", [0, 1.44, side*.31], [.22, .22, .1], "#f4943a", sphere=True, parent="shell")
        item(f"foot{i}", [0, .18, .13*side], [.36, .36, .25], "#203c54", parent="courier", sphere=True)
        entities.append({"id": f"arm{i}", "parent": "shell", "position": [0, .94, .26*side]})
        item(f"sleeve{i}", [0, -.14, 0], [.19, .46, .2], "#fff3ce", parent=f"arm{i}", sphere=True)
        item(f"glove{i}", [0, -.36, 0], [.17, .19, .17], "#183951", parent=f"arm{i}", sphere=True)
    return {"name": "crossing", "entities": entities,
            "camera3d": {"eye": [-2.6, 3.25, 5.4], "target": [.7, 1, 0], "fov": 48},
            "ocean": {"height": -4, "deep": "#276785", "shallow": "#63c8be", "waveHeight": .12},
            "environment": {"sky": "#4690b9", "horizon": "#ffdfae", "ground": "#86bdd1", "clouds": .26,
                            "fogStart": 10, "fogEnd": 53, "haze": .15, "shadowSoftness": .35,
                            "ambient": "#aec8e8", "direction": [-.7, 1, .5], "shadowSize": 16}}


def replay():
    steps = [{"op": "pad", "left": [1, 0]}]
    last = 0
    for tick in (20, 40, 53, 95, 105, 124, 133, 155, 223):
        steps += [{"op": "advance", "frames": tick - last}, {"op": "capture", "name": f"tick{tick}"}]
        if tick in (105, 133):
            steps.append({"op": "pad", "left": [1, 0], "buttons": ["A"] if tick == 105 else []})
        last = tick
    return {"steps": steps, "trace": {"paths": ["/state/actor", "/state/length", "/state/collected"],
                                      "changes": False, "limit": 250}}


def fixture(folder):
    (folder / "assets/scripts").mkdir(parents=True)
    write_json(folder / "game.json", {"id": "parkour", "title": "Crossing", "width": 960, "height": 540,
                                      "scene": "scenes/play.json", "script": "assets/scripts/play.lua"})
    write_json(folder / "scenes/play.json", scene())
    write_json(folder / "tests/crossing.json", replay())
    (folder / "assets/scripts/play.lua").write_text(PLAYER, encoding="utf-8")
    return Project.load(str(folder))


def check_scene(project):
    result = validate(project)
    require(result["ok"], result["issues"])
    for key in ("category", "mask"):
        for bad in (True, -1, 65536, 1.5, 2**64):
            check = Check(project)
            check.entity("/test", {"body3d": {key: bad}})
            require([v["path"] for v in check.issues] == ["/test/body3d/" + key], check.issues)


def run(project, bins, folder):
    check_scene(project)
    traces = {}
    for platform, binary in bins.items():
        result = execute(project, platform, binary, replay(), folder / platform, render=True, timeout=90)
        require(result["ok"], result.get("errors"))
        rows = result["trace"]["rows"]
        require(len(rows) == 223 and not result["trace"]["truncated"], result["trace"]["coverage"])
        traces[platform] = rows
        write_json(folder / platform / "trace.json", rows)
        actors = [r["values"]["/state/actor"] for r in rows]
        times = [i+1 for i, a in enumerate(actors) if a["jumped"]]
        ground = set(a["floorId"] for a in actors)
        require(times == [106] and not any(a["stuck"] for a in actors), (times, ground))
        require({"start", "step1", "step2", "step3", "ramp", "takeoff", "landing", "moving"} <= ground, ground)
        require(actors[-1]["wallId"] == "wall" and actors[-1]["feet"][2] > .1, actors[-1])
        require(len(result["final"]["state"]["collected"]) == 5, result["final"]["state"]["collected"])
        lengths = [r["values"]["/state/length"] for r in rows]
        require(min(lengths) < 3.5 and lengths[-1] > 6, min(lengths))
    delta = differences(traces["windows"], traces["web"], .0002, 10)
    require(delta["ok"], delta)
    write_json(folder / "character3d.json", {"version": VERSION, "comparison": delta})
    print("Character, sensor and camera tracks verified on Windows and Web", delta["maxAbsoluteDelta"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True, help="new disposable working directory")
    parser.add_argument("--reports", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=4)
    args = parser.parse_args()
    args.work.mkdir(parents=True, exist_ok=False)
    project = fixture(args.work.resolve() / "fixture")
    bins = {name: build(project, name, args.work.resolve() / name, clean=False, no_build=False,
                        quiet=True, jobs=args.jobs, tests=name == "windows") for name in ("windows", "web")}
    run(project, bins, args.reports.resolve())


if __name__ == "__main__":
    main()
