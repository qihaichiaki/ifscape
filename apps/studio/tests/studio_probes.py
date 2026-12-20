"""Inspect the bake and an explicit DXR layout read on the same occupied lattice."""

import numpy as np

from browser import require, shot, write_json
from editing import inspect, press
from apps.cli.app import parser
from toolchain.assets.capture import measure, plan

FIELD = "assets/遮挡.irradiance"
GRID = dict(at=[-3, 0.9, -1], grid=[13, 3, 5], spacing=[0.5, 0.5, 0.5])


def prepare(game, binary):
    # The thin dividing wall crosses the center column. The solid sphere
    # includes several lattice points that cannot reach a free surface.
    args = parser("bake").parse_args(
        [
            "bake",
            str(game.path),
            "--out",
            FIELD,
            *(token for key, v in GRID.items() for token in ("--" + key, *map(str, v))),
        ]
    )
    measure(args, game, binary, plan(args, game))


def exercise(page, run, reports):
    first = inspect(run)
    query = dict(only="irradiance", file=FIELD)
    info = run.op("lighting", query)["irradiance"]
    require(info["relocated"] > 0 and info["inactive"] > 0, info)
    baked = {}
    for kind in ("inactive", "relocated"):
        rows = run.op("lighting", dict(query, status=kind, limit=8192))
        require(rows["total"] == info[kind] and len(rows["items"]) == info[kind], rows["total"])
        for p in rows["items"]:
            baked[p["index"]] = p
            require(p["inactive"] == (kind == "inactive"), p)
            require(np.allclose(np.add(p["nominal"], p["offset"]), p["position"]), p)
            if kind == "relocated":
                require(any(p["offset"]), p)
        first_page = run.op("lighting", dict(query, status=kind, offset=0, limit=1))
        require(first_page["items"] == rows["items"][:1], "unstable probe paging")

    def probe(**extra):
        args = dict(environment=dict(diffuseGI=GRID), **extra)
        return run.op("lighting.sample", args)["result"]["lighting"]["irradiance"]

    require("adjustments" not in probe(), "ordinary preview read back the DXR layout")
    live = probe(lightingLayout=True)
    records = live["adjustments"]
    require(live["inactive"] > 0 and live["relocated"] > 0, live)
    require(len(records) == len({row[0] for row in records}) == live["inactive"] + live["relocated"], records)
    require(sum(row[-1] for row in records) == live["inactive"], "mixed relocated and invalid points")
    wall = {6 + 13 * n for n in range(15)}
    sphere = {x + 13 * (y + 3 * z) for x in (2, 3, 4) for y in range(3) for z in (1, 2, 3)}
    require(wall <= {r[0] for r in records if not r[-1]}, "did not move every thin-wall point")
    require({93, 94, 95} <= {r[0] for r in records if r[-1]}, "embedded sphere points still active")
    require({r[0] for r in records} == set(baked) == wall | sphere, "incorrectly classified solid geometry")
    for index, dx, dy, dz, rejected in records:
        p = baked[index]
        require(p["inactive"] == rejected and np.allclose(p["offset"], [dx, dy, dz]), p)
    write_json(reports / "probe-layout.json", dict(baked=info, live=live))

    def ready():
        page.wait_for_selector("#lightFrame[aria-busy=false]")
        require(not page.is_visible(".lighting-notice.error"), page.inner_text(".lighting-notice"))

    def check(meta, name):
        for kind, label in (("relocated", "偏移"), ("inactive", "失效")):
            button = page.locator(f'[data-probe="{kind}"]')
            require(str(meta[kind]) + " 点" in button.inner_text(), button.inner_text())
            button.click()
            text = page.inner_text("#fieldSample")
            require(label in text, text)
            if kind == "inactive":
                require("线性 RGB" not in text, "inactive probe presented as contributing")
            else:
                require("原格点" in text, text)
        shot(page, reports / (name + ".png"))

    press(page, "filter:sun")
    press(page, "asset:" + FIELD)
    page.select_option("#lightSource", "game")
    ready()
    page.check("#fieldShow")
    page.wait_for_selector("#fieldMap:visible")
    # Z rows coincide under this orthographic camera. Select the closest
    # rendered marker at X=1, not a point on a hidden plane or another row.
    box = page.locator("#trialVolume").bounding_box()
    page.keyboard.down("Control")
    page.mouse.click(box["x"] + box["width"] * (0.5 + 336 / (768 * 2.8)), box["y"] + box["height"] * 0.5)
    page.keyboard.up("Control")
    require("#177" in page.inner_text("#fieldSample"), page.inner_text("#fieldSample"))
    page.click("#fieldFrame")
    page.wait_for_selector("#fieldMap:visible")
    ready()
    require(page.is_hidden("#fieldAudit"), "GPU layout offered for a bake")
    check(info, "baked-layout")
    page.check("#liveEnable")
    ready()
    page.wait_for_selector("#fieldAudit:visible")
    require(not page.is_checked("#fieldAudit input") and page.is_hidden("#fieldChecks"), "old bake markers survived")
    page.check("#fieldAudit input")
    ready()
    page.click("#fieldFrame")
    ready()
    check(live, "live-layout")
    page.uncheck("#fieldAudit input")
    ready()
    require(page.is_hidden("#fieldChecks"), "layout survived opt-out")
    page.keyboard.press("Escape")
    page.wait_for_selector("#modal", state="hidden")
    require(inspect(run)["content"] == first["content"], "inspecting probes rewrote the grid")
