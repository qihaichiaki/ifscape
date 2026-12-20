"""Run a real CC0 walk/jog/sprint blend and exercise the last WebGL2 skin slot."""

import argparse
import json
from pathlib import Path
import shutil
import struct
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
if not __package__:
    sys.path.insert(0, str(ROOT))
from tests.support.cli import cli
from toolchain.paths import TOOLS
from toolchain.projects.project import write_json

sys.path.insert(0, str(TOOLS / "python"))
import numpy as np
from PIL import Image

MODEL = ROOT / "templates/locomotion/assets/models/actor.glb"

SCRIPT = """local function observe(c,id,record,phase,untilPhase)
    local point=c.socket(id,phase<0.5 and "ball_l" or "ball_r").position
    local contact=phase%0.5<untilPhase and point[2]<0.035
    if contact and record.contacted then
        local x,z=point[1]-record.x,point[3]-record.z
        record.slide=record.slide+math.sqrt(x*x+z*z)
        record.ticks=record.ticks+1
    end
    record.x,record.z,record.contacted=point[1],point[3],contact
end

local function graph(c,z)
    local s,t=c.state.branch,c.frame
    local air=(t>=35 and t<39) or (t>=150 and t<182) or (t>=204 and t<208)
    local input={grounded=not air,jab=t==72,speed=3.4,travel=3.4/60}
    local asset="assets/character.graph.json"
    local frame
    if t%3==0 then
        frame=c.animationGraph3D("graph",asset,input)
    elseif t%3==1 then
        local events=c.animationGraph3D("graph",asset,input,{output="events"})
        frame=c.animationGraph3D("graph")
        assert(#events==#frame.events)
        for i,e in ipairs(events) do
            assert(e.name==frame.events[i].name and e.tag==frame.events[i].tag)
            assert(e.phase==frame.events[i].phase and e.fraction==frame.events[i].fraction)
        end
    else
        assert(c.animationGraph3D("graph",asset,input,{output="pose"})==nil)
        frame=c.animationGraph3D("graph")
    end
    c.set("graph",{position={0.94,0,z-0.88}})
    if frame.suppressedEvents>0 then
        assert(frame.lastTransition.rule=="land" and frame.fadeWeight<0.65)
        s.muted=s.muted+frame.suppressedEvents
        s.log=s.log.." muted"..t
    end
    if frame.entered and frame.lastTransition then
        local edge=frame.lastTransition
        s.log=s.log.." "..edge.rule..t
        if edge.interrupted then s.cancels=s.cancels+1 end
        if edge.rule=="land" then assert(edge.inputs.grounded) end
    end
    for _,e in ipairs(frame.events) do
        s.log=s.log.." "..e.name..t
        if e.name=="step" then
            assert(frame.state=="move" and e.tag~=s.last)
            s.last=e.tag
            if frame.fadeWeight==1 then
                s.contacts=s.contacts+1
                s.worst=math.max(s.worst,math.abs(c.socket("graph",e.tag).position[2]))
            end
        elseif e.name=="impact" then
            assert(frame.state=="strike" and e.tag=="hand_r")
            s.hits=s.hits+1
        end
    end
    s.weight=frame.fadeWeight
end

-- The same graph phase drives a cooked sword clip and a warped hand contact.
local function strike(c)
    local graph="assets/strike.graph.json"
    local asset="assets/strike.warp.json"
    local mark=13/46
    local f=c.animationGraph3D("strike",graph,{},0)
    local raw=c.motionWarp3D("strike",asset,{from=0,to=mark,target={0,0,0}}).source
    local goal={raw[1]+.12,raw[2],raw[3]-.13}
    local far=c.motionWarp3D("strike",asset,{from=0,to=mark,target={raw[1],raw[2],raw[3]+.2}})
    assert(far.limited and far.supportScale<.85 and far.supportScale>.4 and far.residual[3]>.03)
    local yaw=0
    for i=1,26 do
        local from=f.phase
        f=c.animationGraph3D("strike",graph,{},{seconds=f.duration/92})
        local move=c.motionWarp3D("strike",asset,{from=from,to=f.phase,target=goal,yaw=12})
        assert(not move.limited and move.crossed==(i==26))
        if i<=16 then assert(move.weight<.0001) end
        yaw=yaw+move.yawDelta
        c.set("strike",{position=c.worldPoint("strike",move.rootDelta),rotation={0,yaw,0}})
    end
    assert(#f.events==1 and f.events[1].name=="strike" and math.abs(yaw-12)<.0001)
    local p=c.socket("strike","hand_r").position
    for i=1,3 do assert(math.abs(p[i]-goal[i])<.00002) end
end

return {
    start=function(c)
        strike(c)
        local s=c.state
        s.phase=0
        s.steps=0
        s.worst=0
        s.unsynced=0
        s.branch={log="",cancels=0,contacts=0,hits=0,muted=0,worst=0}
        c.layer3D("actor",1,{animation="Sword_Attack", root="spine_01", weight=0.25})
        s.driver={feet={-3,0,0},velocity={0,0,0}}
        s.walk=0
        s.unchecked=0
        s.jog=0
        for _,name in ipairs({"driverFoot","wallFoot","jogFoot","pacedFoot","timedFoot","fitFoot"}) do
            s[name]={ticks=0,slide=0}
        end
        s.wallEvents=0
        s.falseEvents=0
        s.travel=0
        s.blocked=false
        local turn=c.animation3D("driver","assets/turn.motion.json",{seconds=2})
        assert(turn.hasRootMotion and math.abs(turn.yawDelta-90)<0.001)
        local back=c.animation3D("driver","assets/turn.motion.json",{seconds=2,rate=-1})
        assert(math.abs(back.yawDelta+turn.yawDelta)<0.001)
    end,
    update=function(c)
        local s=c.state
        local speed=0.975+(8.25-0.975)*math.min(c.frame/180,1)
        local motion=c.animation3D("actor","assets/gait.motion.json",{phase=s.phase,speed=speed})
        assert(not motion.hasRootMotion)
        local plain=c.animation3D("plain","assets/plain.motion.json",{phase=s.phase,speed=speed})
        assert(motion.phase==plain.phase and #motion.events==#plain.events)
        s.phase=motion.phase
        -- The raw source includes root translation. Keep the tracking camera
        -- centered on its animated origin without altering the imported pose.
        local origin=c.socket("actor","root").position
        graph(c,origin[3])
        c.camera3D({eye={2.8,1.55,origin[3]+3.05},target={0,0.84,origin[3]}})
        for _,event in ipairs(motion.events) do
            s.steps=s.steps+1
            assert(event.name=="step" and event.tag==(s.steps%2==1 and "ball_r" or "ball_l"))
            assert(event.fraction>0 and event.fraction<=1)
            local foot=c.socket("actor",event.tag).position
            s.worst=math.max(s.worst,math.abs(foot[2]))
            s.unsynced=math.max(s.unsynced,math.abs(c.socket("plain",event.tag).position[2]))
        end
    end,
    afterPhysics=function(c,dt)
        local s=c.state
        local profile="assets/gait.motion.json"
        local f=c.animation3D("driver",profile,{phase=s.walk,speed=0.975})
        local ghost=c.animation3D("unchecked",profile,{phase=s.unchecked,speed=0.975})
        s.unchecked=ghost.phase
        assert(f.hasRootMotion and f.rootDelta[3]>0)
        s.travel=s.travel+f.rootDelta[3]
        s.driver.velocity[3]=f.rootDelta[3]/dt
        local z=s.driver.feet[3]
        s.driver=c.character3D(s.driver,{},{brake=0,airBrake=0,ignore="driver"})
        local accepted=math.max(0,math.min(1,(s.driver.feet[3]-z)/f.rootDelta[3]))
        if accepted<0.9999 then
            f=c.animation3D("driver",profile,{phase=s.walk,speed=0.975,rate=accepted})
        end
        s.walk=f.phase
        if s.driver.wallId=="limit" then s.blocked=true end
        c.set("driver",{position=s.driver.feet})
        c.set("unchecked",{position=s.driver.feet})
        if s.blocked then
            observe(c,"driver",s.driverFoot,f.phase,0.4)
            observe(c,"unchecked",s.wallFoot,ghost.phase,0.4)
            s.wallEvents=s.wallEvents+#f.events
            s.falseEvents=s.falseEvents+#ghost.events
        end
        local bone=c.socket("driver","root").position
        assert(math.abs(bone[3]-s.driver.feet[3])<0.00001)
        -- Identical jog poses. Only horizontal speed changes between runs.
        local a,b=c.config.authored,c.config.paced
        local jog=c.animation3D("jog",profile,{phase=s.jog,speed=a})
        local paced=c.animation3D("paced","assets/paced.motion.json",{phase=s.jog,speed=b})
        assert(math.abs(jog.phase-paced.phase)<0.00001)
        s.jog=jog.phase
        c.set("jog",{position={3,0,c.frame*a*dt}})
        c.set("paced",{position={3,0,c.frame*b*dt}})
        observe(c,"jog",s.jogFoot,jog.phase,0.13)
        observe(c,"paced",s.pacedFoot,paced.phase,0.13)
        -- Same distance on both runs. Compare the stock time clock with
        -- marker-aware distance matching at a 50/50 jog/sprint blend.
        local v=(b+c.config.sprint)*0.5
        local path="assets/paced.motion.json"
        local timer=c.animation3D("timed",path,{speed=v,phase=s.timed or 0})
        local fitted=c.animation3D("fit",path,{speed=v,phase=s.fit or 0,distance=v*dt})
        assert(math.abs(fitted.stride-c.config.midpoint)<0.00001)
        s.timed,s.fit=timer.phase,fitted.phase
        c.set("timed",{position={3,0,c.frame*v*dt}})
        c.set("fit",{position={3,0,c.frame*v*dt}})
        observe(c,"timed",s.timedFoot,timer.phase,0.13)
        observe(c,"fit",s.fitFoot,fitted.phase,0.13)
    end
}
"""


