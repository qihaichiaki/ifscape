"""Exercise Windows dev control through the real mailbox and hidden game window."""

from __future__ import annotations

import argparse
import base64
from io import BytesIO
import json
import mmap
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import time
import uuid

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.support.host import ROOT, native, require
from tests.support.cli import cli
from tests.support.playtest_driver import Driver
from toolchain.projects.project import Project, build, read_object, write_json
from toolchain.sessions.player import WindowsPlayer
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


def live_agent(game, folder, reports):
    """An agent can discover a real player, replay input and look without Studio."""
    base = ("live", game.path, "--build-dir", folder, "--dev")

    def session(action, *args, **params):
        command = {"op": "session", "action": action, **params}
        return cli(*base, *args, "--op", json.dumps(command))

    launched = session("describe", "--start", "--hidden", "--paused", "--no-build", versions=[1])
    try:
        require(launched["session"]["ticks"] == 0 and launched["session"]["paused"], launched["session"])
        host = launched["host"]
        require({"seek", "hold", "observe"}.issubset(host["actions"]) and "gameOnly" in host["observe"], host)
        track = {"steps": [{"op": "key", "key": "W", "down": True}, {"op": "advance", "frames": 4}]}
        moved = session("seek", "--select", "/session/ticks", recording=track)
        require(moved["selected"]["/session/ticks"] == 4 and "final" not in moved, moved.get("selected"))
        frame = session("observe", query={}, gameOnly=True)
        require(frame["pid"] == launched["pid"] and frame["session"]["ticks"] == 4, frame["session"])
        image = base64.b64decode(frame["image"].partition(",")[2], validate=True)
        require(Image.open(BytesIO(image)).size == (1280, 720), "wrong agent snapshot")
        pick = session("observe", query={"point": [640, 360]})
        require("pick" in pick and "image" not in pick, "agent pick needs no pixel transfer")
        held = session("hold")
        require(held["recording"]["steps"] == track["steps"], held["recording"]["steps"])
        write_json(reports / "agent.json", {"host": host, "session": held["session"], "pick": pick["pick"]})
        (reports / "agent.png").write_bytes(image)
    finally:
        closed = session("status", "--close")
        require(
            not closed["released"]["sessionActive"] and closed["released"]["gpuObjects"] == 0, "agent leaked resources"
        )


def viewport(player):
    """Compare raw UI pixels to the lossless capture of this exact frame."""
    owner = WindowsPlayer(player.folder, player.proc.pid, player.proc)
    host = owner.negotiate()
    require(host["version"] == 1 and "rgba8" in host["ownerPreview"], host)
    ordinary = owner.session("observe", query={})
    png = base64.b64decode(ordinary["image"].partition(",")[2], validate=True)
    image = Image.open(BytesIO(png)).convert("RGBA")
    pixels = owner.preview("observe", image.size, query={})
    require(pixels["image"] == image.tobytes(), "preview differs in orientation, channels or content from the PNG")
    require(pixels["session"] == ordinary["session"], "reading raw pixels changed the game")
    missing = owner.session("observe", previewFrame="rgba8", query={})
    require(missing["image"] == ordinary["image"], "no fallback for a missing mapping")
    for w in (image.width - 1, image.width + 1, 16384):
        fallback = owner.preview("observe", (w, image.height), query={})
        require(fallback["image"] == ordinary["image"], "accepted a mismatched frame geometry")
    # Even a correctly sized mapping with the expected name is off limits
    # unless its header matches this specific request.
    key = uuid.uuid4().hex
    name = f"Local\\Ifscape.Studio.Frame.{owner.pid}.{key}"
    with mmap.mmap(-1, 48 + image.width * image.height * 4, tagname=name) as outsider:
        outsider[:48] = struct.pack("<8sII32s", b"IFSRGBA1", *image.size, b"wrong token")
        before = outsider[:]
        result = owner._request({"op": "session", "action": "observe", "query": {}, "previewFrame": "rgba8"}, key)
        require(result["image"] == ordinary["image"] and outsider[:] == before, "a foreign buffer was overwritten")


