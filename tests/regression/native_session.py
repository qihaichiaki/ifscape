"""Exercise Windows dev control through the real mailbox and hidden game window."""

from __future__ import annotations

import argparse
import base64
from io import BytesIO
from pathlib import Path
import shutil
import sys
import time

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.support.host import ROOT, native, require
from tests.support.playtest_driver import Driver
from toolchain.projects.project import Project, build, read_object, write_json
from toolchain.paths import TOOLS

sys.path.insert(0, str(TOOLS / "python"))
from PIL import Image

GAME = """return {
  draw=function(c)
    c.rect(550, 300, 180, 120, "#ff00ff")
  end,
  start=function(c)
    c.state = {distance=c.arrival().distance or 0, age=0}
  end,
  update=function(c)
    c.state.age=c.state.age+1
    if c.held('W') then c.state.distance=c.state.distance+1 end
    if c.pressed('E') then c.scene('scenes/next.json', {distance=c.state.distance}) end
    if c.pressed('Q') then error('invalid branch') end
  end
}
"""


def fixture(folder):
    shutil.copytree(ROOT / "templates/basic3d", folder)
    game = read_object(folder / "game.json")
    game["id"] = "control3d"
    write_json(folder / "game.json", game)
    other = read_object(folder / game["scene"])
    other["name"] = "next"
    write_json(folder / "scenes/next.json", other)
    (folder / game["script"]).write_text(GAME, encoding="utf-8")
    return Project.load(str(folder))


