"""Exercise global and regional IBL, projection, lighting budgets and reversible writes."""

import argparse
from pathlib import Path

from browser import ROOT, browser, page_for, require, server, shot, write_json
from editing import command, inspect, press, save, same
from fixtures import build_web
from apps.studio.examples import copy_game
from toolchain.projects.project import read_object

NIGHT = "assets/light/blue.ibl"
WARM = "assets/light/金窗.ibl"
ROSE = "assets/light/rose.png"


def fixture(work):
    import numpy as np
    from PIL import Image
    from toolchain.assets.ibl import bake

    game = copy_game(ROOT / "templates/basic3d", work / "game")
    (game.path / "assets/light").mkdir()
    y, x = np.mgrid[:96, :192]
    u, v = (x + 0.5) / 192, (y + 0.5) / 96
    rgb = np.zeros((96, 192, 3), np.float32)
    rgb[:] = [0.09, 0.17, 0.32] * (0.3 + 1.25 * np.cos(np.pi * v) ** 2)[:, :, None]
    rgb[v > 0.53] = [0.11, 0.08, 0.06]
    for center, color in [(0.22, [0.3, 3.5, 5]), (0.48, [4, 2.2, 0.6]), (0.92, [0.34, 1.8, 3.6])]:
        for dx in (-0.04, 0, 0.04):
            rgb[(np.abs(u - center - dx) < 0.017) & (np.abs(v - 0.39) < 0.085)] = color
    (game.path / NIGHT).write_bytes(bake(rgb, 64, samples=64))
    (game.path / WARM).write_bytes(bake(rgb[:, ::-1, ::-1] * [1.4, 0.7, 0.35], 64, samples=64))
    y, x = (np.mgrid[:256, :256] - 127.5) / 128
    r, a = np.hypot(x, y), np.arctan2(y, x)
    aperture = ((np.sin(8 * a) * r) ** 2 > 0.003) & (np.abs(r - 0.72) > 0.03)
    panes = np.where((np.cos(8 * a) > 0)[:, :, None], [255, 163, 57], [75, 189, 255])
    panes[r < 0.18] = [255, 218, 154]
    panes[~aperture & (r > 0.15)] = [5, 5, 5]
    Image.fromarray(panes.astype("uint8")).save(game.path / ROSE)
    camera = {"eye": [0, 2.7, 10], "target": [0, 1.6, 0], "fov": 34}
    environment = {
        "ibl": NIGHT,
        "iblIntensity": 0.58,
        "iblBackground": 1,
        "iblRotation": 20,
        "samples": 4,
        "intensity": 0.01,
        "shadows": False,
        "bloom": 0.07,
    }
    rows = [
        {
            "id": "floor",
            "position": [0, -0.1, 0],
            "scale": [14, 0.2, 12],
            "mesh": {"model": "@cube", "roughness": 0.32, "metallic": 0.23},
        },
        {
            "id": "wall",
            "position": [0, 2.8, -1.7],
            "scale": [13, 5.6, 0.2],
            "mesh": {"model": "@cube", "roughness": 0.9},
        },
        {
            "id": "booth",
            "position": [-2, 1.5, 1.5],
            "rotation": [0, 16, 0],
            "probe": {"map": WARM, "size": [4.5, 3, 6], "intensity": 0.65, "fade": 0.45, "priority": 2},
        },
        {
            "id": "lamp",
            "position": [2.7, 4.65, 4.3],
            "rotation": [-31, 27, 0],
            "light": {"range": 13, "intensity": 125, "cone": 24, "softness": 0.07},
        },
    ]
    for i, rough in enumerate([0.05, 0.24, 0.46, 0.68, 0.84]):
        x, h = (i - 2) * 1.72, [0.3, 0.62, 0.92, 0.62, 0.3][i]
        rows.append(
            {
                "id": f"stand{i}",
                "position": [x, h / 2, 0.4],
                "scale": [1.26, h, 1.26],
                "mesh": {"model": "@cube", "color": "#384050", "roughness": 0.42},
            }
        )
        rows.append(
            {
                "id": f"orb{i}",
                "position": [x, h + 0.71, 0.4],
                "scale": [1.42] * 3,
                "mesh": {"model": "@sphere", "roughness": rough, "metallic": int(i != 4)},
            }
        )
    write_json(
        game.path / game.game["scene"],
        {"name": "booth", "environment": environment, "camera3d": camera, "entities": rows},
    )
    (game.path / game.game["script"]).write_text("return {update=function(c) end}\n", encoding="utf-8")
    return game


