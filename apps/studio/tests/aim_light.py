"""Aim real Studio lights at authored models and sample the exact same D3D12 frame."""

from base64 import b64decode
from io import BytesIO
import math

from PIL import Image, ImageChops, ImageStat
from browser import require, shot
from editing import command, inspect, point, press, save
from shell import wait_revision
from apps.studio.transforms import pose


def image(url):
    data = b64decode(url.split(",", 1)[1])
    return Image.open(BytesIO(data)).convert("RGB")


def aimed(state, key, target):
    origin, axes, _ = pose(state["document"]["values"]["entities"], key, {})
    ray = [x - y for x, y in zip(origin, target)]
    z = axes[2]
    require(math.dist([x / math.hypot(*ray) for x in ray], [x / math.hypot(*z) for x in z]) < 2e-6, (key, z, ray))
    return origin


def exercise(page, run, reports):
    # Reuse the staging shot and runtime. One fixture, no second native build.
    page.set_viewport_size({"width": 1600, "height": 900})
    command(page, run, "view", {"camera": {}, "mode": "scene"})
    start = inspect(run)
    offer = run.op("describe")
    require("aimLight" in offer["operations"] and offer["lighting"]["positionLight"]["op"] == "aimLight", offer.keys())
    post = [810, 280]
    courier = [542, 242]

    def sample(**args):
        return run.op("aimLight", args)["result"]

    for args, expected in (
        (dict(point=[2, 2]), "missing_surface"),
        (dict(point=post, ticks=1), "wrong_tick"),
        (dict(point=post, target="courier"), "invalid_light"),
        (dict(target="point", id="point"), "invalid_light"),
        (dict(id="lamp", target="postbox"), "missing_light"),
        (dict(target="postbox", orbit={"distance": 0}), "invalid_light"),
        (dict(target="courier", fromPoint=post, orbit={}), "invalid_light"),
        (dict(target="courier", fromPoint=post, offset=50), "invalid_light"),
        (dict(target="courier", light={"cookie": "assets/absent.png"}), "invalid_light"),
        (dict(at=[0, 0, 0], position=[0, 0, 0]), "invalid_light"),
        (dict(point=post, light={"cone": 90}), "invalid_light"),
    ):
        error = run.op("aimLight", args, code=1)["error"]
        require(error["code"] == expected, (args, error))

    trial = sample(point=post, id="point", light={"cone": 18}, image=True)
    require(trial["target"]["id"] == "postbox" and trial["target"]["material"], trial["target"])
    require(abs(trial["diameter"] - 2 * trial["distance"] * math.tan(math.radians(18))) < 1e-6, trial["diameter"])
    require(0 < trial["coreDiameter"] < trial["diameter"], "Missing penumbra")
    require(sample(target="postbox", light={"range": 1})["diameter"] == 0, "Forgot sphere cutoff")
    first = sample(target="courier", image=True, view="game")
    require(first["target"]["kind"] == "center" and first["add"][0]["source"] == "@spot", first["target"])
    before = image(run.op("capture", {"view": "game"})["result"]["png"])
    after = image(first["png"])
    delta = ImageChops.difference(before, after)
    require(max(ImageStat.Stat(delta.crop((490, 180, 597, 333))).mean) > 3, "Lamp failed to illuminate the subject")
    require(max(ImageStat.Stat(delta.crop((20, 10, 90, 60))).mean) < 1, "Lamp changed the background")
    mounted = sample(target="courier", fromPoint=post, offset=0.17)
    require(mounted["source"]["id"] == "postbox", mounted)
    require(abs(math.dist(mounted["origin"], mounted["source"]["world"]) - 0.17) < 1e-6, mounted)
    require(run.state()["revision"] == start["revision"], "A sample edited the draft")
    command(page, run, "compose", {"add": first["add"]})
    now = inspect(run)
    aimed(now, now["selection"], first["target"]["world"])
    command(page, run, "undo")

    # Preserve a reflected, rotated, non-uniform parent, signed child scale
    # and a name containing JSON pointer separators.
    key = "下弦/灯~2"
    lamp = {"source": "@spot", "parent": "frame", "id": key, "scale": [1, 1, -1.3]}
    command(page, run, "compose", {"add": [lamp]})
    inspect(run)
    result = sample(id=key, point=post, position=[0.9, 2.7, 1.2])
    require(result["changes"][0]["path"].startswith("/entities/下弦~1灯~02/"), result)
    command(page, run, "edit", {"changes": result["changes"]})
    origin = aimed(inspect(run), key, result["target"]["world"])
    require(math.dist(origin, [0.9, 2.7, 1.2]) < 1e-6, origin)
    command(page, run, "undo")
    command(page, run, "undo")

    def ready():
        page.wait_for_selector('#lightFrame[aria-busy="false"]')

    def hit(pixel, label):
        page.mouse.click(*point(page, *pixel, "#lightFrame"))
        page.wait_for_function("s=>document.querySelector('#aimReach').textContent.includes(s)", arg=label)
        ready()

    def apply():
        revision = run.state()["revision"]
        page.click("#lightApply")
        page.wait_for_selector("#modal", state="hidden")
        wait_revision(page, {"revision": revision + 1})
        return inspect(run)

    command(page, run, "select", {"id": "point"})
    press(page, "lighting")
    ready()
    require(not page.is_visible(".lighting-notice.error"), page.inner_text(".lighting-notice"))
    page.click("#spotPreset")
    ready()
    require(page.is_enabled("#lightApply"), "Existing lamp must remain editable without a target")
    page.fill("[data-light=cone]", "18")
    page.click("#aimLight")
    ready()
    hit(post, "postbox")
    page.fill("[data-light=range]", "1")
    ready()
    require("超出" in page.inner_text("#aimReach"), "No range warning")
    page.click("[data-restore=range]")
    page.click("#aimOff")
    ready()
    require(page.inner_text("#lightWipe span:first-child") == "关闭此灯", "Wrong reference image")
    require(62 <= float(page.input_value("#lightWipe input")) <= 65, "Wipe missed the subject")
    shot(page, reports / "aim-post.png")
    state = apply()
    origin = aimed(state, "point", trial["target"]["world"])
    require(origin == trial["origin"], "Aiming moved the original lamp")

    command(page, run, "select", {"id": "courier"})
    press(page, "fillLight")
    ready()
    require("中心" in page.inner_text("#aimReach"), "Selected mesh was not targeted")
    page.select_option("#aimKind", "source")
    page.fill("#aimOffset", "0.17")
    ready()
    hit(post, "postbox → courier")
    distance = float(page.input_value("[data-arm=distance]"))
    require(abs(distance - mounted["distance"]) < 0.001, "Point-picked light source disagrees with CLI")
    shot(page, reports / "aim-source.png")
    page.select_option("#aimKind", "surface")
    ready()
    page.mouse.click(*point(page, *post, "#lightFrame"))
    page.keyboard.press("Escape")
    page.wait_for_selector("#modal", state="hidden")
    require(inspect(run)["content"] == state["content"], "Dismissing a pick edited the scene")
    press(page, "fillLight")
    ready()
    hit(courier, "clay")
    page.mouse.move(*point(page, 600, 420, "#lightFrame"))
    page.mouse.down()
    page.mouse.move(*point(page, 808, 352, "#lightFrame"), steps=8)
    page.mouse.up()
    page.mouse.wheel(0, -160)
    page.wait_for_function("()=>Number(document.querySelector('[data-arm=distance]').value)<2.5")
    ready()
    arm = {k: float(page.input_value(f"[data-arm={k}]")) for k in ("azimuth", "elevation", "distance")}
    require(arm["azimuth"] > 0 and arm["elevation"] > 30, arm)
    shot(page, reports / "aim-courier.png")
    expected = sample(point=courier, orbit=arm)
    page.click("#volumeToggle")
    ready()
    require(page.is_visible("#trialVolume"), "Missing range guide")
    page.set_viewport_size({"width": 1060, "height": 670})
    require(page.locator(".lighting-fields").evaluate("p=>p.scrollWidth<=p.clientWidth+1"), "Overflowing controls")
    shot(page, reports / "aim-compact.png")
    current = apply()
    origin = aimed(current, current["selection"], expected["target"]["world"])
    require(math.dist(origin, expected["origin"]) < 0.001, "Viewport and agent used different light poses")
    save(page, run)
    command(page, run, "undo")
    require(inspect(run)["content"] == state["content"], "One undo must remove the new light")
    command(page, run, "undo")
    restored = save(page, run)
    require(restored["stamp"] == start["stamp"], "Undo across saves lost original bytes")
