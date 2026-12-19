"""Follow repeated entity IDs through changing rooms on the real Web player."""

import argparse
from pathlib import Path

from browser import ROOT, browser, page_for, require, server, shot, write_json
from editing import change, command, inspect, press, save, same
from fixtures import build_web
from interval import mark
from apps.studio.examples import copy_game
from toolchain.projects.project import read_object


ENTRY = "scenes/main.json"
BELL = "scenes/annex/bell.json"
LOCKED = "scenes/annex/locked.json"
POSITION = "/entities/main/position"
SCRIPT = """
return {
    start = function(c)
        local key = c.load("key", false)
        if c.entity("gate") and not key then error("Enter from the lobby first") end
        c.state = {key = key}
    end,
    update = function(c)
        if c.pressed("E") then
            c.save("key", true)
            c.scene(c.entity("bell") and "scenes/main.json" or "scenes/annex/bell.json")
        elseif c.pressed("L") then
            c.save("key", true)
            c.scene("scenes/annex/locked.json")
        end
    end
}
"""


def fixture(work):
    game = copy_game(ROOT / "templates/basic3d", work / "game")
    (game.path / "scenes/annex").mkdir()
    for path, tag, model, tint in (
        (ENTRY, "lobby", "@cube", "#319bb8"),
        (BELL, "bell", "@sphere", "#bc592f"),
        (LOCKED, "gate", "@cube", "#65a638"),
    ):
        scene = {
            "name": tag,
            "camera3d": {"eye": [0, 1.5, 6], "target": [0, 1, 0]},
            "entities": [
                {"id": tag},
                {"id": "main", "position": [0, 1, 0], "scale": [2, 2, 2], "mesh": {"model": model, "color": tint}},
            ],
        }
        write_json(game.path / path, scene)
    (game.path / game.game["script"]).write_text(SCRIPT, encoding="utf-8")
    return game


def key(name, frames):
    return [{"op": "key", "key": name, "down": True}, {"op": "advance", "frames": frames}, {"op": "clear"}]


def feedback(page, run, out):
    command(page, run, "view", {"mode": "game"})
    steps = [{"op": "advance", "frames": 15}, *key("E", 14), *key("E", 18), *key("E", 32)]
    command(page, run, "drive", {"steps": steps})
    frozen = inspect(run)
    timeline = [(v["ticks"], v["scene"]) for v in frozen["trace"]["history"]]
    require(timeline == [(0, ENTRY), (16, BELL), (30, ENTRY), (48, BELL)], timeline)
    require(
        frozen["scene"] == BELL and frozen["editorScene"] == ENTRY and frozen["runtime"]["state"]["key"],
        frozen["scene"],
    )
    page.keyboard.press("F8")
    page.wait_for_selector("#note")
    mark(page, "point", [640, 360])
    command(page, run, "seek", {"tick": 10})
    mark(page, "point", [640, 360])
    command(page, run, "seek", {"tick": frozen["ticks"]})
    same(frozen["runtime"], inspect(run)["runtime"], "Seek changed the room")
    err = run.op("scene.open", {"scene": BELL}, code=1)["error"]
    require(err["code"] == "unsaved_interval", err)
    file = Path(command(page, run, "feedback.save", {"note": "从蓝匣转到铜钟。"})["result"]["file"])
    packet = read_object(file)
    iv = packet["interval"]
    targets = [(iv["views"][m["view"]]["scene"], m["hit"]["id"]) for m in iv["markers"]]
    require(targets == [(BELL, "main"), (ENTRY, "main")], targets)
    original = file.read_bytes()
    press(page, "review:jump:1")
    page.wait_for_selector('[data-node="lobby"]')
    press(page, "review:jump:0")
    page.wait_for_selector('[data-node="main"].selected')
    page.wait_for_selector("#sceneNotice.live")
    require(not page.locator('input[data-path="/entities/main/position"]').count(), "Wrong scene inspector")
    shot(page, out / "rooms-feedback.png")
    for op, args in (("edit", {"path": POSITION, "value": [4, 0, 0]}), ("compose", {"remove": {"ids": ["main"]}})):
        require(run.op(op, args, code=1)["error"]["code"] == "wrong_scene", op)
    page.locator('#sceneNotice [data-action="openLive"]').click()
    page.wait_for_selector('input[data-path="/entities/main/position"]')
    direct = inspect(run)
    require(
        direct["editorScene"] == BELL and direct["selection"] == "main" and not direct["ticks"], direct["selection"]
    )
    require(not direct["runtime"]["state"]["key"], "A fresh scene inherited a sandbox save")
    command(page, run, "scene.open", {"scene": ENTRY})
    command(page, run, "feedback.open", {"ref": packet["id"]})
    restored = inspect(run)
    require(
        restored["interval"]["verified"] and restored["scene"] == BELL and restored["selection"] == "main",
        "Wrong anchor",
    )
    same(frozen["runtime"], restored["runtime"], "Stored recording diverged")
    require(file.read_bytes() == original, "Changed feedback original")
    command(page, run, "scene.open", {"scene": BELL, "id": "main"})


