"""Start from an empty 3D stage. Use the real Studio browser and renderer."""

import argparse
from pathlib import Path

from browser import ROOT, browser, page_for, require, server, shot, write_json
from editing import command, inspect, point, press, save, same
from fixtures import build_web
from apps.studio.examples import copy_game
from toolchain.projects.project import read_object


def fixture(work):
    from toolchain.assets import SurfaceMesh, BinaryScene

    game = copy_game(ROOT / "templates/basic3d", work / "game")
    folder = game.path / "assets" / "garden"
    folder.mkdir()
    mesh = SurfaceMesh("pine")
    mesh.mat = "root"
    mesh.sweep([(0, 0, 0), (0.12, 1.5, 0), (0, 3, 0)], [0.16, 0.11, 0.08], "7e4533", reference=(1, 0, 0))
    mesh.mat = "needles"
    for y, r, color in [(1.4, 1.08, "0f655c"), (2.2, 0.9, "208757"), (3, 0.64, "4db77e")]:
        mesh.sweep(
            [(0, y - 0.15, 0), (0, y, 0), (0.11, y + 1.18, 0)],
            [0.25 * r, r, 0.035],
            color,
            reference=(1, 0, 0),
            caps=True,
        )
    materials = {"root": {"roughness": 0.84}, "needles": {"roughness": 0.72}}
    (folder / "pine.glb").write_bytes(BinaryScene(mesh, materials=materials).bytes())
    scene = game.path / game.game["scene"]
    data = read_object(scene)
    data["camera3d"] = {"eye": [0, 5.5, 12.5], "target": [0, 1.25, 0], "fov": 44}
    data["entities"] = []
    data["prefabs"] = {
        "grass": {"mesh": {"model": "@cube", "color": "#7ab876"}, "scale": [12, 0.3, 9]},
        "lantern": {
            "scale": [0.47, 0.62, 0.47],
            "mesh": {"model": "@sphere", "color": "#ff823d", "emissive": 1.65},
            "light": {"color": "#ffae5e", "range": 2.2, "intensity": 0.8},
        },
    }
    write_json(scene, data)
    return game


def isolated(page):
    frame = next(f for f in page.frames if "/game/" in f.url)
    base = frame.evaluate("()=>ifscape.inspect()")

    def render(**args):
        return frame.evaluate(
            "req=>ifscape.control({op:'observe',camera3d:{eye:[0,2,10],target:[0,2,0]},point:[640,360],...req})", args
        )

    cube = {"id": "cube", "position": [0, 2, 0], "mesh": {"model": "@cube"}}
    tree = {"id": "pine", "mesh": {"model": "assets/garden/pine.glb"}}
    hit = render(additions=[tree], isolated=True)["pick"]
    require(hit["id"] == "pine" and hit["surface"]["material"] == "needles", hit)
    for bad in (
        [],
        [cube, cube],
        [cube] * 65,
        [{"id": "script", "body3d": {}}],
        [{**cube, "parent": "missing"}],
        [{"id": "wrong", "mesh": {"model": "src/pine.glb"}}],
        [{"id": "wrong", "mesh": {"model": "assets/../src/pine.glb"}}],
        [{"id": "wrong", "mesh": {"model": "@cube", "texture": "assets/a.lua"}}],
    ):
        require(not render(additions=bad)["ok"], bad)
    require(not render()["pick"]["id"], "Visual additions persisted")
    same(base, frame.evaluate("()=>ifscape.inspect()"), "Palette changed the live world")


