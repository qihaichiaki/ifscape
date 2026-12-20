"""Exercise shared partition selection, editing and writeback with an actual player."""

import argparse
from pathlib import Path

from browser import browser, page_for, require, server, shot
from editing import change, command, drag, inspect, point, press, save
from fixtures import build_player
from grading import exercise as grade_scene
from apps.studio.tests.test_grading import fixture
from apps.studio.tests.test_partitions import MAIN, PIER, PORT, QUALIFIED, TIMBER
from toolchain.projects.project import read_object, write_json


def observer_isolation(exe):
    from tests.support.host import native

    camera = dict(eye=[32, 2.24, 8], target=[32, 2.24, 0], fov=43)
    with native(exe) as player:

        def study(**changes):
            query = {"camera3d": camera, "point": [640, 360], **changes}
            return player.command(dict(op="session", action="observe", query=query))

        def hold():
            return player.command(dict(op="session", action="hold"))["final"]

        before = hold()
        baseline = study()["pick"]
        actual = study(cells=["远"])
        require(actual["pick"]["id"] == "远/arch/lamp" and actual["pick"]["cell"]["preview"], actual)
        for invalid in (
            {"cells": ["远", "远"]},
            {"cells": ["scenes/main.json"]},
            {"cells": ["远"] * 65},
            {"cells": "camera", "rect": [0, 0, -4, 1]},
        ):
            require(not study(**invalid)["ok"], "Invalid observer input accepted")
            require(study()["pick"] == baseline, "A failed pick left temporary entities in the player")
        after = hold()
        require(
            all(before[k] == after[k] for k in ("entities", "partition", "state")), "Player changed during inspection"
        )
        require(player.send(dict(op="step", frames=1))["ok"], "Cannot advance from a held cell preview")
        require("远/arch/lamp" not in hold()["entities"], "A preview entered the player after resume")


def check_lighting_view(page, run, prior):
    from studio_reflections import pixels
    import numpy as np

    def trial(**flags):
        return run.op("lighting.sample", dict(view="scene", image=True, **flags))["result"]

    def ready():
        page.wait_for_selector('#lightFrame[aria-busy="false"]')
        return pixels(page.locator("#lightAfter").evaluate("c=>c.toDataURL('image/png')"))

    full = trial()
    require(list(full["cells"]["extra"]) == ["远"], "Lighting opened on the wrong cell")
    local = trial(previewCells=False)
    require("cells" not in local, "Lighting ignored an explicit override")
    command(page, run, "view", dict(clearFog=True))
    clear = trial()
    press(page, "lighting")
    require(np.array_equal(ready(), pixels(clear["png"])), "Lighting lost the editor context")
    page.click("#lightFog")
    require(np.array_equal(ready(), pixels(full["png"])), "Cannot restore authored fog during a trial")
    page.click("#lightCells")
    require(np.array_equal(ready(), pixels(local["png"])), "Cannot isolate the player partition in a trial")
    page.select_option("#lightSource", "game")
    ready()
    require(page.is_hidden("#lightCells") and page.is_hidden("#lightFog"), "Editor switches on game view")
    press(page, "dismiss")
    page.wait_for_selector("#modal", state="hidden")
    require(inspect(run)["view"] == dict(prior, clearFog=True), "Lighting changed the outside viewport")
    sequence = dict(keys=[dict(at=0, camera3d=prior["camera"])], image=True)
    picture = run.op("sequence.sample", sequence)["result"]
    require(list(picture["cells"]["extra"]) == ["远"], "Sequence did not sample the camera partition")
    require(np.array_equal(pixels(picture["png"]), pixels(clear["png"])), "Wrong observer composition")
    only = run.op("sequence.sample", dict(sequence, previewCells=False, clearFog=False))["result"]
    require(np.array_equal(pixels(only["png"]), pixels(local["png"])), "Player-only preview ignored")
    focus = dict(keys=sequence["keys"], point=[640, 360])
    remote = run.op("focus", focus)["result"]
    require(remote["id"] == "远/arch/lamp" and remote["focus"] > 0, remote)
    missing = run.op("focus", dict(focus, previewCells=False), code=1)
    require(missing["error"]["code"] == "missing_surface", "A dormant surface remained visible")
    press(page, "sequence")
    page.wait_for_selector("#seqTracks")
    require(np.array_equal(ready(), pixels(clear["png"])), "Remote sequence opened without its cell")
    page.click("#lightCells")
    page.click("#lightFog")
    require(np.array_equal(ready(), pixels(local["png"])), "Sequence toggles ignored")
    page.click("#lightCells")
    ready()
    page.click("#seqAim")
    page.mouse.click(*point(page, 640, 360, "#lightFrame"))
    page.wait_for_function("()=>document.querySelector('.lighting-notice').textContent.includes('远/arch/lamp')")
    press(page, "dismiss")
    page.locator("#seqDiscard").click()
    page.wait_for_selector("#modal", state="hidden")
    require(inspect(run)["view"] == dict(prior, clearFog=True), "Sequence changed the outside viewport")
    command(page, run, "view", dict(clearFog=False))


