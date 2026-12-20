"""Author, inspect and mount a terrain in the Windows Studio player."""

import argparse
import json
from pathlib import Path

from browser import browser, page_for, require, server, shot
from editing import command, drag, inspect, point, press, save
from fixtures import build_player, require_placements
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
    recipe = forest(page, run, game, reports, target)
    sculpt(page, run, game, reports)
    replant(page, run, reports, recipe)
    partition_brush(page, run, root, reports)
    require(all((root / k).read_bytes() == v for k, v in keep.items()), "Terrain brush touched source data")


def partition_brush(page, run, root, reports):
    if inspect(run)["editorScene"] != MAIN:
        command(page, run, "scene.open", {"scene": MAIN})
    press(page, "terrain")
    page.wait_for_selector("#terrainCreate:enabled")
    if page.locator("#terrainSource").input_value() != RECIPE:
        page.locator("#terrainSource").fill(RECIPE)
        page.locator("#terrainSource").press("Enter")
        page.wait_for_selector("#terrainCreate:enabled")
    page.locator('[data-terrain-tab="3"]').click()
    form = page.locator("#terrainJSON")
    value = json.loads(form.input_value())
    value["partition"] = {"loadDistance": 1}
    form.fill(json.dumps(value, ensure_ascii=False))
    page.locator('[data-terrain-tab="2"]').click()
    page.locator("#terrainInherit").check()
    page.locator("#terrainOut").fill("scenes/archipelago")
    page.locator("#terrainPlan").click()
    page.locator("#terrainCreate:enabled").click()
    page.wait_for_function("document.body.innerText.includes('scenes/archipelago/main.json')", timeout=30000)
    initial = inspect(run)
    folder = root / "scenes/archipelago"
    keep = {p: p.read_bytes() for p in folder.glob("*.json")}
    require(len(keep) == 9 and initial["editorScene"] == "scenes/archipelago/main.json", initial["editorScene"])
    command(page, run, "select", {"id": "marker"})
    press(page, "scatter")
    ready = '#brushView[data-ready="true"]'
    page.wait_for_selector(ready)
    require("跨分区" in page.locator("#brushTiles").inner_text(), "No partition surfaces")
    page.locator("#brushPick").click()
    page.wait_for_selector(ready)
    page.mouse.click(*point(page, 896, 405, "#brushView"))
    page.wait_for_function("document.querySelector('#brushPick').getAttribute('aria-pressed')==='false'")
    page.wait_for_selector(ready)
    drag(page, point(page, 220, 260, "#brushView"), point(page, 1080, 434, "#brushView"))
    page.wait_for_selector('[data-action="applyBrush"]:enabled')
    source = json.loads(page.locator("#brushRecipe").input_value())
    plan = run.op("plan", source)
    surface = plan["pattern"]["surface"]
    require(surface["partitioned"] and surface["loaded"] > 1 and surface["target"].endswith("/surface"), surface)
    page.locator('[data-brush-view="angle"]').click()
    page.wait_for_selector(ready)
    shot(page, reports / "terrain-partition.png")
    page.locator('[data-brush-view="top"]').click()
    page.wait_for_selector(ready)
    require(json.loads(page.locator("#brushRecipe").input_value()) == source, "Lost host brush")
    press(page, "applyBrush")
    page.wait_for_selector("#modal", state="hidden")
    require(inspect(run)["changes"], "No host draft")
    command(page, run, "undo")
    require(
        inspect(run)["content"] == initial["content"] and all(p.read_bytes() == v for p, v in keep.items()),
        "Brush modified partition sources or survived undo",
    )