def observe(page):
    frame = next(f for f in page.frames if "/game/" in f.url)
    initial = frame.evaluate("()=>ifscape.inspect()")

    def draw(**fields):
        return frame.evaluate("v=>ifscape.control({op:'observe',lightingStats:true,...v})", fields)

    require(initial["resources"]["gpu"]["stage"]["probeVolumes"] == 1, "Gallery metrics replaced the player view")
    extra = {"id": "new", "probe": {"map": WARM}}
    require(draw(additions=[extra])["lighting"]["probeVolumes"] == 2, "Missing placement preview")
    isolated = draw(isolated=True, additions=[{"id": "preview", "mesh": {"model": "@sphere"}}])
    require(isolated["lighting"]["probeVolumes"] == 0, isolated)
    for invalid in [
        {"previews": [{"id": "booth", "probe": {"map": "assets/../outside.ibl"}}]},
        {"previews": [{"id": "booth", "probe": {"size": [0, 2, 3]}}]},
        {"previews": [{"id": "lamp", "probe": {"map": WARM}}]},
        {"previews": [{"id": "lamp", "light": {"cookie": NIGHT}}]},
        {"additions": [{"id": "lamp-b", "light": {"cookie": "assets/light/rose.png.txt", "cone": 42}}]},
        {"environment": {"ibl": "assets/light/rose.png"}},
    ]:
        require(not draw(**invalid)["ok"], invalid)
    lights = [{"id": f"lamp{i}", "light": {"cookie": ROSE, "cone": 15, "scatter": 0.01}} for i in range(9)]
    usage = draw(additions=lights)["lighting"]
    require(usage["projectorOverflow"] == 1 and usage["volumeOverflow"] == 1, usage)
    restored = frame.evaluate("()=>ifscape.inspect()")
    same(initial, restored, "Preview touched playable state")
    require(initial["resources"]["gpu"] == restored["resources"]["gpu"], "Preview replaced GPU counters")
    require(initial["performance"]["drawCalls"] == restored["performance"]["drawCalls"], "Wrong draw count")


def mirrors(page, run, game, reports):
    import math

    def aim(x, y):
        rect = page.locator("#lightFrame").bounding_box()
        page.mouse.click(rect["x"] + rect["width"] * x / 1280, rect["y"] + rect["height"] * y / 720)

    def pick():
        page.locator(".plane-editor summary").click()
        page.locator("#planePick").click()
        page.wait_for_selector('#planePick[aria-pressed="true"]')

    def vector(key):
        return page.eval_on_selector_all(f'[data-plane="{key}"]', "(all)=>all.map(v=>v.valueAsNumber)")

    def surface(name):
        command(page, run, "select", {"id": name})
        press(page, "materials")
        pick()

    def cancel():
        page.keyboard.press("Escape")
        page.wait_for_selector("#modal", state="hidden")

    def target():
        page.wait_for_selector("#trialPlane")
        page.wait_for_selector("#lightApply:enabled")
        require("640 × 360" in page.locator("#planeHint").inner_text(), "Wrong reflection dimensions")
        return page.locator("#lightAfter").evaluate("el=>el.toDataURL()")

    source = game.path / game.game["scene"]
    original = source.read_bytes()
    surface("orb2")
    aim(640, 370)
    page.wait_for_selector(".lighting-notice.error")
    require(vector("mirrorScale") == [0, 0], "Curved surface accepted")
    cancel()
    surface("floor")
    aim(640, 380)
    page.wait_for_selector(".lighting-notice.error")
    require(vector("mirrorScale") == [0, 0], "Occluded floor accepted")
    aim(640, 662)
    target()
    require(abs(vector("mirrorPoint")[1]) < 0.0005, "Picked floor center instead of visible face")
    require(vector("mirrorNormal") == [0, 1, 0], "Wrong floor normal")
    page.locator('[data-mat="roughness"]').fill("0.09")
    page.locator('[data-mat="metallic"]').fill("0.85")
    reflected = target()
    shot(page, reports / "floor.png")
    page.locator("#planeFlip").click()
    page.wait_for_selector("#planeStatus.error")
    require(page.locator("#lightAfter").evaluate("el=>el.toDataURL()") != reflected, "Backface still reflects")
    page.locator("#planeFlip").click()
    page.locator("#planeGrid").click()
    page.locator("#lightSplit").click()
    page.wait_for_selector("#lightApply:enabled")
    shot(page, reports / "reflection.png")
    page.locator("#lightApply").click()
    page.wait_for_selector("#modal", state="hidden")
    draft = inspect(run)
    require(len(draft["changes"]) == 3, draft["changes"])
    require(run.op("lighting")["runtime"]["reflectionDraws"] > 0, "No mirror draws reported")
    require(page.locator("#gamePixels").evaluate("el=>el.toDataURL()") == reflected, "Applied mirror differs")
    save(page, run)
    result = read_object(source)
    require(result["entities"][0]["mesh"]["materials"]["*"]["mirror"] == 0.9, "Wrong slot")
    require(result["environment"]["mirrorScale"] == 0.5 and "mirrorNormal" not in result["environment"], "Sparse edit")
    command(page, run, "undo")
    save(page, run)
    require(source.read_bytes() == original, "Undo did not restore the shared plane and its material")

    command(page, run, "edit", {"path": "/entities/wall/rotation", "value": [0, 17, 0]})
    press(page, "lighting")
    page.locator('[data-light-tab="ibl"]').click()
    pick()
    aim(305, 145)
    target()
    angle = math.radians(17)
    nx, nz = math.sin(angle), math.cos(angle)
    n, p = vector("mirrorNormal"), vector("mirrorPoint")
    require(math.dist(n, [nx, 0, nz]) < 0.002, n)
    require(abs(nx * p[0] + nz * (p[2] + 1.7) - 0.1) < 0.002, p)
    page.locator("#planeReset").click()
    page.wait_for_selector("#lightApply:disabled")
    cancel()
    command(page, run, "undo")
    require(not inspect(run)["dirty"], "Cancel left an edit behind")