def expanded(raw):
    """Move all real influences into high slots, preserving the exact rendered pose."""
    (size,) = struct.unpack_from("<I", raw, 12)
    doc = json.loads(raw[20 : 20 + size])
    binary = bytearray(raw[28 + size :])
    skin = doc["skins"][0]
    count = 256 - len(skin["joints"])
    first = len(doc["nodes"])
    doc["nodes"].extend({"name": f"pad{i}"} for i in range(count))
    doc["nodes"][66]["children"].extend(range(first, first + count))
    # Leave the actual knee at the highest index so weighted vertices sample 255.
    order = list(range(len(skin["joints"])))
    knee = next(i for i, node in enumerate(skin["joints"]) if doc["nodes"][node]["name"] == "calf_l")
    order[knee], order[-1] = order[-1], order[knee]
    skin["joints"] = list(range(first, first + count)) + [skin["joints"][i] for i in order]
    lookup = np.argsort(order) + count
    for primitive in doc["meshes"][0]["primitives"]:
        indices = doc["accessors"][primitive["attributes"]["JOINTS_0"]]
        offset = doc["bufferViews"][indices["bufferView"]]["byteOffset"]
        values = np.frombuffer(binary, dtype=np.uint8, count=4 * indices["count"], offset=offset)
        values[:] = lookup[values]
        del values
    acc = doc["accessors"][skin["inverseBindMatrices"]]
    view = doc["bufferViews"][acc["bufferView"]]
    inverse = np.frombuffer(binary, dtype="<f4", count=65 * 16, offset=view["byteOffset"]).reshape(65, 16)[order]
    full = np.concatenate((np.tile(np.eye(4, dtype="<f4").ravel(), (count, 1)), inverse))
    view.update(byteOffset=len(binary), byteLength=full.nbytes)
    acc["count"] = 256
    binary.extend(full.tobytes())
    doc["buffers"][0]["byteLength"] = len(binary)
    header = json.dumps(doc, separators=(",", ":")).encode()
    header += b" " * (-len(header) % 4)
    return (
        struct.pack("<4sIII4s", b"glTF", 2, 28 + len(header) + len(binary), len(header), b"JSON")
        + header
        + struct.pack("<I4s", len(binary), b"BIN\0")
        + binary
    )


