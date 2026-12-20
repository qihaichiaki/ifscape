"""Compare a pair of rooms with baked, live and baseline lighting in the Windows player."""

import argparse
from pathlib import Path

import numpy as np

from browser import browser, page_for, require, server, shot, write_json
from editing import command, inspect, press, save
from fixtures import build_player
import studio_reflections
import studio_caustics
import studio_follow
import studio_probes
import studio_resolution
import studio_atmosphere
from apps.cli.app import parser
from apps.studio.tests.test_irradiance import FIELD
from tests.visual.irradiance import rooms
from tests.visual.point_shadows import create as point_scene
from toolchain.assets.capture import measure, plan
from toolchain.projects.project import Project, build, read_object

PIXELS = """()=>{
  const data=id=>{
    const canvas=document.querySelector(id);
    return canvas.getContext('2d').getImageData(0,0,canvas.width,canvas.height).data;
  };
  const before=data('#lightBefore'),after=data('#lightAfter'),width=document.querySelector('#lightAfter').width;
  let changed=0,reference=0,energy=0,left=0,right=0;
  for(let i=0;i<before.length;i+=4){
    const r=after[i],g=after[i+1],b=after[i+2];
    reference+=before[i]+before[i+1]+before[i+2];
    energy+=r+g+b;
    if(r!==before[i]||g!==before[i+1]||b!==before[i+2])changed++;
    if((i/4)%width<width/2)left+=r-b;
    else right+=b-r;
  }
  return {changed,reference,energy,left,right};
}"""

POINTS = "scenes/point.json"


def add_points(game, work):
    # The renderer's occluder fixture, paused before any gameplay updates.
    source = point_scene(work / "source")
    doc = read_object(source.path / source.game["scene"])
    next(row for row in doc["entities"] if row["id"] == "main")["light"]["shadows"] = False
    write_json(game.path / POINTS, doc)


def fixture(work, reports, jobs, renderer):
    game = rooms(work / "rooms")
    if renderer != "auto":
        write_json(game.path / "game.json", {**game.game, "player": {"windowsRenderer": renderer}})
        game = Project.load(str(game.path))
    (game.path / "assets/scripts/main.lua").write_text("return {update=function() end}", encoding="utf-8")
    directory = work / ("windows-" + game.copy_id)
    binary = build(game, "windows", directory, clean=False, no_build=False, quiet=True, jobs=jobs, dev=True)
    args = parser("bake").parse_args(
        [
            "bake",
            str(game.path),
            "--grid",
            "8",
            "3",
            "7",
            "--at",
            "-2.8",
            "0.5",
            "-2.4",
            "--spacing",
            "0.8",
            "0.9",
            "0.8",
            "--bounces",
            "2",
            "--exclude",
            "marble",
            "--out",
            FIELD,
            "--preview",
            str(reports / "bake.png"),
        ]
    )
    measure(args, game, binary, plan(args, game))
    if renderer != "gl43":
        studio_probes.prepare(game, binary)
    add_points(game, work)
    studio_reflections.prepare(game, work)
    studio_caustics.prepare(game, work)
    return game


