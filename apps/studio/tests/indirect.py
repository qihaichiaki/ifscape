"""Inspect a real two-bounce volume, compare pixels, then write one sparse edit."""

import argparse
from pathlib import Path

from browser import browser, page_for, require, server, shot, write_json
from editing import command, inspect, press, save
from fixtures import build_player
from apps.cli.app import parser
from apps.studio.tests.test_irradiance import FIELD
from tests.visual.irradiance import rooms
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


def fixture(work, reports, jobs):
    game = rooms(work / "rooms")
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


def fallback(page, run, game, reports):
    live = run.op("lighting")["runtime"]["irradiance"]
    require(not live["supported"] and live["requested"] and not live["enabled"], live)
    press(page, "filter:sun")
    press(page, "asset:" + FIELD)
    page.wait_for_selector("#fieldStatus.fallback")
    page.locator("#fieldOnly").check()
    page.wait_for_selector('#lightFrame[aria-busy="false"]')
    require(page.evaluate(PIXELS)["changed"] == 0, "Fallback unexpectedly changed diffuse lighting")
    page.locator("#fieldShow").check()
    page.wait_for_selector("#fieldMap:visible")
    require("#83" in page.locator("#fieldSample").inner_text(), "Cannot inspect unsupported field")
    page.locator('[data-light="irradianceIntensity"]').fill("1.3")
    page.wait_for_selector('#lightFrame[aria-busy="false"]')
    require(page.locator("#lightApply").is_enabled(), "Fallback must still allow editing")
    shot(page, reports / "fallback.png")
    page.keyboard.press("Escape")
    page.wait_for_selector("#modal", state="hidden")
    require(not inspect(run)["dirty"], "Fallback trial made a persistent edit")


def main():
    options = argparse.ArgumentParser(description=__doc__)
    options.add_argument("--work", type=Path, required=True)
    options.add_argument("--reports", type=Path, required=True)
    options.add_argument("--jobs", type=int, default=3)
    args = options.parse_args()
    args.work.mkdir(parents=True)
    args.reports.mkdir(parents=True)
    game = fixture(args.work, args.reports, args.jobs)
    home = args.work / "home"
    home.mkdir()
    with browser() as web:
        for check in (exercise, fallback):
            if check is fallback:
                config = game.path / "game.json"
                write_json(config, {**read_object(config), "player": {"windowsRenderer": "gl33"}})
                game = Project.load(str(game.path))
            binary = build_player(game, args.work, "windows", jobs=args.jobs)
            with server(game.path, home, use_build=True, build_dir=binary, target="windows") as run:
                page, errors = page_for(web, run)
                try:
                    check(page, run, game, args.reports)
                except Exception:
                    shot(page, args.reports / "failure.png")
                    print(errors)
                    raise
                require(not errors, errors)
                page.close()
    print("Studio baked indirect lighting, sample slices and same-frame comparison passed")


if __name__ == "__main__":
    main()
