"""Check actual shoulder strain and capsule placement on one held player frame."""

from math import dist
from browser import browser, page_for, require, server, shot
from editing import command, inspect, press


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
    report = run.op("cloth.sample", dict(id="actor", ticks=33))
    stats, volumes = report["stats"], report["capsules"]
    require(report["id"] == "mantle" and "path" not in report and report["solved"], "Wrong live cloth")
    require(len(volumes) == 6 and volumes[0]["nodeA"] == "spine_03", volumes)
    a, b = stats["edgePoints"]
    require(stats["stretch"] > 0 and dist(a, b) > 0.001, stats)
    require(dist(stats["edgeCenter"], [(x + y) / 2 for x, y in zip(a, b)]) < 1e-5, stats)
    require(dist(a, volumes[0]["a"]) < 0.5, "Capsule must move with the shoulder")
    require(report["markers"][0]["inFrame"], report["markers"])
    press(page, "cloth")
    ready(page)
    shot(page, reports / "cloak.png")
    # The right arm is separated from the torso in this focused pose.
    box = page.locator("#lightFrame").bounding_box()
    page.mouse.click(box["x"] + box["width"] * 0.577, box["y"] + box["height"] * 0.33)
    picked = page.locator(".cloth-item.on")
    require("upperarm_r" in picked.inner_text(timeout=3000), "Missed right arm")
    page.click('[data-light-tab="stats"]')
    page.click(".cloth-peak")
    ready(page)
    shot(page, reports / "shoulder.png")
    press(page, "dismiss")
    state = inspect(run)
    require(state["ticks"] == 33 and not state["dirty"], "Inspection advanced or modified the game")


def adjust(page, run, reports):
    command(page, run, "select", {"id": "cloak"})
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
    report = run.op("cloth.sample", dict(id="cloak"))
    require(report["path"] == "/entities/cloak/mesh/cloth/capsules", report.get("path"))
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
    require(len(run.op("cloth.sample", dict(id="cloak"))["authored"]) == 6, "Capsules survived undo")


def run_cloth(game, build, work, reports):
    home = work / "tailor"
    home.mkdir()
    with server(game.path, home, target="windows", build_dir=build, use_build=True) as run, browser() as web:
        page, errors = page_for(web, run)
        try:
            exercise(page, run, reports)
            item = dict(id="cloak", source="prefab:mantle", parent="actor", parentNode="spine_03")
            command(page, run, "compose", {"add": [item]})
            adjust(page, run, reports)
            require(not errors, errors)
        except Exception:
            shot(page, reports / "cloth-failure.png")
            print(errors)
            raise
        page.close()
