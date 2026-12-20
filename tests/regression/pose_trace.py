"""Observe solved skeletons directly in inspect and live, including a rotating carrier."""

import argparse
import math
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.cli.test_actor import FULL, MODEL, MODEL_NAME, split_pivots, variant
from tests.support.cli import cli
from tests.support.host import require
from toolchain.assets.terrain import plan, publish
from toolchain.paths import ROOT
from toolchain.projects.project import Project, read_object, write_json

from PIL import Image

SAMPLE = ROOT / "templates/locomotion"
RIDE = """
return {update=function(c)
    c.animate("actor","Idle_Loop",{speed=0,time=0})
    local t=c.frame
    local yaw=t*3
    local at=t*.1
    c.set("floor",{position={at,-.42,0},rotation={0,yaw,0}})
    -- Slide exactly 1 cm along the local X axis after four stationary frames.
    local step=t>4 and .01 or 0
    local a=math.rad(yaw)
    c.set("actor",{position={at+step*math.cos(a),0,-step*math.sin(a)},rotation={0,yaw,0}})
end,afterPhysics=function(c)
    local foot=c.entity("actor").properties.locomotion.feet[1]
    local hit=c.footContact3D("actor",foot,{mask=1})
    assert(hit and hit.id=="floor" and math.abs(hit.gap)<.035)
    c.state.deck=c.state.deck or hit.localPoint
    local carried=c.worldPoint(hit.id,c.state.deck)
    local x,z=carried[1]-hit.point[1],carried[3]-hit.point[3]
    local step=c.frame>4 and .01 or 0
    assert(math.abs(math.sqrt(x*x+z*z)-step)<.0001)
end}
"""
SURFACES = """
local feet
return {
start=function(c)
    feet=c.entity("actor").properties.locomotion.feet
    c.state.steps={}
end,
update=function(c)
    c.set("actor",{position={0,0,(c.frame-121)*.98172/60},rotation={0,0,0}})
end,
afterPhysics=function(c)
    local events=c.motionMatch3D("actor","assets/forward.match.json",{velocity={0,.98172}},{output="events"})
    for _,event in ipairs(events) do
        assert(event.name=="step")
        local foot=feet[event.tag==feet[1].toe and 1 or 2]
        local hit=c.footContact3D("actor",foot,{mask=2})
        assert(hit and hit.triangle>=0 and hit.material=="terrain")
        assert(hit.normal[2]>.99 and hit.layers[hit.surface]>=.5)
        assert(c.footContact3D("actor",foot,{mask=1})==nil)
        table.insert(c.state.steps,hit)
    end
end}
"""


def surfaces(root):
    """Walk over two materials on one collider, querying the shoe only on the event frame."""
    shutil.copytree(SAMPLE, root, dirs_exist_ok=True)
    src = root / "art/ground"
    src.mkdir()
    Image.new("I;16", (17, 17)).save(src / "height.png")
    Image.new("RGB", (16, 16), (110, 68, 23)).save(src / "mud.png")
    Image.new("RGB", (16, 16), (85, 90, 96)).save(src / "rock.png")
    mask = Image.new("L", (17, 17))
    mask.paste(255, (0, 8, 17, 17))
    mask.save(src / "mask.png")
    value = dict(
        height="height.png",
        size=[8, 1, 8],
        origin=[-4, 0, -4],
        tile=16,
        atlas=128,
        category=2,
        layers=[
            dict(name="mud", albedo="mud.png", repeat=1),
            dict(name="rock", albedo="rock.png", mask="mask.png", repeat=1),
        ],
    )
    scene = read_object(root / "scenes/main.json")
    scene["entities"] = [e for e in scene["entities"] if e["id"] == "actor"]
    write_json(root / "scenes/main.json", scene)
    draft = plan(
        Project.load(str(root)), "art/ground/surface.json", value, scene="scenes/main.json", out="scenes/ground"
    )
    game = read_object(root / "game.json")
    game["config"]["motion"]["mask"] = value["category"]
    game["scene"] = publish(draft, write_recipe=True)["entry"]
    write_json(root / "game.json", game)
    cli(
        "asset",
        "motion-index",
        root,
        "--actor",
        "assets/actor.prefab.json",
        "--out",
        root / "assets/forward.match.json",
    )
    (root / "assets/scripts/main.lua").write_text(SURFACES, encoding="utf-8")
    write_json(root / "tests/walk.json", {"steps": [{"op": "advance", "frames": 240}]})


