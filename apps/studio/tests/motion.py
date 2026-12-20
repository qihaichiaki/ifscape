"""Inspect the same articulated pendulum via Studio, gameplay sockets and the CLI."""

import argparse
import json
import math
from pathlib import Path

from browser import ROOT, browser, page_for, require, server, shot, single_mount, write_json
from editing import command, inspect, press, save
from fixtures import build_player
from apps.studio.examples import copy_game
from toolchain.projects.project import read_object

MODEL = "assets/悬灯.glb"
PIVOT = r"手柄🌙\n"
SWING = r"摆动🌙\u9732"
ACTOR = "arm/1~"
POINTER = "/entities/arm~11~0/mesh/"
OFFSET = [0.07, -0.04, 0.08]
SOCKETS = [{"node": PIVOT, "offset": [0, 0, 0]}, {"node": "tip", "offset": OFFSET}]
SCRIPT = """
return {
    start=function(c)
        local entry=c.arrival()
        c.state={x=entry.x or 0,gate=entry.gate or "start",prior=c.load("slot",0)}
        c.set("support",{position={c.state.x,.12,0}})
    end,
    update=function(c)
        c.state.cancelled=c.state.cancelled or c.actions({forward={"W"}}).cancelled
        if c.pressed("J") then c.animate("arm/1~", [=[CLIP]=], {fade=.1,loop=false}) end
        if c.pressed("L") then
            c.layer3D("arm/1~",1,{animation="rest",root=[=[PIVOT]=],exclude={"tip"},weight=.24})
            c.constraint3D("arm/1~",1,{type="aim",node=[=[PIVOT]=],target={.3,1,1.8},limit=20,weight=.3})
            c.constraint3D("arm/1~",2,{type="reach",node="tip",target={.5,1,-.8},pole={.3,1,.6},weight=.42})
        end
        if c.pressed("F") then c.freeze(not c.frozen) end
        if c.pressed("R") then c.reset() end
        if c.pressed("G") then c.save("slot",c.state.x) end
        if c.pressed("E") then c.scene("scenes/main.json",{gate="east",x=.8}) end
        if c.held("W") then
            c.state.x=c.state.x+.024
            c.set("support",{position={c.state.x,.12,0}})
        end
    end,
    afterPhysics=function(c)
        c.state.socket=c.socket("arm/1~","tip")
        c.state.a=c.socket("arm/1~",[=[PIVOT]=]).position
    end
}
"""


def fixture(work):
    from toolchain.assets import BinaryScene, Rig, SurfaceMesh

    game = copy_game(ROOT / "templates/basic3d", work / "game")
    rig = Rig()
    root = rig.bone("root", (0, 0, 0))
    arm = rig.bone(PIVOT, (0, 2, 0), root)
    lamp = rig.bone("tip", (0, 0.52, 0), arm)
    rig.channel("rest", arm, "rotation", [0, 0.5, 1], [(0, 0, 0), (0, 0, 6), (0, 0, 0)])
    rig.channel(SWING, arm, "rotation", [0, 0.25, 0.45, 1], [(0, 0, -53), (0, 0, -70), (0, 0, 84), (0, 0, 71)])
    rig.channel(SWING, lamp, "rotation", [0, 1], [(0, 0, 0), (0, 0, -60)])
    mesh = SurfaceMesh("orb")
    mesh.mat = "brass"
    mesh.box((0, 0.1, -0.28), (1.2, 0.2, 0.8), "765333")
    mesh.box((0, 1, -0.28), (0.13, 2, 0.13), "b29868")
    mesh.ellipsoid((0, 2, 0), (0.18, 0.18, 0.4), "dac291")
    mesh.joint = arm
    mesh.box((0, 1.26, 0), (0.08, 1.5, 0.08), "cda254")
    mesh.joint = lamp
    mesh.ellipsoid((0, 0.52, 0), (0.24, 0.3, 0.24), "fff8bc")
    mesh.mat = "glow"
    mesh.ellipsoid((0, 0.52, 0), (0.26, 0.13, 0.26), "6effc2")
    info = {"brass": {"roughness": 0.32, "metallic": 0.62}, "glow": {"emissive": [0.12, 1.9, 1.2]}}
    model = BinaryScene(mesh, materials=info, rig=rig)
    model.doc["nodes"][lamp]["children"] = [4, 5, 6]
    model.doc["nodes"].extend(
        [
            {"name": "扣环", "translation": [-0.18, 0, 0]},
            {"name": "扣环", "translation": [0.18, 0, 0]},
            {},
            {"name": "OtherScene"},
        ]
    )
    (game.path / MODEL).write_bytes(model.bytes())
    scene = game.path / game.game["scene"]
    doc = read_object(scene)
    doc["camera3d"] = {"eye": [1, 2.72, 6.9], "target": [0, 1.2, 0], "fov": 37}
    doc["environment"].update({"samples": 2, "bloom": 0.22})
    doc["prefabs"] = {"clock": {"mesh": {"model": MODEL, "animation": "rest"}}}
    doc["entities"] = [
        doc["entities"][0],
        {"id": "support", "position": [0, 0.12, 0], "rotation": [0, -16, 0], "scale": [1.16, 1.1, 0.92]},
        {"id": ACTOR, "parent": "support", "prefab": "clock", "rotation": [0, 31, 0]},
        {"id": "other", "position": [2.6, 0, -2], "prefab": "clock"},
    ]
    write_json(scene, doc)
    script = SCRIPT.replace("PIVOT", PIVOT).replace("CLIP", SWING)
    (game.path / game.game["script"]).write_text(script, encoding="utf-8")
    return game