def inactive_pier(page, run, reports):
    """A distant instance shares every local name with the active piers and the host gate."""
    before = inspect(run)
    if before["host"]["connection"] != "process":
        return
    require("cells" in before["host"]["session"]["observe"], "Missing cell observation capability")
    camera = dict(eye=[32, 2.24, 8], target=[32, 2.24, 0], fov=43)
    command(page, run, "view", dict(mode="scene", camera=camera, grid=False))
    page.wait_for_selector("#viewCells")
    hit = run.op("pick", dict(point=[640, 360]))["result"]
    cell = hit["cell"]
    require(hit["id"] == "远/arch/lamp" and cell["preview"] and cell["scene"] == PIER, hit)
    require(hit["cells"]["entities"] == 16 and list(hit["cells"]["extra"]) == ["远"], hit["cells"])
    check_lighting_view(page, run, inspect(run)["view"])
    page.mouse.click(*point(page, 640, 360))
    page.wait_for_selector("#viewCellSource")
    shot(page, reports / "shared-source.png")
    page.locator("#viewCells").click()
    page.wait_for_function("()=>document.querySelector('#viewCells').textContent==='仅玩家分区'")
    only = run.op("pick", dict(point=[640, 360]))["result"]
    require(only["id"] != hit["id"], "Distant cell leaked into gameplay")
    page.locator("#viewCells").click()
    page.wait_for_function("()=>document.querySelector('#viewCells').textContent.includes('补入')")
    placement = run.op("placeInView", dict(source="@cube", point=[835, 615], image=True))["result"]
    require(placement["cell"]["id"] == "远" and placement["destination"] == MAIN, placement["hit"])
    press(page, "asset:@cube")
    page.fill("#placeName", "crate")
    press(page, "placeModel")
    page.mouse.move(*point(page, 835, 615))
    page.wait_for_function("()=>document.querySelector('#placeHint').textContent.includes('宿主')")
    page.mouse.click(*point(page, 835, 615))
    page.wait_for_selector('.node[data-node="crate"]')
    page.wait_for_selector("#scenePixels[aria-busy=false]")
    actual = inspect(run)
    position = actual["runtime"]["entities"]["crate"]["position"]
    require(
        abs(position[1] - placement["add"][0]["position"][1]) < 0.001 and abs(position[1] - 0.495) < 0.001,
        "Wrong deck height",
    )
    require(before["runtime"]["partition"] == actual["runtime"]["partition"], "Preview cell activated")
    shot(page, reports / "distant-pier.png")
    command(page, run, "undo")
    require(inspect(run)["content"] == before["content"], "Undo lost prior scene")
    page.mouse.click(*point(page, 640, 360))
    page.locator("#viewCellSource").click()
    page.wait_for_selector('[data-action="cellHost"]')
    child = inspect(run)
    require(child["selection"] == "arch/lamp" and child["editorScene"] == PIER, "Wrong source link")
    press(page, "cellHost")
    page.wait_for_selector("#cellMap")
    require(page.locator("#cellId").input_value() == "远", "Wrong bound cell")
    press(page, "dismiss")
    command(page, run, "view", dict(camera={}, grid=True))


