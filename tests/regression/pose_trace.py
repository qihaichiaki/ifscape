"""Observe solved skeletons directly in inspect and live, including a rotating carrier."""

import argparse
import math
from pathlib import Path
import shutil
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.cli.test_root_motion import MODEL, variant
from tests.support.cli import cli
from tests.support.host import require
from toolchain.paths import ROOT
from toolchain.projects.project import read_object, write_json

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
end}
"""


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
    print("Measured 9 footfalls, reset and transitions, 2 live samples and a rotating deck", slide)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--reports", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=2)
    args = parser.parse_args()
    run(args.work.resolve(), args.reports.resolve(), args.jobs)