def sculpt(page, run, game, reports):
    command(page, run, "select", {"id": ""})
    current = inspect(run)
    root = game.path
    source = root / current["editorScene"]
    original = source.read_bytes()
    ready = '#sculptView[data-ready="true"]'

    def count(n):
        page.wait_for_selector(ready + f'[data-count="{n}"]')

    def near_center():
        page.locator(ready).hover()
        page.wait_for_function("document.querySelector('#sculptInspect').textContent.includes('X ')")

    press(page, "sculpt")
    count(0)
    near_center()
    shot(page, reports / "terrain-cursor.png")
    page.locator("#sculptView").click()
    count(1)
    page.keyboard.press("Control+z")
    count(0)
    require(page.locator("#sculptSave").is_disabled(), "Undo still offered to save an empty revision")
    page.keyboard.press("Control+y")
    count(1)
    shared = run.op("terrain.strokes")
    points = shared["plan"]["strokes"][0]["points"]
    rows = [
        dict(tool="paint", layer=shared["layers"][-1], radius=3, points=points),
        dict(tool="raise", amount=0.75, radius=4, points=points),
    ]
    run.op("terrain.propose", dict(basis=shared["basis"], append=rows, label="山脊 · 试抬高 0.75 米"))
    page.wait_for_selector("#sculptShare.offer")

    def pixels():
        return page.locator("#sculptView").evaluate("c=>c.toDataURL()")

    prior = pixels()
    page.locator("#sculptShare").click()
    page.wait_for_selector("#sculptCompare:visible:enabled")
    require(
        prior != pixels() and run.op("terrain.strokes")["plan"] == shared["plan"],
        "Preview should only affect the displayed frame",
    )
    shot(page, reports / "terrain-proposal.png")
    page.locator("#sculptCompare").click()
    require(prior == pixels(), "Comparison did not restore the current frame")
    page.locator("#sculptAccept").click()
    count(3)
    require(run.op("terrain.strokes")["plan"]["strokes"] == shared["plan"]["strokes"] + rows, "Wrong proposal applied")
    page.keyboard.press("Control+z")
    count(1)
    require(run.op("terrain.strokes")["plan"] == shared["plan"], "Undo should reverse the whole proposal")
    page.locator("#sculptShare").click()
    marker = dict(tool="lower", amount=1.1, points=[[8, 15]], radius=4)
    page.locator("#sculptStrokes").fill(json.dumps([*shared["plan"]["strokes"], marker]))
    page.locator("#sculptAccept").click()
    count(2)
    page.locator("#sculptGround").click()
    page.locator("#sculptList label", has_text="marker").hover()
    page.locator("#sculptNear").click()
    shot(page, reports / "terrain-props.png")
    page.locator("#sculptFollow").click()
    count(2)
    require(run.op("terrain.strokes")["plan"].get("follow") == ["marker"], "Lost terrain attachment")
    page.keyboard.press("Control+z")
    count(2)
    require("follow" not in run.op("terrain.strokes")["plan"], "Undo retained the attachment")
    press(page, "dismiss")
    require(
        inspect(run)["content"] == current["content"] and source.read_bytes() == original,
        "Dismissed brush changed the scene",
    )
    press(page, "sculpt")
    count(0)
    page.locator("#sculptTop").click()
    count(0)
    page.locator('[data-sculpt="flatten"]').click()
    page.locator("#sculptHeight").fill("2.75")
    page.locator("#sculptRadius").fill("5")
    page.locator("#sculptHardness").fill("55")
    a, b = point(page, 629, 270, "#sculptView"), point(page, 658, 427, "#sculptView")
    drag(page, a, b)
    count(1)
    require("4 / 8" in page.locator("#sculptGrid").inner_text(), "Stroke missed tile borders")
    page.locator('[data-sculpt="smooth"]').click()
    page.locator("#sculptStrength").fill("40")
    page.locator("#sculptRadius").fill("6")
    drag(page, a, b)
    count(2)
    page.locator('[data-layer="0"]').click()
    page.locator("#sculptRadius").fill("3")
    page.locator("#sculptStrength").fill("100")
    drag(page, a, b)
    count(3)
    near_center()
    require("100%" in page.locator('[data-layer="0"]').inner_text(), "Hand paint did not take precedence")
    shot(page, reports / "terrain-painted.png")
    page.locator("#sculptCurrent").click()
    count(3)
    page.locator("#sculptBefore").click()
    count(3)
    require(page.locator("#sculptSave").is_disabled(), "Accepted the original comparison frame")
    shot(page, reports / "terrain-before.png")
    page.locator("#sculptBefore").click()
    count(3)
    shot(page, reports / "terrain-crossing.png")
    page.locator("#sculptOut").fill(current["editorScene"].rsplit("/", 1)[0])
    page.locator("#sculptSave").click()
    page.wait_for_selector("#sculptStatus.error")
    page.locator("#sculptOut").fill("scenes/crossing")
    page.locator("#sculptSave").click()
    page.wait_for_selector("#modal", state="hidden", timeout=30000)
    page.wait_for_function("document.querySelector('#busy').hidden")
    page.wait_for_function("document.body.innerText.includes('scenes/crossing/main.json')", timeout=30000)
    after = inspect(run)
    require(
        after["editorScene"] == "scenes/crossing/main.json" and after["entryScene"] == current["entryScene"],
        "Wrong scene",
    )
    require(not after["previewError"] and not after["dirty"], after.get("previewError"))
    require(source.read_bytes() == original and "marker" in after["runtime"]["entities"], "Lost original contents")
    check = run.op("terrain.sculpt", dict(samples=[[0, 0]]))
    sample = check["samples"][0]
    require(check["indexed"] and check["recipe"] == "art/terrain/crossing/terrain.json", check)
    replay = read_object(root / "art/terrain/crossing/strokes.json")
    require(replay["scene"] == current["editorScene"] and len(replay["strokes"]) == 3, replay)
    require(abs(sample["position"][1] - 2.75) < 0.01 and sample["layers"][0] > 0.99, sample)
    view = run.op("terrain.view", dict(point=[512, 288]))
    require(view.get("hit") and view["id"].startswith("terrain_"), view)
    press(page, "sculpt")
    count(0)
    press(page, "dismiss")