def edit_rooms(page, run, game, out):
    files = {game.path / name: (game.path / name).read_bytes() for name in ("game.json", ENTRY, BELL, LOCKED)}
    page.locator('[data-node="main"]').click()
    change(page, POSITION, 1.05)
    require(run.op("scene.open", {"scene": ENTRY}, code=1)["error"]["code"] == "unsaved", "Lost draft")
    page.reload()
    page.wait_for_selector("#busy", state="hidden", timeout=20000)
    draft = inspect(run)
    require(draft["editorScene"] == BELL and draft["changes"][0]["file"] == BELL, draft["changes"])
    save(page, run)
    require(read_object(game.path / BELL)["entities"][1]["position"][0] == 1.05, "Wrong position")
    require(all(p.read_bytes() == raw for p, raw in files.items() if p != game.path / BELL), "Unrelated write")
    page.keyboard.press("Control+Shift+o")
    field = page.locator("#sceneSearch")
    field.fill("main")
    page.wait_for_selector(".scene-info b")
    shot(page, out / "rooms-switch.png")
    field.press("Enter")
    page.wait_for_selector('[data-node="lobby"]')
    page.reload()
    page.wait_for_selector("#busy", state="hidden", timeout=20000)
    command(page, run, "drive", {"steps": key("E", 7)})
    current = inspect(run)["runtime"]["entities"]["main"]
    require(abs(current["position"][0] - 1.05) < 0.0001, "The mounted scene reverted after reload")
    command(page, run, "scene.open", {"scene": BELL, "id": "main"})
    command(page, run, "undo")
    save(page, run)
    require(all(p.read_bytes() == raw for p, raw in files.items()), "Undo did not restore the source")
    command(page, run, "scene.open", {"scene": LOCKED})
    page.wait_for_selector("#mountWarning")
    require("Enter from the lobby" in page.locator("#mountReason").get_attribute("title"), "No direct-start diagnostic")
    command(page, run, "scene.open", {"scene": ENTRY})
    page.wait_for_selector("#mountWarning", state="hidden")
    command(page, run, "drive", {"steps": key("L", 4)})
    require(inspect(run)["scene"] == LOCKED, "Could not enter a gated scene in normal play")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--reports", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=4)
    args = parser.parse_args()
    args.work.mkdir(parents=True)
    args.reports.mkdir(parents=True)
    game = fixture(args.work)
    build = build_web(game, args.work, jobs=args.jobs)
    home = args.work / "home"
    home.mkdir()
    with server(game.path, home, use_build=True, build_dir=build) as run, browser() as web:
        page, errors = page_for(web, run)
        try:
            feedback(page, run, args.reports)
            edit_rooms(page, run, game, args.reports)
        except Exception:
            shot(page, args.reports / "failure.png")
            raise
        require(not errors, errors)
        page.close()
    print("Studio room navigation passed")


if __name__ == "__main__":
    main()
