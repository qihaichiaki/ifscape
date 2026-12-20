"""Compare player-rendered dynamic reflections without moving the simulation."""

from base64 import b64decode
from io import BytesIO

from browser import require, shot, write_json
from editing import command, inspect, press, save
from tests.visual.reflections import fixture
from toolchain.projects.project import read_object
import numpy as np
from PIL import Image

GLOSS = "scenes/gloss.json"


def prepare(game, work):
    source = fixture(work / "reflection-source")
    for scene in (GLOSS, "scenes/curved.json"):
        write_json(game.path / scene, read_object(source.path / scene))


def pixels(url):
    with Image.open(BytesIO(b64decode(url.split(",", 1)[1]))) as image:
        return np.asarray(image.convert("RGB"))


def sample(run, state, **overrides):
    args = dict(
        image=True,
        basis="live",
        scene=state["runtime"]["scene"],
        generation=state["runtime"]["generation"],
        ticks=state["ticks"],
        at=0,
        keys=[{"at": 0, "environment": overrides}],
    )
    result = run.op("sequence.sample", args)["result"]
    return pixels(result["png"])


def ray_lights(page, run, reports):
    """Check the same trial budget when a ninth lamp enables the three-axis grid."""
    content = inspect(run)["content"]
    lamps = [dict(source="@point", id=f"lamp{i}", position=[(i % 3 - 1) * 2, 1.6, (i // 3 - 1) * 2]) for i in range(9)]
    command(page, run, "compose", {"add": lamps})
    command(page, run, "select", {"id": "lamp0"})
    inspect(run)
    live = run.op("lighting")["runtime"]
    require(live["lights"] == 9 and live["clusters"]["method"] == "axes", live)
    page.locator('#panel-inspector [data-action="lighting"]').click()
    page.wait_for_selector('[data-light-tab="light"].on')
    require(not page.locator('[data-light="pointShadowLimit"]').count(), "Unexpected cube shadow budget")
    page.locator('[data-light="shadows"]').check()
    page.locator('[data-light="sourceRadius"]').fill("0.06")
    page.wait_for_selector('#lightFrame[aria-busy="false"]')
    budget = page.locator(".lighting-budget")
    details = budget.inner_text() + budget.get_attribute("title")
    require("灯光 9" in details and "三轴分区" in details and "undefined" not in details, details)
    require(page.is_enabled("#lightApply"), "DXR source radius trial")
    shot(page, reports / "light-grid.png")
    page.keyboard.press("Escape")
    page.wait_for_selector("#modal", state="hidden")
    command(page, run, "undo")
    require(inspect(run)["content"] == content, "Lighting budget trial left an edit behind")


def exercise(page, run, game, reports, *, supported=True, method="screen"):
    def field(key):
        return page.locator(f'[data-light="{key}"]')

    def ready():
        page.wait_for_selector('#lightFrame[aria-busy="false"]')
        require(not page.locator(".lighting-notice.error").count(), page.locator(".lighting-notice").inner_text())

    def open_desk():
        press(page, "lighting")
        page.select_option("#lightSource", "game")
        page.click('[data-light-tab="ibl"]')
        page.click('[data-environment="reflections"]')
        page.check("#reflectionOnly")
        ready()

    if inspect(run)["editorScene"] != GLOSS:
        command(page, run, "scene.open", {"scene": GLOSS, "id": "floor"})
    initial = inspect(run)
    source = game.path / GLOSS
    before = source.read_bytes()
    report = run.op("lighting")
    live = report["runtime"]["reflections"]
    rays = method == "dxr"
    require(live["method"] == method, live)
    require(live["requested"] and live["supported"] == supported and live["enabled"] == supported, live)
    require((live["targetBytes"] > 0) == supported, live)
    off = sample(run, initial, reflections=0)
    on = sample(run, initial, reflections=1)
    require(np.array_equal(off, on) != supported, "Runtime and sampled reflection support disagree")
    open_desk()
    note = page.locator("#reflectionStatus")
    budget = page.locator(".lighting-budget")
    details = budget.inner_text() + budget.get_attribute("title")
    require("灯光 0" in details and "undefined" not in details and "NaN" not in details, details)
    require(("DXR" if rays else "屏幕空间") in note.inner_text(), note.inner_text())
    require(bool(field("reflectionThickness").count()) != rays, "Wrong controls for this method")
    if not supported:
        require("不支持" in note.inner_text() and not page.is_visible("#reflectionDelta"), note.inner_text())
        field("reflections").fill("0.7")
        ready()
        require(page.is_enabled("#lightApply"), "Fallback unnecessarily blocked editing")
        shot(page, reports / "reflection-fallback.png")
        page.keyboard.press("Escape")
        page.wait_for_selector("#modal", state="hidden")
        require(not inspect(run)["dirty"], "Fallback trial made an edit")
        return
    require("反射缓冲" in note.inner_text() and page.is_visible("#reflectionDelta"), note.inner_text())
    with page.expect_download() as download:
        page.click("#lightPair")
    dest = reports / "reflection-ab.png"
    download.value.save_as(dest)
    pair = np.asarray(Image.open(dest).convert("RGB"))
    width = on.shape[1]
    require(pair.shape == (on.shape[0], width * 2, 3), pair.shape)
    require(np.array_equal(pair[:, :width], off), "Reference differs from independent CLI image")
    require(np.array_equal(pair[:, width:], on), "Trial differs from independent CLI image")
    changed = np.count_nonzero(np.any(off != on, axis=-1))
    require(changed > width, "Too little reflection coverage")
    shot(page, reports / "reflection.png")
    page.click("#reflectionSwitch")
    ready()
    require(field("reflections").input_value() == "0" and "0.0%" in page.inner_text("#reflectionDelta"), "Off")
    page.click("#reflectionSwitch")
    ready()
    require(page.is_disabled("#lightApply"), "Restoring intensity left a phantom edit")
    values = dict(reflections=0.75, reflectionDistance=16, reflectionThickness=0.18, reflectionRoughness=0.62)
    if rays:
        del values["reflectionThickness"]
    for key, invalid in (
        ("reflections", 1.1),
        ("reflectionDistance", 0),
        ("reflectionThickness", 0),
        ("reflectionRoughness", 0.09),
    ):
        if key not in values:
            continue
        field(key).fill(str(invalid))
        page.wait_for_selector(".lighting-notice.error")
        require(page.is_disabled("#lightApply"), key)
        field(key).fill(str(values[key]))
        ready()
    page.click('[data-environment="panorama"]')
    ready()
    require(bool(page.locator(".plane-editor").count()) != rays, "Unexpected plane controls")
    require(page.is_visible('[data-light="ibl"]') and "原画面" in page.inner_text("#lightWipe"), "Panorama labels")
    page.click('[data-environment="reflections"]')
    ready()
    require(page.is_checked("#reflectionOnly") and inspect(run)["content"] == initial["content"], "Trial changed scene")
    page.click("#lightApply")
    page.wait_for_selector("#modal", state="hidden")
    revised = inspect(run)
    require({item["path"] for item in revised["changes"]} == {"/environment/" + k for k in values}, "Nonlocal edit")
    report = run.op("lighting")
    require(all(report["environment"][key] == value for key, value in values.items()), report)
    require(report["runtime"]["reflections"]["enabled"] and source.read_bytes() == before, "Early write")
    command(page, run, "undo")
    require(inspect(run)["content"] == initial["content"], "Controls did not undo together")
    command(page, run, "redo")
    save(page, run)
    require(all(read_object(source)["environment"][k] == v for k, v in values.items()), "Incorrect saved environment")
    command(page, run, "undo")
    save(page, run)
    require(source.read_bytes() == before, "Saved undo did not restore original bytes")
    write_json(reports / "reflection-stats.json", {"changedPixels": int(changed), "live": live})
    if rays:
        # Material mirrors remain active when both global controls are zero.
        command(page, run, "edit", {"path": "/environment/reflections", "value": 0})
        command(page, run, "select", {"id": "floor"})
        inspect(run)
        press(page, "materials")
        page.select_option("#lightSource", "game")
        require(not page.locator(".plane-editor").count(), "DXR material still needs a shared plane")
        page.locator('[data-mat="mirror"]').fill("1")
        ready()
        require("DXR" in page.inner_text("#materialReflection"), "Mirror hint")
        require("共享反射面" not in page.inner_text(".lighting-notice"), "Misleading plane warning")
        shot(page, reports / "material-mirror.png")
        page.click("#lightApply")
        page.wait_for_selector("#modal", state="hidden")
        edited = inspect(run)
        report = run.op("lighting")
        stats = report["runtime"]["reflections"]
        env = report["environment"]
        require(not env["mirrorScale"] and not env["reflections"], env)
        require(stats["requested"] and stats["enabled"] and stats["materialMirrors"] == 1, stats)
        mirror = sample(run, edited, reflections=0)
        overlap = sample(run, edited, reflections=0.6, mirrorScale=1)
        require(np.array_equal(mirror, on) and np.array_equal(mirror, overlap), "Material mirror strength")
        open_desk()
        require("材质倒影" in note.inner_text(), note.inner_text())
        # A short ray should change both halves despite the zero global value.
        field("reflectionDistance").fill("0.25")
        ready()
        short = sample(run, edited, reflections=0, reflectionDistance=0.25)
        require(not np.array_equal(short, mirror), "No response to reflection distance")
        for selector in ("#lightBefore", "#lightAfter"):
            url = page.locator(selector).evaluate("el=>el.toDataURL()")
            require(np.array_equal(pixels(url), short), f"Stale material reflection on {selector}")
        write_json(
            reports / "material-stats.json",
            {"live": stats, "distancePixels": int(np.any(short != mirror, axis=-1).sum())},
        )
        shot(page, reports / "material-pair.png")
        page.keyboard.press("Escape")
        page.wait_for_selector("#modal", state="hidden")
        command(page, run, "undo")
        command(page, run, "undo")
        require(inspect(run)["content"] == initial["content"] and source.read_bytes() == before, "Mirror undo")
        ray_lights(page, run, reports)
    command(page, run, "scene.open", {"scene": "scenes/curved.json", "id": "ball"})
    inspect(run)
    open_desk()
    shot(page, reports / "reflection-sphere.png")
    page.click("#lightSplit")
    require(not page.is_checked("#reflectionOnly") and not page.is_visible("#lightPair"), "Stale isolation")
    press(page, "dismiss")
    page.wait_for_selector("#modal", state="hidden")
    press(page, "sequence")
    page.wait_for_selector("#seqTracks")
    page.click('[data-light-tab="ibl"]')
    page.click('[data-environment="reflections"]')
    ready()
    require(not page.locator("#reflectionOnly").count(), "Sequence comparison must retain its first frame")
    page.click("#reflectionSwitch")
    ready()
    require(field("reflections").input_value() == "0", "No reflection key")
    page.click("#seqUndo")
    page.wait_for_function("()=>document.querySelector('[data-light=reflections]').value==='1'")
    page.click("#seqRedo")
    page.wait_for_function("()=>document.querySelector('[data-light=reflections]').value==='0'")
    position = page.locator("#seqAt")
    position.fill("4")
    position.press("Enter")
    position.blur()
    ready()
    field("reflections").fill("0.8")
    ready()
    position.fill("2")
    position.press("Enter")
    position.blur()
    page.wait_for_function("()=>Math.abs(+document.querySelector('[data-light=reflections]').value-.4)<1e-5")
    ready()
    shot(page, reports / "reflection-sequence.png")
    page.keyboard.press("Escape")
    page.click("#seqDiscard")
    page.wait_for_selector("#modal", state="hidden")