def source_roundtrip(page, run, game, reports):
    # All three lamps have the same local ID, including the one in the host.
    page.mouse.click(*point(page, 338, 302))
    page.wait_for_selector('[data-action="openCell"]')
    require(inspect(run)["selection"] == QUALIFIED, "Picked the wrong lamp")
    result = run.op("source", {"id": QUALIFIED})
    require(result["origin"] == "partition" and result["source"]["scene"] == PIER, result)
    require(result["source"]["path"] == "/entities/arch~1lamp", result)
    require(run.op("source", {"id": "远/arch/lamp"})["source"]["scene"] == PIER, "Missing unloaded source")
    args = {"path": "/entities/北.1~1arch~1lamp/position", "value": [0, 1, 0]}
    require(run.op("edit", args, code=1)["error"]["code"] == "generated_entity", "Cell edit rewrote a local object")
    shot(page, reports / "qualified.png")
    press(page, "openCell")
    page.wait_for_selector('[data-action="cellHost"]')
    child = inspect(run)
    require(child["selection"] == "arch/lamp" and child["editorScene"] == PIER, "Wrong local target")
    shot(page, reports / "source.png")
    change(page, "/entities/arch~1lamp/position", 1.75, 1)
    press(page, "cellHost")
    page.wait_for_selector("#modal[open]")
    require("请先保存" in page.locator("#modal").inner_text(), "Source navigation lost a draft")
    press(page, "dismiss")
    save(page, run)
    child = read_object(game.path / PIER)
    require(child["entities"][0]["children"]["lamp"] == {"position": [0, 1.75, 0]}, "Lost sparse override")
    press(page, "cellHost")
    page.wait_for_selector("#cellMap")
    actual = inspect(run)
    require(actual["editorScene"] == MAIN and page.locator("#cellId").input_value() == "北.1", "Wrong return")
    entities = actual["runtime"]["entities"]
    require(entities[QUALIFIED]["position"][1] == entities["南/arch/lamp"]["position"][1] == 1.75, "Stale shared data")
    require(abs(entities["arch/lamp"]["position"][1] - 2.24) < 1e-5, "Host lamp was overwritten")


def arrays(page, run, reports):
    initial = command(page, run, "select", {"id": "arch"})
    apply = '[data-action="applyArray"]'

    def ready():
        page.wait_for_selector(apply + ":enabled")

    def open_array(mode):
        page.keyboard.press("Control+Shift+d")
        ready()
        page.locator(f'[data-array-mode="{mode}"]').click()
        ready()

    def place_and_check(rows, selected):
        require(inspect(run)["content"] == initial["content"], "Preview changed the draft")
        press(page, "applyArray")
        page.wait_for_selector("#modal", state="hidden")
        saved = inspect(run)
        require(saved["selectedIds"] == selected, "Selection does not match the semantic plan")
        require(not saved["previewError"], saved["previewError"])
        for row in rows:
            key = row["id"]
            require(key + "/lamp" in saved["runtime"]["entities"], "Incomplete hierarchy")
            actual = saved["document"]["world"][key]["position"]
            require(all(abs(x - y) < 1e-6 for x, y in zip(actual, row["position"])), "Plan and position differ")
        command(page, run, "undo")
        restored = inspect(run)
        require(restored["content"] == initial["content"] and restored["selection"] == "arch", "Not one undo")

    open_array("grid")
    page.locator("#gridColumns").fill("1025")
    page.wait_for_selector("#arrayResult.error")
    require(page.locator(apply).is_disabled(), "Oversized grid accepted")
    page.locator("#gridColumns").fill("5")
    page.locator("#gridRows").fill("8")
    page.locator("#rowStepY").fill("0.45")
    page.locator("#rowStepZ").fill("4")
    ready()
    info = page.locator("#arrayResult").inner_text()
    require("273" in info and "63" in info, "Expected nine full gate previews")
    shot(page, reports / "grid.png")
    place_and_check([{"id": "arch_40", "position": [20, 3.15, 26]}], [f"arch_{i:02}" for i in range(2, 41)])

    open_array("path")
    page.locator('[data-array-view="top"]').click()
    ready()
    page.locator("#pathPen").click()
    page.keyboard.down("Shift")
    for x, y in ((850, 550), (840, 400), (685, 160), (425, 175)):
        page.mouse.click(*point(page, x, y, "#arrayView"))
    page.keyboard.up("Shift")
    page.locator("#pathPen").click()
    ready()
    inputs = page.locator(".array-point input").all()
    before = [field.input_value() for field in inputs]
    require(len(before) == 12, "Free drawing should replace the default path")
    drag(page, point(page, 850, 550, "#arrayView"), point(page, 925, 519, "#arrayView"), modifier="Shift")
    ready()
    values = [field.input_value() for field in inputs]
    require(before[0] != values[0] and before[3:] == values[3:], "Point drag changed unrelated knots")
    require(all((float(v) * 2).is_integer() for v in values), "Half-metre snapping failed")
    shot(page, reports / "sketch.png")
    inputs[1].fill("1.5")
    page.locator("#pathClosed").check()
    page.locator('[data-array-view="full"]').click()
    ready()
    points = [[float(f.input_value()) for f in inputs[i : i + 3]] for i in range(0, len(inputs), 3)]
    path = {"points": points, "spacing": 5, "align": True, "closed": True}
    plan = run.op("plan", {"copy": {"ids": ["arch"], "path": path}})
    require(plan["pattern"]["copies"] >= 8, "Expected a multi-segment route")
    shot(page, reports / "path.png")
    place_and_check(plan["additions"], plan["selectedIds"])

    open_array("line")
    command(page, run, "select", {"id": ""})
    press(page, "applyArray")
    page.wait_for_selector("#arrayResult.error")
    require(page.locator(apply).is_disabled() and not inspect(run)["dirty"], "Applied a stale preview")
    press(page, "dismiss")


