"""Verify that the displayed probe is in the current window, not at the authored base."""

import numpy as np

from browser import require, shot, write_json
from editing import command, drag, inspect, press
from apps.studio.tests.test_irradiance import FIELD


def exercise(page, run, reports):
    first = inspect(run)
    ids = ["floor", "ceiling"]
    grid = dict(at=[5.2, 3.2, -8], grid=[8, 3, 7], spacing=[0.8, 0.9, 0.8], response=0.18, scroll="xyz", period=4)
    for args in (
        dict(fit=dict(ids=ids, period=0)),
        dict(fit=dict(ids=ids, scroll="all")),
        dict(environment=dict(diffuseGI={**grid, "period": 1.2})),
    ):
        error = run.op("lighting.sample", args, code=1)["error"]
        require(error["code"] == "invalid_field", error)

    for scroll, dy in (("xz", 0), ("xyz", -3)):
        reply = run.op("lighting.sample", dict(environment=dict(diffuseGI={**grid, "scroll": scroll})))["result"]
        field = reply["lighting"]["irradiance"]
        require(field["offset"] == [-10, dy, 7] and field["shift"] == [0, 0, 0], field)
        require(field["scroll"] == scroll and field["period"] == 4, field)
        require(field["retained"] == 0 and field["updated"] == 168 and field["rays"] == 168 * 512, field)
        require(np.allclose(field["origin"], [-2.8, 3.2 + dy * 0.9, -2.4]), field)
        require(reply["changes"][0]["value"]["at"] == grid["at"], "proposal rebased to current window")

    fitted = run.op("lighting.sample", dict(fit=dict(ids=ids, scroll="xyz", period=4)))["result"]
    require(fitted["diffuseGI"]["scroll"] == "xyz" and fitted["diffuseGI"]["period"] == 4, fitted)
    command(page, run, "select", {"ids": ids})
    press(page, "filter:sun")
    press(page, "asset:" + FIELD)
    page.select_option("#lightSource", "game")
    page.check("#liveEnable")

    def ready():
        page.wait_for_selector("#lightFrame[aria-busy=false]")
        require(not page.is_visible(".lighting-notice.error"), page.inner_text(".lighting-notice"))

    ready()
    for i, value in enumerate(grid["at"]):
        page.fill(f'[data-live="at"][data-axis="{i}"]', str(value))
        ready()
    page.select_option("[data-live=period]", "4")
    page.select_option("[data-live=scroll]", "xz")
    ready()
    require("-10　0　7" in page.inner_text("#liveTracking"), "incorrect horizontal window")
    page.select_option("[data-live=scroll]", "xyz")
    ready()
    require("-10　-3　7" in page.inner_text("#liveTracking"), "incorrect vertical window")
    require("10,752" in page.inner_text("#liveCost"), "did not account for four-way stagger")
    shot(page, reports / "live-window.png")
    page.check("#fieldShow")
    page.locator("#fieldMap").press("ArrowRight")
    before = page.inner_text("#fieldSample")
    require("#84" in before and "0.4　1.4　0 m" in before, before)
    b = page.locator("#lightFrame").bounding_box()
    x, y, w, h = (b[k] for k in ("x", "y", "width", "height"))
    drag(page, (x + w * 0.5, y + h * 0.48), (x + w * 0.76, y + h * 0.48), modifier="Shift")
    ready()
    after = page.inner_text("#fieldSample")
    require("#84" in after and after != before, "sample index or world space lost while panning")
    require(page.input_value('[data-live="at"][data-axis="0"]') == "5.2", "camera rewrote base grid")
    shot(page, reports / "live-pan.png")
    page.select_option("#lightSource", "game")
    ready()
    require(page.inner_text("#fieldSample") == before, "sample did not return with the camera")
    page.click('[data-field-fit="room"]')
    page.wait_for_function("""()=>document.querySelector('#liveFitNote').textContent.includes('跟随')""")
    ready()
    page.click("#liveMatch")
    ready()
    require(inspect(run)["content"] == first["content"], "tracking changed the draft before apply")
    page.click("#lightApply")
    page.wait_for_selector("#modal", state="hidden")
    report = run.op("lighting")
    saved = report["environment"]["diffuseGI"]
    require(saved == {**grid, "at": [-2.8, 0.5, -2.4]}, saved)
    live = report["runtime"]["irradiance"]
    require(live["scroll"] == "xyz" and live["period"] == 4, live)
    again = run.op("lighting.sample", dict(fit=dict(ids=ids)))["result"]
    require(again["diffuseGI"] == fitted["diffuseGI"], "selection fit dropped tracking")
    write_json(reports / "live-window.json", dict(authored=saved, runtime=live, initial=before, panned=after))
    command(page, run, "undo")
    require(inspect(run)["content"] == first["content"], "tracking did not undo")