def forest(page, run, game, reports, recipe):
    current = inspect(run)
    file = game.path / current["editorScene"]
    before = file.read_bytes()
    command(page, run, "select", {"id": "marker"})
    press(page, "scatter")
    canvas = '#brushView[data-ready="true"]'
    page.wait_for_selector(canvas)
    require(page.locator("#brushSurface").input_value() == "terrain", "Missing cross-tile surface")
    page.locator("#brushLayer").select_option("草坡")
    page.locator("#brushRadius").fill("12")
    page.locator("#brushSpacing").fill("1.8")
    page.locator("#brushCount").fill("240")
    page.locator("#brushScaleMax").fill("1.35")
    page.wait_for_function("document.querySelector('#brushRecipe').value.includes('240')")
    page.wait_for_selector(canvas)
    drag(page, point(page, 220, 260, "#brushView"), point(page, 1080, 434, "#brushView"))
    page.wait_for_selector('[data-action="applyBrush"]:enabled')
    source = json.loads(page.locator("#brushRecipe").input_value())["copy"]
    result = run.op("plan", {"copy": source, "instances": {}})
    info = result["pattern"]["surface"]
    require(info["tiles"] == info["loaded"] == 8 and info["layer"] == "草坡", info)
    require(len(result["sites"]) == 240 and result["pattern"]["rejected"]["layer"] > 0, result["pattern"])
    tiles = set()
    for start in (0, 128):
        points = result["sites"][start : start + 128]
        expected = run.op("terrain.plan", {"recipe": recipe, "samples": [[x, z] for x, _, z in points]})
        for site, sample in zip(points, expected["samples"], strict=True):
            tiles.add(tuple(sample["tile"]))
            require(abs(sample["position"][1] - site[1]) < 1e-5 and sample["layers"][0] >= 0.5, (site, sample))
    require(len(tiles) >= 6, "Stroke lost its extent across tiles")
    shot(page, reports / "paint.png")
    page.locator('[data-brush-view="angle"]').click()
    page.wait_for_selector(canvas)
    page.locator("#brushMarks").click()
    shot(page, reports / "orchard.png")

    def luminance():
        page.wait_for_selector(canvas)
        return page.locator(canvas).evaluate("""el=>{
          const pixels=el.getContext('2d').getImageData(0,0,el.width,el.height).data;
          let sum=0;
          for(let i=0;i<pixels.length;i+=4)sum+=pixels[i]+pixels[i+1]+pixels[i+2];
          return sum/(3*el.width*el.height);
        }""")

    clear = luminance()
    fog = page.locator("#brushFog")
    fog.click()
    require(abs(luminance() - clear) > 5, "The distant islands should fade into the fixture's ochre fog")
    shot(page, reports / "orchard-fog.png")
    fog.click()
    require(abs(luminance() - clear) < 1, "Disabling fog changed the layout camera")
    page.click('[data-brush-view="current"]')
    page.wait_for_selector(canvas)
    require(fog.is_disabled() and fog.get_attribute("aria-pressed") == "true", "Overrode the scene camera")
    require(json.loads(page.locator("#brushRecipe").input_value())["copy"] == source, "View controls rewrote brush")
    page.locator("#brushBake").click()
    page.wait_for_function("document.querySelector('#brushBake').textContent.includes('确认烘焙')")
    page.locator("#brushBake").click()
    page.wait_for_selector("#modal", state="hidden", timeout=40000)
    planted = inspect(run)
    key = planted["selection"]
    require(key == result["instanceDraft"]["id"] and not planted["previewError"], key)
    require_placements(planted, 240)
    require(len(planted["changes"]) == 1 and file.read_bytes() == before, "Bypassed scene save")
    press(page, "redrawBrush")
    page.wait_for_selector("#brushBake:enabled")
    restored = json.loads(page.locator("#brushRecipe").input_value())["copy"]
    require(restored == source, "Redraw dropped layer or stroke")
    page.locator("#brushInvert").check()
    page.wait_for_function("document.querySelector('#brushRecipe').value.includes('\"invertLayer\":true')")
    page.locator("#brushTiles").select_option("one")
    page.wait_for_function("document.querySelector('#brushRecipe').value.includes('\"targets\"')")
    press(page, "dismiss")
    command(page, run, "select", {"id": ""})
    page.wait_for_selector("#scenePixels")
    shot(page, reports / "planted.png")
    command(page, run, "undo")
    require(
        inspect(run)["content"] == current["content"] and file.read_bytes() == before, "Brush did not undo in one step"
    )
    command(page, run, "select", {"id": "marker"})
    page.keyboard.press("Control+Shift+d")
    apply = '[data-action="applyArray"]:enabled'
    page.wait_for_selector(apply)
    fog = page.locator("#arrayFog")
    require(fog.is_enabled() and fog.get_attribute("aria-pressed") == "false", "Full layout obscured by fog")
    page.click('[data-array-view="current"]')
    page.wait_for_selector(apply)
    require(fog.is_disabled() and fog.get_attribute("aria-pressed") == "true", "Lost scene atmosphere")
    page.click('[data-array-view="top"]')
    page.wait_for_selector(apply)
    require(fog.is_enabled() and fog.get_attribute("aria-pressed") == "false", "Layout fog state changed")
    fog.click()
    page.wait_for_selector(apply)
    require(fog.get_attribute("aria-pressed") == "true", "Failed to toggle array fog")
    press(page, "dismiss")
    require(inspect(run)["content"] == current["content"] and file.read_bytes() == before, "Changed scene atmosphere")
    return source