def edit_map(page, run, game, reports):
    require(page.locator("#cellGap").inner_text() == "0.1 m", "Wrong box distance")
    require("3 处" in page.locator("#cellUsage").inner_text(), "Missing shared count")
    require(page.locator('[data-distance="keepDistance"]').get_attribute("placeholder") == "15", "Wrong keep")
    require(page.locator('[data-distance="prepareDistance"]').get_attribute("placeholder") == "31", "Wrong prepare")
    budget = page.locator("#cellBudget")
    require(not budget.input_value() and budget.get_attribute("placeholder") == "64", "Missing default budget")
    for bad in ("-1", "3.5", "513"):
        budget.fill(bad)
        require(page.locator("#applyCells").is_disabled() and "MiB" in page.locator("#cellIssue").inner_text(), bad)
    budget.fill("0")
    require(page.locator("#applyCells").is_enabled(), "Could not disable prefetch")
    budget.fill("")
    shot(page, reports / "map.png")
    budget.fill("96")
    page.locator("#cellFrame").click()
    canvas = page.locator("#cellMap").bounding_box()
    x, y = canvas["x"] + canvas["width"] / 2, canvas["y"] + canvas["height"] / 2
    drag(page, (x, y), (x - 40, y + 45), modifier="Shift")
    origin = [float(t.input_value()) for t in page.locator('[data-vector="origin"]').all()]
    require(origin[0] < -4 and origin[1] == 0 and origin[2] > 0 and all(n.is_integer() for n in origin), origin)
    require(page.locator("#openCellFile").is_disabled(), "Pending edits could be lost")
    page.locator("#copyCell").click()
    require(page.locator("#cellId").input_value() != "北.1", "Copy did not allocate a name")
    page.locator("#removeCell").click()
    page.locator("#addCell").click()
    page.locator("#cellScene").select_option(PIER)
    require(page.locator("#cellId").input_value() == "栈桥", "Suggested name did not follow the new file")
    page.locator("#cellScene").select_option(PORT)
    page.locator("#cellId").fill("南")
    require(page.locator("#applyCells").is_disabled(), "Duplicate cell was accepted")
    page.locator("#cellId").fill("候船厅")
    page.locator("#cellScene").select_option(PIER)
    page.locator("#cellScene").select_option(PORT)
    require(page.locator("#cellId").input_value() == "候船厅", "Changing a source rewrote a manual ID")
    page.locator('[aria-label="局部中心 Y"]').fill("18")
    page.locator('[aria-label="完整尺寸 Z"]').fill("-1")
    require(page.locator("#applyCells").is_disabled(), "Negative extent was accepted")
    page.locator('[aria-label="完整尺寸 Z"]').fill("4")
    require(page.locator("#cellGap").inner_text() == "15.76 m", "Distance ignored height")
    page.locator('[data-distance="keepDistance"]').fill("4")
    require(page.locator("#applyCells").is_disabled(), "Invalid hysteresis accepted")
    page.locator('[data-distance="keepDistance"]').fill("")
    page.locator("#cellFit").click()
    shot(page, reports / "bounds.png")
    page.locator("#applyCells").click()
    page.wait_for_selector("#modal", state="hidden")
    now = inspect(run)
    require(now["runtime"]["partition"]["total"] == 4, "Preview did not load the draft")
    require("候船厅" not in now["runtime"]["partition"]["active"], "Vertical offset was ignored")
    require(len(now["changes"]) == 1 and now["changes"][0]["path"] == "/partition", "Expected one edit")
    command(page, run, "undo")
    require(not inspect(run)["dirty"], "Undo did not restore the original partition")
    redo = command(page, run, "redo")
    page.keyboard.press("Control+s")
    page.wait_for_selector(".cell-review")
    review = page.locator(".cell-review").inner_text()
    require("候船厅" in review and "北.1" in review and "远" not in review, "Review includes unchanged cells")
    shot(page, reports / "save.png")

    def publishes_preview(request):
        if not request.url.endswith("/sync"):
            return False
        data = request.post_data_json
        # Windows may refer to a frame the same native host already inspected.
        frame = data.get("runtimeRef") or data.get("runtime") or {}
        return "metrics" not in data and data["revision"] == redo["revision"] and frame.get("content") == redo["content"]

    with page.expect_request(publishes_preview):
        press(page, "confirmSave")
    page.wait_for_selector("#modal", state="hidden")
    saved = read_object(game.path / MAIN)["partition"]
    require(saved["cells"][0]["origin"] == origin, "Saved another field")
    require(
        saved["cells"][-1] == {"id": "候船厅", "scene": PORT, "center": [0, 18, 0], "size": [0, 0, 4]},
        saved["cells"][-1],
    )
    require(set(saved) == {"cells", "loadDistance", "follow", "prefetchMiB"}, "Inherited defaults became literals")
    require(saved["prefetchMiB"] == 96, "Wrong saved media budget")