def stair_pivots(root, inspect):
    """Auxiliary pivots must preserve authored and generated rigs on the same six steps."""
    shutil.copytree(SAMPLE, root, dirs_exist_ok=True)
    scene = read_object(root / "scenes/main.json")
    write_json(
        root / "tests/walk.json", {"steps": [dict(op="key", key="W", down=True), dict(op="advance", frames=230)]}
    )
    original = {}
    for rig in ("source", "helpers"):
        if rig == "helpers":
            variant(MODEL, root / MODEL_NAME, split_pivots)
        generated = cli("asset", "actor", root, MODEL_NAME, *FULL, "--out", f"assets/actors/{rig}")
        for config, entry in (("manual", "assets/actor.prefab.json"), ("generated", generated["entry"])):
            scene["prefabs"]["actor"]["source"] = entry
            write_json(root / "scenes/main.json", scene)
            _, full = inspect(root, "walk.json", f"stairs-{config}-{rig}", "--pose", "actor")
            data = full["pose"]
            require(data["coverage"] == "complete" and data["markerNear"] == data["markerCount"] == 8, data)
            for foot in data["contacts"].values():
                require(foot["lowest"]["gap"] > -0.015 and foot["slide"]["mean"] < 0.015, foot)
            track = [sample["pose"]["joints"] for sample in full["trace"]["rows"]]
            require(len(track) == 230, len(track))
            if rig == "source":
                original[config] = track
                continue
            peak = max(
                math.dist(before[node]["world"], after[node]["world"])
                for before, after in zip(original[config], track)
                for node in ("foot_l", "foot_r", "calf_l", "calf_r")
            )
            require(peak < 0.0001, (config, peak))
            print(f"Stair helper pivots ({config}): maximum deviation {peak * 1000:.3f} mm")


