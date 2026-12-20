"""A real file drop, import confirmation and an identical placement through Studio op."""

import base64
from math import dist

from browser import cli, require, shot
from editing import command, inspect, point, press
from apps.studio.tests.environment import ROOT

ACTOR = ROOT / "templates/locomotion/assets/models/actor.glb"
TOWER = ROOT / "templates/thirdperson/assets/models/tower.glb"


def drop(page, selector="#scenePixels"):
    page.evaluate("""()=>{
        const input=document.createElement('input');
        input.type='file';input.hidden=input.multiple=true;
        input.id='test-drop-files';document.body.append(input);
    }""")
    page.set_input_files("#test-drop-files", [TOWER, ACTOR])
    return page.locator(selector).evaluate(
        """(el,[clientX,clientY])=>{
        const src=document.querySelector('#test-drop-files'),dataTransfer=new DataTransfer();
        for(const f of src.files)dataTransfer.items.add(f);
        src.remove();
        let e;
        for(const type of ['dragover','drop']){
            e=new DragEvent(type,{dataTransfer,bubbles:true,cancelable:true,clientX,clientY});
            el.dispatchEvent(e);
            if(!e.defaultPrevented)throw Error('File drop would navigate away from the project');
        }
        const r=el.getBoundingClientRect();
        return [(e.clientX-r.left)*el.width/r.width,(e.clientY-r.top)*el.height/r.height];
    }""",
        point(page, 460, 429),
    )


