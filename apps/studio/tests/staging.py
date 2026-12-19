"""Real WebGL staging, observer isolation, F8 and protected save on a new template copy."""

import argparse
from pathlib import Path

from browser import ROOT, browser, server, require, page_for, shot, write_json
from editing import command, drag, inspect, point, press, save
from fixtures import build_web
from interval import mark
from apps.studio.examples import copy_game
from toolchain.projects.project import read_object


def fixture(work):
    game = copy_game(ROOT / "templates/basic3d", work / "game")
    path = game.path / game.game["scene"]
    data = read_object(path)
    data["camera3d"] = {"eye": [0, 4.8, 10.5], "target": [0, 1, 0], "fov": 44}
    data["entities"][1].update(position=[-2.1, 0.8, 0], scale=[1.6] * 3)
    data["entities"] += [
        {
            "id": "sphere",
            "position": [1.5, 0.7, 0.5],
            "scale": [1.4] * 3,
            "mesh": {"model": "@sphere", "color": "#ec7552", "roughness": 0.37},
        },
        {
            "id": "child",
            "parent": "cube",
            "position": [0, 0.78, 0],
            "scale": [0.5] * 3,
            "mesh": {"model": "@cube", "color": "#ffbf65"},
        },
        {
            "id": "pillar",
            "position": [2.6, 1.75, -2],
            "scale": [1.25, 3.5, 1.25],
            "mesh": {"model": "@cube", "color": "#5882d3"},
        },
        {"id": "lantern", "position": [0, 2.1, 1.3], "light": {"color": "#ffd29e", "range": 4, "intensity": 2}},
    ]
    data["ocean"] = {"height": -1, "waveHeight": 0.18}
    write_json(path, data)
    return game


def observe(page, run):
    """Actual transient API. Invalid replacements must fail before drawing or mutating."""
    frame = next(f for f in page.frames if "/game/" in f.url)

    def request(**params):
        return frame.evaluate("a=>ifscape.control({op:'observe',...a})", params)

    start = inspect(run)
    loc = [480, 370]
    require(request(point=loc)["pick"]["id"] == "cube", "Missed original object")
    trial = request(
        point=loc,
        previews=[
            {"id": "cube", "position": [-12, 1, 0]},
            {"id": "lantern", "light": {"intensity": 18}},
        ],
        environment={"exposure": 1},
        ocean={"waveHeight": 0.4},
    )
    require(trial["ok"] and trial["pick"]["id"] != "cube", trial)
    for invalid in (
        {"previews": [{"id": "cube"}, {"id": "cube"}]},
        {"previews": [{"id": "cube", "light": {"range": 3}}]},
        {"previews": [{"id": "lantern", "light": {"range": -1}}]},
        {"ocean": {"clarity": 0}},
        {"environment": {"exposure": 24}},
        {"environment": {"notASetting": 0}},
    ):
        require(not request(**invalid)["ok"], invalid)
    require(request(point=loc)["pick"]["id"] == "cube", "Preview persisted")
    require(inspect(run)["runtime"] == start["runtime"], "Observer changed the simulation")


def stage(page, run, out):
    def action(name):
        press(page, name)
        page.wait_for_timeout(240)

    def undo():
        action("undo")
        require(not inspect(run)["dirty"], "Group edit did not undo together")

    page.locator('[data-node="cube"]').click()
    page.wait_for_selector('[data-node="cube"].selected')
    drag(page, point(page, 660, 300), point(page, 855, 420), modifier="Shift")
    require(run.state()["selectedIds"] == ["cube", "sphere"], "Centre marquee failed")
    page.keyboard.down("Control")
    drag(page, point(page, 660, 300), point(page, 855, 420), modifier="Shift")
    page.keyboard.up("Control")
    require(run.state()["selectedIds"] == ["cube"], "Marquee subtraction failed")
    drag(page, point(page, 855, 420), point(page, 660, 300), modifier="Shift")
    require("ground" in run.state()["selectedIds"], "Crossing marquee failed")

    for i, key in enumerate(("cube", "child", "sphere")):
        page.locator(f'[data-node="{key}"]').click(modifiers=["Shift"] if i else [])
        page.wait_for_selector(f'[data-node="{key}"].primary-node')
    require(run.state()["selectedIds"] == ["cube", "child", "sphere"], "Selection order changed")
    shot(page, out / "arrange.png")
    page.locator('[data-offset="0"]').fill("1.25")
    page.locator('[data-offset="1"]').fill(".5")
    page.locator('[data-offset="2"]').fill("-1")
    page.locator('[data-offset="2"]').press("Enter")
    page.wait_for_selector('[data-action="undo"]:not(:disabled)')
    s = inspect(run)
    require(len(s["changes"]) == 2 and s["document"]["history"][-1]["label"] == "整体偏移", s["changes"])
    require(s["document"]["values"]["entities"]["child"]["position"] == [0, 0.78, 0], "Double transform")
    undo()
    action("arrange:y")
    require(inspect(run)["document"]["world"]["cube"]["position"][1] == 0.7, "Wrong primary")
    undo()
    action("arrange:surface")
    page.keyboard.press("Escape")
    require(page.locator("#placeHint").is_hidden() and not run.state()["dirty"], "Placement cancel")
    action("arrange:surface")
    page.mouse.click(*point(page, 640, 500))
    page.wait_for_timeout(300)
    s = inspect(run)
    require(len(s["changes"]) == 2 and "ground" in s["document"]["history"][-1]["label"], s["changes"])
    undo()
    action("focus")
    x, y = point(page, 640, 360)
    for tool, start, end in [
        ("move", (38, 0), (113, 11)),
        ("move", (23, -22), (67, -38)),
        ("rotate", (39, 38), (-6, 54)),
        ("scale", (0, 0), (32, -8)),
    ]:
        action("tool:" + tool)
        drag(page, (x + start[0], y + start[1]), (x + end[0], y + end[1]), modifier="Control")
        changes = inspect(run)["changes"]
        require(len(changes) == (2 if tool == "move" else 4), changes)
        require(not any("child" in row["path"] for row in changes), changes)
        if tool == "move":
            p = changes[0]
            delta = [round(v - u, 5) for v, u in zip(p["value"], p["before"])]
            require(delta == ([1, 0, 0] if start[1] == 0 else [0.5, 0.25, 0]), delta)
        undo()
    command(page, run, "view", {"camera": {}})
    command(page, run, "tool", {"name": "move"})


