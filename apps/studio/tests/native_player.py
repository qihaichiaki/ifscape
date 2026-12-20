"""Exercise Windows Studio with a real native player and no Web build."""

import argparse
import base64
from pathlib import Path
import time

from browser import browser, cli, page_for, require, server, shot
from collision import fixture as gates
from editing import command, inspect
from hierarchy import gallery, navigate
from toolchain.sessions.player import alive
from toolchain.sessions.runner import png_size


def fixture(work):
    game = gates(work)
    gallery(game)
    script = game.path / game.game["script"]
    script.write_text(
        script.read_text(encoding="utf-8")
        .replace("return {", 'return {draw = function(c) c.rect(16, 16, 48, 48, "#ff00ff") end,', 1)
        .replace("c.state = {}", 'c.state = {}; if c.entity("beacon").position[1]>90 then error("bad beacon") end'),
        encoding="utf-8",
    )
    return game


def has_hud(page, image):
    return page.evaluate(
        """async src => {
          const frame = new Image();
          frame.src = src;
          await frame.decode();
          const ctx = document.createElement('canvas').getContext('2d');
          ctx.drawImage(frame, 0, 0);
          const [r,g,b] = ctx.getImageData(32,32,1,1).data;
          return r > 240 && g < 15 && b > 240;
        }""",
        image,
    )


def rapid_edits(page, run):
    command(page, run, "view", {"mode": "scene"})
    command(page, run, "select", {"id": "beacon"})
    page.locator('button[data-tab="inspector"]').click()
    before = inspect(run)
    frames = []

    def response(reply):
        if reply.url.endswith("/ui") and reply.request.post_data:
            item = reply.request.post_data_json
            if item.get("op") == "player":
                frames.append((item["args"]["kind"], bool(reply.headers.get("ifscape-frame-offset"))))

    page.on("response", response)
    try:
        inputs = page.locator('input[data-path="/entities/beacon/position"]')
        inputs.first.wait_for()
        inputs.evaluate_all("""items => {
          for (const [index,value] of [1,0.5,-2].entries()){
            const field = items[index];
            field.value = String(value);
            field.dispatchEvent(new Event('change', {bubbles:true}));
          }
        }""")
        page.wait_for_function(
            "n=>document.querySelector('.revision')?.textContent==='r'+n", arg=before["revision"] + 3
        )
        moved = inspect(run)
        require(moved["runtime"]["entities"]["beacon"]["position"] == [1, 0.5, -2], "rapid edits lost sibling axes")
        png = run.op("capture", {"view": "scene"})["result"]["png"]
        require(png.startswith("data:image/png;base64,"), "capture unexpectedly changed format")
        same = page.evaluate(
            """async src => {
              const image = new Image();
              image.src = src;
              await image.decode();
              const scene = document.querySelector('#scenePixels');
              const copy = document.createElement('canvas');
              copy.width = scene.width;
              copy.height = scene.height;
              copy.getContext('2d',{alpha:false}).drawImage(image,0,0);
              const pixels = canvas => canvas.getContext('2d').getImageData(0,0,canvas.width,canvas.height).data;
              const a = pixels(scene), b = pixels(copy);
              return a.every((v,i) => v === b[i]);
            }""",
            png,
        )
        require(same, "the raw scene preview differs from the same scene captured as a PNG")
        require([row for row in frames if row[0] == "mount"] == [("mount", True)], frames)
        require(("observe", True) in frames and ("observe", False) in frames, frames)
    finally:
        page.remove_listener("response", response)
    command(page, run, "undo")
    partial = inspect(run)
    require(partial["runtime"]["entities"]["beacon"]["position"] == [1, 0.5, 0], "undo merged distinct edits")
    command(page, run, "undo")
    command(page, run, "undo")
    require(not inspect(run)["dirty"], "edited fields did not return to their original values")

    # Simulate a stale update arriving after a successful mutation. The UI
    # must read a full document without submitting the edit a second time.
    revision = run.state()["revision"]
    operations = []

    def mismatch(route):
        operation = route.request.post_data_json["op"]
        operations.append(operation)
        if operation != "edit":
            route.continue_()
            return
        response = route.fetch()
        result = response.json()
        result["editPatch"]["content"] = "wrong baseline"
        route.fulfill(response=response, json=result)

    page.route("**/ui", mismatch)
    try:
        field = page.locator('input[data-path="/entities/beacon/position"]').first
        field.fill("0.75")
        field.press("Enter")
        page.wait_for_function("n=>document.querySelector('.revision')?.textContent==='r'+n", arg=revision + 1)
    finally:
        page.unroute("**/ui", mismatch)
    require(operations.count("edit") == 1 and operations.count("state") == 1, operations)
    state = inspect(run)
    require(
        state["revision"] == revision + 1 and state["runtime"]["entities"]["beacon"]["position"] == [0.75, 0, 0],
        "wrong fallback state",
    )
    command(page, run, "undo")
    require(not inspect(run)["dirty"], "a rejected patch submitted the edit twice")