def entity_frames(session, scene, doc):
    """One exact baseline. Changing names, large rewrites and bad tokens must never be patched."""
    nodes = [{"id": f"灯-{i:03}"} for i in range(256)]
    nodes[1]["parent"] = nodes[0]["id"]
    nodes[2]["properties"] = {"flag": True}
    nodes[3].update(position=[0, -10, 1], mesh={"model": "@cube", "materials": {"*": {"roughness": 0.3}}})
    nodes[4]["light"] = {"intensity": 1.0}
    nodes[5]["body3d"] = {"type": "static"}
    nodes[6]["properties"] = {"note": "A\u0000B", "keys": [True, "1", 1.0]}
    nodes[7]["sprite"] = {"color": "#ffffff"}
    nodes[8]["rotation"] = [0.0, 0.0, 0.0]
    room = {**doc, "entities": [*doc["entities"], *nodes]}

    def mount(base, *, full=False):
        write_json(scene, room)
        reply = session(scene="scenes/main.json", entityBase=base)
        require(reply["ok"], reply["errors"])
        entities = reply["final"]["entities"]
        frame = reply["entityFrame"]
        require(frame["count"] == len(room["entities"]) and 0 < frame["cacheBytes"] <= 64 << 20, frame)
        if full:
            require("base" not in frame and len(entities) == frame["count"], frame)
        else:
            require(frame["base"] == base, frame)
        return frame["id"], entities

    try:
        token, previous = mount("", full=True)
        token, same = mount(token)
        require(not same, "unchanged entities were retransmitted")
        # An unsuccessful remount must not invalidate a committed baseline.
        scene.write_bytes(b"{")
        require(not session(scene="scenes/main.json", entityBase=token)["ok"], "corrupt scene was accepted")
        nodes[0]["position"] = [2, 4, 6]
        nodes[2]["properties"]["flag"] = 1
        token, delta = mount(token)
        require(set(delta) == {node["id"] for node in nodes[:3]}, list(delta))
        require(type(delta[nodes[2]["id"]]["properties"]["flag"]) is int, "boolean survived numeric edit")
        complete = session("hold")
        require("entityFrame" not in complete, "ordinary requests were patched")
        require({**previous, **delta} == complete["final"]["entities"], "reconstructed world differs from hold")
        previous = complete["final"]["entities"]
        nodes[3]["mesh"]["materials"]["*"]["roughness"] = 0.7
        nodes[4]["light"]["intensity"] = 0.0
        nodes[5]["body3d"]["friction"] = 0.72
        nodes[6]["properties"]["note"] = "A\u0000C"
        del nodes[7]["sprite"]
        nodes[8]["rotation"][2] = -0.0
        token, delta = mount(token)
        require(set(delta) == {n["id"] for n in nodes[3:9]}, list(delta))
        updated = session("hold")["final"]["entities"]
        require({**previous, **delta} == updated, "changed component omitted from frame")
        # A start hook changes an entity whose authored row didn't change.
        script = scene.parent.parent / "assets/scripts/main.lua"
        before = script.read_bytes()
        try:
            script.write_text(
                'return {start=function(c) c.set("灯-020",{visible=false}) end,update=function() end}', encoding="utf8"
            )
            token, delta = mount(token)
            require(set(delta) == {"灯-020"} and not delta["灯-020"]["visible"], delta)
            require({**updated, **delta} == session("hold")["final"]["entities"], "start hook lost from frame")
        finally:
            script.write_bytes(before)
        token, _ = mount(uuid.uuid4().hex, full=True)
        nodes[3]["id"] = "replacement"
        token, _ = mount(token, full=True)
        room["entities"].append({"id": "extra"})
        token, _ = mount(token, full=True)
        for node in nodes:
            node["visible"] = False
        token, _ = mount(token, full=True)
        malformed = session("hold", entityBase=7)
        require("entityFrame" not in malformed and malformed["ok"], "malformed opt-in altered a hold")
    finally:
        write_json(scene, doc)
    small = session(scene="scenes/main.json", entityBase="")
    require(small["ok"] and "entityFrame" not in small, "cached a tiny world")


