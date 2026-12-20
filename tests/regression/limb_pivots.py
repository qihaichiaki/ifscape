"""Compare stairs, matched strides and support-limited strikes across equivalent exported rigs."""

import math
import shutil

from tests.cli.test_actor import FULL, MODEL, MODEL_NAME, split_pivots, variant
from tests.support.cli import cli
from tests.support.host import require
from toolchain.projects.project import read_object, write_json

SAMPLE = MODEL.parents[2]
CALIBRATE = """
return {
start=function(c)
    local warp="assets/strike.warp.json"
    local mark=13/46
    local p=c.motionWarp3D("strike",warp,{from=0,to=mark,target={0,0,0}}).source
    local far=c.motionWarp3D("strike",warp,{from=0,to=mark,target={p[1],p[2],p[3]+.2}})
    assert(far.limited and far.supportScale<.85 and far.supportScale>.4 and far.residual[3]>.03)
    c.state.support=far.supportScale
    c.state.delta=far.rootDelta
    c.state.correction=0
end,
update=function(c)
    local tick=c.frame
    local v=tick<=50 and .98172 or (tick<=90 and -.98172 or (tick>125 and tick<=163 and 3.28 or 0))
    c.motionMatch3D("actor",c.config.index,{velocity={0,v}},{output="pose"})
    c.motionMatch3D("raw",c.config.index,{velocity={0,v},contactWeight=0},{output="pose"})
    for _,node in ipairs({"ball_l","ball_r"}) do
        local a,b=c.socket("actor",node).position,c.socket("raw",node).position
        local shift=math.sqrt((a[1]-b[1])^2+(a[2]-b[2])^2+(a[3]-b[3])^2)
        c.state.correction=math.max(c.state.correction,shift)
    end
end}
"""


def compare(source, candidate, frames, label):
    joints = ("foot_l", "foot_r", "calf_l", "calf_r")
    require(len(source) == len(candidate) == frames, (label, len(source), len(candidate)))
    peak = max(
        math.dist(a["pose"]["joints"][node]["world"], b["pose"]["joints"][node]["world"])
        for a, b in zip(source, candidate)
        for node in joints
    )
    require(peak < 0.0001, (label, peak))
    print(f"Helper pivots ({label}): maximum deviation {peak * 1000:.3f} mm")


def verify_pivots(root, inspect):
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
            rows = full["trace"]["rows"]
            if rig == "source":
                original[config] = rows
            else:
                compare(original[config], rows, 230, f"stairs {config}")
    # Reuse the generated prefabs and the same two source files to check
    # the animation-only foot correction independently of ground fitting.
    game = read_object(root / "game.json")
    game.update(scene="scenes/calibration.json", script="assets/scripts/calibrate.lua")
    (root / game["script"]).write_text(CALIBRATE, encoding="utf-8")
    write_json(root / "tests/measure.json", {"steps": [dict(op="advance", frames=200)]})
    foot = read_object(root / "assets/actor.prefab.json")["properties"]["locomotion"]["feet"][0]
    support = {field: foot[field] for field in ("hip", "knee", "ankle", "ball")}
    support.update(until=0.46, maxDrop=0.02)
    write_json(root / "assets/strike.warp.json", dict(clip="Sword_Attack", end=13 / 46, node="hand_r", support=support))
    outputs = []
    for rig in ("source", "helpers"):
        if rig == "source":
            shutil.copyfile(MODEL, root / MODEL_NAME)
        else:
            variant(MODEL, root / MODEL_NAME, split_pivots)
        strike = f"assets/models/{rig}.glb"
        cli(
            "asset",
            "root-motion",
            root / MODEL_NAME,
            "--root",
            "root",
            "--yaw",
            "--clip",
            "Sword_Attack",
            "--out",
            root / strike,
        )
        index = f"assets/{rig}.match.json"
        actor = f"assets/actors/{rig}/actor.prefab.json"
        cli("asset", "motion-index", root, "--actor", actor, "--out", root / index)
        game["config"]["index"] = index
        write_json(root / "game.json", game)
        scene = dict(
            name="calibration",
            prefabs={"player": dict(source=actor)},
            entities=[
                dict(id="actor", prefab="player"),
                dict(id="raw", prefab="player"),
                dict(id="strike", mesh=dict(model=strike)),
            ],
        )
        write_json(root / game["scene"], scene)
        _, full = inspect(root, "measure.json", f"matching-{rig}", "--pose", "actor")
        require(full["pose"]["markerCount"] >= 3 and full["pose"]["transitionCount"] >= 3, full["pose"])
        require(full["final"]["state"]["correction"] > 0.02, full["final"]["state"])
        outputs.append(full)
    source, helpers = outputs
    compare(source["trace"]["rows"], helpers["trace"]["rows"], 200, "matching")
    a, b = source["final"]["state"], helpers["final"]["state"]
    require(abs(a["support"] - b["support"]) < 1e-5 and math.dist(a["delta"], b["delta"]) < 1e-5, (a, b))
    require(abs(a["correction"] - b["correction"]) < 1e-5, (a, b))
