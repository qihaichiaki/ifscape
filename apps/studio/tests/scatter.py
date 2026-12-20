"""Exercise an interactive surface brush against a real, paused player."""

import argparse
from hashlib import sha256
import json
from math import dist
from pathlib import Path
from time import perf_counter

from browser import browser, page_for, require, server, shot
from editing import command, drag, inspect, point, press, save
from fixtures import build_player
from shell import wait_revision
from apps.studio.tests.scatter_fixture import fixture, GROUP, MAIN, NURSERY, TREE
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
    page.locator("#brushRadius").fill("8")
    page.locator("#brushSpacing").fill("1.5")
    page.mouse.click(*position(720, 247))
    ready()
    page.locator(".brush-recipe summary").click()
    page.locator("#brushDraft").click()
    page.wait_for_selector("#brushInstances")
    compiled = run.op("plan", {**recipe(), "instances": {}})["instanceDraft"]
    require(json.loads(page.locator("#brushInstances").input_value()) == compiled["source"], "Instance data mismatch")
    shot(page, reports / "draft.png")
    bake(page, run, game, reports, compiled, recipe)
    nursery(page, run, reports)


def nursery(page, run, reports):
    command(page, run, "scene.open", {"scene": NURSERY, "id": "seedling"})
    require(inspect(run)["selection"] == "seedling", "Did not mount the nursery")
    press(page, "scatter")
    canvas = '#brushView[data-ready="true"]'
    page.wait_for_selector(canvas)
    target, search = page.locator("#brushTarget"), page.locator("#brushSearch")
    require(target.input_value() == "garden", "Default target should be the widest ground")
    require(target.locator("option").count() == 96, "Created an unbounded surface selector")
    search.fill("苗床_255")
    require(target.input_value() == "garden", "Searching changed the authored target")
    require(target.locator("option").count() == 2, "Current target was not pinned")
    shot(page, reports / "surfaceFilter.png")
    page.locator("#brushPick").click()
    page.wait_for_selector(canvas)
    page.mouse.click(*point(page, 640, 360, "#brushView"))
    page.wait_for_function("document.querySelector('#brushTarget').value==='中心'")
    page.wait_for_selector(canvas)
    search.press("Enter")
    page.wait_for_function("document.querySelector('#brushTarget').value==='苗床_255'")
    page.wait_for_selector(canvas)
    search.fill("not a model")
    search.press("Enter")
    require(target.input_value() == "苗床_255", "Empty search discarded the selected target")
    search.fill("VALLEY.GLTF")
    search.press("Enter")
    page.wait_for_function("document.querySelector('#brushTarget').value==='小山'")
    page.wait_for_selector(canvas)
    press(page, "dismiss")
    require(not inspect(run)["dirty"], "Surface browsing modified the scene")


def bake(page, run, game, reports, compiled, recipe):
    stream, source = game.path / compiled["file"], game.path / compiled["recipeFile"]
    button = page.locator("#brushBake")
    key, original = compiled["id"], recipe()["copy"]
    baseline = inspect(run)
    scene = (game.path / MAIN).read_bytes()
    if run.info["target"] == "windows":
        # Abort after the isolated pack was built, at the native handoff.
        def interrupt(route):
            row = route.request.post_data_json
            if row.get("op") == "player" and row["args"]["kind"] == "prepare":
                page.keyboard.press("Escape")
            route.continue_()

        page.route("**/ui", interrupt)
        button.click()
        page.wait_for_function("document.querySelector('#brushFile')?.textContent.includes('已中止烘焙')")
        page.unroute("**/ui", interrupt)
        require(not stream.exists() and not source.exists(), "Cancelled bake leaked an output")
        require(inspect(run)["content"] == baseline["content"] and recipe()["copy"] == original, "Lost brush")
    start = perf_counter()
    button.click()
    page.wait_for_selector("#modal", state="hidden")
    result = inspect(run)
    print(f"Validated instance trial + commit {perf_counter() - start:.3f}s", flush=True)
    require(result["selection"] == key and not result["previewError"], result["selection"])
    require(set(result["runtime"]["entities"]) - set(baseline["runtime"]["entities"]) == {key}, "Expanded rows")
    if run.info["target"] == "windows":
        gpu = result["runtime"]["resources"]["gpu"]["stage"]["placements"]
        require(gpu["count"] == 12 and gpu["gpuBytes"] == 12 * 64 and gpu["draws"] > 0, gpu)
    require(sha256(stream.read_bytes()).hexdigest() == compiled["sha256"], "Trial differs from disk")
    require(read_object(source)["copy"] == original, "Recipe lost its authored strokes")
    require((game.path / MAIN).read_bytes() == scene, "Baked scene was published without Save")
    page.wait_for_selector("#groupBounds:not([data-pending-box])")
    extent = run.op("catalog.preview", {"source": compiled["file"], "model": compiled["mesh"]["model"]})["item"]["box"]
    center = [(a + b) * 0.5 for a, b in zip(*extent)]
    press(page, "focus")
    wait_revision(page, {"revision": result["revision"] + 1})
    require(dist(run.state()["editorCamera"]["target"], center) < 0.0001, "Focused one tree instead of the whole group")
    shot(page, reports / "instances.png")
    press(page, "redrawBrush")
    page.wait_for_selector("#brushBake:enabled")
    require(recipe()["copy"] == original, "Redraw changed author values")
    page.locator("#brushCount").fill("32")
    button.click()
    page.wait_for_function("document.querySelector('#brushBake').textContent.includes('确认烘焙 32 份')")
    edited = run.op("plan", recipe())["instanceDraft"]
    require(edited["file"] != compiled["file"] and edited["id"] == key, "Unexpected replacement")
    shot(page, reports / "redraw.png")
    button.click()
    page.wait_for_selector("#modal", state="hidden")
    require(run.op("instances.read", {"id": key})["file"] == edited["file"], "Did not replace root")
    command(page, run, "undo")
    require(inspect(run)["content"] == result["content"], "Rebake undo failed")
    command(page, run, "redo")
    save(page, run)
    require(read_object(game.path / MAIN)["entities"][-1]["mesh"]["instances"] == edited["file"], "Lost asset")
    require(sha256(stream.read_bytes()).hexdigest() == compiled["sha256"], "Previous version overwritten")
    # Let a CLI client revise the saved root via the same transaction as the panel.
    data = run.op("instances.read", {"id": key})
    args = {"copy": data["copy"], "instances": data["instances"]}
    args["copy"]["scatter"]["seed"] += 1
    final = run.op("plan", args)["instanceDraft"]
    result = command(page, run, "instances.bake", {**args, "ticket": final["ticket"]})
    require(result["result"]["file"] == final["file"], "CLI bake lost its output")
    (change,) = result["changes"]
    require(change["path"] == f"/entities/{key}/mesh/instances", change)
    command(page, run, "undo")
    require(not inspect(run)["dirty"], "Saved placement not restored")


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
