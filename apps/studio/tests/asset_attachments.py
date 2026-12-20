"""Try a hand prop on a moving actor, then reopen and edit the authored rig."""

from math import dist

from browser import require, shot
from editing import change, command, inspect, press, save
from shell import wait_revision
from apps.studio.document import Document
from apps.studio.tests.asset_motion import MODEL


def exercise(page, run, game, reports):
    command(page, run, "view", {"camera": {}, "mode": "scene", "space": "world", "grid": False})
    start = inspect(run)
    scene = start["editorScene"]
    path = game.path / scene
    raw = path.read_bytes()
    model = "assets/atelier/lamp.glb"
    actor = {
        "id": "walker",
        "source": MODEL,
        "position": [1.45, 0.9, 2.5],
        "rotation": [0, 18, 0],
        "motion": {"animation": "Walk_Loop", "time": 0.22},
    }
    command(page, run, "compose", {"add": [actor]})
    before = inspect(run)
    frames = run.op("motion", {"id": "walker", "nodeFrames": ["hand_r", "#46"]})["result"]["nodeFrames"]
    require(frames["hand_r"] == frames["#46"], frames)
    wait = lambda: page.wait_for_selector('#lightFrame[aria-busy="false"]')

    def choose(index):
        press(page, "motion")
        wait()
        page.click('[data-light-tab="bones"]')
        page.fill("#boneFilter", f"#{index}")
        page.click(f'[data-bone="{index}"] span')
        page.click("#propTools summary")

    choose(46)
    page.fill("#propFilter", "atelier lamp.glb")
    page.select_option("#propSource", "+" + model)
    for i, value in enumerate([0.015, 0.10, -0.17]):
        page.fill(f'[data-prop="scale"][data-axis="{i}"]', "0.32")
        page.fill(f'[data-offset="{i}"]', str(value))
    page.fill('[data-prop="rotation"][data-axis="0"]', "120")
    page.click("#propSolo")
    wait()
    shot(page, reports / "actor-prop.png")
    page.click("#propDetail")
    wait()
    shot(page, reports / "prop-detail.png")
    pixels = page.locator("#lightAfter").evaluate("c=>c.toDataURL()")
    page.click("#motionNext")
    wait()
    require(page.locator("#lightAfter").evaluate("c=>c.toDataURL()") != pixels, "Preview remained frozen")
    trial = inspect(run)
    require(before["ticks"] == trial["ticks"] and before["content"] == trial["content"], "Trial changed game")
    page.click("#propApply")
    page.wait_for_selector('[data-action="detach"]')
    mounted = inspect(run)
    key = mounted["selection"]

    def check(state):
        doc = state["document"]
        live = state["runtime"]["entities"][key]
        world = doc["world"][key]
        require(dist(world["position"], live["worldPosition"]) < 1e-5, (key, world, live["worldPosition"]))
        return world

    original = check(mounted)
    row = mounted["document"]["values"]["entities"][key]
    require(row["parent"] == "walker" and row["parentNode"] == "hand_r", row)
    require(row["rotation"] == [120, 0, 0] and row["scale"] == [0.32] * 3, row)
    require(len(mounted["changes"]) == len(before["changes"]) + 1, "Trial leaked")
    saved = save(page, run)
    doc = Document(game, scene)
    require(doc.content == saved["content"] and "parentNodeFrame" not in doc.rows[key], doc.rows[key])
    require(doc.packet()["world"][key] == {"unavailable": "attachment_frame"}, "Offline pose was fabricated")
    command(page, run, "scene.open", {"scene": start["entryScene"]})
    inspect(run)
    command(page, run, "scene.open", {"scene": scene, "id": key})
    reopened = inspect(run)
    require(check(reopened) == original, "Reopening changed the authored socket pose")
    moved_x = original["position"][0] + 0.08
    change(page, f"/entities/{key}/position", moved_x)
    wait_revision(page, {"revision": reopened["revision"] + 1})
    moved = check(inspect(run))
    require(abs(moved["position"][0] - moved_x) < 1e-6, "Inspector used the parent origin")
    command(page, run, "undo")
    press(page, "detach")
    page.wait_for_selector('[data-action="detach"]', state="detached")
    detached = inspect(run)
    fixed = detached["document"]["world"][key]
    require("parentNode" not in detached["document"]["values"]["entities"][key], "Left a dangling socket")
    require(dist(original["position"], fixed["position"]) < 1e-6, "Dropping the prop displaced it")
    require(all(dist(a, b) < 1e-5 for a, b in zip(original["axes"], fixed["axes"])), "Dropping turned the prop")
    command(page, run, "select", {"ids": ["walker"]})
    choose(22)
    page.fill("#propFilter", key)
    page.select_option("#propSource", "=" + key)
    page.click("#propKeep")
    page.wait_for_function("()=>document.querySelector('[data-offset]').valueAsNumber!==0")
    wait()
    page.click("#propApply")
    page.wait_for_selector('[data-action="detach"]')
    handed = inspect(run)
    require(handed["document"]["values"]["entities"][key]["parentNode"] == "hand_l", "Wrong socket")
    require(dist(check(handed)["position"], fixed["position"]) < 1e-5, "Reattachment changed position")
    shot(page, reports / "mounted-prop.png")
    for _ in range(4):
        command(page, run, "undo")
    restored = save(page, run)
    require(path.read_bytes() == raw and restored["stamp"] == start["stamp"], "Socket edit left a source change")