def replant(page, run, reports, recipe):
    args = dict(copy=recipe, instances={})
    plan = run.op("plan", args)["instanceDraft"]
    command(page, run, "instances.bake", dict(**args, ticket=plan["ticket"]))
    save(page, run)
    command(page, run, "select", {"id": ""})
    press(page, "sculpt")
    ready = '#sculptView[data-ready="true"]'
    page.wait_for_selector(ready)
    page.locator("#sculptShare").click()
    row = dict(tool="raise", amount=2.1, radius=9, points=[[-26, -7], [17, -9]])
    page.locator("#sculptStrokes").fill(json.dumps([row]))
    page.locator("#sculptAccept").click()
    page.wait_for_selector(ready + '[data-count="1"]')
    page.locator("#sculptGround").click()
    page.locator("#sculptGroves input").check()
    page.locator("#sculptFollow").click()
    page.wait_for_selector(ready)
    draft = run.op("terrain.strokes")
    item = draft["groves"]["items"][0]
    require(item["sha256"] != plan["sha256"] and item["placed"] > 0, item)
    shot(page, reports / "terrain-replanted.png")
    page.locator("#sculptOut").fill("scenes/forest")
    page.locator("#sculptSave").click()
    page.wait_for_selector("#modal", state="hidden", timeout=30000)
    page.wait_for_function("document.body.innerText.includes('scenes/forest/main.json')", timeout=30000)
    current = inspect(run)
    require(not current["previewError"], current["previewError"])
    require_placements(current, item["placed"])
    group = run.op("instances.read", {"id": plan["id"]})
    require(group["file"] != plan["file"] and group["copy"] == recipe, "Derived scene lost the brush recipe")
    rebuilt = run.op("plan", dict(copy=group["copy"], instances=group["instances"]))["instanceDraft"]
    require(rebuilt["sha256"] == item["sha256"], "Serialized tile projection differs from preview")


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