def remount(exe, reports):
    """Only the private test archive is patched, never the built game."""
    data = exe.parent / "data"
    scene = data / "scenes/main.json"
    script = data / "assets/scripts/main.lua"
    texture = data / "assets/tint.png"
    doc = read_object(scene)
    cube = doc["entities"][1]
    cube["mesh"].update(texture="assets/tint.png", color="#ffffff")
    write_json(scene, doc)
    Image.new("RGB", (16, 16), (255, 0, 0)).save(texture, compress_level=0)
    with native(exe) as player:

        def session(action="remount", **payload):
            return player.command({"op": "session", "action": action, **payload})

        def mount():
            reply = session(scene="scenes/main.json", arrival={"distance": 4}, image=True)
            require(reply["ok"], reply.get("errors"))
            require(reply["session"]["paused"] and reply["reload"]["accepted"], reply["session"])
            require(reply["session"]["generation"] == 1 and reply["session"]["frame"] == 0, reply["session"])
            require(reply["sessionTicks"] == [0] and reply["sessionScenes"] == ["scenes/main.json"], "bad history")
            require(reply["recording"]["steps"] == [] and reply["final"]["state"]["distance"] == 4, "bad start")
            raw = base64.b64decode(reply["image"].partition(",")[2], validate=True)
            frame = Image.open(BytesIO(raw)).convert("RGB")
            require(frame.getpixel((640, 360)) == (255, 0, 255), "remount lost the authored HUD")
            return reply["reload"], raw

        player.send({"op": "step", "frames": 8})
        cube["position"][0] = 0.25
        write_json(scene, doc)
        warm, red = mount()
        require(warm["mode"] == "data" and warm["reusedGraphics"] and warm["checkedBytes"] > 0, warm)
        viewport(player)
        player.send({"op": "key", "key": "W", "down": True}, {"op": "step", "frames": 3})
        before = session("hold")
        require(before["final"]["state"]["distance"] == 7, before["final"]["state"])
        frame = session("observe", gameOnly=True, query={})["image"]
        for file, bad in [
            (scene, b"{"),
            (texture, b"not a PNG"),
            (script, b"return {start=function() error('reject start') end}"),
            # Fails on the first real draw, *after* graphics preparation.
            (script, b"local n=0; return {draw=function() n=n+1; if n>1 then error('reject draw') end end}"),
            (data / "engine/playtest.json", b"{"),
        ]:
            old = file.read_bytes()
            file.write_bytes(bad)
            try:
                failed = session(image=True)
                require(not failed["ok"] and failed["reload"]["accepted"] is False, failed.get("errors"))
                require(failed["session"] == before["session"] and "image" not in failed, failed["session"])
            finally:
                file.write_bytes(old)
            held = session("hold")
            require(held["recording"] == before["recording"], "rollback lost the input history")
            require(held["final"]["state"] == before["final"]["state"], "rollback changed gameplay")
            require(session("observe", gameOnly=True, query={})["image"] == frame, "rollback changed game pixels")
        player.send({"op": "step", "frames": 1})
        require(session("hold")["final"]["state"]["distance"] == 8, "failure released the held key")
        stats = texture.stat()
        Image.new("RGB", (16, 16), (0, 0, 255)).save(texture, compress_level=0)
        os.utime(texture, ns=(stats.st_atime_ns, stats.st_mtime_ns))
        require(texture.stat().st_size == stats.st_size, "test must preserve file size")
        cold, blue = mount()
        require(
            cold["mode"] == "full" and not cold["reusedGraphics"] and cold["changedFile"] == "assets/tint.png", cold
        )
        require(red != blue, "stale texture after same-size replacement")
        again, same = mount()
        require(again["reusedGraphics"] and same == blue, "fresh media did not remain reusable")
        write_json(reports / "remount.json", {"warm": warm, "updated": cold, "again": again})
        (reports / "before.png").write_bytes(red)
        (reports / "after.png").write_bytes(blue)
        entity_frames(session, scene, doc)
        Driver(player, reports).tap("F8")
        require(not session()["ok"] and session("status")["session"]["opened"], "remount closed F8")
        session("resume")
        require(not session()["ok"], "remounted a running game")
        print("Warm preview, rejected drafts, media reload and recovery passed", warm, flush=True)


