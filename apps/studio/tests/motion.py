"""Inspect the same articulated pendulum via Studio, gameplay sockets and the CLI."""

import argparse
import json
import math
from pathlib import Path

from browser import ROOT, browser, page_for, require, server, shot, write_json
from editing import command, inspect, press, save
from fixtures import build_web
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
    start=function(c) c.state={x=0} end,
    update=function(c)
        if c.pressed("J") then c.animate("arm/1~", [=[CLIP]=], {fade=.1,loop=false}) end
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
    (game.path / MODEL).write_bytes(BinaryScene(mesh, materials=info, rig=rig).bytes())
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
        page.wait_for_timeout(190)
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
    require([c["name"] for c in first["clips"]] == ["rest", SWING], first)
    for bad, code in (
        ({"id": ACTOR, "sockets": [{"node": "x"}]}, "invalid_motion"),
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
    verify_state(run, step(6), first["samples"][6])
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


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--work", type=Path, required=True)
    p.add_argument("--reports", type=Path, required=True)
    p.add_argument("--jobs", type=int, default=4)
    args = p.parse_args()
    args.work.mkdir(parents=True)
    args.reports.mkdir(parents=True)
    game = fixture(args.work)
    build = build_web(game, args.work, jobs=args.jobs)
    home = args.work / "home"
    home.mkdir()
    with server(game.path, home, use_build=True, build_dir=build) as run, browser() as web:
        page, errors = page_for(web, run)
        try:
            exercise(page, run, game, args.reports)
        except Exception:
            shot(page, args.reports / "failure.png")
            print(errors)
            raise
        require(not errors, errors)
        page.close()
    print("Studio motion checks passed")


if __name__ == "__main__":
    main()