def large_world(page, run, game, reports):
    """Hot-reload thousands of cells without creating thousands of widgets."""
    file = game.path / MAIN
    scene = read_object(file)
    cells = scene["partition"]["cells"]
    for i in range(len(cells), 4096):
        cells.append(
            {"id": f"远桥.{i}", "scene": PIER, "origin": [24 * (i % 64), 0, 32 + 24 * (i // 64)], "size": [8, 3, 5]}
        )
    write_json(file, scene)
    plan = run.op("resources.scan")
    command(page, run, "resources.reload", {"target": plan["target"], "resetHistory": True})
    page.locator("#partitionChooser").click()
    page.wait_for_selector("#cellMap")
    require("4096" in page.locator("#cellStatus").inner_text(), "Outdated streaming graph")
    require(page.locator("#cellBudget").input_value() == "96", "Hot reload dropped the budget")
    require(page.locator(".cell-row").count() == 50, "List rendered every entry")
    page.locator("#nextCells").click()
    require(page.locator(".cell-row").first.get_attribute("data-cell-index") == "50", "Broken paging")
    shot(page, reports / "world.png")
    page.locator("#cellSearch").fill("远桥.4095")
    page.locator(".cell-row").click()
    require(page.locator("#cellId").input_value() == "远桥.4095", "Search changed the wrong cell")
    page.locator('[aria-label="世界偏移 Y"]').fill("5")
    require(page.locator("#frameHostCell").is_disabled(), "Framing used a pending map adjustment")
    page.locator("#applyCells").click()
    page.wait_for_selector("#modal", state="hidden", timeout=30000)
    page.keyboard.press("Control+s")
    page.wait_for_selector(".cell-review")
    review = page.locator(".cell-review").inner_text()
    require(len(review) < 128 and "远桥.4095" in review, "The entire world appeared in a one-cell review")
    press(page, "confirmSave")
    page.wait_for_selector("#modal", state="hidden", timeout=30000)
    cells[-1]["origin"][1] = 5
    require(read_object(file) == scene, "Writeback changed an unrelated cell")
    prior = inspect(run)
    if prior["host"]["connection"] != "process":
        return
    page.locator("#partitionChooser").click()
    page.locator("#cellSearch").fill("远桥.4095")
    page.locator(".cell-row").click()
    page.locator("#frameHostCell").click()
    page.wait_for_selector("#returnCell")
    page.wait_for_selector("#scenePixels[aria-busy=false]")
    shot(page, reports / "framed.png")
    framed = inspect(run)
    require(
        framed["cellFocus"] == "远桥.4095" and framed["editorCamera"]["target"] == cells[-1]["origin"], "Wrong cell"
    )
    require(framed["content"] == prior["content"] and framed["gameCamera"] == prior["gameCamera"], "Camera changed")
    page.locator("#partitionChooser").click()
    page.wait_for_selector("#frameHostCell")
    require(page.locator("#cellId").input_value() == "远桥.4095", "Reopening map lost the focused cell")
    page.locator("#cellSearch").fill("远桥.2109")
    page.locator(".cell-row").click()
    page.locator("#frameHostCell").click()
    page.wait_for_function("()=>document.querySelector('#returnCell').textContent.includes('2109')")
    page.locator("#returnCell").click()
    page.wait_for_selector("#returnCell", state="hidden")
    require(inspect(run)["view"] == prior["view"], "Repeated jumps lost the departure camera")
    camera = dict(eye=[384, 260, 392], target=[384, 0, 392], up=[0, 0, -1], ortho=True, height=240, far=520)
    command(page, run, "view", dict(camera=camera, mode="scene", grid=False))
    page.wait_for_function("()=>document.querySelector('#viewCells').textContent.includes('省略')")
    page.locator("#clearFog").click()
    page.wait_for_function("()=>document.querySelector('#clearFog').classList.contains('on')")
    page.wait_for_selector("#scenePixels[aria-busy=false]")
    shot(page, reports / "coverage.png")
    hit = run.op("pick", dict(point=[640, 360]))["result"]
    require(hit["cell"]["id"] == "远桥.976" and hit["cell"]["preview"], hit["id"])
    require(len(hit["cells"]["extra"]) == 64 and hit["cells"]["skipped"] > 0, "Observer ignored per-view budget")
    item = {"source": "@cube", "point": [1, 1]}
    require(run.op("placeInView", item, code=1)["error"]["code"] == "no_surface", "Placement silently fell to y=0")
    require(not run.op("placeInView", dict(**item, ignore=True))["result"]["hit"], "Explicit ground ignored")
    require(prior["runtime"]["partition"] == inspect(run)["runtime"]["partition"], "Framing changed the player")


def exercise(page, run, game, reports):
    runtime = inspect(run)["runtime"]
    require(set(runtime["partition"]["active"]) == {"北.1", "南"}, "Expected two active piers")
    original = {name: (game.path / name).read_bytes() for name in (MAIN, PORT, TIMBER)}
    shot(page, reports / "harbour.png")
    inactive_pier(page, run, reports)
    grade_scene(page, run, game, reports)
    arrays(page, run, reports)
    source_roundtrip(page, run, game, reports)
    require(original[MAIN] == (game.path / MAIN).read_bytes(), "Writing a child changed its host")
    child = (game.path / PIER).read_bytes()
    edit_map(page, run, game, reports)
    large_world(page, run, game, reports)
    require(child == (game.path / PIER).read_bytes(), "Editing bounds changed a shared scene")
    require(all(original[k] == (game.path / k).read_bytes() for k in (PORT, TIMBER)), "External source changed")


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
    if args.target == "windows":
        observer_isolation(build / "bin" / (game.id + ".exe"))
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
    print("Studio partition map, scoped source editing and shared instances passed")


if __name__ == "__main__":
    main()
