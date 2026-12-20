"""Check a reusable prefab through the browser, Studio protocol, and independent player."""

import argparse
from pathlib import Path

from browser import ROOT, browser, page_for, require, server, shot, write_json
from editing import change, command, drag, inspect, point, press, save
from fixtures import build_player
from apps.studio.examples import copy_game
from apps.studio.tests.test_prefab_instances import GATE, LAMP, CHILD, INTENSITY, ROOT_ID, make_gate
from toolchain.projects.project import read_object


def fixture(work):
    game = copy_game(ROOT / "templates/basic3d", work / "game")
    file = make_gate(game)

    def wood(position, scale, color="#653226"):
        return {"mesh": {"model": "@cube", "color": color, "roughness": 0.47}, "position": position, "scale": scale}

    # The root and beam are pivots. Previewing just the first mesh would
    # omit the lamp, beams, posts and the deliberately masked left panel.
    gate = read_object(game.path / GATE)
    gate["body3d"].update(size=[2.42, 2.4, 0.36], offset=[0, 1.2, 0])
    parts = gate["children"]
    beam = parts["beam"]
    del beam["mesh"]
    slate, gold = "#1d3348", "#fab96b"
    beam["children"].update(
        {
            "lintel": wood([0, 0.1, 0], [2.65, 0.18, 0.24]),
            "stripe": wood([0, 0.19, 0], [2.79, 0.045, 0.28], gold),
            "roof": wood([0, 0.31, 0], [2.88, 0.2, 0.58], slate),
            "finial": wood([0, 0.44, 0], [0.72, 0.08, 0.35], gold),
        }
    )
    parts["panel"] = wood([0, 1.1, 0], [1.98, 1.85, 0.1], "#366070")
    for side, x in (("left", -1.1), ("right", 1.1)):
        parts[side] = wood([x, 1.05, 0], [0.2, 2.1, 0.22])
        parts[side + "Base"] = wood([x, 0.15, 0], [0.3, 0.3, 0.32], slate)
        parts[side + "Cap"] = wood([x, 1.85, 0], [0.35, 0.1, 0.31], gold)
    write_json(game.path / GATE, gate)
    lamp = read_object(game.path / LAMP)
    lamp["scale"] = [0.42, 0.46, 0.42]
    lamp["mesh"]["emissive"] = 3
    write_json(game.path / LAMP, lamp)
    scene = read_object(file)
    scene["camera3d"] = {"eye": [3.7, 3.45, 7.6], "target": [-0.45, 1.5, 0], "fov": 35}
    scene["environment"] = {
        "sky": "#253660",
        "horizon": "#eb946e",
        "ground": "#172131",
        "ambient": "#a4b3eb",
        "sun": "#ffd59a",
        "direction": [0.5, 0.45, 0.4],
        "intensity": 1.4,
        "bloom": 0.32,
        "shadows": True,
    }
    scene["entities"].append({"id": "floor", **wood([0, -0.1, 0], [12, 0.2, 5], "#2d405a")})
    write_json(file, scene)
    (game.path / game.game["script"]).write_text(
        "return {start = function(c) c.state = {} end, update = function(c) end}", encoding="utf-8"
    )
    return game