def fixture(project):
    assets = project / "assets"
    (assets / "scripts").mkdir(parents=True, exist_ok=True)
    (assets / "scripts/gait.lua").write_text(SCRIPT, encoding="utf-8")
    shutil.copyfile(MODEL, assets / "raw.glb")
    (assets / "wide.glb").write_bytes(expanded(MODEL.read_bytes()))
    with tempfile.TemporaryDirectory(dir=project.parent) as tmp:
        cooked = Path(tmp) / "in-place.glb"
        cli("asset", "root-motion", MODEL, "--root", "root", "--yaw", "--out", cooked)
        shutil.copyfile(cooked, assets / cooked.name)
        names = ("Walk_Loop", "Jog_Fwd_Loop", "Sprint_Loop")
        args = ["asset", "gait", cooked, "--left", "ball_l", "--right", "ball_r"]
        for name in names:
            args.extend(("--clip", name))
        gait = cli(*args, "--out", Path(tmp) / "gait.motion.json")["profile"]
        shutil.copyfile(Path(tmp) / "gait.motion.json", assets / "gait.motion.json")
        paced = cli(*args, "--pace", "support")["profile"]
    config = {
        "authored": gait["clips"][1]["speed"],
        "paced": paced["clips"][1]["speed"],
        "sprint": paced["clips"][2]["speed"],
        "midpoint": paced["clips"][1]["midStride"],
    }
    write_json(
        project / "game.json",
        dict(
            id="gait",
            title="Gait",
            width=768,
            height=512,
            scene="scenes/raw.json",
            script="assets/scripts/gait.lua",
            config=config,
        ),
    )
    write_json(assets / "paced.motion.json", paced)
    plain = [{"clip": row["clip"], "speed": row["speed"]} for row in gait["clips"]]
    write_json(assets / "plain.motion.json", {"clips": plain, "events": gait["events"]})
    write_json(assets / "turn.motion.json", {"clips": [{"clip": "Turn90_L"}]})
    strike = {"clip": "Sword_Attack", "loop": False, "events": [{"phase": 13 / 46, "name": "strike"}]}
    write_json(assets / "strike.graph.json", {"initial": "cut", "states": {"cut": strike}})
    write_json(
        assets / "strike.warp.json",
        {
            "clip": "Sword_Attack",
            "end": 13 / 46,
            "node": "hand_r",
            "support": {"ankle": "foot_l", "ball": [0, 0.181, 0.013], "until": 0.46, "maxDrop": 0.02},
        },
    )
    shutil.copyfile(MODEL.parents[1] / "gait.motion.json", assets / "graph.motion.json")
    write_json(
        assets / "character.graph.json",
        {
            "inputs": {"grounded": True, "jab": False, "speed": 0, "travel": 0},
            "initial": "move",
            "states": {
                "move": {"motion": "assets/graph.motion.json", "speed": "speed", "distance": "travel"},
                "air": {"clip": "Jump_Loop"},
                "strike": {
                    "clip": "Punch_Jab",
                    "loop": False,
                    "events": [{"name": "impact", "tag": "hand_r", "phase": 0.25}],
                },
            },
            "transitions": [
                {"name": "takeoff", "from": "*", "to": "air", "when": {"grounded": False}, "fade": 0.2},
                {
                    "name": "land",
                    "from": "air",
                    "to": "move",
                    "when": {"grounded": True},
                    "fade": 0.2,
                    "entry": "resume",
                    "minEventWeight": 0.65,
                },
                {"name": "jab", "from": "move", "to": "strike", "when": {"jab": True}},
                {"name": "ready", "from": "strike", "to": "move", "finished": True, "entry": "resume"},
            ],
        },
    )
    for name in ("raw", "wide"):
        write_json(
            project / f"scenes/{name}.json",
            {
                "name": name,
                "camera3d": {"eye": [2.8, 1.55, 3.05], "target": [0, 0.84, 0], "fov": 34},
                "environment": {
                    "shadows": True,
                    "shadowSize": 7,
                    "shadowSoftness": 0.45,
                    "horizon": "#547695",
                    "sky": "#183454",
                    "ambient": "#bed9ff",
                    "direction": [-0.6, 0.75, 0.85],
                    "intensity": 4.8,
                    "samples": 1,
                },
                "entities": [
                    {"id": "actor", "mesh": {"model": f"assets/{name}.glb"}},
                    {
                        "id": "graph",
                        "mesh": {
                            "model": "assets/raw.glb",
                            "lodModel": "assets/wide.glb",
                            "lodDistance": 10 if name == "raw" else 1,
                        },
                    },
                    {"id": "plain", "visible": False, "mesh": {"model": f"assets/{name}.glb"}},
                    *[
                        {"id": actor, "visible": False, "mesh": {"model": "assets/in-place.glb"}}
                        for actor in ("driver", "unchecked", "jog", "paced", "timed", "fit", "strike")
                    ],
                    {"id": "limit", "position": [-3, 1.5, 2.6], "body3d": {"size": [2, 3, 0.3]}},
                    {
                        "id": "floor",
                        "scale": [60, 0.1, 60],
                        "position": [0, -0.05, 0],
                        "body3d": {"size": [60, 0.1, 60]},
                        "mesh": {"model": "@cube", "color": "#355469"},
                    },
                ],
            },
        )


