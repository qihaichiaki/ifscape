"""Start a placed actor in the same pose reviewed under studio lighting."""

from browser import require, shot
from editing import command, inspect, press, point

MODEL = "assets/atelier/actor.glb"


def exercise(page, run, reports):
    command(page, run, "view", {"camera": {}, "mode": "scene", "grid": False})
    original = inspect(run)
    press(page, "filter:cube")
    page.fill("#assetSearch", "atelier actor.glb")
    page.locator(f'[data-source="{MODEL}"]').click()
    view = page.locator('#modelView[aria-busy="false"]')
    view.wait_for()
    before = view.evaluate("c=>c.toDataURL()")
    page.fill("#placeName", "watch")
    page.fill("#placeYaw", "178")
    page.select_option("#openingClip", "Walk_Loop")
    page.wait_for_function("()=>Number(document.querySelector('#openingTick').value)>5")
    page.click("#openingPlay")
    view.wait_for()
    page.locator("#openingTick").evaluate("e=>{e.value=20;e.dispatchEvent(new Event('input'));}")
    view.wait_for()
    require("开局 0 s" in page.inner_text("#openingStart"), "Scrubbing changed the opening")
    selected = view.evaluate("c=>c.toDataURL()")
    require(before != selected, "The selected clip did not move the actor")
    shot(page, reports / "choose-action.png")
    page.click("#openingUse")
    view.wait_for()
    require(selected == view.evaluate("c=>c.toDataURL()"), "Captured pose differs from the rendered frame")
    page.select_option("#openingRate", "0.75")
    page.uncheck("#openingLoop")
    view.wait_for()
    press(page, "assetMotion")
    page.wait_for_selector('#lightFrame[aria-busy="false"]')
    require(page.input_value('[data-motion="animation"]') == "Walk_Loop", "Lost the chosen clip")
    page.select_option('[data-motion="blendAnimation"]', "Jog")
    page.fill('[data-motion="blendWeight"]', "0.24")
    page.wait_for_selector('#lightFrame[aria-busy="false"]')
    page.click("#returnMotion")
    view.wait_for()
    require(page.input_value("#placeName") == "watch" and page.input_value("#placeYaw") == "178", "Lost place options")
    require(page.input_value("#openingRate") == "0.75" and not page.is_checked("#openingLoop"), "Lost playback mode")
    require("Jog" in page.inner_text("#openingHelp"), "Lost blended clip")
    shot(page, reports / "blended-entry.png")
    press(page, "placeModel")
    page.wait_for_selector("#placeHint")
    page.mouse.move(*point(page, 460, 429))
    page.wait_for_function("()=>document.querySelector('#statusInfo').textContent.includes('落在 ')")
    page.wait_for_selector('#scenePixels[aria-busy="false"]')
    shot(page, reports / "posed-ghost.png")
    before = inspect(run)
    require(
        before["content"] == original["content"] and before["ticks"] == original["ticks"], "Preview advanced gameplay"
    )
    page.mouse.click(*point(page, 460, 429))
    page.wait_for_selector('[data-node="watch"].selected')
    placed = inspect(run)
    require(len(placed["changes"]) == 1, "Action and actor must be a single change")
    shot(page, reports / "posed-actor.png")
    pose = run.op("motion", {"id": "watch"})["result"]["pose"]
    expected = run.op("motion", {"model": MODEL, "settings": {"animation": "Walk_Loop"}, "tick": 20})["result"]["pose"]
    require(pose["time"] == expected["time"] and pose["animation"] == expected["animation"], pose)
    require(pose["blendAnimation"] == "Jog" and abs(pose["blendWeight"] - 0.24) < 1e-5, pose)
    require(not pose["loop"] and pose["speed"] == 0.75, pose)
    command(page, run, "undo")
    require(inspect(run)["content"] == original["content"], "Did not restore the initial draft")