def verify_state(run, state, points):
    actual = state["runtime"]["state"]
    matrix = actual["socket"]
    target = [matrix["position"][i] + sum(matrix[axis][i] * k for axis, k in zip("xyz", OFFSET)) for i in range(3)]
    require(points[0] == actual["a"], "Parent attachment differs from gameplay")
    require(math.dist(points[1], target) < 1e-6, "Transformed tip differs from gameplay")
    query = run.op("motion", {"id": ACTOR, "sockets": SOCKETS, "ticks": state["ticks"]})["result"]
    require(query["points"] == points, "Unrelated query changed pose or frame")


def exercise(page, run, game, reports):
    scene = game.path / game.game["scene"]
    original, source = scene.read_bytes(), read_object(scene)
    actor = {"id": ACTOR, "sockets": SOCKETS}

    def cli(**opts):
        return run.op("motion", {**actor, **opts})["result"]

    def wait():
        page.wait_for_selector("#motionCurrent button")
        page.wait_for_function("()=>document.querySelector('.lighting-notice')?.textContent?.length>0")
        page.wait_for_selector('#lightFrame[aria-busy="false"]')
        require(not page.locator(".lighting-notice.error").count(), page.locator(".lighting-notice").inner_text())

    def step(ticks):
        command(page, run, "step", {"frames": ticks})
        return inspect(run)

    def pixels(selector="#gamePixels"):
        return page.eval_on_selector(selector, "e=>e.toDataURL()")

    command(page, run, "select", {"id": ACTOR})
    before = inspect(run)
    frozen = pixels()
    first = cli(nodes=True, skeleton=True, range={"start": 0, "end": 6}, samples=True)
    require(first["space"] == "frozen-world" and first["samples"][0] == first["points"], first)
    require(first["nodes"][1] == [0, PIVOT, True] and first["skeleton"][1] == first["points"][0], first)
    require(first["nodeLabels"] == {"#4": "扣环", "#5": "扣环"}, first)
    require(first["nodes"][4:] == [[2, "#4", False], [2, "#5", False], [2, "#6", False], [-2, "", False]], first)
    rings = cli(sockets=[{"node": "#4"}, {"node": "#5"}])
    require(rings["points"] == first["skeleton"][4:6] and math.dist(*rings["points"]) > 0.25, rings)
    require([c["name"] for c in first["clips"]] == ["rest", SWING], first)
    for bad, code in (
        ({"id": ACTOR, "sockets": [{"node": "x"}]}, "invalid_motion"),
        ({"id": ACTOR, "sockets": [{"node": "扣环"}]}, "invalid_motion"),
        ({"id": ACTOR, "sockets": [{"node": "OtherScene"}]}, "invalid_motion"),
        ({"ticks": 1}, "wrong_tick"),
        ({"scene": "scenes/wrong.json"}, "wrong_scene"),
        ({"model": "../bad.glb"}, "missing_model"),
        ({"settings": {"model": MODEL}}, "invalid_motion"),
        ({"settings": {"animation": "absent"}}, "invalid_motion"),
        ({"settings": {"blendWeight": 0.1}}, "invalid_motion"),
        ({"tick": 1.5}, "invalid_motion"),
        ({**actor, "range": {"start": 0, "end": 601}}, "invalid_motion"),
    ):
        failure = run.op("motion", bad, code=1)
        require(failure["error"]["code"] == code, failure["error"])
    require(run.state()["revision"] == before["revision"] and frozen == pixels(), "Queries changed the session")
    stepped = step(6)
    require(not stepped["runtime"]["state"]["cancelled"], "Hidden player injected an input release")
    verify_state(run, stepped, first["samples"][6])
    command(page, run, "drive", {"steps": [{"op": "key", "key": "J", "down": True}, {"op": "advance", "frames": 1}]})
    blend = cli(range={"start": 0, "end": 8}, tick=8, samples=True)
    require(blend["pose"]["animation"] == SWING and not blend["pose"]["blendAnimation"], "Fade did not complete")
    require(blend["points"] == blend["samples"][-1], "Random access differs from forward playback")
    verify_state(run, step(8), blend["points"])
    press(page, "motion")
    wait()
    require(page.locator("#adoptMotion").is_visible() and page.locator("#lightApply").is_disabled(), "Live write leak")
    page.keyboard.press("Escape")
    command(page, run, "stop")

    press(page, "motion")
    wait()

    def field(key):
        return page.locator(f'[data-motion="{key}"]')

    field("animation").select_option(SWING)
    field("loop").uncheck()
    field("speed").fill("1.25")
    page.locator('[data-light-tab="bones"]').click()
    wait()
    for i, value in enumerate(OFFSET):
        page.locator(f'[data-offset="{i}"]').fill(str(value))
    page.locator("#motionTop").click()
    page.locator('[data-guide="radius"]').click()
    wait()
    page.locator('[data-peak="speed"]').click()
    wait()
    shot(page, reports / "sweep.png")
    page.locator('[data-light-tab="query"]').click()
    wait()
    query = json.loads(page.locator("#motionArgs").input_value())
    require(query["sockets"] == SOCKETS and query["range"] == {"start": 0, "end": 48}, query)
    result = run.op("motion", query)["result"]
    require("samples" not in result and result["peaks"]["speed"][1]["tick"] == query["tick"], result)
    previous = pixels("#lightAfter")
    page.locator("#motionNext").click()
    wait()
    require(previous != pixels("#lightAfter"), "Frame did not redraw")
    page.keyboard.press("ArrowLeft")
    wait()
    require(previous == pixels("#lightAfter"), "Back-step changed exact pose")
    page.locator("#trialPlay").click()
    page.wait_for_function("t=>Number(document.querySelector('#trialTime').value)>t", arg=query["tick"])
    page.locator("#trialZero").click()
    page.locator("#lightSplit").click()
    wait()
    require(frozen == pixels() and inspect(run)["ticks"] == 0, "Animation preview advanced game")
    shot(page, reports / "split.png")
    page.locator("#lightApply").click()
    page.wait_for_selector("#modal", state="hidden")
    committed = inspect(run)
    changes = {e["path"]: e["value"] for e in committed["changes"]}
    require(changes == {POINTER + k: query["settings"][k] for k in ("animation", "loop", "speed")}, changes)
    require(scene.read_bytes() == original, "Apply wrote the source directly")
    verify_state(run, step(query["tick"]), result["points"])
    save(page, run)
    saved = read_object(scene)
    require(saved["prefabs"] == source["prefabs"], "Overwrote shared prefab")
    require(set(saved["entities"][2]["mesh"]) == {"animation", "loop", "speed"}, "Unrelated mesh fields written")
    command(page, run, "undo")
    save(page, run)
    require(scene.read_bytes() == original, "Grouped undo did not restore exact source")
    missing = run.op("edit", {"path": POINTER + "animation", "value": "ghost"}, code=1)
    require(missing["error"]["code"] == "missing_clip", missing)

    press(page, "filter:cube")
    page.locator(f'[data-source="{MODEL}"]').click()
    press(page, "assetMotion")
    wait()
    field("animation").select_option(SWING)
    field("blendAnimation").select_option("rest")
    field("blendWeight").fill("0.32")
    wait()
    page.locator("#motionNext").click()
    page.locator('[data-light-tab="bones"]').click()
    page.locator("#boneFilter").fill("扣环")
    require(page.locator("[data-bone]").count() == 2, "Repeated sockets must be searchable by their original name")
    page.locator('[data-bone="5"]').click()
    wait()
    require(page.locator('.motion-sockets [data-slot="1"]').get_attribute("title") == "#5", "Wrong repeated socket")
    page.locator("#boneFilter").fill("OtherScene")
    require(not page.locator("[data-bone]").count(), "Listed a node outside the default scene")
    page.locator("#boneFilter").fill("root")
    page.locator('[data-bone="0"]').click()
    wait()
    shot(page, reports / "asset.png")
    page.locator('[data-light-tab="query"]').click()
    wait()
    args = json.loads(page.locator("#motionArgs").input_value())
    require(args["model"] == MODEL and args["sockets"][1]["node"] == "root" and "id" not in args, args)
    model = run.op("motion", args)["result"]
    require(model["space"] == "model" and model["origin"] == [0, 0, 0], model)
    require(abs(model["pose"]["blendWeight"] - 0.32) < 1e-6 and not page.locator("#lightApply").is_visible(), model)
    page.keyboard.press("Escape")
    require(not inspect(run)["dirty"] and scene.read_bytes() == original, "Asset preview changed the scene")


