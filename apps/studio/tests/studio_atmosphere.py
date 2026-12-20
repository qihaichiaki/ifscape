"""Check the same sky, sunlight and sparse overrides in the trial and the Agent APIs."""

import numpy as np

from browser import require, shot, write_json
from editing import command, inspect, press
from studio_reflections import pixels


def exercise(page, run, game, reports):
    start = inspect(run)
    scene = game.path / start["editorScene"]
    raw = scene.read_bytes()
    first = run.op("lighting")
    require(first["runtime"]["atmosphere"] == {"enabled": False}, "Unexpected sky at start")
    camera = dict(eye=[0, 8, 6], target=[0, 8.5, -3], up=[0, 1, 0], fov=62, ortho=False)
    command(page, run, "view", dict(camera=camera, mode="scene", clearFog=False))
    atmosphere = dict(scale=28, skyLight=2)
    env = dict(atmosphere=atmosphere, sun="#ffffff", intensity=9)
    args = dict(view="scene", environment=env, ticks=start["ticks"])
    pair = run.op("lighting.compare", {**args, "image": "pair"})
    require(pair["kind"] == "atmosphere" and pair["before"] == {"enabled": False}, pair["before"])
    air = pair["after"]
    require(air["enabled"] and abs(air["altitudeKm"] - 0.224) < 1e-5 and air["bytes"] > 0, air)
    require(pair["difference"]["pixels"] > 0, pair["difference"])
    reference, changed = np.hsplit(pixels(pair["png"]), 2)
    sample = run.op("lighting.sample", {**args, "image": True})["result"]
    require(
        sample["changes"] == pair["changes"] and np.array_equal(changed, pixels(sample["png"])), "Different Agent sky"
    )
    for invalid in (True, {"unknown": 1}, {"scale": 0}, {"mie": 80}, {"multipleScattering": False}):
        err = run.op("lighting.sample", dict(environment=dict(atmosphere=invalid)), code=1)["error"]
        require(err["code"] == "invalid_field", err)

    def ready():
        page.wait_for_selector('#lightFrame[aria-busy="false"]')
        require(not page.is_visible(".lighting-notice.error"), page.inner_text(".lighting-notice"))

    def canvas(which):
        return pixels(page.locator("#light" + which).evaluate("c=>c.toDataURL('image/png')"))

    press(page, "lighting")
    page.click('[data-light-tab="sun"]')
    page.click('[data-sky="physical"]')
    page.click("#skyWhite")
    page.click("#skyAir")
    page.fill('[data-light="scale"]', "28")
    page.fill('[data-light="skyLight"]', "2")
    if page.get_attribute("#lightSplit", "aria-pressed") != "true":
        page.click("#lightSplit")
    ready()
    require("0.224 km" in page.inner_text("#skyReport"), "Different optical altitude")
    require(np.array_equal(reference, canvas("Before")), "Different baseline")
    require(np.array_equal(changed, canvas("After")), "Different trial sky")
    page.click('[data-sky="manual"]')
    page.click('[data-sky="physical"]')
    ready()
    require(np.array_equal(changed, canvas("After")), "Toggling lost pending atmosphere")
    page.fill('[data-light="mie"]', "65")
    page.wait_for_selector(".lighting-notice.error")
    require(page.is_disabled("#lightApply"), "Out-of-range scattering was accepted")
    page.fill('[data-light="mie"]', "1")
    ready()
    page.click('[data-elevation="2"]')
    ready()
    require(
        "太阳 2°" in page.inner_text("#skyReport") and not np.array_equal(changed, canvas("After")),
        "Sky did not respond",
    )
    shot(page, reports / "atmosphere.png")
    page.click("#lightApply")
    page.wait_for_selector("#modal", state="hidden")
    current = inspect(run)
    require(current["dirty"] and current["content"] != start["content"], "Missing draft")
    updated = run.op("lighting")
    require(updated["environment"]["atmosphere"] == atmosphere, updated["environment"]["atmosphere"])
    require(abs(updated["runtime"]["atmosphere"]["sunElevation"] - 2) < 0.001, updated["runtime"]["atmosphere"])
    sparse = dict(environment=dict(atmosphere=dict(mie=3)), view="scene")
    change = dict(path="/environment/atmosphere", value=dict(**atmosphere, mie=3))
    partial = run.op("lighting.compare", sparse)
    require(
        partial["changes"] == [change] and run.op("lighting.sample", sparse)["result"]["changes"] == [change],
        "Lost coefficients",
    )
    command(page, run, "undo")
    command(page, run, "view", start["view"])
    require(
        inspect(run)["content"] == start["content"] and raw == scene.read_bytes(),
        "Trial changed a source or undo history",
    )
    write_json(reports / "atmosphere.json", {key: value for key, value in pair.items() if key != "png"})