def exercise(page, run, game, reports):
    from interval import mark

    def field(key):
        return page.locator(f'[data-light="{key}"]')

    def tab(key):
        page.locator(f'[data-light-tab="{key}"]').click()

    def apply():
        page.locator("#lightApply").click()
        page.wait_for_selector("#modal", state="hidden")
        return inspect(run)

    def pixels_same(first, second):
        return page.evaluate(
            "([a,b])=>document.querySelector(a).toDataURL()===document.querySelector(b).toDataURL()", [first, second]
        )

    source = game.path / game.game["scene"]
    original = source.read_bytes()
    initial = inspect(run)
    require(initial["runtime"]["resources"]["gpu"]["stage"]["probeVolumes"] == 1, "Wrong replayTo budget")
    command(page, run, "drive", {"steps": [{"op": "advance", "frames": 2}]})
    usage = run.op("lighting", {"query": "light"})["runtime"]
    require(usage["frame"] == 2 and usage["probeVolumes"] == 1 and not usage["projectors"], usage)
    command(page, run, "select", {"id": "lamp"})
    page.locator('#panel-inspector [data-action="lighting"]').click()
    page.wait_for_selector('[data-light-tab="light"].on')
    field("cone").fill("0")
    field("shadows").check()
    page.wait_for_selector("#lightApply:enabled")
    require(field("cookie").is_disabled(), "Point light offered an image projection")
    field("range").fill("0.005")
    page.wait_for_selector(".lighting-notice.error")
    require(page.locator("#lightApply").is_disabled(), "Accepted shadow range below 1 cm")
    page.locator('[data-restore="range"]').click()
    page.locator("#spotPreset").click()
    field("cone").fill("24")
    field("priority").fill("8")
    field("scatter").fill("0.014")
    field("cookie").select_option(ROSE)
    require(page.locator("#pointPreset").is_disabled(), "Conversion could discard a cookie")
    field("cone").fill("0")
    page.wait_for_selector(".lighting-notice.error")
    require(page.locator("#lightApply").is_disabled(), "Point light accepted a cookie")
    field("cone").fill("24")
    page.locator("#lightSplit").click()
    page.wait_for_function("document.querySelector('.lighting-budget').textContent.includes('投影 1')")
    page.wait_for_selector("#lightApply:enabled")
    require(pixels_same("#gamePixels", "#lightBefore"), "Baseline preview differs from the actual game")
    require(not pixels_same("#gamePixels", "#lightAfter"), "Projected cookie has no effect")
    page.locator("#volumeToggle").click()
    page.wait_for_selector("#trialVolume")
    shot(page, reports / "spotlight.png")
    page.locator("#volumeToggle").click()
    page.locator("#lightSplit").click()
    page.wait_for_selector("#trialVolume", state="hidden")
    shot(page, reports / "rose.png")
    lamp = apply()
    require(len(lamp["changes"]) == 4, lamp["changes"])
    usage = run.op("lighting", {"query": "rose"})
    require(usage["items"][0]["light"]["cookie"] == ROSE, usage)
    require(usage["runtime"]["spotShadows"] == 1 and usage["runtime"]["volumeLights"] == 1, usage)

    command(page, run, "select", {"id": "booth"})
    press(page, "lighting:probe")
    field("sizeX").fill("6.4")
    field("fade").fill("0.8")
    field("projected").uncheck()
    field("intensity").fill("1.05")
    page.locator("#volumeToggle").click()
    page.wait_for_selector("#trialVolume")
    shot(page, reports / "volume.png")
    tab("ibl")
    field("ibl").select_option(WARM)
    field("iblIntensity").fill("0.25")
    field("iblRotation").fill("115")
    field("iblBackground").fill("0.4")
    page.locator("#lightSplit").click()
    page.wait_for_selector("#lightApply:enabled")
    require(pixels_same("#gamePixels", "#lightBefore"), "First trial did not reproduce")
    shot(page, reports / "environment.png")
    trial = page.locator("#lightAfter").evaluate("e=>e.toDataURL()")
    mixed = apply()
    require(mixed["runtime"]["environment"]["ibl"] == WARM, "Global assignment failed")
    require(mixed["runtime"]["entities"]["booth"]["probe"]["projected"] is False, "Probe not received")
    require(trial == page.locator("#gamePixels").evaluate("e=>e.toDataURL()"), "Trial differs after apply")
    require(source.read_bytes() == original, "Source changed before save")
    press(page, "filter:probe")
    card = page.locator(f'button[data-source="{NIGHT}"]')
    card.click()
    page.wait_for_selector('#modelView[aria-busy="false"]')
    before = page.locator("#modelView").evaluate("e=>e.toDataURL()")
    page.locator("#panorama").click()
    page.wait_for_selector('#modelView[aria-busy="false"]')
    require(before != page.locator("#modelView").evaluate("e=>e.toDataURL()"), "Panorama did not render")
    page.locator("#panorama").click()
    page.wait_for_selector('#modelView[aria-busy="false"]')
    shot(page, reports / "catalog.png")
    press(page, "useEnvironment")
    require(field("ibl").input_value() == NIGHT, "Global map did not follow card")
    page.keyboard.press("Escape")
    page.wait_for_selector("#modal", state="hidden")
    require(inspect(run)["content"] == mixed["content"], "Cancel wrote a draft")
    card.click()
    page.locator("#placeName").fill("door")
    press(page, "atOrigin")
    page.wait_for_selector('[data-node="door"]')
    placed = inspect(run)
    door = placed["runtime"]["entities"]["door"]
    require(door["probe"]["map"] == NIGHT and door["position"] == [0, 2, 0], door)
    saved = save(page, run)
    actual = read_object(source)
    require(actual["entities"][-1]["probe"] == {"map": NIGHT, "size": [8, 4, 8]}, actual["entities"][-1])
    require(actual["environment"]["iblRotation"] == 115, "Wrong saved angle")
    require(len(saved["document"]["history"]) == 3, "A single trial created several undo steps")

    command(page, run, "view", {"mode": "game"})
    page.keyboard.press("F5")
    page.wait_for_selector("#studio.playing")
    page.wait_for_timeout(230)
    page.keyboard.press("F8")
    page.wait_for_selector("#note")
    mark(page, "point", [640, 360])
    paused = inspect(run)
    command(page, run, "seek", {"tick": 0})
    command(page, run, "seek", {"tick": paused["ticks"]})
    same(paused["runtime"], inspect(run)["runtime"], "F8 lost lighting on seek")
    packet = command(page, run, "feedback.save", {"note": "核对瓣形光束与两张光照图。"})
    feedback = Path(packet["result"]["file"])
    evidence = feedback.read_bytes()
    command(page, run, "resume")
    command(page, run, "pause")
    command(page, run, "view", {"mode": "scene"})
    for _ in range(3):
        command(page, run, "undo")
    save(page, run)
    require(source.read_bytes() == original, "Undo across save did not restore the exact source")
    require(feedback.read_bytes() == evidence, "Undo changed the feedback original")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--reports", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=4)
    args = parser.parse_args()
    args.work.mkdir(parents=True)
    args.reports.mkdir(parents=True)
    game = fixture(args.work)
    build = build_web(game, args.work, jobs=args.jobs)
    home = args.work / "home"
    home.mkdir()
    with server(game.path, home, build_dir=build, use_build=True) as run, browser() as web:
        page, errors = page_for(web, run)
        try:
            mirrors(page, run, game, args.reports)
            observe(page)
            exercise(page, run, game, args.reports)
        except Exception:
            shot(page, args.reports / "failure.png")
            print(errors)
            raise
        require(not errors, errors)
        page.close()
    print("Studio light and probe authoring passed")


if __name__ == "__main__":
    main()
