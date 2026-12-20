"""Exercise an interactive surface brush against a real, paused player."""

import argparse
import json
from pathlib import Path
from time import perf_counter

from browser import browser, page_for, require, server, shot
from editing import command, drag, inspect, point, press, save
from fixtures import build_player
from apps.studio.tests.scatter_fixture import fixture, GROUP, MAIN, TREE
from toolchain.projects.project import read_object


def exercise(page, run, game, reports):
    before = command(page, run, "select", {"id": "larch"})
    original = (game.path / TREE).read_bytes()
    press(page, "scatter")
    canvas = '#brushView[data-ready="true"]'
    apply = '[data-action="applyBrush"]'

    def ready():
        page.wait_for_selector(apply + ":enabled")

    def recipe():
        return json.loads(page.locator("#brushRecipe").input_value())

    def position(x, y):
        return point(page, x, y, "#brushView")

    page.wait_for_selector(canvas)
    require(page.locator("#brushTarget").input_value() == "hills", "Expected the broadest mesh first")
    page.locator("#brushTarget").select_option("lake")
    page.wait_for_selector(canvas)
    page.locator("#brushPick").click()
    page.wait_for_selector(canvas)
    page.mouse.click(*position(440, 200))
    page.wait_for_function("document.querySelector('#brushTarget').value==='hills'")
    page.wait_for_selector(canvas)
    page.locator("#brushHeightMin").fill("0.1")
    page.locator("#brushCount").fill("48")
    page.locator("#brushSeed").fill("7")
    page.wait_for_function("document.querySelector('#brushRecipe').value.includes('\"seed\":7')")
    requests = []

    def observe(request):
        if request.url.endswith("/ui"):
            operation = request.post_data_json
            if operation["op"] == "plan":
                requests.append("plan")
            elif operation["op"] == "player" and operation["args"].get("kind") == "observe":
                requests.append("draw")

    page.on("request", observe)
    page.mouse.move(*position(365, 221))
    page.mouse.down()
    page.mouse.move(*position(907, 273), steps=32)
    require(not requests, "Projection should not call the player while dragging")
    start = perf_counter()
    page.mouse.up()
    ready()
    print(f"Stroke to verified preview {perf_counter() - start:.3f}s", flush=True)
    page.remove_listener("request", observe)
    expected = ["plan", "draw"] if run.info["target"] == "windows" else ["plan"]
    require(requests == expected, requests)
    initial = recipe()
    require(len(initial["copy"]["scatter"]["strokes"]) == 1, initial)
    shot(page, reports / "stroke.png")
    # Two presses in succession must be accepted even if the last draw
    # is still in flight. Local undo does not go through the scene history.
    page.mouse.click(*position(583, 410))
    page.mouse.click(*position(784, 411))
    ready()
    require(len(recipe()["copy"]["scatter"]["strokes"]) == 3, "Lost a quick stroke")
    page.keyboard.press("Control+z")
    page.locator("#brushUndo").click()
    ready()
    require(recipe() == initial, "Undoing a stroke changed the previous recipe")
    drag(page, position(392, 472), position(921, 449))
    ready()
    page.locator("#brushStrict").check()
    page.locator("#brushSpacing").fill("40")
    page.wait_for_selector("#brushResult.warning")
    require(page.locator(apply).is_disabled(), "Strict recipe silently accepted a shortage")
    page.locator("#brushSpacing").fill("1.5")
    ready()
    page.locator("#brushSurface").select_option("collider")
    ready()
    require("62" in page.locator("#brushResult").inner_text(), "Proxy did not reserve a preview slot")
    shot(page, reports / "proxy.png")
    page.locator("#brushSurface").select_option("model")
    ready()
    page.locator("#brushView").hover()
    page.mouse.wheel(0, -120)
    page.wait_for_selector(canvas)
    drag(page, position(646, 350), position(706, 366), button="middle")
    ready()
    page.locator('[data-brush-view="angle"]').click()
    page.locator("#brushMarks").click()
    ready()
    shot(page, reports / "angle.png")
    args = recipe()
    plan = run.op("plan", args)
    require(plan["pattern"]["copies"] == 48 and plan["pattern"]["nodes"] == 96, plan["pattern"])
    require(inspect(run)["content"] == before["content"], "A brush stroke wrote to the scene")
    press(page, "applyBrush")
    page.wait_for_selector("#modal", state="hidden")
    result = inspect(run)
    require(not result["previewError"] and result["selectedIds"] == plan["selectedIds"], "Selection mismatch")
    rows = plan["additions"]
    for row in rows:
        key = row["id"]
        require(result["document"]["world"][key]["position"] == row["position"], "CLI and UI placements differ")
        require(key + "/trunk" in result["runtime"]["entities"], "Missing tree trunk")
    command(page, run, "undo")
    require(inspect(run)["content"] == before["content"], "Undo did not restore all strokes at once")
    command(page, run, "redo")
    require(inspect(run)["content"] == result["content"], "Redo changed the scatter")
    save(page, run)
    require(read_object(game.path / MAIN)["entities"][4:] == rows, "Saved rows differ from the CLI plan")
    require((game.path / TREE).read_bytes() == original, "Prefab source changed")
    command(page, run, "view", {"mode": "game"})
    shot(page, reports / "forest.png")
    press(page, "filter:layers")
    press(page, "asset:" + GROUP)
    page.wait_for_selector("#placementInfo h3")
    require("73 个实例" in page.locator("#placementInfo").inner_text(), "Incorrect instance metadata")
    shot(page, reports / "instanceInfo.png")
    press(page, "dismiss")
    command(page, run, "view", {"mode": "scene"})
    command(page, run, "compose", {"add": [{"source": "assets/larch.gltf", "id": "crown"}]})
    require(inspect(run)["selection"] == "crown", "Player has not mounted the new source")
    press(page, "scatter")
    page.wait_for_selector(canvas)
    page.locator("#brushCount").fill("12")
    page.mouse.click(*position(720, 247))
    ready()
    page.locator(".brush-recipe summary").click()
    page.locator("#brushDraft").click()
    page.wait_for_selector("#brushInstances")
    compiled = run.op("plan", {**recipe(), "instances": {}})["instanceDraft"]
    require(json.loads(page.locator("#brushInstances").input_value()) == compiled["source"], "Instance data mismatch")
    shot(page, reports / "draft.png")
    press(page, "dismiss")
    command(page, run, "undo")
    require(not inspect(run)["dirty"], "Generating instance data changed the scene")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--reports", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=3)
    parser.add_argument("--target", choices=("windows", "web"), default="windows")
    args = parser.parse_args()
    args.work.mkdir(parents=True)
    args.reports.mkdir(parents=True)
    game = fixture(args.work)
    home = args.work / "home"
    home.mkdir()
    build = build_player(game, args.work, args.target, jobs=args.jobs)
    with server(game.path, home, use_build=True, build_dir=build, target=args.target) as run, browser() as web:
        page, errors = page_for(web, run)
        try:
            exercise(page, run, game, args.reports)
        except Exception:
            shot(page, args.reports / "failure.png")
            print(errors)
            raise
        require(not errors, errors)
        page.close()
    print("Studio surface brush, placement and prefab writeback passed")


if __name__ == "__main__":
    main()