def exercise(page, run, game, reports):
    command(page, run, "view", {"camera": {}, "grid": False, "mode": "scene", "snap": False})
    before = inspect(run)
    path = game.path / before["editorScene"]
    raw = path.read_bytes()
    folder = game.path / "assets/码头"
    drop(page, "body")
    require(not page.is_visible("#modal"), "Missed drop opened the import dialog")
    drop(page)
    page.fill("#assetImportFolder", "assets/码头")
    page.click("#assetCancelImport")
    require(not folder.exists() and run.state()["stamp"] == before["stamp"], "Cancel created files")

    pixel = drop(page)
    page.select_option("#importPlace", "1")
    inputs = page.locator("[data-import-name]")
    inputs.nth(0).fill("actor.GLB")
    require(page.is_disabled("#assetApplyImport"), "Accepted two copies at the same path")
    inputs.nth(0).fill("tower.glb")
    page.fill("#assetImportFolder", "assets/atelier")
    page.click("#assetApplyImport")
    page.click("#assetRetry")
    require(page.input_value("#importPlace") == "1", "Conflict lost the chosen model")
    inputs.nth(1).fill("信使.glb")
    page.fill("#assetImportFolder", "assets/码头")
    page.click("#assetApplyImport")
    page.wait_for_selector('#modelView[aria-busy="false"]', timeout=45000)
    page.fill("#placeName", "newcomer")
    page.fill("#placeYaw", "30")
    page.select_option("#openingClip", "Idle_Loop")
    page.wait_for_function("()=>Number(document.querySelector('#openingTick').value)>5")
    page.click("#openingPlay")
    press(page, "placeModel")
    page.wait_for_function("()=>document.querySelector('#placeHint').textContent.includes('Enter 放在落点')")
    require(page.locator("[data-source]").count() == 2, "Missing the last import filter")
    page.mouse.move(*point(page, 850, 492))
    initial = page.inner_text("#statusInfo")
    for key in ["f", "f"]:
        page.keyboard.press(key)
    require(page.inner_text("#statusInfo") == initial, "F failed to restore original size")
    page.keyboard.press("f")
    page.wait_for_selector('#scenePixels[aria-busy="false"]')
    shot(page, reports / "import-anchor.png")
    require(not inspect(run)["dirty"], "Preview wrote a scene change")
    page.keyboard.press("Enter")
    page.wait_for_selector('[data-node="newcomer"].selected')
    placed = inspect(run)
    require(len(placed["changes"]) == 1, "Placement is not one undoable action")
    actor = placed["document"]["values"]["entities"]["newcomer"]
    require(actor["mesh"]["animation"] == "Idle_Loop", actor)
    command(page, run, "undo")
    clean = inspect(run)
    require(not clean["dirty"] and path.read_bytes() == raw, "Undo did not restore the scene")
    for source, name in [(ACTOR, "信使.glb"), (TOWER, "tower.glb")]:
        require(source.read_bytes() == (folder / name).read_bytes(), "An imported copy was changed or removed")

    args = dict(source="assets/码头/信使.glb", point=pixel, fit=0.32, heading=30, motion={"animation": "Idle_Loop"})
    preview = run.op("placeInView", {**args, "image": True})
    result = preview["result"]
    require(
        preview["revision"] == clean["revision"] and result["png"].startswith("data:image/png;base64,"), "Bad image"
    )
    suggestion = result["add"][0]
    require(dist(actor["position"], suggestion["position"]) < 1e-5, (actor, suggestion))
    require(dist(actor["scale"], suggestion["scale"]) < 1e-5, (actor, suggestion))
    projection = result["projection"]
    require(projection["visible"] and abs(max(projection["width"], projection["height"]) - 0.32) < 1e-4, projection)
    for extra, code in (
        ({"ratio": 1}, "invalid_placement"),
        ({"point": [1280, 0]}, "invalid_placement"),
        ({"ticks": clean["ticks"] + 1}, "wrong_tick"),
        ({"motion": {"animation": "?"}}, "missing_clip"),
    ):
        error = run.op("placeInView", {**args, **extra}, code=1)["error"]
        require(error["code"] == code, (extra, error))
    require(run.state()["revision"] == clean["revision"], "Placement query changed the revision")

    tower = dict(source="assets/码头/tower.glb", point=[780, 530], fit=0.32, id="fittedTower")
    preview = run.op("placeInView", {**tower, "view": "game"})["result"]
    require(preview["ratio"] < 1 and preview["projection"]["visible"], preview)
    group = {"view": "game", "image": True, "items": [{**args, "point": tower["point"]}, tower]}
    batch = run.op("placeInView", group)["result"]
    one, two = batch["items"]
    require(one["hit"] == two["hit"] and one["target"] == two["target"], "First preview masked the second pick")
    require(two["target"] == preview["target"] and batch["add"][1] == preview["add"][0], "Batch altered the proposal")
    require(batch["png"] != result["png"], "Missing group image")
    duplicate = run.op("placeInView", {"items": [tower, tower]}, code=1)["error"]
    require(duplicate["code"] == "duplicate_id" and "items[1]" in duplicate["message"], duplicate)
    require(run.state()["revision"] == clean["revision"], "Batch trial edited the scene")
    command(page, run, "compose", {"add": batch["add"]})
    row = inspect(run)["document"]["values"]["entities"]["fittedTower"]
    require(dist(row["position"], preview["add"][0]["position"]) < 1e-5, row)
    expected, actual = reports / "trial-group.png", reports / "committed-group.png"
    expected.write_bytes(base64.b64decode(batch["png"].split(",")[-1], validate=True))
    run.cli("capture", "--view", "game", "--out", actual)
    measured = cli("compare", expected, actual, "--mean-rgb", 0.1)
    require(measured["meanRGB"] < 0.1, measured)
    # Immediately grab the next model. A costly remount may still be in
    # flight at this point, before the new scene pixels reach the browser.
    command(page, run, "undo")
    source = page.locator('[data-source="assets/码头/tower.glb"]')
    source.hover()
    page.mouse.down()
    page.mouse.move(*point(page, *tower["point"]), steps=8)
    page.wait_for_selector("#placeHint")
    page.keyboard.press("f")
    page.wait_for_function("()=>document.querySelector('#placeHint').textContent.includes('恢复大小')")
    page.keyboard.press("Escape")
    page.mouse.up()
    require(not inspect(run)["dirty"] and path.read_bytes() == raw, "Esc committed the pending drag")