def exercise(page, run, game, reports):
    scene = game.path / game.game["scene"]
    original = read_object(scene)["environment"]
    raw = (game.path / FIELD).read_bytes()
    initial = inspect(run)
    fields = run.op("lighting", {"only": "irradiance", "query": "双室"})
    require(fields["items"][0]["irradiance"]["points"] == 168, fields)
    samples = run.op("lighting", {"only": "irradiance", "file": FIELD, "layer": 1, "offset": 27, "limit": 2})["items"]
    require([s["index"] for s in samples] == [83, 84], samples)
    require(samples[0]["rgb"][0] > samples[0]["rgb"][2] and samples[1]["rgb"][0] < samples[1]["rgb"][2], samples)

    def field(key):
        return page.locator(f'[data-light="{key}"]')

    def ready():
        page.wait_for_selector('#lightFrame[aria-busy="false"]')
        require(not page.locator(".lighting-notice.error").count(), page.locator(".lighting-notice").inner_text())

    press(page, "filter:sun")
    press(page, "asset:" + FIELD)
    ready()
    require(field("irradiance").input_value() == FIELD, "Field file not selected")
    require("0.048 m" in page.locator("#fieldBias").inner_text(), "Bias is a fraction of the shortest cell")
    shot(page, reports / "lit.png")
    page.locator("#fieldOnly").check()
    ready()
    full = page.evaluate(PIXELS)
    require(full["reference"] == 0 and full["left"] > 0 and full["right"] > 0, full)
    field("irradianceBlend").fill("0")
    ready()
    off = page.evaluate(PIXELS)
    require(off["changed"] == 0 and off["energy"] == 0, off)
    field("irradianceBlend").fill("0.65")
    field("irradianceBias").fill("0.51")
    page.wait_for_selector(".lighting-notice.error")
    require(page.locator("#lightApply").is_disabled(), "Invalid bias was accepted")
    field("irradianceBias").fill("0.08")
    ready()
    mixed = page.evaluate(PIXELS)
    require(0 < mixed["energy"] < full["energy"] and mixed["reference"] == 0, mixed)
    write_json(reports / "comparison.json", dict(full=full, off=off, mixed=mixed))
    shot(page, reports / "compare.png")

    page.locator("#fieldFrame").click()
    page.wait_for_selector("#fieldMap:visible")
    ready()
    marker = page.locator("#fieldSample")
    require("#83" in marker.inner_text(), marker.inner_text())
    page.locator("#fieldMap").press("ArrowRight")
    require("#84" in marker.inner_text(), marker.inner_text())
    page.locator("#fieldLayer").press("ArrowRight")
    require("#92" in marker.inner_text(), marker.inner_text())
    require(page.locator("#trialVolume").is_visible(), "Missing range guides")
    shot(page, reports / "volume.png")
    page.locator("#fieldFrame").click()
    ready()
    require(page.evaluate(PIXELS) == mixed and page.locator("#fieldOnly").is_checked(), "Lost the previous view")
    page.locator('[data-environment="panorama"]').click()
    ready()
    require(field("ibl").is_visible() and not page.locator("#trialVolume").is_visible(), "Leaked field guides")
    page.locator('[data-environment="field"]').click()
    ready()
    require(page.evaluate(PIXELS) == mixed, "Comparison changed after switching panels")
    require(inspect(run)["content"] == initial["content"], "Trial touched the scene")
    page.locator("#lightApply").click()
    page.wait_for_selector("#modal", state="hidden")
    state = inspect(run)
    paths = {v["path"] for v in state["changes"]}
    require(paths == {"/environment/" + k for k in ("irradiance", "irradianceBlend", "irradianceBias")}, paths)
    live = run.op("lighting")["runtime"]["irradiance"]
    require(live["enabled"] and live["samples"] == 168, live)
    command(page, run, "undo")
    require(inspect(run)["content"] == initial["content"], "Expected one undo")
    command(page, run, "redo")
    save(page, run)
    expected = {**original, "irradiance": FIELD, "irradianceBlend": 0.65, "irradianceBias": 0.08}
    require(read_object(scene)["environment"] == expected, "Unexpected field write")
    require((game.path / FIELD).read_bytes() == raw, "Modified baked source")