def exercise(exe, reports):
    reports.mkdir(exist_ok=True, parents=True)
    track = {
        "initial": [{"op": "key", "key": "W", "down": True}, {"op": "key", "key": "E", "down": True}],
        "steps": [{"op": "advance", "frames": 3}],
    }
    with native(exe) as preview:

        def session(action, **payload):
            return preview.command({"op": "session", "action": action, **payload})

        first = session("hold")
        description = session("describe", versions=[3, 1])
        require(description["ok"] and description["session"] == first["session"], description)
        host = description["host"]
        require(host["protocol"] == "ifscape.session" and host["version"] == 1 and host["capture"] == "png", host)
        require(
            set(host["ownerPreview"])
            == {"primeInput", "remount", "rgba8", "entityDelta", "release", "poseTrace", "standby", "advanceObserve"}
            and "point" in host["observe"],
            host,
        )
        require(not {"image", "recording", "final"} & description.keys(), "discovery unexpectedly sampled the game")
        for versions in ([], [True], [0], [2, 3], [1] * 17):
            rejected = session("describe", versions=versions)
            require(not rejected["ok"] and rejected["session"] == first["session"], rejected)
        require(session("hold")["recording"] == first["recording"], "discovery changed inputs")
        write_json(reports / "discovery.json", description)
        for invalid in (None, -1, 0, True, 4294967296, preview.proc.pid):
            require(not session("standby", ownerPid=invalid)["ok"], "standby accepted an invalid owner")
        require(session("standby", ownerPid=os.getpid())["ok"], "could not start on-demand preview")
        require(not session("standby", ownerPid=os.getpid())["ok"], "replaced the previous preview owner")
        drawn = session("hold")["final"]["performance"]["renderedFrames"]
        time.sleep(0.3)
        require(
            drawn > 0 and session("hold")["final"]["performance"]["renderedFrames"] == drawn, "idle preview rendered"
        )
        require(session("primeInput", recording=track)["ok"], "initial controls failed")
        require(not session("remount")["ok"], "remounted an independent input preview")
        require(not session("primeInput", recording=track)["ok"], "reprimed the same scene")
        reply = preview.command(dict(studioPlayback=True, steps=[dict(op="step", frames=1)]))
        require(reply["ok"] and reply["progress"] == dict(frame=1, generation=1) and "final" not in reply, reply)
        for steps in ([dict(op="step", frames=601)], [dict(op="step", frames=1), dict(op="quit")]):
            reply = session("advanceObserve", steps=steps, query={})
            require(not reply["ok"] and reply["session"]["ticks"] == 1, reply)
        moved = session("advanceObserve", steps=[dict(op="advance", frames=2)], query={})
        require(
            moved["ok"] and moved["frame"] == 3 and "image" in moved and "final" not in moved, "missing replay image"
        )
        frame = session("hold")
        require(
            frame["session"]["generation"] == 1 and frame["final"]["state"]["distance"] == 3,
            "held controls must survive without new presses",
        )
        require(frame["recording"]["initial"] == track["initial"], "missing initial state")
        require(not session("resume")["ok"], "accepted preview takeover")
        fresh = session("seek", recording={"steps": []})
        require(fresh["ok"] and "initial" not in fresh["recording"], "failed to reset after preview")
        closed = session("release")
        require(closed["ok"] and "final" not in closed, "release inspected a discarded world")
        require(preview.proc.wait(timeout=10) == 0, "preview did not exit cleanly")
    with (
        native(exe) as preview,
        subprocess.Popen(
            [sys.executable, "-I", "-S", "-c", "import sys; sys.stdin.read()"],
            stdin=subprocess.PIPE,
            creationflags=subprocess.CREATE_NO_WINDOW,
        ) as owner,
    ):
        reply = preview.command(dict(op="session", action="standby", ownerPid=owner.pid))
        require(reply["ok"], reply)
        require(preview.command(dict(op="session", action="resume"))["ok"], "hidden resume failed")
        deadline = time.monotonic() + 5
        while (
            not preview.command(dict(op="session", action="status"))["session"]["ticks"] and time.monotonic() < deadline
        ):
            time.sleep(0.05)
        require(
            preview.command(dict(op="session", action="hold"))["session"]["ticks"] > 0, "hidden preview did not advance"
        )
        owner.communicate(timeout=5)
        require(preview.proc.wait(timeout=5) == 0, "hidden preview outlived its owner")
    with native(exe, record=reports / "recorded.json") as player:

        def command(action, *, expect=True, **payload):
            reply = player.command({"op": "session", "action": action, **payload})
            require(reply["ok"] is expect and "session" in reply, reply.get("errors"))
            return reply

        initial = command("status")
        require(command("describe")["host"]["ownerPreview"] == [], "recording host advertised private preview")
        command("standby", ownerPid=os.getpid(), expect=False)
        command("advanceObserve", steps=[dict(op="advance", frames=2)], query={}, expect=False)
        command("release", expect=False)
        command("remount", expect=False)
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
        require(command("describe")["session"] == opened["session"], "discovery closed the feedback panel")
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
    parser.add_argument("--d3d12-pick", action="store_true", help="Also exercise GPU picking on D3D12 SM 6.6")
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
    from tests.regression import attachments

    attachments.run(binary / (game.id + ".exe"), args.work / "attachments", args.reports / "attachments")
    live_agent(game, binary.parent, args.reports)
    clone = shutil.copytree(binary, args.work / "remount")
    remount(clone / (game.id + ".exe"), args.reports)
    if args.d3d12_pick:
        from tests.visual import d3d12_pick

        d3d12_pick.run(binary / (game.id + ".exe"), args.work / "d3d12-pick", args.reports / "d3d12-pick")


if __name__ == "__main__":
    main()
