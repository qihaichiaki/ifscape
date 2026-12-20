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

MODEL = ROOT / "tests/fixtures/media/models/quaternius.glb"
GAIT = {
    "sync": [0, 0.5],
    "clips": [
        {"clip": "Walk_Loop", "speed": 0.975, "sync": [0.10, 0.60]},
        {"clip": "Jog_Fwd_Loop", "speed": 5.357, "sync": [0.05, 0.55]},
        {"clip": "Sprint_Loop", "speed": 8.25, "sync": [0.05, 0.60]},
    ],
    "events": [{"phase": 0, "name": "step", "tag": "ball_l"}, {"phase": 0.5, "name": "step", "tag": "ball_r"}],
}

SCRIPT = """return {
    start=function(c)
        local s=c.state
        s.phase=0
        s.steps=0
        s.worst=0
        s.unsynced=0
        c.layer3D("actor",1,{animation="Sword_Attack", root="spine_01", weight=0.25})
        s.driver={feet={-3,0,0},velocity={0,0,0}}
        s.walk=0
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
        local f=c.animation3D("driver","assets/walk.motion.json",{phase=s.walk})
        assert(f.hasRootMotion and f.rootDelta[3]>0)
        s.walk=f.phase
        s.travel=s.travel+f.rootDelta[3]
        s.driver.velocity[3]=f.rootDelta[3]/dt
        s.driver=c.character3D(s.driver,{},{brake=0,airBrake=0,ignore="driver"})
        if s.driver.wallId=="limit" then s.blocked=true end
        c.set("driver",{position=s.driver.feet})
        local bone=c.socket("driver","root").position
        assert(math.abs(bone[3]-s.driver.feet[3])<0.00001)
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
    write_json(
        project / "game.json",
        dict(id="gait", title="Gait", width=768, height=512, scene="scenes/raw.json", script="assets/scripts/gait.lua"),
    )
    (assets / "scripts/gait.lua").write_text(SCRIPT, encoding="utf-8")
    write_json(assets / "gait.motion.json", GAIT)
    plain = [{"clip": row["clip"], "speed": row["speed"]} for row in GAIT["clips"]]
    write_json(assets / "plain.motion.json", {"clips": plain, "events": GAIT["events"]})
    shutil.copyfile(MODEL, assets / "raw.glb")
    (assets / "wide.glb").write_bytes(expanded(MODEL.read_bytes()))
    with tempfile.TemporaryDirectory(dir=project.parent) as tmp:
        cooked = Path(tmp) / "in-place.glb"
        cli("asset", "root-motion", MODEL, "--root", "root", "--yaw", "--out", cooked)
        shutil.copyfile(cooked, assets / cooked.name)
    write_json(assets / "walk.motion.json", {"clips": [{"clip": "Walk_Loop"}]})
    write_json(assets / "turn.motion.json", {"clips": [{"clip": "Turn90_L"}]})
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
                    {"id": "plain", "visible": False, "mesh": {"model": f"assets/{name}.glb"}},
                    {"id": "driver", "visible": False, "mesh": {"model": "assets/in-place.glb"}},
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
            assert not data["errors"] and data["released"]["gpuObjects"] == 0
            assert state["steps"] == 8 and 0 < state["worst"] < 0.055, state
            assert state["worst"] < state["unsynced"] * 0.5, state
            driver = state.pop("driver")
            assert state["blocked"] and abs(state["travel"] - 3.46125) < 0.001, state
            assert driver["grounded"] and 2.08 < driver["feet"][2] < 2.11, driver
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
