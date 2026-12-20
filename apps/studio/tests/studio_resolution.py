"""Read native resolution, compare identical pixels and apply a single scene edit."""

import numpy as np

from browser import require, shot, write_json
from editing import command, inspect, press
from studio_reflections import pixels


def exercise(page, run, game, reports):
    start = inspect(run)
    scene = game.path / start["editorScene"]
    raw = scene.read_bytes()
    w, h = (game.game[key] for key in ("width", "height"))
    full, small = [w, h], [w * 3 // 4, h * 3 // 4]
    change = dict(path="/environment/renderScale", value=0.75)
    first = run.op("lighting")
    require(first["environment"]["renderScale"] == 1, first["environment"])

    def check(temporal, size):
        require(temporal["inputSize"] == size and temporal["outputSize"] == full, temporal)
        require(temporal["upscaling"] == (size != full), temporal)

    def sample(scale, size):
        env = dict(renderScale=scale)
        result = run.op("lighting.sample", dict(ticks=start["ticks"], environment=env, image=True))["result"]
        check(result["lighting"]["temporal"], size)
        require(result["changes"] == ([] if scale == 1 else [change]), result["changes"])
        pixels_rgb = pixels(result["png"])
        require(pixels_rgb.shape == (h, w, 3), pixels_rgb.shape)
        return pixels_rgb

    for key, value in (
        ("renderScale", False),
        ("renderScale", 0.49),
        ("renderScale", 1.01),
        ("temporalAA", 1),
        ("temporalSharpness", 1.1),
    ):
        error = run.op("lighting.sample", {"environment": {key: value}}, code=1)["error"]
        require(error["code"] == "invalid_field", error)
    check(first["runtime"]["temporal"], full)
    reference, trial = sample(1, full), sample(0.75, small)
    changed = int(np.any(np.abs(reference.astype(int) - trial) > 2, axis=2).sum())
    require(changed > 0 and start["content"] == inspect(run)["content"], changed)

    def ready():
        page.wait_for_selector('#lightFrame[aria-busy="false"]')
        require(not page.is_visible(".lighting-notice.error"), page.inner_text(".lighting-notice"))

    def canvas(name):
        return pixels(page.locator("#" + name).evaluate("c=>c.toDataURL('image/png')"))

    def detail(u, v):
        box = page.locator("#lightFrame").bounding_box()
        page.keyboard.down("Control")
        page.mouse.click(box["x"] + u * box["width"], box["y"] + v * box["height"])
        page.keyboard.up("Control")
        point = page.inner_text("#scalePixel")
        x, y = map(int, point.strip("[]").split(","))
        require(abs(x - u * w) < 3 and abs(y - v * h) < 3, (point, u, v))
        for side, expected in (("Before", reference), ("After", trial)):
            name = "scale" + side
            crop = canvas(name)
            dh, dw, _ = crop.shape
            left = max(0, min(x - dw // 2, w - dw))
            top = max(0, min(y - dh // 2, h - dh))
            require(np.array_equal(crop, expected[top : top + dh, left : left + dw]), (name, point, crop.shape))
            ratio = page.locator("#" + name).evaluate("c=>[c.width / c.getBoundingClientRect().width,devicePixelRatio]")
            require(abs(ratio[0] - ratio[1]) < 0.01, ratio)
        return {"point": [x, y], "size": [dw, dh], "dpr": ratio[1]}

    press(page, "lighting")
    page.select_option("#lightSource", "game")
    page.click('[data-light-tab="grade"]')
    ready()
    page.click("#resolutionJump")
    page.click('[data-scale="0.75"]')
    page.check("#scaleOnly")
    ready()
    require("100%" in page.inner_text("#lightWipe"), "Wrong reference label")
    require(f"{small[0]}×{small[1]}" in page.inner_text("#scaleTrial"), page.inner_text("#scaleTrial"))
    require(f"{w}×{h}" in page.inner_text("#scaleLive"), page.inner_text("#scaleLive"))
    require(np.array_equal(canvas("lightBefore"), reference), "Studio reference differs from agent")
    require(np.array_equal(canvas("lightAfter"), trial), "Studio trial differs from agent")
    corner = detail(0.995, 0.005)
    pick = detail(0.457, 0.366)
    shot(page, reports / "resolution.png")
    info = run.op("describe")
    require("lighting.compare" in info["reads"] and "lighting.compare" in info["host"]["features"], info.get("host"))
    args = dict(view="game", environment=dict(renderScale=0.75), ticks=start["ticks"])
    pair = run.op("lighting.compare", dict(args, image="pair", point=pick["point"], size=pick["size"]))
    check(pair["before"], full)
    check(pair["after"], small)
    require(pair["changes"] == [change] and pair["after"]["samples"] == 1, pair["changes"])
    require(
        np.array_equal(pixels(pair["png"]), np.hstack([canvas("scaleBefore"), canvas("scaleAfter")])),
        "Bounded player crop differs from Studio",
    )
    whole = run.op("lighting.compare", args)
    require("png" not in whole and whole["difference"]["pixels"] == changed, whole["difference"])
    page.fill('[data-light="renderScale"]', "0.45")
    page.wait_for_selector(".lighting-notice.error")
    require(page.is_disabled("#lightApply") and page.is_hidden("#scalePair"), "Stale crop after a failed trial")
    page.click('[data-scale="1"]')
    ready()
    require(
        page.is_disabled("#lightApply") and np.array_equal(canvas("scaleBefore"), canvas("scaleAfter")),
        "100% did not restore identical images",
    )
    page.click("#lightSplit")
    ready()
    require(not page.is_checked("#scaleOnly") and page.is_hidden("#scalePair"), "Isolation survived split off")
    page.check("#scaleOnly")
    page.click('[data-scale="0.75"]')
    ready()
    require(np.array_equal(canvas("lightAfter"), trial), "Wrong image after reopening comparison")
    check(run.op("lighting")["runtime"]["temporal"], full)
    page.click("#lightApply")
    page.wait_for_selector("#modal", state="hidden")
    edits = inspect(run)["changes"]
    require([{key: row[key] for key in change} for row in edits] == [change], edits)
    report = run.op("lighting")
    require(report["environment"]["renderScale"] == 0.75, report["environment"])
    check(report["runtime"]["temporal"], small)
    command(page, run, "undo")
    check(run.op("lighting")["runtime"]["temporal"], full)
    require(start["content"] == inspect(run)["content"] and raw == scene.read_bytes(), "Unexpected write")
    write_json(reports / "resolution.json", dict(input=small, output=full, changed=changed, pick=pick, corner=corner))
