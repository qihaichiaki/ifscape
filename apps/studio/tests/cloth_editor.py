"""Check actual shoulder strain and capsule placement on one held player frame."""

from math import dist
import json
import shutil
from browser import browser, page_for, require, server, shot
from editing import command, inspect, press
from apps.studio.tests.environment import ROOT
from apps.studio.transforms import rotation, mul
from toolchain.projects.project import write_json


def lantern(path):
    model = "assets/models/lamp.glb"
    shutil.copyfile(ROOT / "templates/thirdperson" / model, path / model)
    write_json(
        path / "assets/lantern.prefab.json",
        dict(
            position=[0.01, 0.08, -0.12],
            rotation=[118, 0, 0],
            scale=[0.32] * 3,
            mesh=dict(model=model),
            children=dict(glow=dict(position=[0, 0.7, 0], light=dict(color="#ffae56", intensity=0.4, range=1.2))),
        ),
    )


def ready(page):
    page.wait_for_selector('#lightFrame[aria-busy="false"]')


def exercise(page, run, reports):
    steps = [
        dict(op="key", key="M", down=True),
        dict(op="advance", frames=1),
        dict(op="key", key="M", down=False),
        dict(op="key", key="W", down=True),
        dict(op="advance", frames=32),
    ]
    command(page, run, "drive", {"steps": steps})
    command(page, run, "select", {"id": "actor"})
    report = run.op("cloth.sample", dict(id="actor", ticks=33, hulls=True))
    stats, volumes = report["stats"], report["capsules"]
    require(report["id"] == "mantle" and "path" not in report and report["solved"], "Wrong live cloth")
    require(len(volumes) == 6 and volumes[0]["nodeA"] == "spine_03", volumes)
    require(len(stats["hullSamples"]) == 6 and min(stats["hullSamples"]) > 10, stats)
    require(len(report["hulls"]) == 6 and all(8 <= len(cloud) <= 192 for cloud in report["hulls"]), "Incomplete hull")
    a, b = stats["edgePoints"]
    require(stats["stretch"] > 0 and dist(a, b) > 0.001, stats)
    require(dist(stats["edgeCenter"], [(x + y) / 2 for x, y in zip(a, b)]) < 1e-5, stats)
    require(dist(a, volumes[0]["a"]) < 0.5, "Capsule must move with the shoulder")
    require(report["markers"][0]["inFrame"], report["markers"])
    press(page, "cloth")
    ready(page)
    shot(page, reports / "cloak.png")
    page.uncheck("#clothHulls")
    require(page.locator("[data-hull]").count() == len(report["hulls"]), "Missing fitted regions")
    # The right arm is separated from the torso in this focused pose.
    box = page.locator("#lightFrame").bounding_box()
    page.mouse.click(box["x"] + box["width"] * 0.577, box["y"] + box["height"] * 0.33)
    picked = page.locator(".cloth-item.on")
    require("upperarm_r" in picked.inner_text(timeout=3000), "Missed right arm")
    page.click('[data-light-tab="stats"]')
    page.click(".cloth-peak")
    ready(page)
    shot(page, reports / "shoulder.png")
    page.click('[data-hull="0"]')
    ready(page)
    require(page.is_checked("#clothHulls"), "Focus did not restore the fitted body")
    shot(page, reports / "chest.png")
    press(page, "dismiss")
    state = inspect(run)
    require(state["ticks"] == 33 and not state["dirty"], "Inspection advanced or modified the game")


def grip(page, reports):
    """One visible lamp handle and the animated palm at the held walk frame."""
    page.click("#propDetail")
    ready(page)
    page.click('[data-guide="skeleton"]')
    page.click('[data-guide="trail"]')
    page.click('[data-grip-tool="move"]')
    ready(page)
    box = page.locator("#motionOverlay").bounding_box()

    def point(x, y):
        return box["x"] + box["width"] * x, box["y"] + box["height"] * y

    def drag(start, end, abort=False):
        page.mouse.move(*point(*start))
        page.mouse.down()
        page.mouse.move(*point(*end), steps=5)
        if abort:
            page.keyboard.press("Escape")
        page.mouse.up()
        ready(page)

    def offsets():
        return [float(v.input_value()) for v in page.locator("[data-offset]").all()]

    def read():
        return [json.loads(line.split(" ", 1)[1]) for line in page.inner_text("#gripPosition").splitlines()]

    first = offsets()
    axis = (0.58, 0.535), (0.626, 0.482)
    drag(*axis, abort=True)
    require(offsets() == first, "Escape lost the original socket")
    drag(*axis)
    require(offsets()[0] > first[0] + 0.02 and offsets()[1:] == first[1:], offsets())
    page.click("#gripUndo")
    ready(page)
    require(offsets() == first, "Move did not undo")
    page.click("#gripPick")
    ready(page)
    page.mouse.click(*point(0.493, 0.426))
    page.wait_for_selector("#gripAlign")
    ready(page)
    page.click("#gripAlign")
    ready(page)
    page.select_option("#gripSpace", "item")
    page.click('[data-grip-tool="rotate"]')
    ready(page)
    local, target = read()
    require(target == [0, 0, 0] and 0.25 < local[1] < 0.45, (local, target))
    aligned = offsets()
    drag((0.476, 0.308), (0.52, 0.428))
    require(dist(offsets(), aligned) > 0.04 and read() == [local, target], "Rotation displaced the held point")
    page.click("#gripSurface")
    ready(page)
    page.mouse.click(*point(0.507, 0.51))
    page.wait_for_selector('#gripSurface[aria-pressed="false"]')
    ready(page)
    new, target = read()
    require(local == new and 0.05 < dist(target, [0, 0, 0]) < 0.1, (new, target))
    page.click('[data-grip-tool="rotate"]')
    ready(page)
    shot(page, reports / "grip.png")
    return local, target