def run(work, reports, jobs):
    reports.mkdir(parents=True, exist_ok=True)
    project = work / "fixture"
    fixture(project)
    images = {}
    timeline = None
    for platform in ("windows", "web"):
        for name in ("raw", "wide"):
            target = reports / f"{platform}-{name}.png"
            report = target.with_suffix(".json")
            cli(
                "screenshot",
                project,
                "--scene",
                name,
                "--platform",
                platform,
                "--frames",
                213,
                "-o",
                target,
                "--report",
                report,
                "-j",
                jobs,
            )
            data = json.loads(report.read_text(encoding="utf-8"))
            state = data["final"]["state"]
            branch = state["branch"]
            assert branch["cancels"] == 2 and branch["hits"] == 1 and 0 < branch["weight"] < 1, branch
            assert branch["muted"] == 1 and "muted185" in branch["log"], branch
            assert branch["contacts"] >= 2 and branch["worst"] < 0.055, branch
            if timeline is None:
                timeline = branch["log"]
            assert branch["log"] == timeline, "Graph transition and marker ticks changed across hosts or LOD"
            assert not data["errors"] and data["released"]["gpuObjects"] == 0
            assert state["steps"] == 8 and 0 < state["worst"] < 0.055, state
            assert state["worst"] < state["unsynced"] * 0.5, state
            driver = state.pop("driver")
            # Calibrated left/right support periods differ slightly. At a wall
            # the same proposed phase is evaluated repeatedly until we move.
            assert state["blocked"] and abs(state["travel"] - 3.46125) < 0.005, state
            assert driver["grounded"] and 2.08 < driver["feet"][2] < 2.11, driver
            assert state["driverFoot"]["ticks"] > 60 and state["driverFoot"]["slide"] < 0.002, state
            assert state["wallFoot"]["slide"] > 0.9 and state["falseEvents"] >= 2, state
            assert state["wallEvents"] == 0, state
            assert state["jogFoot"]["ticks"] == state["pacedFoot"]["ticks"] > 35, state
            assert state["pacedFoot"]["slide"] < 0.55 * state["jogFoot"]["slide"], state
            timed, fit = state["timedFoot"], state["fitFoot"]
            assert min(timed["ticks"], fit["ticks"]) > 35, state
            assert fit["slide"] / fit["ticks"] < timed["slide"] / timed["ticks"] * 0.6, state
            with Image.open(target) as frame:
                image = np.asarray(frame.convert("RGB"), dtype=float)
            assert (image[:, :, 0] > image[:, :, 2] + 40).sum() > 3500, "missing orange mannequin"
            images[platform, name] = image
            print(platform, name, state, flush=True)
        error = np.abs(images[platform, "wide"] - images[platform, "raw"]).mean()
        assert error < 0.05, f"Skin remapping changed rendered pose by {error}"
    delta = np.abs(images["windows", "raw"] - images["web", "raw"]).mean()
    assert delta < 2.0, f"Cross-platform mean pixel difference {delta}"
    print(f"Verified high skin indices and synchronized footsteps on both hosts, mean RGB difference {delta:.4f}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--reports", type=Path, required=True)
    parser.add_argument("--jobs", "-j", type=int, default=3)
    args = parser.parse_args()
    run(args.work.resolve(), args.reports.resolve(), args.jobs)