def run(work, reports, jobs):
    def inspect(project, script, name, *args):
        report = reports / (name + ".json")
        result = cli(
            "inspect",
            project,
            "--platform",
            "windows",
            "--jobs",
            jobs,
            "--script",
            script,
            "--out",
            reports / "captures",
            "--report",
            report,
            *args,
        )
        return result, read_object(report)

    case, full = inspect(SAMPLE, "course.json", "course", "--pose", "actor")
    data = full["pose"]
    require("final" not in case and "trace" not in case and "joints" not in case["pose"], list(case))
    require(data["coverage"] == "complete" and not data["truncated"] and data["observed"] > 300, case)
    require(data["markerCount"] == data["markerNear"] == full["final"]["state"]["steps"] == 9, case)
    for marker in data["markers"]:
        hit = marker["contact"]
        require(hit["id"] == marker["floor"] and abs(hit["gap"]) <= 0.035, marker)
        require("triangle" not in hit and "surface" not in hit, hit)
    require(set(data["contacts"]) == {"ball_l", "ball_r"}, case)
    require(0.01 < data["peakChange"]["metres"] < 0.20 and data["peakTravel"]["tick"] > 0, case)
    require(all(foot["slide"]["count"] > 40 for foot in data["contacts"].values()), case)
    for foot in data["contacts"].values():
        slide = foot["slide"]
        require(sum(entry["count"] for entry in slide["byPoint"].values()) == slide["count"], slide)
        require(abs(sum(entry["total"] for entry in slide["byPoint"].values()) - slide["total"]) < 3e-6, slide)
        require(set(slide["byPoint"]) <= {"heel", "ball", "tip"}, slide)

    case, full = inspect(SAMPLE, "layers.json", "layers", "--pose", "actor", "--joint", "foot_l", "--joint", "pelvis")
    data = full["pose"]
    require(set(data["joints"]) == {"pelvis", "foot_l"}, case)
    takeoff = [t for t in data["transitions"] if t.get("rule") == "takeoff" and t["from"] == "rest"]
    require(len(takeoff) == 1 and takeoff[0]["peakChange"]["metres"] < 0.10, case)
    rows = full["trace"]["rows"]
    require(rows[-1]["generation"] > 1 and any(r["pose"].get("layers") for r in rows), case)
    pairs = sum(a["generation"] == b["generation"] and b["frame"] == a["frame"] + 1 for a, b in zip(rows, rows[1:]))
    require(data["joints"]["foot_l"]["travel"]["count"] == pairs, case)

    live = cli(
        "live",
        SAMPLE,
        "--start",
        "--paused",
        "--hidden",
        "--close",
        "--no-build",
        "--op",
        '{"op":"step","frames":6}',
        "--pose",
        "actor",
        "--trace",
        "/state/motion",
        "--trace-start",
        2,
        "--trace-every",
        2,
        "--trace-limit",
        2,
    )
    require(live["released"] and live["pose"]["truncated"] and live["pose"]["observed"] == 2, list(live))
    require([r["tick"] for r in live["trace"]["rows"]] == [2, 4] and live["trace"]["firstOmitted"] == 6, list(live))
    require(live["trace"]["coverage"]["/state/motion"]["status"] == "complete", list(live))

    project = work / "ride"
    shutil.copytree(SAMPLE, project, dirs_exist_ok=True)
    scene = read_object(project / "scenes/main.json")
    scene["entities"] = [e for e in scene["entities"] if e["id"] in ("actor", "floor")]
    write_json(project / "scenes/main.json", scene)
    (project / "assets/scripts/main.lua").write_text(RIDE, encoding="utf-8")
    pose = {
        "entity": "actor",
        "mask": 1,
        "joints": [],
        "probes": {"boot": {"tip": {"node": "ball_l", "offset": [0, 0.064, -0.015]}}},
    }
    script = project / "tests/ride.json"
    write_json(script, {"trace": {"pose": pose}, "steps": [{"op": "advance", "frames": 8}]})
    case, full = inspect(project, script, "ride", "--trace-all")
    points = [r["pose"]["probes"]["boot"]["tip"] for r in case["trace"]["rows"]]
    require(math.dist(points[0]["world"], points[-1]["world"]) > 0.5, points)
    require(math.dist(points[0]["anchor"], points[3]["anchor"]) < 0.0001, points)
    slide = full["pose"]["contacts"]["boot"]["slide"]
    require(slide["count"] == 7 and abs(slide["peak"]["metres"] - 0.01) < 0.0001, slide)
    case, _ = inspect(project, script, "missing", "--pose", "absent")
    require(case["pose"]["coverage"] == "neverFound" and case["pose"]["missing"] == {"entity": 8}, case)

    # Two identically named wrists must remain independently addressable.
    wrists = []
    selectors = {}

    def rename(doc):
        for i, node in enumerate(doc["nodes"]):
            selectors[node.get("name")] = f"#{i}"
            if node.get("name") in ("hand_l", "hand_r"):
                wrists.append(f"#{i}")
                node["name"] = "wrist"

    variant(MODEL, project / "assets/models/actor.glb", rename)
    require(len(wrists) == 2, wrists)
    write_json(script, {"steps": [{"op": "advance", "frames": 1}]})
    bad = cli("inspect", project, "--jobs", jobs, "--script", script, "--pose", "actor", "--joint", "wrist", expected=1)
    require("ambiguous glTF node wrist" in str(bad["errors"]), bad)
    require(all(key in str(bad["errors"]) for key in wrists), bad)

    # The OpenGL renderer consumes the same selectors as the pose sampler.
    prefab = project / "assets/actor.prefab.json"
    actor = read_object(prefab)
    for capsule in actor["mesh"]["occluders"]:
        for end in ("nodeA", "nodeB"):
            capsule[end] = selectors[capsule[end]]
    write_json(prefab, actor)
    write_json(
        script,
        {
            "windowsRenderer": "gl43",
            "steps": [
                {"op": "advance", "frames": 1},
                {"op": "capture", "name": "indexed"},
                {"op": "snapshot", "name": "actor"},
            ],
        },
    )
    a, b = wrists
    case, full = inspect(project, script, "wrists", "--render", "--pose", "actor", "--joint", a, "--joint", b)
    gpu = full["snapshots"][0]["state"]["resources"]["gpu"]
    require(gpu["device"]["path"] == "gl43" and gpu["stage"]["indirectShadows"] >= 2, gpu)
    joints = full["trace"]["rows"][0]["pose"]["joints"]
    require(math.dist(joints[a]["local"], joints[b]["local"]) > 0.2, case)
    with TemporaryDirectory(dir=work) as trial:
        surfaces(Path(trial))
        _, full = inspect(Path(trial), "walk.json", "surfaces", "--pose", "actor")
        steps = full["final"]["state"]["steps"]
        require(len(steps) == full["pose"]["markerNear"] == full["pose"]["markerCount"] >= 5, steps)
        require(len({hit["id"] for hit in steps}) == 1 and {hit["surface"] for hit in steps} == {"mud", "rock"}, steps)
        for hit, marker in zip(steps, full["pose"]["markers"]):
            z = hit["point"][2]
            if abs(z) > 0.6:
                require(hit["layers"]["mud" if z < 0 else "rock"] > 0.99, hit)
            observed = marker["contact"]
            for key in ("probe", "id", "surface", "material", "triangle"):
                require(observed[key] == hit[key], marker)
            for key in ("point", "normal", "localPoint", "sole"):
                require(math.dist(observed[key], hit[key]) < 1e-5, marker)
            require(abs(observed["layers"]["mud"] - hit["layers"]["mud"]) < 1e-5, marker)
    with TemporaryDirectory(dir=work) as trial:
        stair_pivots(Path(trial), inspect)
    print("Measured 9 footfalls, reset and transitions, 2 live samples, a rotating deck and 2 terrain surfaces", slide)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--reports", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=2)
    args = parser.parse_args()
    run(args.work.resolve(), args.reports.resolve(), args.jobs)