def outfit(page, run, reports):
    command(page, run, "select", {"id": "actor"})
    initial = inspect(run)
    press(page, "motion")
    ready(page)
    page.click('[data-light-tab="bones"]')
    page.click("#propTools summary")
    page.select_option("#propSource", "*prefab:mantle")
    page.wait_for_selector("#propQueue")
    ready(page)
    offsets = [float(v.input_value()) for v in page.locator("[data-offset]").all()]
    require("spine_03" in page.inner_text("#propApply") and offsets == [0, 0.136, -0.185], offsets)
    page.click("#propQueue")
    page.fill("#boneFilter", "hand_r")
    page.click('[data-bone][title="hand_r"] span')
    page.select_option("#propSource", "*prefab:lantern")
    page.wait_for_selector("#propQueue")
    ready(page)
    shot(page, reports / "outfit.png")
    local, anchor = grip(page, reports)
    page.click('[data-recall="0"]')
    page.click("#outfit summary")
    page.click("#gearCapture")
    page.wait_for_function("() => document.querySelector('#gearData').value.length > 10")
    recipe = json.loads(page.input_value("#gearData"))
    lamp = next(v for v in recipe["items"] if v["parentNode"] == "hand_r")
    require(dist(lamp["grip"], local) < 1e-5 and dist(lamp["position"], anchor) < 1e-5, "Grip lost from outfit")
    page.click("#gearFit")
    page.wait_for_selector("#gearLoad:visible")
    require(page.locator("[data-gear]").count() >= 12, "Cloth capsules absent from outfit")
    paired = {k: page.locator(f'[aria-label="{k} 的目标骨骼"]') for k in ("spine_03", "hand_r")}
    for first, second in (("hand_r", "spine_03"), ("spine_03", "hand_r")):
        for field, target in zip(paired.values(), (first, second)):
            field.click()
            page.locator(f'[data-bone][title="{target}"] span').click()
        require([field.input_value() for field in paired.values()] == [first, second], "Wrong active mapping")
    page.click("#gearFit")
    page.click("#gearLoad")
    page.wait_for_selector("#propQueue")
    page.click("#motionNext")
    ready(page)
    require(inspect(run)["content"] == initial["content"], "Trial changed the draft")
    page.click("#propApply")
    page.wait_for_selector("#modal", state="hidden")
    draft = inspect(run)["document"]["values"]["entities"]
    require(draft["actor_mantle"]["parentNode"] == "spine_03", "Wrong cloak socket")
    require(draft["actor_lantern"]["parentNode"] == "hand_r", "Wrong lamp socket")
    require(draft["actor_lantern/glow"]["parent"] == "actor_lantern", "Lost grouped light")
    prop = draft["actor_lantern"]
    delta = mul(rotation(prop["rotation"]), [x * s for x, s in zip(local, prop["scale"])])
    require(dist([p + d for p, d in zip(prop["position"], delta)], anchor) < 1e-5, "Grip drifted in scene")


def adjust(page, run, reports):
    command(page, run, "select", {"id": "actor_mantle"})
    press(page, "cloth")
    ready(page)
    page.click('[data-light-tab="volumes"]')
    page.click('[data-volume="0"]')
    page.fill("#capRadius", "315")
    ready(page)
    page.click("#capAdd")
    ready(page)
    shot(page, reports / "bones.png")
    box = page.locator("#lightFrame").bounding_box()

    def attach(x, y, expected):
        page.mouse.click(box["x"] + box["width"] * x, box["y"] + box["height"] * y)
        page.wait_for_function("key=>document.querySelector('#capNode')?.value===key", arg=expected)

    attach(0.438, 0.275, "upperarm_l")
    page.click('[data-end="B"]')
    page.click("#capPick")
    attach(0.402, 0.422, "lowerarm_l")
    page.click("#lightApply:enabled")
    page.wait_for_selector("#modal", state="hidden")
    command(page, run, "drive", {"steps": [dict(op="advance", frames=3)]})
    report = run.op("cloth.sample", dict(id="actor_mantle"))
    require(report["path"] == "/entities/actor_mantle/mesh/cloth/capsules", report.get("path"))
    arm = report["authored"][-1]
    require((arm["nodeA"], arm["nodeB"]) == ("upperarm_l", "lowerarm_l"), arm)
    overlap = report["stats"].get("pinOverlap")
    require(overlap and overlap["capsule"] == 0 and overlap["depth"] > 0.1, report["stats"])
    press(page, "cloth")
    ready(page)
    page.wait_for_selector('[data-mark="pinOverlap"]')
    shot(page, reports / "overlap.png")
    press(page, "dismiss")
    command(page, run, "undo")
    require(len(run.op("cloth.sample", dict(id="actor_mantle"))["authored"]) == 6, "Capsules survived undo")
    command(page, run, "undo")
    require(not inspect(run)["dirty"], "Outfit should undo as a unit")


def run_cloth(game, build, work, reports):
    home = work / "tailor"
    home.mkdir()
    with server(game.path, home, target="windows", build_dir=build, use_build=True) as run, browser() as web:
        page, errors = page_for(web, run)
        try:
            exercise(page, run, reports)
            outfit(page, run, reports)
            adjust(page, run, reports)
            require(not errors, errors)
        except Exception:
            shot(page, reports / "cloth-failure.png")
            print(errors)
            raise
        page.close()
