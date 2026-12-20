"""Fit a gate, place invisible triggers and check real contacts in a running game."""

import argparse
import base64
from pathlib import Path

from browser import ROOT, browser, page_for, require, server, shot, write_json
from editing import command, drag, inspect, point, press, save, same
from fixtures import build_player
from apps.studio.examples import copy_game
from apps.studio.tests.collision_fixture import ramp
from toolchain.projects.project import read_object

SCRIPT = """
return {
    start = function(c) c.state = {} end,
    update = function(c) end,
    afterPhysics = function(c)
        local door = c.sweep3D({center={-.2,1,3},radius=.1}, {0,0,-6}, {mask=2})
        c.state.solid = door and door.id or "-"
        c.state.distance = door and door.distance or -1
        local zones = c.overlap3D({center={1.65,1,0},radius=.1},{mode="sensors",mask=4})
        c.state.trigger = zones[1] and zones[1].id or "-"
        local surface = c.raycast({.6,10,0}, {0,-1,0}, 20, "", 128)
        c.state.surface = surface and {id=surface.id, material=surface.material, y=surface.point[2]} or false
    end
}
"""


def fixture(work):
    from toolchain.assets import SurfaceMesh, BinaryScene

    game = copy_game(ROOT / "templates/basic3d", work / "game")
    (game.path / game.game["script"]).write_text(SCRIPT, encoding="utf-8")
    model = "assets/beacon.glb"
    mesh = SurfaceMesh("beacon")
    mesh.box((0, 0.75, 0), (0.6, 1.5, 0.6), "5e7585")
    mesh.box((0, 1.6, 0), (0.52, 0.2, 0.52), "ffca83")
    (game.path / model).write_bytes(BinaryScene(mesh).bytes())
    ramp(game.path / "assets")
    scene = read_object(game.path / game.game["scene"])
    scene["camera3d"] = {"eye": [4.8, 3.8, 8.4], "target": [0, 1.2, 0], "fov": 41}
    scene["environment"].update(sky="#567caa", horizon="#fdcead", shadows=True, shadowSoftness=0.4)
    scene["prefabs"] = {"door": {"rotation": [0, 90, 0], "properties": {"note": "preserve"}}}
    scene["entities"] = [
        {
            "id": "floor",
            "position": [0, -0.15, 0],
            "scale": [10, 0.3, 7],
            "mesh": {"model": "@cube", "color": "#496176"},
            "body3d": {"size": [10, 0.3, 7]},
        },
        {"id": "hinge", "prefab": "door", "position": [-1, 0, 0]},
        {
            "id": "panel",
            "parent": "hinge",
            "position": [0.01, 1, 0.8],
            "scale": [0.38, 2, 1.6],
            "mesh": {"model": "@cube", "color": "#995a34"},
        },
        {
            "id": "inlay",
            "parent": "hinge",
            "position": [-0.19, 1, 0.8],
            "scale": [0.02, 1.7, 1.3],
            "mesh": {"model": "@cube", "color": "#e3b665", "metallic": 0.35},
        },
        {"id": "beacon", "position": [-2.4, 0, 0], "mesh": {"model": model}},
        {"id": "second", "position": [-3.6, 0, 0], "mesh": {"model": model}, "scale": [1.5, 1.5, 1.5]},
        {
            "id": "beam",
            "position": [-0.4, 2.25, -0.08],
            "scale": [3, 0.35, 0.68],
            "mesh": {"model": "@cube", "color": "#758797"},
        },
        {
            "id": "zone",
            "position": [1.65, 1, 0],
            "body3d": {"size": [1.4, 2, 1.4], "sensor": True, "category": 4, "mask": 8},
        },
        {
            "id": "weight",
            "position": [1.65, 3.1, 0],
            "scale": [0.6, 0.6, 0.6],
            "mesh": {"model": "@sphere", "color": "#7de2bb", "roughness": 0.34},
            "body3d": {"shape": "sphere", "size": [0.6, 0.6, 0.6], "type": "dynamic", "category": 8, "mask": 5},
        },
    ]
    write_json(game.path / game.game["scene"], scene)
    return game


