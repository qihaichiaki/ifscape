"""Fit a region around an actual lens and measure a held receiver under focused sunlight."""

from browser import require, shot, write_json
from editing import command, inspect, save
from tests.visual.caustics import fixture
from toolchain.projects.project import read_object

SCENE = "scenes/optic.json"


def prepare(game, work):
    source = fixture(work / "optical-source")
    scene = read_object(source.path / "scenes/lens.json")
    scene["environment"].pop("caustics")
    for obj in scene["entities"]:
        name = obj["mesh"]["model"]
        target = "assets/optic-" + name.split("/")[-1]
        with (game.path / target).open("xb") as out:
            out.write((source.path / name).read_bytes())
        obj["mesh"]["model"] = target
    write_json(game.path / SCENE, scene)


def exercise(page, run, game, reports):
    command(page, run, "scene.open", {"scene": SCENE, "id": "lens"})
    first = inspect(run)
    before = (game.path / SCENE).read_bytes()
    require(first["document"]["values"]["environment"]["caustics"] is False, "unrequested sunlight region")
    w, h = game.game["width"], game.game["height"]
    # The camera is orthographic. A 1.14 m displacement on Z moves
    # 0.8 * 1.14 m to the left, independent of the test host's aspect ratio.
    lens = [int(w / 2 - 0.8 * 1.14 * h / 3.2), h // 2]
    center = [w // 2, h // 2]
    samples = run.op("pixel", dict(view="game", pixels=[lens, center]))["samples"]
    require([s["surface"]["entity"] for s in samples] == ["lens", "screen"], "wrong receivers")
    fit = run.op(
        "lighting",
        dict(only="caustics", id="lens", glass=samples[0]["position"], receiver=samples[1]["position"], resolution=512),
    )
    region = fit["caustics"]
    require(region["at"][2] > 0 and fit["sunDirection"][2] > 0.99 and fit["fullRadius"] > region["at"][2], fit)
    trial = run.op("pixel", dict(point=center, caustics=region, compare=True))
    beam = trial["samples"][0]["direct"][1]
    require(beam > 5 * trial["before"]["samples"][0]["direct"][1], "light failed to converge")
    require(trial["causticsStats"]["rays"] == 512**2 and not trial["before"]["causticsStats"]["enabled"], trial)
    # A 6-degree tilt deflects the bright spot, and the first cone sample
    # brings it back onto the receiver without changing the saved direction.
    sweep = run.op(
        "pixel",
        dict(point=center, caustics=region, searchSun={"degrees": 6}, sun=dict(direction=[0.10452846, 0, 0.9945219])),
    )
    result = sweep["searchSun"]
    require(result["improved"] and 9 <= result["draws"] <= 10, result)
    require(result["best"]["gain"] > 0 and result["best"]["direction"][2] > 0.999, result)
    require(sweep["before"]["sun"] == sweep["sun"], "direct-light baseline used a different direction")
    require(len(result["points"]) == 5 and result["points"][0] == center, result)
    write_json(reports / "caustic-search.json", result)
    shot_stats = run.op("lighting.sample", dict(environment=dict(caustics=region)))["result"]
    require(shot_stats["lighting"]["caustics"]["enabled"], shot_stats)
    require(inspect(run)["content"] == first["content"], "diagnostics edited scene")

    def click(selector, p):
        b = page.locator(selector).bounding_box()
        page.mouse.click(b["x"] + (p[0] + 0.5) * b["width"] / w, b["y"] + (p[1] + 0.5) * b["height"] / h)

    def ready():
        page.wait_for_selector("#lightFrame[aria-busy=false]")
        require(not page.is_visible(".lighting-notice.error"), page.inner_text(".lighting-notice"))

    page.click("#pixelTool")
    page.wait_for_selector("#pxCenter")
    click("#scenePixels", lens)
    page.wait_for_selector("h3:text('透射表面')")
    page.click("[data-pixel-sun]")
    page.wait_for_selector("#caustics")
    ready()
    page.click('[data-zone="glass"]')
    click("#lightFrame", center)
    page.wait_for_selector("#caustHint.warning")
    click("#lightFrame", lens)
    page.wait_for_selector('[data-zone="receiver"][aria-pressed="true"]')
    click("#lightFrame", center)
    page.wait_for_selector("#caustParams:visible")
    ready()
    require(page.is_visible("#trialVolume"), "missing coverage overlay")
    shot(page, reports / "caustic-volume.png")
    page.select_option("#caustLevel", "512")
    page.click("#caustCompare")
    page.wait_for_selector("#lightFrame.paired")
    page.wait_for_selector("#caustDelta:visible")
    ready()
    require(page.locator("#lightWipe span").all_text_contents() == ["直透", "聚焦"], "wrong baseline")
    require(page.is_hidden("#trialVolume"), "gizmos over measured points")

    def measure():
        page.click("#caustRead")
        page.wait_for_function("""()=>document.querySelector('#caustProbe output').textContent.includes('聚焦')""")
        return float(page.inner_text("#caustProbe output").splitlines()[-1].split()[2])

    initial = measure()
    require(initial > 1, "no focused sunlight")
    shot(page, reports / "caustic-light.png")
    page.click("#caustSearch")
    page.wait_for_function("""()=>document.querySelector('#caustProbe output').textContent.includes('保留原方向')""")
    require(page.is_hidden("#caustUse"), "suggested a weaker sun direction for a centered lens")
    azimuth = '[data-light="azimuth"]'
    page.fill(azimuth, "6")
    ready()
    page.click("#caustSearch")
    page.wait_for_selector("#caustUse:visible")
    require(float(page.input_value(azimuth)) == 6, "suggestion overwritten without preview")
    shot(page, reports / "caustic-suggestion.png")
    page.click("#caustUse")
    ready()
    require(abs(float(page.input_value(azimuth))) < 0.001, "preview did not aim the sun")
    require(page.is_hidden("#caustUse") and inspect(run)["content"] == first["content"], "stale or committed preview")
    page.fill('[data-light="intensity"]', "0.5")
    ready()
    require(not page.inner_text("#caustProbe output"), "measurement survived a light edit")
    require(0.48 < measure() / initial < 0.52, "meter ignored trial intensity")
    page.uncheck('[data-light="shadows"]')
    ready()
    require(page.is_disabled("#caustRead") and "阴影" in page.inner_text("#caustStats"), "no shadow diagnostic")
    page.check('[data-light="shadows"]')
    radius = 'input[data-caust="radius"][type="number"]'
    page.fill(radius, "0.1")
    ready()
    require("区域外" in page.inner_text("#caustHint"), "outside glass reported as inside")
    page.fill(radius, "0")
    page.wait_for_selector(".lighting-notice.error")
    require(page.is_disabled("#lightApply"), "invalid radius applied")
    page.fill(radius, "1.2")
    ready()
    page.click("#lightApply:not(:disabled)")
    page.wait_for_selector("#modal", state="hidden")
    saved = inspect(run)
    require(saved["runtime"]["resources"]["gpu"]["stage"]["caustics"]["enabled"], "trial lost after remount")
    require((game.path / SCENE).read_bytes() == before, "early write")
    save(page, run)
    mapped = read_object(game.path / SCENE)["environment"]
    require(mapped["caustics"]["resolution"] == 512 and mapped["intensity"] == 0.5, "settings were not saved")
    command(page, run, "undo")
    save(page, run)
    require((game.path / SCENE).read_bytes() == before, "undo did not restore exact source")