def export_and_place(page, run, game, reports):
    scene = game.path / game.game["scene"]
    original = scene.read_bytes()
    file = "assets/prefabs/Jade Arch.prefab.json"
    command(page, run, "view", {"mode": "scene"})
    command(page, run, "select", {"id": ROOT_ID})
    press(page, "extractPrefab")
    page.wait_for_selector("#prefabFile")
    page.locator("#prefabFile").fill(GATE)
    page.locator("#exportPrefab").click()
    page.wait_for_selector("#prefabError:not(:empty)")
    page.locator("#prefabFile").fill(file)
    shot(page, reports / "export.png")
    page.locator("#exportPrefab").click()
    button = page.locator('[data-source="prefab:Jade_Arch"]')
    button.wait_for()
    require(not inspect(run)["dirty"] and scene.read_bytes() == original, "Export rewrote a source")
    require("panel" not in read_object(game.path / file)["children"], "An excluded panel leaked into a new prefab")
    require(not run.op("catalog", {"query": file})["items"][0]["registered"], "Premature registration")
    button.click()
    page.wait_for_selector("#modelView")
    require("登记为 Jade_Arch" in page.locator("#modal").inner_text(), "Missing proposed name")
    page.locator("#placeName").fill("jade")
    press(page, "atOrigin")
    page.wait_for_selector('[data-node="jade/beam/lamp~1"]')
    diff = run.op("diff")["changes"]
    require({row["path"] for row in diff} == {"/entities/jade", "/prefabs/Jade_Arch"}, diff)
    require(run.op("catalog", {"query": file})["items"][0]["registered"], "Missing registration")
    shot(page, reports / "placed.png")
    command(page, run, "undo")
    require(
        not inspect(run)["dirty"] and not run.op("catalog", {"query": file})["items"][0]["registered"],
        "Undo split the edits",
    )
    command(page, run, "redo")
    save(page, run)
    require(read_object(scene)["prefabs"]["Jade_Arch"] == {"source": file}, "Wrong declaration")
    command(page, run, "undo")
    save(page, run)
    require(scene.read_bytes() == original and (game.path / file).is_file(), "Undo destroyed the library asset")


def drag_and_transform(page, run, reports):
    press(page, "catalog")
    page.locator("#assetSearch").fill(LAMP)
    button = page.locator('[data-source="prefab:lamp"]')
    rect = button.bounding_box()
    drag(page, (rect["x"] + 12, rect["y"] + 12), point(page, 1010, 535), modifier="Alt")
    page.wait_for_selector('[data-node="lamp"]')
    require(run.op("source", {"id": "lamp"})["instance"]["file"] == LAMP, "A direct file drop lost its declaration")
    command(page, run, "undo")
    require(not inspect(run)["dirty"], "Drag registration survived undo")
    command(page, run, "select", {"ids": [ROOT_ID, CHILD, "west"]})
    field = page.locator('[aria-label="整体偏移 Y"]')
    field.fill("0.5")
    field.press("Enter")
    page.wait_for_selector(f'[data-node="{ROOT_ID}"] .changed-dot:not([hidden])')
    doc = run.op("document")
    require(doc["world"][CHILD]["position"] == [1, 3.5, 0], "Moved a nested selection twice")
    require(len(doc["changes"]) == 2, "An inherited child should follow its parent")
    press(page, "focus")
    page.wait_for_timeout(250)
    camera = inspect(run)["view"]["camera"]
    require(1.9 < camera["target"][1] < 2.4, "Focus excluded the inherited lamps")
    shot(page, reports / "group.png")
    command(page, run, "undo")
    command(page, run, "view", {"camera": {}})


