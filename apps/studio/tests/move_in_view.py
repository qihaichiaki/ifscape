"""Reposition a model by a visible point, without losing height or moving a child twice."""

import math

from browser import require, shot
from editing import command, inspect, point
from shell import check_layout, wait_revision
from toolchain.projects.project import write_json

SCENE = "scenes/等潮.json"
START = [542, 242]
END = [474, 338]


def fixture(root):
    def add(name, position, scale=1):
        return dict(id=name, position=position, scale=[scale] * 3, mesh={"model": f"assets/atelier/{name}.glb"})

    write_json(
        root / SCENE,
        {
            "name": "暮港 · 等潮",
            "camera3d": {"eye": [4, 4, 8], "target": [0, 0.85, 0], "fov": 36},
            "environment": {
                "sky": "#78649d",
                "horizon": "#ffb384",
                "sun": "#ffbc76",
                "ambient": "#8e82bc",
                "direction": [0.961, 0.139, -0.240],
                "intensity": 3.1,
                "clouds": 0.4,
                "shafts": 0.45,
            },
            "entities": [
                add("deck", [0, 0.9, 0], 1.5),
                add("gate", [-0.71, 0.9, -3.42], 0.83),
                add("pennant", [-4.176, 0.9, -0.655], 0.93),
                add("garden", [-1.987, 0.9, 2.01]),
                add("postbox", [1.488, 0.9, -0.198], 0.76),
                add("courier", [-0.237636, 0.893998, 0.931644]),
                {"id": "frame", "position": [2.45, 1.1, 0.83], "rotation": [28, 41, 17], "scale": [-1.2, 0.7, 1.9]},
                {
                    "id": "lamp",
                    "parent": "frame",
                    "position": [0, 0.1, 0.03],
                    "mesh": {"model": "assets/atelier/lamp.glb"},
                },
                {"id": "point", "position": [1.305, 2.7, 1.434], "light": {"color": "#ffdba3", "intensity": 12}},
            ],
        },
    )


def exercise(page, run, reports):
    command(page, run, "scene.open", {"scene": SCENE})
    command(page, run, "view", {"mode": "scene", "grid": False})
    page.locator("#scene").focus()
    page.keyboard.press("t")
    page.wait_for_selector('[data-action="tool:moveXZ"].on')
    start = inspect(run)
    require(start["editorScene"] == SCENE and not start["dirty"], "Expected a clean scene")
    require("moveInView" in run.op("describe")["operations"], "Missing CLI operation")
    args = {"from": START, "to": END}

    def plan(**extra):
        return run.op("moveInView", {**args, **extra})

    def position(state, key):
        return state["document"]["world"][key]["position"]

    def match(state, key, delta):
        a = position(start, key)
        b = position(state, key)
        require(math.dist([x + dx for x, dx in zip(a, delta)], b) < 1e-5, (key, a, b, delta))
        require(abs(a[1] - b[1]) < 1e-10, "World elevation changed")

    check_layout(page, "level")
    proposal = plan(ids=["courier"])
    result = proposal["result"]
    require(result["hit"] == "courier" and math.dist(result["pixel"], END) < 1, result)
    require(abs(result["delta"][2]) > 1 and result["delta"][1] == 0, result)
    require(proposal["revision"] == start["revision"], "Move preview advanced the revision")
    for options, expected in (
        (dict(ids=["frame"]), "wrong_selection"),
        (dict(ids=["courier", "courier"]), "wrong_selection"),
        (dict(to=[542, 0]), "unstable_plane"),
        (dict(to=[542, 720]), "invalid_move"),
        (dict(ticks=1), "wrong_tick"),
    ):
        error = run.op("moveInView", {**args, **options}, code=1)["error"]
        require(error["code"] == expected, (options, error))
    require(run.state()["revision"] == start["revision"], "Rejected proposal mutated the scene")

    def begin(steps=1):
        page.mouse.move(*point(page, *START))
        page.mouse.down()
        page.mouse.move(*point(page, *END), steps=steps)

    # No prior selection. The grip should still be the same surface
    # after a single press-drag-release in a perspective camera.
    begin(9)
    page.wait_for_function("()=>document.querySelector('#statusInfo').textContent.includes('ΔZ')")
    shot(page, reports / "level.png")
    page.mouse.up()
    page.wait_for_selector('[data-node="courier"].selected')
    moved = inspect(run)
    require(moved["selectedIds"] == ["courier"], moved["selectedIds"])
    match(moved, "courier", result["delta"])
    again = run.op("pick", {"point": END, "view": "scene"})["result"]
    require(again["id"] == "courier" and math.dist(again["surface"]["world"], result["destination"]) < 0.001, again)
    command(page, run, "undo")
    require(inspect(run)["content"] == start["content"], "Move should undo in one step")

    # The child's parent includes a rotated reflection and nonuniform scale.
    group = ["courier", "lamp"]
    command(page, run, "select", {"ids": group})
    snapped = plan(ids=group, snap=True)["result"]
    require(all((x * 4).is_integer() for x in map(float, snapped["delta"])), snapped)
    revision = run.state()["revision"]
    page.keyboard.down("Control")
    begin()
    page.mouse.up()
    page.keyboard.up("Control")
    wait_revision(page, {"revision": revision + 1})
    moved = inspect(run)
    require(moved["selectedIds"] == group, "Group selection lost")
    for key in group:
        match(moved, key, snapped["delta"])
    match(moved, "frame", [0, 0, 0])
    command(page, run, "undo")

    # A rapid cancellation can precede the native pick reply.
    begin()
    page.keyboard.press("Escape")
    page.mouse.up()
    group.append("frame")
    whole = plan(ids=group, view="game")
    require(whole["result"]["roots"] == ["courier", "frame"], whole)
    require(not inspect(run)["dirty"], "Cancelled gesture changed draft")
    applied = run.op("edit", {"changes": whole["result"]["changes"]}, base=whole["revision"])
    wait_revision(page, applied)
    moved = inspect(run)
    for key in group:
        match(moved, key, whole["result"]["delta"])
    command(page, run, "undo")
    require(inspect(run)["content"] == start["content"], "Could not restore all roots together")

    # A side-on orthographic projection has no unique depth. A top
    # projection does. Sampling the game must ignore the observer pose.
    x, y, z = result["anchor"]
    camera = {**start["editorCamera"], "ortho": True, "height": 4, "eye": [x, y, 8], "target": [x, y, z]}
    command(page, run, "view", {"camera": camera})
    center = [640, 360]
    error = run.op("moveInView", {"from": center, "to": END}, code=1)["error"]
    require(error["code"] == "unstable_plane", error)
    require(plan(view="game")["result"]["delta"] == whole["result"]["delta"], "Editor camera leaked into the game")
    camera.update(eye=[x, 8, z], up=[0, 0, -1])
    command(page, run, "view", {"camera": camera})
    top = plan(**{"from": center, "to": [730, 450]})["result"]
    require(math.dist(top["delta"], [0.5, 0, 0.5]) < 1e-6, top)
    require(not inspect(run)["dirty"], "Camera-only inspection changed draft")