def exercise(page, run, game, reports):
    original = (game.path / game.game["scene"]).read_bytes()
    first = inspect(run)
    require(first["target"] == "windows" and page.locator("iframe").count() == 0, "Unexpected Web mount")
    advertised = run.info["host"]
    require(
        advertised["connection"] == "process" and advertised["clock"] == "player" and "session" not in advertised,
        advertised,
    )
    negotiated = run.op("describe")["host"]
    require(negotiated == first["host"] and "remount" in negotiated["session"]["ownerPreview"], negotiated)
    require("previewLimit" not in negotiated["features"] and "compare" not in negotiated["features"], negotiated)
    state = command(page, run, "step", {"frames": 10})
    pid = state["result"]["pid"]
    require(alive(pid) and inspect(run)["ticks"] == 10, "Native step did not advance the Windows player")
    trial = run.op(
        "input.sample",
        {
            "recording": {
                "initial": [{"op": "key", "key": "W", "down": True}],
                "steps": [{"op": "advance", "frames": 3}],
            },
            "image": True,
            "at": 2,
            "times": [0, 2],
        },
    )["result"]
    require(
        trial["preview"]["tick"] == 2 and all(s["held"]["W"] and not s["pressed"] for s in trial["samples"]),
        "Initial held controls became new presses",
    )
    require(inspect(run)["ticks"] == 10 and page.locator("iframe").count() == 0, "Trial affected the original")
    initial = run.op("capture", {"view": "game"})["result"]
    png = base64.b64decode(initial["png"].split(",")[1], validate=True)
    require(initial["source"]["ticks"] == 10 and png_size(png) == (1280, 720), initial["source"])
    require(has_hud(page, initial["png"]), "Game capture omitted the authored Lua HUD")
    require(not has_hud(page, run.op("capture", {"view": "scene"})["result"]["png"]), "HUD occluded the editor")
    (reports / "native.png").write_bytes(png)
    steps = [
        {"op": "key", "key": "A", "down": True},
        {"op": "advance", "frames": 15},
        {"op": "key", "key": "A", "down": False},
    ]
    command(page, run, "drive", {"steps": steps})
    driven = inspect(run)
    require(driven["ticks"] == 25 and driven["trace"]["steps"][-3:] == steps, driven["trace"])
    page.keyboard.press("F5")
    page.wait_for_selector("#studio.playing")
    a, b = run.state(), run.state(True)
    require(a["player"]["pid"] == pid and b["runtime"]["ticks"] >= a["ticks"] > 25, a)
    page.keyboard.press("F8")
    page.wait_for_selector("#note")
    frozen = inspect(run)
    tick = frozen["ticks"]
    require(tick == frozen["interval"]["tick"] == frozen["trace"]["recordedTicks"], "Hold was not atomic")
    require(run.op("seek", {"tick": 12})["result"]["tick"] == 12, "Could not restore input prefix")
    run.op("event", {"label": "检查门口", "tick": 12})
    marker = run.op("mark", {"origin": "game", "kind": "point", "from": [640, 360]})["result"]["markers"][0]
    require(marker["hit"]["id"] == "inlay" and marker["tick"] == 12, marker)
    shot(page, reports / "studio-f8.png")
    saved = run.op("feedback.save", {"note": "原生工作台回放与反馈"})["result"]
    require(saved["platform"] == "windows", saved)
    packet = run.op("feedback.get", {"ref": saved["id"]})["record"]
    require(has_hud(page, packet["screenshot"]), "F8 evidence omitted the authored Lua HUD")
    require(packet["anchor"]["ticks"] == tick and packet["interval"]["events"][0]["tick"] == 12, "Lost anchor")
    require(run.op("feedback.open", {"ref": saved["id"]})["result"]["verified"], "Native replay drifted")
    command(page, run, "seek", {"tick": 12})
    command(page, run, "resume")
    paused = command(page, run, "pause")["result"]
    require(paused["ticks"] >= 12 and paused["pid"] == pid, paused)
    command(page, run, "stop")
    require(not alive(pid), "Stop left an interactive process behind")
    restarted = command(page, run, "step", {"frames": 3})["result"]
    require(restarted["ticks"] == 3 and alive(restarted["pid"]), restarted)
    page.reload()
    page.wait_for_selector("#busy[hidden]", state="attached", timeout=45000)
    require(inspect(run)["ticks"] == 3 and alive(restarted["pid"]), "Refresh discarded the native player")
    rapid_edits(page, run)
    command(page, run, "edit", {"path": "/entities/beacon/position", "value": [-0.5, 0, 0]})
    draft = inspect(run)
    require(draft["dirty"] and draft["runtime"]["entities"]["beacon"]["position"] == [-0.5, 0, 0], "Wrong draft")
    moved = command(page, run, "step", {"frames": 2})["result"]
    require(moved["pid"] == restarted["pid"] and moved["ticks"] == 2, "Edit restarted the player or retained old time")
    command(page, run, "edit", {"path": "/entities/beacon/position", "value": [91, 0, 0]})
    page.wait_for_selector("#mountWarning")
    rejected = run.state()
    require("bad beacon" in rejected["previewError"] and alive(moved["pid"]), rejected["previewError"])
    blocked = run.op("save", {"stamp": rejected["stamp"], "content": rejected["content"]}, code=1)
    require(blocked["error"]["code"] == "preview_failed", blocked)
    command(page, run, "undo")
    page.wait_for_selector("#mountWarning", state="hidden")
    restored = inspect(run)
    require(restored["ticks"] == 2 and restored["content"] == draft["content"], "Undo lost the paused world")
    command(page, run, "freeze")
    command(page, run, "seek", {"tick": 1})
    require(inspect(run)["ticks"] == 1 and alive(moved["pid"]), "Seek did not read the restored archive")
    command(page, run, "resume")
    command(page, run, "pause")
    command(page, run, "undo")
    require(not inspect(run)["dirty"] and (game.path / game.game["scene"]).read_bytes() == original, "Source changed")
    command(page, run, "view", {"mode": "scene", "colliders": True})
    layer = run.op("capture", {"view": "collision"})["result"]
    require(any(row["id"] == "zone" for row in layer["markers"]), "Collision observer did not project the trigger")
    shot(page, reports / "studio-scene.png")
    navigate(page, run, reports)
    return command(page, run, "step", {"frames": 1})["result"]["pid"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--reports", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=3)
    args = parser.parse_args()
    args.work.mkdir(parents=True)
    args.reports.mkdir(parents=True)
    game = fixture(args.work)
    build, home = args.work / "windows", args.work / "home"
    home.mkdir()
    cli("build", game.path, "-p", "windows", "--dev", "--build-dir", build, "-j", args.jobs)
    with server(game.path, home, build_dir=build, use_build=True, target=None) as run, browser() as web:
        page, errors = page_for(web, run)
        try:
            pid = exercise(page, run, game, args.reports)
        except Exception:
            shot(page, args.reports / "failure.png")
            print(errors)
            raise
        require(not errors, errors)
        page.close()
    deadline = time.monotonic() + 5
    while alive(pid) and time.monotonic() < deadline:
        time.sleep(0.05)
    require(not alive(pid), "Studio shutdown left an interactive process behind")
    print("Studio Windows native playback, review, feedback, draft preview and cleanup passed")


if __name__ == "__main__":
    main()
