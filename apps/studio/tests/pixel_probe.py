"""Require the D3D12 player, Studio and study to agree on the same real material pixels."""

import json
from pathlib import Path

from browser import cli, require, shot
from editing import inspect, point


def parity(run, game, reports, build, scene):
    from PIL import Image

    points = [[640, 360], [8, 7], [911, 390], [1279, 719]]
    args = dict(scene=scene, view="game", pixels=points)
    output = reports / "material-pixels.png"
    options = ["--no-build", "--build-dir", build]
    session = dict(entry=run.entry, env=run.env)
    request = ["--op", "pixel", "--args", json.dumps(args)]
    held = run.cli("op", *request)
    detached = cli("studio", "project", game.path, *request, "--out", output, *options, **session)
    study = cli(
        "study",
        game.path,
        "--dev",
        "--renderer",
        "d3d12",
        "--at",
        0,
        "--scene",
        scene,
        *(v for p in points for v in ("--pixel", *p)),
        *options,
        "--out",
        reports / "material-study",
        **session,
    )
    reference = json.loads(Path(study["report"]).read_bytes())["moments"][0]["surfaces"]["samples"]
    require(held["capture"] == "gameOnly" and len(held["samples"]) == len(points), held)
    require(held["samples"] == detached["samples"], "hidden and held pixels differ")
    with Image.open(output) as frame:
        for p, sample, expected in zip(points, held["samples"], reference, strict=True):
            require(
                sample["pixel"] == p and sample["finalRGB"] == list(frame.getpixel(tuple(p))[:3]), "wrong final RGB"
            )
            require({k: v for k, v in sample.items() if k != "source"} == expected, "surface differs from study")
    source = held["samples"][0]["source"]
    detail = run.op(**source["inspect"])["detail"]
    require(detail["slot"] == "glaze" and detail["path"] == source["path"], source)
    invalid = run.op("pixel", dict(point=[1280, 0]), code=1)
    require(invalid["error"]["code"] == "bad_pixel", invalid)


def trial(page, run, reports):
    before = inspect(run)
    page.click("#pixelTool")
    page.click("#pxCenter")
    page.wait_for_selector("#pixelCard[aria-busy=false] [data-pixel-material]")
    require("crystal" in page.inner_text("#pixelCard"), "missed optical material")
    page.keyboard.press("ArrowRight")
    page.wait_for_selector("#pixelCard[aria-busy=false]")
    require("641 , 360" in page.inner_text(".px-caption"), "one pixel nudge moved the camera")
    shot(page, reports / "pixel.png")
    page.click("[data-pixel-material]")
    page.wait_for_selector("#glassHint")
    require(page.input_value("#matSlot") == "crystal", "wrong slot after pixel jump")
    page.fill("[data-mat=roughness]", "0.58")
    page.fill("[data-mat=metallic]", "0.8")
    page.wait_for_selector("#lightApply:not(:disabled)")
    page.wait_for_selector("#lightFrame[aria-busy=false]")
    page.click("#matPixel")
    page.wait_for_selector("#matPixelResult:not([hidden])")
    text = page.inner_text("#matPixelResult")
    require("0.580" in text and "0.800" in text, text)
    shot(page, reports / "pixel-retest.png")
    page.fill("[data-mat=metallic]", "0.7")
    page.wait_for_selector("#matPixelResult[hidden]", state="attached")
    page.keyboard.press("Escape")
    page.wait_for_selector("#modal", state="hidden")
    after = inspect(run)
    require(all(after[k] == before[k] for k in ("content", "dirty", "stamp", "ticks")), "retest edited the scene")


def review(page, run, reports):
    before = inspect(run)
    page.click("#pixelTool")
    page.wait_for_selector("#pxCenter")
    page.mouse.click(*point(page, 640.5, 360.5, "#gamePixels"))
    page.wait_for_selector("#pixelCard[aria-busy=false] .px-caption")
    require(
        "silk/01~A" in page.inner_text("#pixelCard") and not page.locator("[data-pixel-material]").count(),
        "F8 surface missing or trial enabled",
    )
    shot(page, reports / "pixel-held.png")
    page.keyboard.press("Escape")
    page.wait_for_selector("#pixelCard", state="detached")
    result = run.op("pixel", dict(view="game", point=[640, 360], ticks=before["ticks"]))
    require(result["samples"][0]["source"]["path"].endswith("/silk~101~0A"), "wrong slot pointer")
    require(page.is_visible("#note") and inspect(run)["ticks"] == before["ticks"], "F8 lost its paused sample")
