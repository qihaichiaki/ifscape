"""Compare player-rendered screen reflections without moving the simulation."""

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
    return np.asarray(Image.open(BytesIO(b64decode(result["png"].split(",", 1)[1]))).convert("RGB"))


def exercise(page, run, game, reports, *, supported=True):
    def field(key):
        return page.locator(f'[data-light="{key}"]')

    def ready():
        page.wait_for_selector('#lightFrame[aria-busy="false"]')
        require(not page.locator(".lighting-notice.error").count(), page.locator(".lighting-notice").inner_text())

    def open_desk():
        press(page, "lighting")
        page.select_option("#lightSource", "game")
        page.click('[data-light-tab="ibl"]')
        page.click('[data-environment="screen"]')
        page.check("#reflectionOnly")
        ready()

    if inspect(run)["editorScene"] != GLOSS:
        command(page, run, "scene.open", {"scene": GLOSS, "id": "floor"})
    initial = inspect(run)
    source = game.path / GLOSS
    before = source.read_bytes()
    report = run.op("lighting")
    live = report["runtime"]["screenReflections"]
    require(live["requested"] and live["supported"] == supported and live["enabled"] == supported, live)
    require((live["targetBytes"] > 0) == supported, live)
    off = sample(run, initial, screenReflections=0)
    on = sample(run, initial, screenReflections=1)
    require(np.array_equal(off, on) != supported, "Runtime and sampled reflection support disagree")
    open_desk()
    note = page.locator("#reflectionStatus")
    if not supported:
        require("不支持" in note.inner_text() and not page.is_visible("#reflectionDelta"), note.inner_text())
        field("screenReflections").fill("0.7")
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
    require(field("screenReflections").input_value() == "0" and "0.0%" in page.inner_text("#reflectionDelta"), "Off")
    page.click("#reflectionSwitch")
    ready()
    require(page.is_disabled("#lightApply"), "Restoring intensity left a phantom edit")
    values = dict(screenReflections=0.75, reflectionDistance=16, reflectionThickness=0.18, reflectionRoughness=0.62)
    for key, invalid in (
        ("screenReflections", 1.1),
        ("reflectionDistance", 0),
        ("reflectionThickness", 0),
        ("reflectionRoughness", 0.09),
    ):
        field(key).fill(str(invalid))
        page.wait_for_selector(".lighting-notice.error")
        require(page.is_disabled("#lightApply"), key)
        field(key).fill(str(values[key]))
        ready()
    page.click('[data-environment="panorama"]')
    ready()
    require(page.is_visible('[data-light="ibl"]') and "原画面" in page.inner_text("#lightWipe"), "Panorama labels")
    page.click('[data-environment="screen"]')
    ready()
    require(page.is_checked("#reflectionOnly") and inspect(run)["content"] == initial["content"], "Trial changed scene")
    page.click("#lightApply")
    page.wait_for_selector("#modal", state="hidden")
    revised = inspect(run)
    require({item["path"] for item in revised["changes"]} == {"/environment/" + k for k in values}, "Nonlocal edit")
    report = run.op("lighting")
    require(all(report["environment"][key] == value for key, value in values.items()), report)
    require(report["runtime"]["screenReflections"]["enabled"] and source.read_bytes() == before, "Early write")
    command(page, run, "undo")
    require(inspect(run)["content"] == initial["content"], "Controls did not undo together")
    command(page, run, "redo")
    save(page, run)
    require(all(read_object(source)["environment"][k] == v for k, v in values.items()), "Incorrect saved environment")
    command(page, run, "undo")
    save(page, run)
    require(source.read_bytes() == before, "Saved undo did not restore original bytes")
    write_json(reports / "reflection-stats.json", {"changedPixels": int(changed), "live": live})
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
    page.click('[data-environment="screen"]')
    ready()
    require(not page.locator("#reflectionOnly").count(), "Sequence comparison must retain its first frame")
    page.click("#reflectionSwitch")
    ready()
    require(field("screenReflections").input_value() == "0", "No reflection key")
    page.click("#seqUndo")
    page.wait_for_function("()=>document.querySelector('[data-light=screenReflections]').value==='1'")
    page.click("#seqRedo")
    page.wait_for_function("()=>document.querySelector('[data-light=screenReflections]').value==='0'")
    position = page.locator("#seqAt")
    position.fill("4")
    position.press("Enter")
    position.blur()
    ready()
    field("screenReflections").fill("0.8")
    ready()
    position.fill("2")
    position.press("Enter")
    position.blur()
    page.wait_for_function("()=>Math.abs(+document.querySelector('[data-light=screenReflections]').value-.4)<1e-5")
    ready()
    shot(page, reports / "reflection-sequence.png")
    page.keyboard.press("Escape")
    page.click("#seqDiscard")
    page.wait_for_selector("#modal", state="hidden")