def verify_focus(page, run, game, reports):
    path = game.path / game.game["scene"]
    original = path.read_bytes()
    command(page, run, "stop")
    command(page, run, "select", {"id": ACTOR})
    command(page, run, "step", {"frames": 11})
    before = inspect(run)
    reply = run.op("focus", {"id": ACTOR, "node": "tip", "ticks": 11})
    require(
        reply["revision"] == before["revision"] and "runtime" not in reply and "document" not in reply, "Focus reply"
    )
    r = reply["result"]
    point = before["runtime"]["state"]["socket"]["position"]
    require(math.dist(point, r["world"]) < 1e-5, "Node measurement differs from gameplay")
    eye, target = [before["editorCamera"][k] for k in ("eye", "target")]
    depth = sum((b - a) * (x - a) for a, b, x in zip(eye, target, point)) / math.dist(eye, target)
    require(abs(depth - r["focus"]) < 1e-5 and r["pixel"], "Expected axial depth")
    require(run.op("focus", {"id": ACTOR, "ticks": 10}, code=1)["error"]["code"] == "wrong_tick", "Stale focus target")
    press(page, "lighting")
    page.click('[data-light-tab="lens"]')
    page.click("#lensAnchor summary")
    page.wait_for_selector("#lensNode:enabled")
    page.fill("#lensNode", "tip")
    page.click("#lensJoint")
    page.wait_for_selector("#lensHold:checked")
    require(abs(float(page.locator("[data-lens=focus]").input_value()) - depth) < 1e-5, "GUI and CLI depth differ")
    page.locator("#lightFrame").hover()
    page.mouse.wheel(0, -120)
    near = depth + math.dist(eye, target) * (math.exp(-120 * 0.0018) - 1)
    page.wait_for_function("d=>Math.abs(+document.querySelector('[data-lens=focus]').value-d)<1e-5", arg=near)
    # The player view uses float32 (e.g. near=0.100000001...), while
    # the document omits defaults. A lens edit must not rewrite them.
    page.select_option("#lightSource", "game")
    page.wait_for_selector("#lensPoint", state="hidden")
    page.click("#lensJoint")
    page.wait_for_selector("#lensHold:checked")
    page.fill("[data-lens=aperture]", "42")
    page.click("#lightSplit")
    page.wait_for_selector("#lightApply:enabled")
    page.wait_for_function(
        "() => document.querySelector('#lightBefore').toDataURL()!==document.querySelector('#lightAfter').toDataURL()"
    )
    shot(page, reports / "focus.png")
    require(inspect(run)["runtime"] == before["runtime"], "Focus preview changed the live frame")
    page.click("#lightApply")
    page.wait_for_selector("#modal", state="hidden")
    changed = inspect(run)
    require({c["path"] for c in changed["changes"]} == {"/camera3d/focus", "/camera3d/aperture"}, changed["changes"])
    require(abs(changed["runtime"]["camera3d"]["focus"] - depth) < 1e-5, "Preview did not use the new lens")
    save(page, run)
    require(read_object(path)["camera3d"]["aperture"] == 42, "Lens edit was lost")
    command(page, run, "undo")
    save(page, run)
    require(path.read_bytes() == original, "Could not undo lens edit exactly")


