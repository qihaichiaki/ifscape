"""Join, drive, troubleshoot and duplicate a mechanical assembly on a real player."""

import argparse
from pathlib import Path

from browser import browser, page_for, require, server, shot
from editing import command, drag, inspect, press, save
from fixtures import build_player
from apps.studio.tests.joint_fixture import fixture, SLIDE, SWING
from toolchain.projects.project import read_object


def exercise(page, run, game, reports):
    source = game.path / game.game["scene"]
    before = source.read_bytes()

    def ready():
        page.wait_for_selector('#lightFrame[aria-busy="false"]')

    def open_desk():
        press(page, "joints")
        ready()

    def apply():
        page.wait_for_selector("#lightApply:enabled")
        page.click("#lightApply")
        page.wait_for_selector("#modal", state="hidden")
        return inspect(run)

    def edit(field, value):
        page.fill(f'[data-joint="{field}"]', str(value))

    def tab(name):
        page.click(f'[data-light-tab="{name}"]')
        ready()

    def state(key):
        return run.op("joints", {"scope": "live", "id": key})["items"][0]

    def select(*ids):
        command(page, run, "select", {"ids": list(ids)})

    def undo():
        command(page, run, "undo")
        return inspect(run)

    command(page, run, "view", {"mode": "scene", "colliders": True})
    select("door")
    command(page, run, "step", {"frames": 30})
    door = state("大门")
    require(door["active"] and 22 < door["angle"] < 32 and door["worldAnchor"] == SWING["anchor"], door)
    layer = run.op("capture", {"view": "collision"})["result"]
    require(
        layer["jointCount"] == 1 and layer["joints"][0]["id"] == "大门" and len(layer["joints"][0]["point"]) == 2,
        "Missing joint marker on AI collision capture",
    )
    shot(page, reports / "swing.png")
    open_desk()
    require(page.input_value('[data-joint="id"]') == "大门", "Wrong connected joint selected")
    shot(page, reports / "edit.png")
    point = page.locator("#jointHandle").bounding_box()
    x, y = point["x"] + point["width"] / 2, point["y"] + point["height"] / 2
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + 24, y + 36)
    page.keyboard.press("Escape")
    page.mouse.move(x + 70, y + 36)
    page.mouse.up()
    ready()
    require(page.is_disabled("#lightApply") and page.is_visible("#jointHandle"), "Drag cancel left a change")
    drag(page, (x, y), (x + 36, y - 18), modifier="Control")
    page.wait_for_selector("#lightApply:enabled")
    coords = [float(page.input_value(f'[data-joint="anchor.{i}"]')) for i in range(3)]
    require(coords != SWING["anchor"] and all(abs(v * 20 - round(v * 20)) < 1e-5 for v in coords), coords)
    page.click("#lightRevert")
    ready()
    page.locator("#jointHandle").press("ArrowUp")
    page.wait_for_selector("#lightApply:enabled")
    page.click("#lightRevert")
    ready()
    require(page.is_disabled("#lightApply") and not inspect(run)["dirty"], "Anchor trial reached the draft")
    page.select_option("#jointPose", "live")
    tab("force")
    require(
        page.is_disabled('[data-joint="breakTorque"]') and page.is_disabled("#lightApply"), "Authored runtime sample"
    )
    require("A 锚点" in page.locator(".lighting-fields").inner_text(), "World anchors not shown")
    shot(page, reports / "force.png")
    page.select_option("#jointPose", "source")
    edit("breakForce", 0.01)
    apply()
    command(page, run, "step", {"frames": 3})
    broken = state("大门")
    require(broken["broken"] and not broken["active"] and any(broken["force"]), broken)
    open_desk()
    require("已断开" in page.inner_text("#jointStatus"), "Missing break indication")
    tab("force")
    shot(page, reports / "broken.png")
    press(page, "dismiss")
    page.wait_for_selector("#modal", state="hidden")
    require(not undo()["dirty"], "Break trial survived undo")
    press(page, "collision")
    page.click('[data-body="remove"]')
    ready()
    require(
        page.is_disabled("#lightApply") and "大门" in page.inner_text(".lighting-notice"),
        "Removing a connected body would leave a dangling joint",
    )
    press(page, "dismiss")
    page.wait_for_selector("#modal", state="hidden")

    select("track", "cart")
    expected = run.op("joints", {"put": SLIDE, "unlock": True})
    open_desk()
    require(
        "解除旋转锁" in page.inner_text(".lighting-notice") and page.is_disabled("#lightApply"),
        "Missing rotation warning",
    )
    edit("id", "rail")
    page.check('[data-joint="unlock"]')
    page.select_option('[data-joint="type"]', "slider")
    page.click('[data-joint-action="x"]')
    edit("anchor.1", 0.5)
    tab("drive")
    page.check('[data-joint="limits"]')
    edit("limits.0", 0.5)
    ready()
    require(page.is_disabled("#lightApply"), "Travel without zero was accepted")
    edit("limits.0", -1.25)
    edit("limits.1", 1.25)
    page.check('[data-joint="motor"]')
    edit("motor.speed", 0.8)
    edit("motor.maxForce", 0)
    ready()
    require(page.is_disabled("#lightApply"), "Zero motor capacity accepted")
    edit("motor.maxForce", 120)
    page.wait_for_selector("#lightApply:enabled")
    shot(page, reports / "slider.png")
    applied = apply()
    require(applied["dirty"] and source.read_bytes() == before, "Trial leaked to scene file")
    changes = [{k: v for k, v in row.items() if k in ("path", "value")} for row in applied["changes"]]
    require(changes == expected["changes"], (changes, expected))
    command(page, run, "step", {"frames": 30})
    slider = state("rail")
    delta = slider["worldAnchorB"][0] - slider["worldAnchor"][0]
    require(0.32 < delta < 0.44 and abs(slider["translation"] - delta) < 0.001, slider)
    open_desk()
    page.select_option("#jointPose", "live")
    ready()
    shot(page, reports / "travel.png")
    page.select_option("#jointPose", "source")
    edit("id", "天车")
    apply()
    require(state("天车")["b"] == "cart", "Failed to rename slider")
    open_desk()
    page.click('[data-joint-action="remove"]')
    apply()
    require(run.op("joints", {"entity": "cart"})["total"] == 0, "Removed joint survived")
    undo()
    undo()
    save(page, run)
    require(read_object(source)["joints3d"] == [SWING, SLIDE], "Wrong saved assembly")
    undo()
    save(page, run)
    require(source.read_bytes() == before, "Undo/save did not restore original bytes")

    select("post", "door")
    press(page, "duplicate")
    page.wait_for_function(
        "document.querySelectorAll('.node.selected').length===2 && !document.querySelector('[data-node=door].selected')"
    )
    copied = inspect(run)
    copies = run.op("joints", {})["items"]
    require(len(copies) == 2 and {copies[1]["a"], copies[1]["b"]} == set(copied["selectedIds"]), copies)
    page.fill('[data-offset="0"]', "2.75")
    press(page, "arrange:offset")
    page.wait_for_function("n=>document.querySelector('.revision').textContent==='r'+n", arg=copied["revision"] + 1)
    shifted = run.op("joints", {})["items"]
    require(shifted[0] == SWING and shifted[1]["anchor"] == [1.75, 1, 0], shifted)
    undo()
    require(run.op("joints", {})["items"] == copies, "Anchor remained after undoing a group offset")
    select(copies[1]["a"])
    press(page, "remove")
    page.wait_for_selector("#modal .warning")
    require(copies[1]["id"] in page.inner_text("#modal"), "Removal dialog omitted the connected joint")
    press(page, "confirmRemove")
    page.wait_for_selector("#modal", state="hidden")
    require(run.op("joints", {})["items"] == [SWING], "Dangling joint after removal")
    undo()
    require(run.op("joints", {})["items"] == copies, "Connected removal was not one undo step")
    require(not undo()["dirty"] and source.read_bytes() == before, "Duplicated assembly survived undo")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--reports", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=2)
    args = parser.parse_args()
    args.work.mkdir(parents=True)
    args.reports.mkdir(parents=True)
    game = fixture(args.work)
    build = build_player(game, args.work, "windows", jobs=args.jobs)
    home = args.work / "home"
    home.mkdir()
    with server(game.path, home, target="windows", build_dir=build, use_build=True) as run, browser() as web:
        page, errors = page_for(web, run)
        try:
            exercise(page, run, game, args.reports)
        except Exception:
            shot(page, args.reports / "failure.png")
            print(errors)
            raise
        require(not errors, errors)
        page.close()
    print("Studio joint authoring and runtime inspection passed")


if __name__ == "__main__":
    main()
