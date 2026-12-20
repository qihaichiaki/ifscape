"""Author, inspect and mount a terrain in the Windows Studio player."""

import argparse
from pathlib import Path

from browser import browser, page_for, require, server, shot
from editing import inspect, press
from fixtures import build_player
from apps.studio.tests.terrain_fixture import fixture, MAIN, RECIPE, SMALL
from toolchain.projects.project import read_object


def exercise(page, run, game, reports):
    root = game.path
    keep = {file: (root / file).read_bytes() for file in (MAIN, RECIPE, SMALL, "game.json")}
    first = inspect(run)

    def ready():
        page.wait_for_selector("#terrainCreate:enabled")
        page.wait_for_selector("#terrainSample .terrain-legend")

    press(page, "asset:" + SMALL)
    press(page, "terrain:" + SMALL)
    ready()
    require("8 位" in page.locator("#terrainInfo").inner_text(), "Did not open 8-bit PNG")
    page.locator('[data-terrain-tab="1"]').click()
    page.locator("#terrainAdd").click()
    page.locator('[data-field="layers.1.name"]').fill("山岩")
    page.locator('[data-field="layers.1.slope.0"]').fill("32")
    page.locator("#terrainPlan").click()
    ready()
    require("山岩" in page.locator("#terrainInfo").inner_text(), "No new layer")
    press(page, "dismiss")
    require(
        first["revision"] == inspect(run)["revision"] and not (root / "assets/terrain").exists(),
        "Cancelled preview wrote files",
    )

    press(page, "terrain")
    ready()
    require(page.locator("#terrainSource").input_value() == RECIPE, "Expected named recipe")
    require("16 位" in page.locator("#terrainInfo").inner_text(), "Wrong raster source")
    require("4 × 2" in page.locator("#terrainInfo").inner_text(), "Expected eight terrain tiles")
    box = page.locator("#terrainCanvas").bounding_box()
    page.mouse.click(box["x"] + box["width"] * 0.35, box["y"] + box["height"] * 0.4)
    page.wait_for_function("document.querySelector('#terrainSample').textContent.includes('X -')")
    page.locator('[data-terrain-tab="1"]').click()
    page.locator("#terrainLayer").select_option("1")
    page.locator('[data-field="layers.1.slope.0"]').fill("45")
    require(page.locator("#terrainCreate").is_disabled(), "Accepted outdated trial")
    mask = page.locator('[data-field="layers.1.mask"]')
    mask.fill("岩层.png")
    page.locator("#terrainPlan").click()
    page.wait_for_selector("#terrainStatus.error")
    require("单通道" in page.locator("#terrainStatus").inner_text(), "Missing invalid mask guidance")
    require(page.locator("#terrainCreate").is_disabled(), "Invalid image left create enabled")
    mask.fill("")
    target = page.locator("#terrainRecipe").input_value()
    require(target != RECIPE and target.startswith("art/青峡/"), "Expected a new recipe beside source")
    page.locator('[data-terrain-tab="2"]').click()
    page.locator('[data-field="lod.distance"]').fill("75")
    page.locator("#terrainInherit").check()
    page.locator("#terrainPlan").click()
    ready()
    shot(page, reports / "terrain.png")
    page.locator("#terrainCreate").click()
    page.wait_for_selector("#modal", state="hidden")
    page.wait_for_selector('.node[data-node="terrain_0_0"]')
    current = inspect(run)
    require(current["editorScene"] == "scenes/青峡/main.json" and current["entryScene"] == MAIN, "Wrong open scene")
    require("marker" in current["runtime"]["entities"] and not current["dirty"], "Base entity missing")
    require(not current["previewError"], current["previewError"])
    baked = read_object(root / target)
    require(baked["lod"]["distance"] == 75 and baked["layers"][1]["slope"] == [45, 90, 7], baked)
    require(all((root / k).read_bytes() == v for k, v in keep.items()), "Prior source modified")
    shot(page, reports / "terrain-world.png")
    hit = run.op("pick", {"point": [512, 290]})["result"]
    require(hit["id"].startswith("terrain_") and hit["surface"]["material"] == "terrain", hit)
    x, y, z = hit["surface"]["world"]
    measured = run.op("terrain.plan", dict(recipe=target, samples=[[x, z]]))
    sample = measured["samples"][0]
    require(abs(sample["position"][1] - y) <= baked["lod"]["error"] + 0.002, (sample, hit))
    press(page, "terrain")
    ready()
    require(page.locator("#terrainSource").input_value() == target, "Did not reopen the latest recipe")
    require(page.locator("#terrainOut").input_value() != "scenes/青峡", "Reused output directory")
    page.locator('[data-terrain-tab="3"]').click()
    require("岩层.png" in page.locator("#terrainJSON").input_value(), "Lost unedited texture")
    page.locator("#terrainJSON").fill("{")
    require(page.locator("#terrainPlan").is_disabled(), "Malformed JSON accepted")
    press(page, "dismiss")


def main():
    options = argparse.ArgumentParser(description=__doc__)
    options.add_argument("--work", type=Path, required=True)
    options.add_argument("--reports", type=Path, required=True)
    options.add_argument("--jobs", type=int, default=2)
    args = options.parse_args()
    args.work.mkdir(parents=True)
    args.reports.mkdir(parents=True)
    game = fixture(args.work)
    home = args.work / "home"
    home.mkdir()
    binary = build_player(game, args.work, "windows", jobs=args.jobs)
    with server(game.path, home, use_build=True, build_dir=binary, target="windows") as run, browser() as web:
        page, errors = page_for(web, run)
        try:
            exercise(page, run, game, args.reports)
        except Exception:
            shot(page, args.reports / "failure.png")
            print(errors)
            raise
        require(not errors, errors)
        page.close()
    print("Studio heightfield editing, click sampling and non-destructive creation passed")


if __name__ == "__main__":
    main()