def input_ownership(page, run):
    if page.locator("#studio").get_attribute("data-target") == "windows":
        command(page, run, "view", {"mode": "game"})
        command(page, run, "play")
        page.locator("#game").focus()
        page.keyboard.press("w")
        command(page, run, "pause")
        steps = inspect(run)["trace"]["steps"]
        require(not any(s["op"] == "key" and s["key"] == "W" for s in steps), "Browser drove the native keyboard")
        command(page, run, "stop")
        return
    # Only the parent controls a Studio mount. A standalone testing host
    # should keep receiving its own browser keyboard and blur events.
    hidden = next(f for f in page.frames if "/game/" in f.url)
    probe = """()=>{
        const keys=()=>ifscape.inspect().input.keys;
        const initial=keys();
        window.dispatchEvent(new KeyboardEvent('keydown',{code:'KeyW',key:'w',bubbles:true}));
        const down=keys();
        window.dispatchEvent(new Event('blur'));
        return [initial,down,keys()];
    }"""
    require(hidden.evaluate(probe) == [[], [], []], "Hidden player accepted window input")
    command(page, run, "view", {"mode": "game"})
    command(page, run, "play")
    page.locator("#game").focus()
    page.keyboard.down("w")
    page.wait_for_function("()=>frames[0].ifscape.inspect().input.keys.includes('W')")
    page.evaluate("()=>window.dispatchEvent(new Event('blur'))")
    page.keyboard.up("w")
    page.wait_for_function("()=>frames[0].ifscape.inspect().state.cancelled")
    command(page, run, "pause")
    steps = inspect(run)["trace"]["steps"]
    require(
        [s for s in steps if s["op"] != "advance"] == [{"op": "key", "key": "W", "down": True}, {"op": "clear"}], steps
    )
    command(page, run, "stop")
    standalone = page.context.browser.new_page()
    try:
        standalone.goto(hidden.url.split("?")[0] + "?test=1")
        standalone.wait_for_function("()=>!!window.ifscape")
        require(standalone.evaluate(probe) == [[], ["W"], []], "Standalone host lost window input")
    finally:
        standalone.close()