def trial(page, run, game, out):
    scene = game.path / game.game["scene"]
    original = scene.read_bytes()
    command(page, run, "select", {"id": "lantern"})
    current = inspect(run)
    open_desk = page.locator('#viewbar [data-action="lighting"]')
    open_desk.click()
    page.locator('[data-light="intensity"]').fill("17.5")
    page.locator('[data-light-tab="sun"]').click()
    page.locator('[data-preset="2"]').click()
    page.locator("#lightSplit").click()
    page.locator("#lightGrid").click()
    page.wait_for_selector("#lightApply:not(:disabled)")
    box = page.locator("#lightFrame").bounding_box()
    x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    drag(page, (x, y), (x - 100, y))
    require(int(page.locator("#lightWipe input").input_value()) < 46, "Cannot wipe preview")
    shot(page, out / "trial.png")
    pixels = page.evaluate("""()=>{
        const image=id=>document.getElementById(id).getContext("2d").getImageData(20,20,1,1).data;
        const a=image("lightBefore"),b=image("lightAfter");
        return a.some((v,i)=>Math.abs(v-b[i])>5);
    }""")
    require(pixels, "Lighting failed to change the rendered sky")
    page.keyboard.press("Escape")
    page.wait_for_selector("#modal", state="hidden")
    after = inspect(run)
    require(
        after["runtime"] == current["runtime"] and after["trace"] == current["trace"] and not after["dirty"],
        "Discarded trial changed the source, input or world",
    )

    open_desk.click()
    page.locator('[data-light="intensity"]').fill("15")
    command(page, run, "view", {"grid": False})
    page.wait_for_selector(".lighting-notice.error")
    require(page.locator("#lightApply").is_disabled(), "Stale trial remained writable")
    page.keyboard.press("Escape")
    open_desk.click()
    page.locator('[data-light="intensity"]').fill("19")
    page.locator('[data-light-tab="grade"]').click()
    page.locator('[data-light="exposure"]').fill("13")
    page.wait_for_selector(".lighting-notice.error")
    require(page.locator("#lightApply").is_disabled(), "Invalid exposure accepted")
    page.locator('[data-light="exposure"]').fill("0.65")
    page.locator('[data-light-tab="ocean"]').click()
    page.locator('[data-light="waveHeight"]').fill("0.5")
    page.locator("#lightFov input[type=number]").fill("58")
    page.locator("#lightWrite").check()
    page.locator("#lightApply").click()
    page.wait_for_selector("#modal", state="hidden")
    draft = inspect(run)
    expected = {
        "/camera3d/fov": 58,
        "/environment/exposure": 0.65,
        "/ocean/waveHeight": 0.5,
        "/entities/lantern/light/intensity": 19,
    }
    require({r["path"]: r["value"] for r in draft["changes"]} == expected, draft["changes"])
    require(scene.read_bytes() == original, "Preview wrote to disk")
    save(page, run)
    require(read_object(scene)["environment"]["exposure"] == 0.65, "Missing grouped save")
    command(page, run, "undo")
    save(page, run)
    require(scene.read_bytes() == original, "Undo failed to restore bytes across a save")

    command(page, run, "drive", {"steps": [{"op": "advance", "frames": 8}]})
    command(page, run, "view", {"mode": "game"})
    page.keyboard.press("F8")
    page.wait_for_selector("#note")
    mark(page, "point", [480, 370])
    require(page.locator(".annotation").count() == 1, "F8 annotation missing")
    shot(page, out / "feedback.png")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True, help="New scratch directory")
    parser.add_argument("--reports", type=Path, required=True, help="New screenshot directory")
    args = parser.parse_args()
    args.work.mkdir(parents=True)
    args.reports.mkdir(parents=True)
    game = fixture(args.work)
    build = build_web(game, args.work)
    home = args.work / "home"
    home.mkdir()
    with server(game.path, home, build_dir=build, use_build=True) as run, browser() as web:
        page, errors = page_for(web, run)
        try:
            observe(page, run)
            stage(page, run, args.reports)
            trial(page, run, game, args.reports)
        except Exception:
            shot(page, args.reports / "failure.png")
            print(errors)
            raise
        require(not errors, errors)
        page.close()
    print("Studio 3D staging passed")


if __name__ == "__main__":
    main()