def dynamic(page, run, game, reports, *, rays):
    """Preview the authored volume with the same geometry in Studio and the agent."""
    start = inspect(run)
    raw = (game.path / game.game["scene"]).read_bytes()
    source = (game.path / FIELD).read_bytes()
    grid = dict(at=[-2.8, 0.5, -2.4], grid=[8, 3, 7], spacing=[0.8, 0.9, 0.8], response=0.18)
    change = dict(path="/environment/diffuseGI", value=grid)

    def sample(**env):
        reply = run.op("lighting.sample", dict(environment=env, image=True, ticks=start["ticks"]))["result"]
        require(reply["scene"] == start["editorScene"], reply["scene"])
        return reply, studio_reflections.pixels(reply["png"])

    for args, expected in (
        (dict(ticks=start["ticks"] + 1), "wrong_tick"),
        (dict(fit=dict(ids=["floor"], height=2)), "invalid_field"),
        (dict(fit=dict(ids=["floor"], mode="floor", height=0.01)), "invalid_field"),
        (dict(fit=dict(ids=["ceiling"], grid=[300, 1, 1])), "invalid_field"),
        (dict(fit=dict(ids=["missing"])), "invalid_field"),
        (dict(fit=dict(ids=["floor"]), environment=dict(diffuseGI=grid)), "invalid_field"),
        (dict(environment=dict(diffuseGI={**grid, "grid": [128, 1, 65]})), "invalid_field"),
        (dict(environment=dict(irradiance="assets/absent.irradiance")), "invalid_field"),
        (dict(environment=dict(exposure=2)), "invalid_field"),
    ):
        error = run.op("lighting.sample", args, code=1)["error"]
        require(error["code"] == expected, error)
    trial, image = sample(diffuseGI=grid)
    require(trial["changes"] == [change], trial["changes"])
    light = trial["lighting"]
    field = light["irradiance"]
    require(field["enabled"] and field["samples"] == 168, field)
    require(bool(field.get("live")) == rays, field)
    if rays:
        require(light["shadowMethod"] == "dxr" and light["shadowLights"] == 0, light)
        require(field["history"] == 1 and field["rays"] == 168 * 512, field)
    _, baked = sample(diffuseGI=False)
    _, original = sample(irradianceBlend=0)
    require(np.array_equal(image, baked) != rays and not np.any(original), "Wrong indirect fallback")
    require(inspect(run)["content"] == start["content"], "Agent trial touched the scene")

    def ready():
        page.wait_for_selector('#lightFrame[aria-busy="false"]')
        require(not page.locator(".lighting-notice.error").count(), page.inner_text(".lighting-notice"))

    def matches(selector, rgb):
        url = page.locator(selector).evaluate("el=>el.toDataURL()")
        require(np.array_equal(studio_reflections.pixels(url), rgb), "Frame differs from lighting.sample: " + selector)

    ids = ["floor", "ceiling"]
    floor = run.op("lighting.sample", dict(fit=dict(ids=["floor"], mode="floor", height=3)))["result"]
    require(floor["diffuseGI"]["at"][1] == 0.5 and floor["diffuseGI"]["spacing"][1] == 1, floor)
    room = run.op("lighting.sample", dict(fit=dict(ids=ids), image=True))["result"]
    lattice = room["diffuseGI"]
    require(lattice["grid"] == [8, 3, 7] and not room["fit"]["approximate"], lattice)
    require(np.allclose(lattice["spacing"], [7 / 8, 3.2 / 3, 6 / 7]), lattice)
    require(np.allclose(lattice["at"], [-3.0625, 1 / 3, -18 / 7]), lattice)
    command(page, run, "select", {"ids": ids})
    press(page, "filter:sun")
    press(page, "asset:" + FIELD)
    page.select_option("#lightSource", "game")
    page.check("#liveEnable")
    ready()
    page.check("#fieldOnly")
    ready()
    note = page.inner_text("#fieldStatus")
    require(("DXR" if rays else "使用烘焙光场") in note, note)
    matches("#lightBefore", original)
    matches("#lightAfter", image)
    if rays:
        page.check("#fieldBaked input")
        ready()
        matches("#lightBefore", baked)
        matches("#lightAfter", image)
    shot(page, reports / "live.png")
    page.click("#fieldFrame")
    ready()
    require("实时点 #83" in page.inner_text("#fieldSample"), page.inner_text("#fieldSample"))
    page.locator("#fieldMap").press("ArrowRight")
    require("#84" in page.inner_text("#fieldSample"), page.inner_text("#fieldSample"))
    shot(page, reports / "live-volume.png")
    page.click("#fieldFrame")
    ready()
    page.click('[data-field-fit="room"]')
    page.wait_for_selector("#fieldShow:checked")
    ready()
    matches("#lightAfter", studio_reflections.pixels(room["png"]))
    require(page.is_visible("#trialVolume"), "Selection fit did not show placement guides")
    shot(page, reports / "live-fit.png")
    page.uncheck("#fieldShow")
    page.click("#liveCenter")
    page.click("#liveMatch")
    for selector, bad, restored in (
        ('[data-live="grid"][data-axis="0"]', "129", "8"),
        ('[data-live="spacing"][data-axis="1"]', "0", "0.9"),
        ('[data-live="response"]', "2.1", "0.18"),
    ):
        page.fill(selector, bad)
        page.wait_for_selector(".lighting-notice.error")
        require(page.is_disabled("#lightApply"), selector)
        page.fill(selector, restored)
        ready()
    matches("#lightAfter", image)
    page.uncheck("#liveEnable")
    ready()
    require(page.is_disabled("#lightApply"), "Off leaves a phantom change")
    page.check("#liveEnable")
    ready()
    page.click("#lightApply")
    page.wait_for_selector("#modal", state="hidden")
    edits = inspect(run)["changes"]
    require([{key: row[key] for key in change} for row in edits] == [change], edits)
    current = run.op("lighting")
    require(current["environment"]["diffuseGI"] == grid, current["environment"])
    live = current["runtime"]["irradiance"]
    require(live["enabled"] and bool(live.get("live")) == rays, live)
    write_json(reports / "live.json", dict(runtime=live, differentPixels=int(np.any(image != baked, axis=2).sum())))
    command(page, run, "undo")
    require(inspect(run)["content"] == start["content"], "Live grid did not undo in one step")
    require(raw == (game.path / game.game["scene"]).read_bytes(), "Edited scene before save")
    require(source == (game.path / FIELD).read_bytes(), "Baked source changed")