def recorded_motion(page, run, game, reports):
    source = game.path / game.game["scene"]
    original = source.read_bytes()
    west = {"gate": "west", "x": -0.125}
    # A well-formed arrival may still be rejected by the game's start hook.
    # The editor must remain usable across a page reload in that state.
    command(page, run, "scene.open", {"scene": game.game["scene"], "arrival": {"x": "bad"}})
    page.wait_for_selector("#mountWarning")
    page.reload()
    page.wait_for_selector("#mountWarning", timeout=45000)
    press(page, "mountDetails")
    page.locator('#modal [data-action="scenes"]').click()
    page.locator("#clearArrival").click()
    page.locator("#arrivalJson").fill("[]")
    page.locator("#switchScene").click()
    page.wait_for_selector("#arrivalError")
    page.locator("#arrivalJson").fill(json.dumps(west))
    shot(page, reports / "arrival.png")
    page.locator("#switchScene").click()
    page.wait_for_selector("#modal", state="hidden")
    page.wait_for_selector("#sceneNotice")
    command(page, run, "select", {"id": ACTOR})
    start = inspect(run)
    require(start["editorArrival"] == start["runtime"]["arrival"] == west, "Wrong entry")

    def key(name, count):
        return [{"op": "key", "key": name, "down": True}, {"op": "advance", "frames": count}, {"op": "clear"}]

    def drive(*events):
        command(page, run, "drive", {"steps": list(events)})
        return inspect(run)

    def ask(**args):
        return run.op("motion", {"id": ACTOR, "sockets": SOCKETS, **args})["result"]

    entered = drive(*key("W", 3), *key("G", 1), *key("R", 2), *key("E", 4))
    runtime = entered["runtime"]
    require([s["ticks"] for s in entered["trace"]["history"]] == [0, 5, 7], "Retry and re-entry")
    require(runtime["frame"] == 3 and runtime["arrival"] == {"gate": "east", "x": 0.8}, "Lost arrival")
    require(abs(runtime["state"]["prior"] + 0.053) < 1e-6, "Game did not read its earlier save")
    drive({"op": "key", "key": "J", "down": True}, {"op": "key", "key": "L", "down": True}, *key("W", 4), *key("F", 6))
    held = ask(range={"start": 0, "end": 4}, samples=True, tick=4)
    require(held["held"] and held["peaks"]["speed"][1]["value"] == 0, "Advanced frozen mesh")
    thaw = ask(range={"start": 0, "end": 4}, advanceFrozen=True)
    require(thaw["peaks"]["speed"][1]["value"] > 0, "Explicit animation clock did not advance")
    overlay = held["layers"][0]
    require(overlay["root"] == PIVOT and overlay["exclude"] == ["tip"], overlay)
    require(abs(overlay["weight"] - 0.24) < 1e-6 and overlay["time"] == thaw["layers"][0]["time"], overlay)
    aim, reach = held["constraints"]
    require(aim["type"] == "aim" and aim["node"] == PIVOT and aim["limit"] == 20, aim)
    require(reach["type"] == "reach" and reach["node"] == "tip" and reach["target"][0] == 0.5, reach)
    live = drive(*key("F", 10), *key("W", 21))
    window = {"start": 7, "end": 51}
    for values, code in (
        ({"replay": {"start": 0, "end": 51}}, "wrong_generation"),
        ({"replay": window, "generation": 1}, "wrong_generation"),
        ({"replay": window, "tick": 6}, "interval_bounds"),
        ({"replay": window, "settings": {}}, "invalid_motion"),
    ):
        err = run.op("motion", {"id": ACTOR, "sockets": SOCKETS, **values}, code=1)["error"]
        require(err["code"] == code, err)
    result = ask(replay=window, samples=True, skeleton=True, generation=3, ticks=51)
    require(result["space"] == "replay-world" and result["frame"] == 44, result["range"])
    require(result["nodeLabels"] == {"#4": "扣环", "#5": "扣环"}, result.get("nodeLabels"))
    require(result["skeleton"][1] == result["points"][0], "Joint and attachment differ")
    require([v["tick"] for v in result["changes"]] == [7, 11, 15, 21, 22], result["changes"])
    require(result["changes"][1]["layers"] == ["rest"], "Missing animation layer")
    require(result["changes"][1]["constraints"] == [PIVOT, "tip"], "Missing constraints")
    require(result["constraints"] == held["constraints"], "Constraints changed during replay")
    require(len(set(result["worldTimes"][7:14])) == 1, "Clock advanced while frozen")
    require(result["origins"][0] != result["origins"][-1], "Missing actor displacement")
    require(result["points"] == result["samples"][-1], "Wrong endpoint")
    verify_state(run, live, result["points"])
    earlier = ask(replay={"start": 9, "end": 15}, samples=True)
    require(earlier["tick"] == 15 and earlier["samples"] == result["samples"][2:9], "Range before cursor")
    require(live["runtime"]["state"] == inspect(run)["runtime"]["state"], "Replay changed live session")
    require(single_mount(page), "CLI leaked a player")

    command(page, run, "freeze")
    page.wait_for_selector("#note")
    command(page, run, "seek", {"tick": 18})
    anchor = inspect(run)
    pose = ask(replay=window, tick=18, samples=True)
    require(pose["samples"] == result["samples"], "F8 replay changed samples")
    verify_state(run, anchor, pose["points"])
    page.locator('button[data-tab="inspector"]').click()
    press(page, "motion")
    page.wait_for_selector("#takeStart")
    require(page.locator("#trialPlay").is_disabled(), "Playing during freeze")
    page.locator('[data-light-tab="bones"]').click()
    for i, value in enumerate(OFFSET):
        page.locator(f'[data-offset="{i}"]').fill(str(value))
    page.locator('[data-light-tab="take"]').click()
    page.locator("#takeStart").click()
    page.wait_for_selector("#motionStatus")
    require(not page.locator("#lightApply").is_visible(), "Can write live replay to source")
    page.locator('[data-peak="speed"]').click()
    peak = result["peaks"]["speed"][1]["tick"]
    page.wait_for_function("t=>document.querySelector('#trialTimeValue').textContent.startsWith('T'+t+' ')", arg=peak)
    page.locator('[data-instant="15"]').click()
    page.wait_for_function("()=>document.querySelector('#motionStatus').textContent.includes('冻结')")
    labels = page.locator("#motionStack").inner_text()
    require(all(label in labels for label in ("rest", PIVOT, "24%", "tip", "瞄准", "触及", "42%")), labels)
    shot(page, reports / "take.png")
    page.locator('[data-light-tab="query"]').click()
    page.wait_for_function("()=>document.querySelector('#motionArgs')?.value")
    query = json.loads(page.locator("#motionArgs").input_value())
    require(query["ticks"] == 18 and query["tick"] == 15 and query["replay"] == window, query)
    require(run.op("motion", query)["result"]["points"] == result["samples"][8], "CLI and UI differ")
    page.locator('[data-light-tab="take"]').click()
    page.locator("#lightSource").select_option("game")
    page.locator('[data-instant="22"]').click()
    page.wait_for_function("()=>!document.querySelector('#motionStatus').textContent.includes('冻结')")
    page.locator("#motionPrev").click()
    page.locator("#motionPrev").click()
    page.wait_for_function("()=>document.querySelector('#motionStatus').textContent.includes('冻结')")
    require(not page.locator(".lighting-notice.error").count(), "Backward seek failed")
    page.locator("#takeStart").click()
    require(page.locator("#trialPlay").is_disabled() and single_mount(page), "Did not restore frozen frame")
    page.wait_for_selector("#motionStack")
    require(PIVOT in page.locator("#motionStack").inner_text(), "Motion trial dropped overlay")
    page.locator("#advanceFrozen").check()
    page.locator("#motionNext").click()
    require(page.locator("#trialTime").input_value() == "1", "Did not advance explicit preview")
    page.locator("#trialPlay").click()
    page.wait_for_function("()=>Number(document.querySelector('#trialTime').value)>1")
    page.keyboard.press("Escape")
    after = inspect(run)
    require(
        after["ticks"] == after["interval"]["tick"] == 18 and after["runtime"] == anchor["runtime"], "F8 cursor changed"
    )

    command(page, run, "seek", {"tick": 4})
    require(inspect(run)["runtime"]["arrival"] == west, "Earlier generation changed")
    command(page, run, "seek", {"tick": 51})
    file = Path(command(page, run, "feedback.save", {"note": "冻结世界时观察挥动。"})["result"]["file"])
    packet = read_object(file)
    require(
        packet["recording"]["arrival"] == west and packet["snapshot"]["arrival"] == runtime["arrival"],
        "Wrong initial arrival",
    )
    raw = file.read_bytes()
    command(page, run, "scene.open", {"scene": game.game["scene"], "id": ACTOR})
    require(not inspect(run)["runtime"].get("arrival"), "Stale arrival")
    command(page, run, "feedback.open", {"ref": packet["id"]})
    require(inspect(run)["interval"]["verified"], "Original did not verify")
    require(ask(replay=window, samples=True)["samples"] == result["samples"], "Published replay changed")
    verify_follow(page, run, game, reports, window)
    require(file.read_bytes() == raw and source.read_bytes() == original, "Changed original or source")