def exercise(exe, reports):
    reports.mkdir(exist_ok=True, parents=True)
    track = {
        "initial": [{"op": "key", "key": "W", "down": True}, {"op": "key", "key": "E", "down": True}],
        "steps": [{"op": "advance", "frames": 3}],
    }
    with native(exe) as preview:

        def session(action, **payload):
            return preview.command({"op": "session", "action": action, **payload})

        require(session("primeInput", recording=track)["ok"], "initial controls failed")
        require(not session("primeInput", recording=track)["ok"], "reprimed the same scene")
        preview.send({"op": "step", "frames": 3})
        frame = session("hold")
        require(
            frame["session"]["generation"] == 1 and frame["final"]["state"]["distance"] == 3,
            "held controls must survive without new presses",
        )
        require(frame["recording"]["initial"] == track["initial"], "missing initial state")
        require(not session("resume")["ok"], "accepted preview takeover")
        fresh = session("seek", recording={"steps": []})
        require(fresh["ok"] and "initial" not in fresh["recording"], "failed to reset after preview")
    with native(exe, record=reports / "recorded.json") as player:

        def command(action, *, expect=True, **payload):
            reply = player.command({"op": "session", "action": action, **payload})
            require(reply["ok"] is expect and "session" in reply, reply.get("errors"))
            return reply

        initial = command("status")
        command("primeInput", expect=False, recording=track)
        require(initial["session"]["paused"] and "final" not in initial and "recording" not in initial, initial)
        # Input received before the first simulation step must remain a press.
        press = {"op": "key", "key": "W", "down": True}
        first = command("seek", recording={"steps": [press]})
        require(first["recording"]["steps"] == [press] and first["session"]["ticks"] == 0, first["recording"])
        player.send({"op": "step", "frames": 10})
        entry = command("hold")
        require(entry["final"]["state"]["distance"] == 10, entry["final"]["state"])
        script = {
            "seed": 8372,
            "arrival": {"distance": 8},
            "steps": [
                press,
                {"op": "advance", "frames": 10},
                {"op": "tap", "key": "E"},
                press,
                {"op": "advance", "frames": 6},
            ],
        }
        moved = command("seek", recording=script)
        state = moved["final"]["state"]
        require(
            moved["sessionTicks"] == [0, 11] and moved["sessionScenes"] == ["scenes/main.json", "scenes/next.json"],
            (moved["sessionTicks"], moved["sessionScenes"]),
        )
        require(moved["session"]["ticks"] == 18 and moved["session"]["frame"] == 7 and state["distance"] == 25, state)
        require(
            moved["session"]["generation"] == 2 and moved["recording"]["arrival"] == {"distance": 8}, moved["session"]
        )
        original = command("hold")
        replay = command("seek", recording=original["recording"])
        require(replay["final"]["state"] == state and replay["session"] == original["session"], replay["session"])
        for broken in [
            {"steps": [{"op": "quit"}]},
            {"steps": [{"op": "set", "path": "/state/age", "value": 300}]},
            {"steps": [{"op": "advance", "frames": -5}]},
            {"steps": [], "initial": [press]},
            {"steps": [], "scene": "scenes/missing.json"},
            {"steps": [{"op": "tap", "key": "Q"}]},
        ]:
            failed = command("seek", expect=False, recording=broken)
            require(failed["session"] == original["session"], failed)
            require(command("hold")["final"]["state"] == state, "rejected seek changed the live game")

        query = {"camera3d": {"eye": [0, 1, 5], "target": [0, 1, 0], "fov": 60}}
        image = command("observe", query=query)["image"]
        require(image.startswith("data:image/png;base64,"), "expected a real game frame")
        png = base64.b64decode(image.partition(",")[2], validate=True)
        require(png.startswith(b"\x89PNG\r\n\x1a\n") and len(png) > 1000, "invalid PNG")
        (reports / "observe.png").write_bytes(png)
        game = command("observe", gameOnly=True, query={})
        frame = base64.b64decode(game["image"].partition(",")[2], validate=True)
        (reports / "game.png").write_bytes(frame)

        def center(data):
            image = Image.open(BytesIO(data)).convert("RGB")
            return image.getpixel((image.width // 2, image.height // 2))

        require(
            center(frame) == (255, 0, 255) and center(png) != (255, 0, 255), "game HUD missing or leaked into editor"
        )
        require(game["session"] == original["session"], "game capture changed the session")
        command("observe", gameOnly=True, query=query, expect=False)
        hit = command("observe", query={**query, "point": [640, 360]})
        require("image" not in hit and hit["pick"]["id"] == "cube", hit.get("pick"))
        require("image" not in command("observe", query={**query, "image": False}), "unexpected camera readback")
        after = command("hold")
        require(
            after["recording"] == original["recording"] and after["final"]["camera3d"] == original["final"]["camera3d"],
            "observer changed the player",
        )
        controls = Driver(player, reports)
        controls.tap("F8")
        opened = command("hold")
        require(opened["session"]["opened"], opened["session"])
        closed = command("hold", closePanel=True)
        require(closed["session"]["paused"] and not closed["session"]["opened"], closed["session"])
        command("seek", recording=original["recording"])
        command("resume", releaseInput=True)
        deadline = time.monotonic() + 5
        while command("status")["session"]["ticks"] <= 18:
            require(time.monotonic() < deadline, "resumed clock did not advance")
        held = command("hold")
        require(held["final"]["state"]["distance"] == 25, held["final"]["state"])
        player.send({"op": "step", "frames": 3})
        last = command("hold")
        require(last["session"]["ticks"] == held["session"]["ticks"] + 3, last["session"])
        write_json(
            reports / "observations.json", {"first": initial, "atTarget": original["session"], "last": last["session"]}
        )
        player.close()
        require(read_object(reports / "recorded.json") == last["recording"], "recording diverged at shutdown")
        print("Input, cross-scene seek, rollback, camera, pick, F8 and takeover passed", last["session"], flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--reports", type=Path, required=True)
    args = parser.parse_args()
    game = fixture(args.work / "project")
    binary = build(
        game,
        "windows",
        game.build_dir("windows", None, True),
        clean=False,
        no_build=False,
        quiet=True,
        dev=True,
        jobs=args.jobs,
    )
    exercise(binary / (game.id + ".exe"), args.reports)


if __name__ == "__main__":
    main()