def exercise(page, run, game, reports):
    host = run.info["host"]
    if run.info["target"] == "web":
        require(
            host["connection"] == "embedded"
            and host["clock"] == "studio"
            and {"previewLimit", "compare"}.issubset(host["features"]),
            host,
        )
    else:
        require(host["connection"] == "process" and "hidden" in host["features"], host)
    export_and_place(page, run, game, reports)
    drag_and_transform(page, run, reports)
    scene = game.path / game.game["scene"]
    original = {name: (game.path / name).read_bytes() for name in (GATE, LAMP)}
    first = inspect(run)
    require(
        CHILD in first["runtime"]["entities"] and ROOT_ID + "/panel" not in first["runtime"]["entities"], "Wrong tree"
    )
    command(page, run, "view", {"mode": "scene", "space": "local"})
    node = page.locator(f'[data-node="{CHILD}"]')
    page.locator("#find").fill("gate.prefab.json")
    node.click()
    page.wait_for_selector('[data-action="instanceRoot"]')
    require(inspect(run)["selection"] == CHILD, "Could not select an inherited child")
    page.locator('#panel-inspector [data-action="lighting"]').click()
    page.wait_for_selector('[data-light-tab="light"].on')
    budget = page.locator(".lighting-budget")
    budget.wait_for()
    details = budget.get_attribute("title")
    if first["runtime"]["resources"]["gpu"]["stage"].get("shadowMethod") == "dxr":
        require("DXR 投影" in budget.inner_text() and "直接遍历" in details, details)
    else:
        require("分区" in budget.inner_text() and "上传" in details, "Missing light grid statistics")
    shot(page, reports / "light-grid.png")
    page.keyboard.press("Escape")
    page.wait_for_selector("#modal", state="hidden")
    path = INTENSITY.replace("light/intensity", "position")
    change(page, path, 1.625, 1)
    page.wait_for_selector(f'[data-node="{CHILD}"] .changed-dot:not([hidden])')
    state = inspect(run)
    require(state["runtime"]["entities"][CHILD]["position"] == [0, 1.625, 0], "Preview missed an override")
    shot(page, reports / "child.png")
    press(page, "instanceRoot")
    page.wait_for_selector(f'[data-node="{ROOT_ID}"][aria-selected="true"]')
    save(page, run)
    local = read_object(scene)["entities"][0]["children"]
    require(local == {"panel": None, "beam": {"children": {"lamp~1": {"position": [0, 1.625, 0]}}}}, local)
    require(all((game.path / name).read_bytes() == data for name, data in original.items()), "Wrote to a prefab source")
    press(page, "asset:prefab:Gate")
    page.wait_for_selector("#modelView")
    page.wait_for_function("""() => {
       const canvas = document.querySelector('#modelView');
       return document.querySelector('#placeError').textContent ||
              canvas.getContext('2d').getImageData(480, 265, 1, 1).data[3] > 0;
    }""")
    require(not page.locator("#placeError").inner_text(), page.locator("#placeError").inner_text())
    require(GATE in page.locator("#modal").inner_text(), "Missing source hint")
    shot(page, reports / "catalog.png")
    page.locator("#placeName").fill("north")
    press(page, "atOrigin")
    page.wait_for_selector('[data-node="north/beam/lamp~1"]')
    state = inspect(run)
    require("north/beam/lamp~1" in state["runtime"]["entities"], "Runtime missed a new instance")
    command(page, run, "compose", {"copy": {"ids": ["north"], "step": [3, 0, 0]}})
    members = {id.removeprefix("west/") for id in first["runtime"]["entities"] if id.startswith("west/")}
    require(len(members) > 8, "The fixture should exercise a nested hierarchy")
    expected = len(first["runtime"]["entities"]) + 2 * (1 + len(members))
    require(len(inspect(run)["runtime"]["entities"]) == expected, "Copy duplicated children")
    command(page, run, "undo")
    command(page, run, "undo")
    command(page, run, "step", {"frames": 7})
    stats = run.op("lighting", {"query": "Gate"})["runtime"]
    if stats.get("shadowMethod") == "dxr":
        require(stats["clusters"]["method"] == "direct" and stats["lights"] == 2, stats)
    else:
        require(stats["clusters"]["method"] in ("texture", "compute") and stats["localLights"] == 2, stats)
    lamp = game.path / LAMP
    updated = read_object(lamp)
    updated["position"] = [0, 1.375, 0]
    write_json(lamp, updated)
    scan = run.op("resources.scan")
    require(scan["resetHistory"] == [game.game["scene"]], "Prefab change left stale history")
    command(page, run, "resources.reload", {"target": scan["target"], "replay": True, "resetHistory": True})
    now = inspect(run)
    require(
        now["ticks"] == 7 and now["runtime"]["entities"][CHILD]["position"] == [0, 1.625, 0], "Reload lost override"
    )
    require(now["runtime"]["entities"]["west/beam/lamp~1"]["position"] == [0, 1.375, 0], "Reload missed inheritance")
    command(page, run, "edit", {"path": INTENSITY, "value": 18})
    updated["light"]["intensity"] = 22
    write_json(lamp, updated)
    conflict = run.op("resources.scan")
    require(conflict["blocked"]["code"] == "source_conflict", conflict)
    require(inspect(run)["dirty"] and read_object(lamp) == updated, "Dirty reload touched a source")
    shot(page, reports / "inherited.png")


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
    print("Studio external prefab inspection, insertion, sparse edits, reloading and conflict protection passed")


if __name__ == "__main__":
    main()