def verify_follow(page, run, game, reports, window):
    from sequence import number, saved

    command(page, run, "seek", {"tick": 18})
    anchor = inspect(run)
    args = dict(id=ACTOR, node="tip", generation=3, ticks=18, replay=window)
    for extra, code in (
        (dict(replay=dict(start=6, end=18)), "wrong_generation"),
        (dict(generation=1), "wrong_generation"),
        (dict(ticks=19), "wrong_tick"),
        (dict(smooth=31), "invalid_follow"),
        (dict(stride=0), "invalid_follow"),
        (dict(replay=dict(start=7, end=7)), "interval_bounds"),
    ):
        error = run.op("sequence.follow", {**args, **extra}, code=1)["error"]
        require(error["code"] == code, error)
    tripod = run.op("sequence.follow", {**args, "mode": "tripod", "node": "", "stride": 14, "at": 2})["result"]
    keys = tripod["generated"]
    require(len(keys) == 5 and all(k["camera3d"]["eye"] == keys[0]["camera3d"]["eye"] for k in keys), "tripod moved")
    require(math.isclose(keys[-1]["at"], 2 + 44 / 60), "lost last sample")
    take = run.op("sequence.follow", {**args, "image": True})["result"]
    require(take["framing"]["inside"] == take["framing"]["steps"] == 45, take["framing"])
    keys = take["generated"]
    sample = run.op("sequence.sample", {"keys": keys, "at": 11 / 60})["result"]
    require(take["frame"] == 11 and sample["camera3d"] == take["sample"]["camera3d"], "wrong camera or room")
    require(inspect(run)["runtime"] == anchor["runtime"], "sampling changed the player")

    press(page, "sequence")
    page.click("#seqFollow summary")
    page.fill("#takeActor", ACTOR)
    page.locator("#takeActor").blur()
    page.wait_for_selector('#takeNodes option[value="#4"]', state="attached")
    page.fill("#takeNode", "tip")
    page.fill("#take-lift", "0")
    page.click("#seqFit")
    page.wait_for_selector("#seqReturn")
    page.wait_for_selector('#lightFrame[aria-busy="false"]')
    number(page, "#seqAt", 11 / 60)
    page.wait_for_selector('#lightFrame[aria-busy="false"]')
    require(page.locator("#lightAfter").evaluate("c=>c.toDataURL()") == take["png"], "UI and API frames differ")
    require("T18" in page.inner_text(".dialog-head strong"), "global clip cursor drifted")
    shot(page, reports / "follow.png")
    page.click("#seqUndo")
    require(page.inner_text("#seqCount") == "2 个时刻", "follow undo omitted original path")
    page.click("#seqRedo")
    require(page.inner_text("#seqCount") == f"{len(keys)} 个时刻", "redo did not restore camera")
    file = "assets/sequences/Follow.json"
    page.fill("#seqName", "Follow")
    page.click("#lightApply")
    page.wait_for_selector("#modal", state="hidden")
    require(not (game.path / file).exists() and inspect(run)["runtime"] == anchor["runtime"], "wrote during feedback")
    command(page, run, "scene.open", {"scene": game.game["scene"], "id": ACTOR})
    press(page, "sequence")
    page.wait_for_selector("#lightApply:enabled")
    require(page.input_value("#seqName") == "Follow", "lost staged take")
    page.click("#lightApply")
    saved(page, file)
    require(run.op("sequence.read", {"file": file})["keys"] == keys, "published a different follow track")
    page.keyboard.press("Escape")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--work", type=Path, required=True)
    p.add_argument("--reports", type=Path, required=True)
    p.add_argument("--jobs", type=int, default=4)
    p.add_argument("--target", choices=("web", "windows"), default="web")
    args = p.parse_args()
    args.work.mkdir(parents=True)
    args.reports.mkdir(parents=True)
    game = fixture(args.work)
    build = build_player(game, args.work, args.target, jobs=args.jobs)
    home = args.work / "home"
    home.mkdir()
    with server(game.path, home, target=args.target, use_build=True, build_dir=build) as run, browser() as web:
        page, errors = page_for(web, run)
        try:
            exercise(page, run, game, args.reports)
            verify_focus(page, run, game, args.reports)
            input_ownership(page, run)
            recorded_motion(page, run, game, args.reports)
        except Exception:
            shot(page, args.reports / "failure.png")
            print(errors)
            raise
        require(not errors, errors)
        page.close()
    print("Studio motion checks passed")


if __name__ == "__main__":
    main()