def points(page, run, game, reports, *, rays):
    def field(key):
        return page.locator(f'[data-light="{key}"]')

    def ready():
        page.wait_for_selector('#lightFrame[aria-busy="false"]')
        require(not page.locator(".lighting-notice.error").count(), page.locator(".lighting-notice").inner_text())

    command(page, run, "scene.open", {"scene": POINTS, "id": "main"})
    initial = inspect(run)
    source = (game.path / POINTS).read_bytes()
    page.locator('#panel-inspector [data-action="lighting"]').click()
    page.wait_for_selector('[data-light-tab="light"].on')
    require(field("cookie").is_disabled(), "Point lights must not offer a projected image")
    page.locator("#lightSplit").click()
    field("shadows").check()
    ready()
    shadow = page.evaluate(PIXELS)
    note = page.locator("#pointShadowInfo")
    require(shadow["changed"] > 1000 and shadow["energy"] < shadow["reference"], shadow)
    if rays:
        require("DXR 投影 1 盏" in note.inner_text() and "点光 1" in note.inner_text(), note.inner_text())
        require(not field("pointShadowLimit").count(), "DXR does not allocate shadow cubes")
        field("sourceRadius").fill("0.08")
        ready()
        adjusted = page.evaluate(PIXELS)
        require(adjusted != shadow, adjusted)
    else:
        require("1/4" in note.inner_text() and "512" in note.inner_text(), note.inner_text())
        field("pointShadowLimit").fill("1.5")
        page.wait_for_selector(".lighting-notice.error")
        require(page.locator("#lightApply").is_disabled(), "Fractional budget accepted")
        field("pointShadowLimit").fill("0")
        ready()
        zero = page.evaluate(PIXELS)
        require(zero["changed"] == 0 and page.locator(".lighting-budget.error").is_visible(), zero)
        page.locator('[data-light-tab="sun"]').click()
        require(field("pointShadowLimit").input_value() == "0", "Lost global budget while changing tabs")
        field("pointShadowLimit").fill("1")
        ready()
        page.locator('[data-light-tab="light"]').click()
        adjusted = shadow
    page.locator("#spotPreset").click()
    require(field("cookie").is_enabled(), "Cookie unavailable for spot")
    page.locator("#pointPreset").click()
    ready()
    require(page.evaluate(PIXELS) == adjusted, "Restoring point shadow changed the view")
    shot(page, reports / "point.png")
    page.locator("#lightApply").click()
    page.wait_for_selector("#modal", state="hidden")
    current = inspect(run)
    paths = {row["path"] for row in current["changes"]}
    control = "/entities/main/light/sourceRadius" if rays else "/environment/pointShadowLimit"
    require(paths == {"/entities/main/light/shadows", control}, paths)
    report = run.op("lighting")
    live = report["runtime"]
    require(live["pointShadows"] == 1, live)
    if rays:
        require(live["shadowMethod"] == "dxr" and live["shadowLights"] == 1 and "pointShadowLimit" not in live, live)
    else:
        require(report["environment"]["pointShadowLimit"] == 1, report)
        require(live["pointShadowSupported"] and live["pointShadowLimit"] == 1 and live["pointShadowSize"] == 512, live)
        require(live["pointShadowOverflow"] == 0, live)
    write_json(reports / "point.json", dict(on=shadow, adjusted=adjusted, runtime=live))
    command(page, run, "undo")
    require(inspect(run)["content"] == initial["content"], "Expected one edit for point and scene settings")
    require((game.path / POINTS).read_bytes() == source, "Point preview changed source")