def spin_edit(page, run, reports):
    command(page, run, "select", {"id": "weight"})
    press(page, "collision")
    page.click('[data-light-tab="motion"]')
    spin = '[data-field="angularVelocity"][data-axis="1"]'
    page.fill(spin, "90")
    page.wait_for_function("document.querySelector('.lighting-notice').textContent.includes('取消锁定旋转')")
    require(page.is_disabled("#lightApply"), "Locked body accepted initial spin")
    page.uncheck('[data-field="lockRotation"]')
    page.fill('[data-field="linearDamping"]', "0.1")
    page.fill('[data-field="angularDamping"]', "-0.6")
    page.wait_for_function("document.querySelector('.lighting-notice').textContent.includes('阻尼')")
    require(page.is_disabled("#lightApply"), "Negative damping accepted")
    page.fill('[data-field="angularDamping"]', "0.6")
    page.click('[data-light-tab="shape"]')
    page.select_option('[data-field="shape"]', "mesh")
    page.select_option('[data-field="model"]', "assets/road.gltf")
    page.wait_for_selector("#lightApply:enabled")
    page.select_option('[data-field="shape"]', "sphere")
    page.click('[data-light-tab="motion"]')
    require(page.input_value(spin) == "90", "Returning to the original primitive lost its spin")
    page.wait_for_selector("#lightApply:enabled")
    shot(page, reports / "spin.png")
    page.click("#lightApply")
    page.wait_for_selector("#modal", state="hidden")
    initial = inspect(run)["runtime"]["entities"]["weight"]["body3d"]
    require(initial["angularVelocity"] == [0, 90, 0] and abs(initial["angularDamping"] - 0.6) < 1e-6, initial)
    command(page, run, "step", {"frames": 6})
    live = run.op("colliders", {"scope": "live", "ids": ["weight"]})["items"][0]["body3d"]
    require(abs(live["angularVelocity"][1] - 90 / 1.01**6) < 0.01, live)
    command(page, run, "undo")
    require(not inspect(run)["dirty"], "Trial changed the opening scene after undo")