def layout(page, run, game, out):
    from interval import mark

    def card(name):
        return page.locator(f'button[data-source="{name}"]')

    def rows(n):
        page.wait_for_function("n=>document.querySelectorAll('[data-node]').length===n", arg=n)

    def place(name, **fields):
        card(name).click()
        page.wait_for_selector("#modelView")
        for key, value in fields.items():
            page.locator("#place" + key).fill(str(value))
        press(page, "placeModel")
        page.wait_for_selector("#placeHint")

    source = game.path / game.game["scene"]
    original = source.read_bytes()
    initial = inspect(run)
    require(initial["dimension"] == "3d" and not initial["runtime"]["entities"], "Not an empty scene")
    pine = "assets/garden/pine.glb"
    catalog = run.op("catalog", {"query": "pine"})
    require(catalog["total"] == 1 and catalog["items"][0]["source"] == pine, catalog)
    page.locator("#assetSearch").fill("pine")
    page.wait_for_selector(".asset.placeable canvas")
    require(page.locator("button[data-source]").count() == 1, "Palette search lost filter")
    card(pine).click()
    view = page.locator("#modelView")
    start = view.evaluate("e=>e.toDataURL()")
    area = view.bounding_box()
    page.mouse.move(area["x"] + 50, area["y"] + 80)
    page.mouse.down()
    page.mouse.move(area["x"] + 180, area["y"] + 60, steps=5)
    page.mouse.up()
    require(start != view.evaluate("e=>e.toDataURL()"), "Turntable did not rotate")
    shot(page, out / "turntable.png")
    press(page, "dismiss")
    page.locator("#assetSearch").fill("")
    card("prefab:grass").click()
    press(page, "atOrigin")
    rows(1)
    grass = inspect(run)
    require(grass["changes"][0]["value"] == {"id": "grass", "prefab": "grass", "position": [0, 0.15, 0]}, "Prefab lost")
    area = card(pine).bounding_box()
    page.mouse.move(area["x"] + 30, area["y"] + 25)
    page.mouse.down()
    page.mouse.move(*point(page, 390, 370), steps=8)
    page.wait_for_selector("#placeHint")
    shot(page, out / "drag.png")
    require(run.state()["content"] == grass["content"], "Pointer move committed an edit")
    page.mouse.up()
    rows(2)
    placed = inspect(run)
    y = placed["document"]["world"]["pine"]["position"][1]
    require(abs(y + catalog["items"][0]["box"][0][1] - 0.3) < 0.002, "Missed the rendered surface")
    place(pine, Name="pine/side~01", Size=0.92, Yaw=70)
    page.keyboard.down("Shift")
    for location in ((510, 405), (865, 374), (816, 501)):
        page.mouse.click(*point(page, *location))
    page.keyboard.up("Shift")
    require(run.state()["content"] == placed["content"], "Stamps were not staged together")
    page.keyboard.press("Backspace")
    page.keyboard.press("Enter")
    rows(4)
    trees = inspect(run)
    require(trees["selectedIds"] == ["pine/side~01", "pine_02"], trees["selectedIds"])
    require(trees["changes"][2]["path"] == "/entities/pine~1side~001", "Unescaped path")
    page.keyboard.press("Control+z")
    rows(2)
    page.keyboard.press("Control+y")
    rows(4)
    place("prefab:lantern", Name="warm", Lift=0.23)
    page.mouse.click(*point(page, 445, 500))
    rows(5)
    start = inspect(run)
    page.keyboard.press("Control+Shift+d")
    page.wait_for_selector("#arrayView")
    page.locator("#arrayCount").fill("65")
    require(page.locator('[data-action="applyArray"]').is_disabled(), "Accepted 65 copies")
    page.locator("#arrayCount").fill("6")
    page.locator("#arrayX").fill("1.21")
    page.wait_for_selector('[data-action="applyArray"]:enabled')
    shot(page, out / "array.png")
    same(start["runtime"], inspect(run)["runtime"], "Preview advanced gameplay")
    press(page, "applyArray")
    rows(11)
    array = inspect(run)
    require(len(array["selectedIds"]) == 6 and array["selection"] == "warm_07", array["selectedIds"])
    positions = array["document"]["world"]
    require(abs(positions["warm_07"]["position"][0] - positions["warm"]["position"][0] - 7.26) < 1e-6, "World step")
    page.keyboard.press("Control+d")
    rows(17)
    page.keyboard.press("Delete")
    page.wait_for_selector(".remove-list")
    require(page.locator(".remove-list li").count() == 6, "Unexpected removal scope")
    press(page, "confirmRemove")
    rows(11)
    require(run.state()["content"] == array["content"], "Deletion changed survivors")
    command(page, run, "compose", {"add": [{"source": "@point", "id": "child", "parent": "pine"}]})
    command(page, run, "select", {"id": "pine"})
    page.keyboard.press("Delete")
    page.wait_for_selector(".remove-list")
    require(page.locator(".remove-list li").count() == 2, "Missing descendant")
    press(page, "dismiss")
    command(page, run, "undo")
    require(source.read_bytes() == original, "Unconfirmed disk writes")
    command(page, run, "view", {"grid": False})
    command(page, run, "select", {"id": ""})
    shot(page, out / "garden.png")
    saved = save(page, run)
    raw = read_object(source)["entities"]
    require(len(raw) == 11 and raw[-1]["prefab"] == "lantern", "Wrong disk content")
    require(saved["content"] == array["content"], "Document diverged on save")
    command(page, run, "view", {"mode": "game"})
    page.keyboard.press("F5")
    page.wait_for_selector("#studio.playing")
    page.wait_for_timeout(300)
    page.keyboard.press("F8")
    page.wait_for_selector("#note")
    mark(page, "point", [640, 410])
    frozen = inspect(run)
    command(page, run, "seek", {"tick": 0})
    command(page, run, "seek", {"tick": frozen["ticks"]})
    same(frozen["runtime"], inspect(run)["runtime"], "F8 did not reproduce the new layout")
    feedback = command(page, run, "feedback.save", {"note": "核对从空场景搭出的花园。"})
    packet = read_object(Path(feedback["result"]["file"]))
    require(len(packet["interval"]["edits"]) == 11, "Missing placement history")
    require(packet["interval"]["markers"][0]["hit"]["id"] == "grass", "Wrong surface after save")
    shot(page, out / "marker.png")
    command(page, run, "resume")
    command(page, run, "pause")
    command(page, run, "view", {"mode": "scene"})
    for _ in saved["document"]["history"]:
        command(page, run, "undo")
    save(page, run)
    require(source.read_bytes() == original, "Undo across save lost original bytes")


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
            isolated(page)
            layout(page, run, game, args.reports)
        except Exception:
            shot(page, args.reports / "failure.png")
            print(errors)
            raise
        require(not errors, errors)
        page.close()
    print("Studio empty stage placement passed")


if __name__ == "__main__":
    main()