def main():
    options = argparse.ArgumentParser(description=__doc__)
    options.add_argument("--work", type=Path, required=True)
    options.add_argument("--reports", type=Path, required=True)
    options.add_argument("--jobs", type=int, default=3)
    switch = options.add_mutually_exclusive_group()
    switch.add_argument("--renderer", choices=("auto", "d3d12", "gl43"), default="auto")
    switch.add_argument("--dxr", action="store_const", const="d3d12", dest="renderer", help="Require DXR trials.")
    args = options.parse_args()
    args.work.mkdir(parents=True)
    args.reports.mkdir(parents=True)
    reports = args.reports
    game = fixture(args.work, reports, args.jobs, args.renderer)
    home = args.work / "home"
    home.mkdir()
    binary = build_player(game, args.work, "windows", jobs=args.jobs)
    with browser() as web, server(game.path, home, use_build=True, build_dir=binary, target="windows") as run:
        page, errors = page_for(web, run)
        try:
            rays = run.op("lighting")["runtime"].get("shadowMethod") == "dxr"
            renderer = "d3d12" if rays else "gl43"
            require(args.renderer in ("auto", renderer), f"Requested {args.renderer}, got {renderer}")
            exercise(page, run, game, reports)
            dynamic(page, run, game, reports, rays=rays)
            if rays:
                studio_follow.exercise(page, run, reports)
                studio_probes.exercise(page, run, reports)
                studio_resolution.exercise(page, run, game, reports)
                studio_atmosphere.exercise(page, run, game, reports)
            points(page, run, game, reports, rays=rays)
            studio_reflections.exercise(page, run, game, reports, method="dxr" if rays else "screen")
            if rays:
                studio_caustics.exercise(page, run, game, reports)
        except Exception:
            shot(page, reports / "failure.png")
            print(errors)
            raise
        require(not errors, errors)
        page.close()
    print(f"Studio baked and live indirect lighting, point shadows and reflection pairs passed on {renderer}")


if __name__ == "__main__":
    main()