def mesh_edit(page, run, game, reports):
    source = game.path / game.game["scene"]
    original = source.read_bytes()
    view = inspect(run)["view"]
    direct = run.op("colliders.mesh", {"model": "assets/beacon.glb", "limit": 2, "sample": True})
    require(direct["total"] == 24 and [r["face"] for r in direct["triangles"]] == [0, 23], "Wrong GLB sample")
    # No visual model and no warmed UI cache: an immediate capture waits
    # for the proxy, including when the body is a surface trigger.
    command(page, run, "view", {"mode": "game", "colliders": False})
    plan = run.op("colliders", {"ids": ["zone"], "fit": "mesh", "set": {"model": "assets/road.gltf"}})
    command(page, run, "edit", {"changes": plan["changes"]})
    layer = run.op("capture", {"view": "collision"})["result"]
    require(layer["meshes"][0]["id"] == "zone" and layer["meshes"][0]["shown"] == 4, layer["meshes"])
    command(page, run, "undo")
    # Changing a dynamic primitive to a mesh must explain the missing
    # source and prevent Apply. Switching back restores dynamic motion.
    command(page, run, "select", {"id": "weight"})
    press(page, "collision")
    page.select_option('[data-field="shape"]', "mesh")
    page.wait_for_function("()=>document.querySelector('.lighting-notice').textContent.includes('请选择有效')")
    require(page.is_disabled("#lightApply"), "A builtin sphere was accepted as a collision mesh")
    page.select_option('[data-field="model"]', "assets/road.gltf")
    page.wait_for_selector("#lightApply:enabled")
    page.select_option('[data-field="shape"]', "sphere")
    page.click('[data-light-tab="motion"]')
    require(page.input_value('[data-field="type"]') == "dynamic", "A trial permanently changed the motion type")
    press(page, "dismiss")
    page.wait_for_selector("#modal", state="hidden")
    # X is reflected both in the nested glTF node and on this root.
    # Non-uniform Y changes the true pitch to atan(3/4).
    command(page, run, "select", {"id": "beacon"})
    command(page, run, "edit", {"path": "/entities/beacon/scale", "value": [-0.5, 1.5, 0.5]})
    press(page, "collision")
    page.select_option('[data-field="shape"]', "mesh")
    page.wait_for_function("()=>document.querySelector('#bodyMeshInfo').textContent.includes('24 个源面')")
    require(not page.locator('[data-field="size"]').count(), "Primitive sizes were offered for a mesh")
    require(page.input_value('[data-field="localOffset"][data-axis="1"]') == "0", "Box pivot displaced the mesh")
    page.select_option('[data-field="model"]', "assets/road.gltf")
    page.wait_for_function("()=>document.querySelector('#bodyMeshInfo').textContent.includes('青铜')")
    page.fill('[data-field="localOffset"][data-axis="0"]', "1")
    page.click('[data-light-tab="filter"]')
    page.fill('[data-field="category"]', "128")
    page.click('[data-light-tab="motion"]')
    require(not page.locator('[data-field="type"]').count(), "Dynamic mesh setting was available")
    page.click('[data-light-tab="shape"]')
    page.click("#bodySolo")
    page.click('[data-axis-view="top"]')
    page.select_option("#bodyMaterial", label="青铜")
    page.wait_for_selector("#lightApply:enabled")
    area = page.locator("#lightFrame").bounding_box()
    page.mouse.move(area["x"] + area["width"] * 0.68, area["y"] + area["height"] * 0.5)
    page.wait_for_function("()=>document.querySelector('#bodyFace').textContent.includes('青铜 · 坡度 36.9° · 朝上')")
    shot(page, reports / "mesh-slope.png")
    page.click("#lightApply")
    page.wait_for_selector("#modal", state="hidden")
    command(page, run, "drive", {"steps": [{"op": "advance", "frames": 1}]})
    runtime = inspect(run)["runtime"]
    actual = runtime["state"]["surface"]
    require(actual["id"] == "beacon" and actual["material"] == "青铜" and abs(actual["y"] - 1.5) < 1e-5, actual)
    stats = runtime["resources"]["collision"]["models"]["assets/road.gltf"]
    require(stats["triangles"] == 4 and stats["vertices"] == 6, stats)
    camera = {"eye": [0.6, 8, 0], "target": [0.6, 1.5, 0], "up": [0, 0, -1], "ortho": True, "height": 6}
    command(page, run, "view", {"mode": "scene", "camera": camera, "colliders": True})
    layer = run.op("capture", {"view": "collision"})["result"]
    mesh = next(m for m in layer["meshes"] if m["id"] == "beacon")
    require(mesh["mode"] == "faces" and mesh["shown"] == 4, mesh)
    (reports / "mesh-layer.png").write_bytes(base64.b64decode(layer["png"].split(",")[1], validate=True))
    pixel = [game.game["width"] // 2, game.game["height"] // 2]
    picked = run.op("pick", {"view": "collision", "point": pixel})["result"]
    require(picked["id"] == "beacon" and picked["sourceFace"] in (2, 3) and picked["material"] == "青铜", picked)
    require(abs(picked["normal"][1] - 0.8) < 1e-5 and abs(picked["slope"] - 36.8699) < 1e-4, picked)
    command(page, run, "stop")
    command(page, run, "view", view)
    press(page, "collision")
    page.select_option('[data-field="shape"]', "box")
    page.click("#lightApply")
    page.wait_for_selector("#modal", state="hidden")
    row = inspect(run)["document"]["values"]["entities"]["beacon"]
    require("model" not in row["body3d"] and row["mesh"]["model"] == "assets/beacon.glb", "Proxy leaked into box")
    for _ in range(3):
        command(page, run, "undo")
    require(not inspect(run)["dirty"] and source.read_bytes() == original, "Mesh edit survived undo")


def exercise(page, run, game, reports):
    source = game.path / game.game["scene"]
    original = source.read_bytes()
    spin_edit(page, run, reports)
    mesh_edit(page, run, game, reports)

    def close():
        press(page, "dismiss")
        page.wait_for_selector("#modal", state="hidden")

    def desk():
        press(page, "collision")
        page.wait_for_selector(".body-desk")
        page.wait_for_function("document.querySelector('.lighting-notice').textContent.length > 0")

    def accept():
        page.locator("#lightApply").click()
        page.wait_for_selector("#modal", state="hidden")
        return inspect(run)

    def field(name, axis=None):
        key = f'[data-axis="{axis}"]' if axis is not None else ""
        return page.locator(f'[data-field="{name}"]' + key)

    def data(name):
        return field(name).evaluate_all("nodes => nodes.map(e => e.valueAsNumber)")

    def tab(name):
        page.locator(f'[data-light-tab="{name}"]').click()

    def bit(key, index):
        page.locator(f'[data-bits="{key}"][data-bit="{index}"]').click()

    draft = run.op("colliders", {"ids": ["hinge"], "fit": "box", "set": {"type": "kinematic", "category": 2}})
    require(draft["items"][0]["fit"]["models"] == 2, draft)
    command(page, run, "select", {"id": "panel"})
    desk()
    require(run.state()["selection"] == "hinge", "Child body did not resolve to a root")
    require(data("size") == [0.4, 2, 1.6] and data("localOffset") == [0, 1, 0.8], data("size"))
    page.locator("#bodySolo").click()
    shot(page, reports / "fit.png")
    page.locator("#bodySolo").click()
    page.locator('[data-axis-view="side"]').click()
    page.wait_for_selector('#lightFrame[aria-busy="false"]')
    area = page.locator("#lightFrame").bounding_box()
    cx, cy = area["x"] + area["width"] / 2, area["y"] + area["height"] / 2
    metre = area["height"] / 2.54
    drag(page, (cx, cy - metre), (cx, cy - metre * 0.5), modifier="Control")
    require(data("size") == [0.4, 1.5, 1.6] and data("localOffset") == [0, 0.75, 0.8], "Opposite face moved")
    drag(page, (cx, cy + 0.25 * metre), (cx, cy + metre * 0.75), modifier="Control")
    require(data("localOffset") == [0, 0.25, 0.8], data("localOffset"))
    page.locator('[data-body="fit"]').click()
    tab("motion")
    field("type").select_option("kinematic")
    tab("filter")
    bit("category", 0)
    bit("category", 1)
    require(field("category").input_value() == "2", "Bit toggles did not update numeric input")
    shot(page, reports / "filters.png")
    result = accept()
    require(result["dirty"] and source.read_bytes() == original, "Unexpected disk write")
    require(
        result["document"]["values"]["entities"]["hinge"]["body3d"] == draft["changes"][0]["value"],
        result["document"]["values"]["entities"]["hinge"],
    )
    command(page, run, "drive", {"steps": [{"op": "advance", "frames": 36}]})
    state = inspect(run)
    actual = state["runtime"]["state"]
    require(actual["solid"] == "hinge" and abs(actual["distance"] - 2.7) < 1e-4 and actual["trigger"] == "zone", actual)
    live = run.op("colliders", {"ids": ["zone", "hinge"], "scope": "live", "ticks": 36})
    require(live["contactCount"] == 1 and live["contacts"][0]["sensor"], live)
    require({live["contacts"][0][key] for key in ("a", "b")} == {"zone", "weight"}, live)
    require(all("path" not in item for item in live["items"]), "Live values offered write paths")
    require(
        run.op("colliders", {"scope": "live", "ticks": 35}, code=1)["error"]["code"] == "wrong_tick",
        "Missing tick guard",
    )

    page.locator('[data-scope="body3d"]').click()
    page.wait_for_selector('[data-action="colliderLayer"].on')
    require(page.locator("[data-node]").count() == 4, "Wrong physical-body filter")
    capture = run.cli("capture", "--view", "collision", "--out", reports / "layer.png")
    require(capture["source"]["ticks"] == 36 and capture["source"]["scene"] == state["scene"], capture["source"])
    pixel = next(m["point"] for m in capture["markers"] if m["id"] == "zone")
    picked = run.op("pick", {"view": "collision", "point": pixel})["result"]
    require(picked["id"] == "zone" and picked["body3d"]["sensor"], picked)
    page.mouse.click(*point(page, *pixel))
    page.wait_for_selector('[data-node="zone"].selected')
    shot(page, reports / "scene.png")
    desk()
    tab("filter")
    page.wait_for_function(
        "() => /weight ↔ zone|zone ↔ weight/.test(document.querySelector('.body-pairs').textContent)"
    )
    field("mask").fill("65536")
    page.wait_for_selector(".lighting-notice.error")
    require(page.locator("#lightApply").is_disabled(), "Invalid 16-bit mask was accepted")
    close()
    command(page, run, "select", {"id": "weight"})
    desk()
    source_center = page.locator("#bodyCenter").inner_text()
    page.locator("#bodyPose").select_option("live")
    page.wait_for_function("a=>document.querySelector('#bodyCenter').innerText!==a", arg=source_center)
    page.locator("#bodyContext").click()
    page.locator("#lightSplit").click()
    page.wait_for_selector('#lightFrame[aria-busy="false"]')
    shot(page, reports / "contact.png")
    close()
    same(state["runtime"], inspect(run)["runtime"], "Inspection advanced the physics world")
    command(page, run, "stop")
    saved = save(page, run)
    require(
        not saved["dirty"] and read_object(source)["entities"][1]["body3d"] == draft["changes"][0]["value"],
        "Mismatch between CLI plan and saved body",
    )
    command(page, run, "undo")
    save(page, run)
    require(source.read_bytes() == original, "Undo did not restore the source bytes")

    ids = ["beacon", "second"]
    command(page, run, "select", {"ids": ids})
    desk()
    page.locator('[data-body="add"]').click()
    page.locator('[data-body="character"]').click()
    require(field("shape").input_value() == "capsule", "Character fit produced a non-capsule")
    field("shape").select_option("sphere")
    field("shape").select_option("capsule")
    page.locator('[data-body="fit"]').click()
    field("sensor").check()
    tab("motion")
    field("friction").fill("0.42")
    tab("shape")
    page.locator("#bodySubject").select_option("0")
    require(abs(data("size")[1] - 1.7) < 1e-5, data("size"))
    field("size", 0).fill("2.3")
    page.wait_for_selector(".lighting-notice.error")
    require(page.locator("#lightApply").is_disabled(), "Accepted a short capsule")
    page.locator('[data-body="fit"]').click()
    page.locator("#bodySubject").select_option("all")
    shot(page, reports / "batch.png")
    batch = accept()
    values = batch["document"]["values"]["entities"]
    expected = run.op("colliders", {"ids": ids, "fit": "capsule", "set": {"sensor": True, "friction": 0.42}})
    require(not expected["changes"], "UI and CLI fit differ")
    for i, key in enumerate(ids):
        body = values[key]["body3d"]
        require(abs(body["size"][1] - 1.7 * (1 + i * 0.5)) < 1e-5 and body["sensor"] and body["friction"] == 0.42, body)
    command(page, run, "undo")
    require(not inspect(run)["dirty"], "Batch edit spread over undo entries")

    page.locator('[data-source="@sensor"]').click()
    page.wait_for_selector("#modelView")
    page.locator("#placeName").fill("threshold")
    page.locator("#placeSize").fill(".5")
    press(page, "atOrigin")
    page.wait_for_selector('[data-node="threshold"].selected')
    added = inspect(run)
    zone = added["runtime"]["entities"]["threshold"]
    require(
        "mesh" not in zone and abs(zone["body3d"]["size"][1] - 0.9) < 1e-5 and abs(zone["position"][1] - 0.45) < 1e-5,
        zone,
    )
    press(page, "array")
    page.wait_for_selector('[data-action="applyArray"]:enabled')
    shot(page, reports / "array.png")
    press(page, "applyArray")
    page.wait_for_selector("#modal", state="hidden")
    array = inspect(run)
    require(
        len(array["selectedIds"]) == 3
        and all(array["runtime"]["entities"][k]["body3d"]["sensor"] for k in array["selectedIds"]),
        array["selectedIds"],
    )
    command(page, run, "undo")
    command(page, run, "undo")
    require(not inspect(run)["dirty"] and source.read_bytes() == original, "Array or placement could not be undone")

    command(page, run, "select", {"id": "zone"})
    desk()
    page.locator('[data-body="remove"]').click()
    removed = accept()
    require("body3d" not in removed["runtime"]["entities"]["zone"], "Removed trigger still simulated")
    command(page, run, "undo")
    command(page, run, "select", {"id": "zone"})
    desk()
    field("size", 0).fill("2")
    latest = run.op("edit", {"changes": draft["changes"]})
    page.wait_for_selector(".lighting-notice.error")
    require(page.locator("#lightApply").is_disabled(), "Concurrent edit bypassed the stale guard")
    close()
    require(inspect(run)["content"] == latest["content"], "Stale trial overwrote a concurrent edit")
    command(page, run, "undo")
    require(not inspect(run)["dirty"] and source.read_bytes() == original, "Concurrent trial wrote through")

    command(page, run, "select", {"id": ""})
    command(page, run, "edit", {"changes": draft["changes"]})
    command(page, run, "view", {"mode": "game"})
    page.keyboard.press("F5")
    page.wait_for_selector("#studio.playing")
    page.wait_for_timeout(360)
    page.keyboard.press("F8")
    page.wait_for_selector("#note")
    frozen = inspect(run)
    require(frozen["runtime"]["state"]["solid"] == "hinge", "Kinematic body missing in game")
    command(page, run, "seek", {"tick": 0})
    command(page, run, "seek", {"tick": frozen["ticks"]})
    same(frozen["runtime"], inspect(run)["runtime"], "F8 did not replay the collision edit")
    require(source.read_bytes() == original, "Feedback or replay wrote over the original")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--reports", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--target", choices=("web", "windows"), default="web")
    args = parser.parse_args()
    args.work.mkdir(parents=True)
    args.reports.mkdir(parents=True)
    game = fixture(args.work)
    build = build_player(game, args.work, args.target, jobs=args.jobs)
    home = args.work / "home"
    home.mkdir()
    with server(game.path, home, target=args.target, build_dir=build, use_build=True) as run, browser() as web:
        page, errors = page_for(web, run)
        try:
            exercise(page, run, game, args.reports)
        except Exception:
            shot(page, args.reports / "failure.png")
            print(errors)
            raise
        require(not errors, errors)
        page.close()
    print("Studio collision editing and live contacts passed")


if __name__ == "__main__":
    main()
