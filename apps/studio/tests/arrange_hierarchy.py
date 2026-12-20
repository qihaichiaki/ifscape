"""Attach a real spotlight, reopen the source and drag the whole group by its mesh."""

from math import dist

from PIL import ImageChops, ImageStat
from browser import require, shot
from editing import command, inspect, point, save
from shell import check_layout, wait_revision
from apps.studio.document import Document
from apps.studio.tests.aim_light import aimed, image
from apps.studio.tests.move_in_view import SCENE, START, END


def exercise(page, run, game, reports):
    page.set_viewport_size({"width": 1600, "height": 900})
    command(page, run, "view", {"camera": {}, "mode": "scene", "grid": False})
    original = inspect(run)
    path = game.path / SCENE
    raw = path.read_bytes()
    lamp = run.op("aimLight", {"point": START, "id": "point", "light": {"cone": 18}})["result"]
    command(page, run, "edit", {"changes": lamp["changes"]})
    start = inspect(run)
    target = lamp["target"]["world"]
    origin = aimed(start, "point", target)
    frame = image(run.op("capture", {"view": "game"})["result"]["png"])

    def row(key):
        item = page.locator(f'.node[data-node="{key}"] .node-label' if key else ".root-node")
        item.scroll_into_view_if_needed()
        box = item.bounding_box()
        return box["x"] + 8, box["y"] + box["height"] / 2

    def attach(parent, cancel=False):
        revision = run.state()["revision"]
        page.mouse.move(*row("point"))
        page.mouse.down()
        page.mouse.move(*row(parent), steps=9)
        page.wait_for_selector(".drop-parent")
        if cancel:
            shot(page, reports / "attach.png")
            page.keyboard.press("Escape")
        page.mouse.up()
        page.wait_for_selector(".drop-parent", state="hidden")
        wait_revision(page, {"revision": revision + (not cancel)})
        return inspect(run)

    def key(action):
        page.locator("#scene").focus()
        revision = run.state()["revision"]
        page.keyboard.press(action)
        if action == "Control+Shift+g":
            page.click('[data-action="confirmUngroup"]')
        wait_revision(page, {"revision": revision + 1})
        return inspect(run)

    unchanged = attach("postbox", cancel=True)
    require(unchanged["content"] == start["content"], "Cancelled attachment changed draft")
    expected = run.op("plan", {"reparent": {"ids": ["point"], "parent": "postbox"}})
    attached = attach("postbox")
    local = attached["document"]["values"]["entities"]["point"]
    require(local["parent"] == "postbox" and local["position"] == expected["moved"][0]["position"], local)
    require(dist(aimed(attached, "point", target), origin) < 1e-6, "Attaching the lamp changed its beam")
    command(page, run, "select", {"ids": ["postbox", "courier"]})
    grouped = key("Control+g")
    group = grouped["selection"]
    require(grouped["selectedIds"] == [group], grouped["selectedIds"])
    check_layout(page, "hierarchy")
    shot(page, reports / "group.png")
    saved = save(page, run)
    loaded = Document(game, SCENE)
    require(loaded.content == saved["content"], "Reloaded hierarchy does not match preview")
    require(loaded.rows["postbox"]["parent"] == group and loaded.rows["point"]["parent"] == "postbox", "Lost links")

    # Mount a different scene and return. Only clean histories survive.
    command(page, run, "scene.open", {"scene": original["entryScene"]})
    inspect(run)
    command(page, run, "scene.open", {"scene": SCENE, "id": group})
    check = inspect(run)
    require(dist(aimed(check, "point", target), origin) < 1e-6, "Beam shifted on remount")
    actual = image(run.op("capture", {"view": "game"})["result"]["png"])
    error = ImageStat.Stat(ImageChops.difference(frame, actual)).mean
    require(max(error) < 0.1, ("Regrouping changed the D3D12 image", error))

    # Grip a descendant, not the empty group pivot. All descendants must
    # inherit exactly one translation, including the attached spotlight.
    action = {"ids": [group], "from": START, "to": END}
    delta = run.op("moveInView", action)["result"]["delta"]
    page.locator("#scene").focus()
    page.keyboard.press("t")
    page.wait_for_selector('[data-action="tool:moveXZ"].on')
    revision = run.state()["revision"]
    page.mouse.move(*point(page, *START))
    page.mouse.down()
    page.mouse.move(*point(page, *END), steps=7)
    page.mouse.up()
    wait_revision(page, {"revision": revision + 1})
    moved = inspect(run)
    require(moved["selectedIds"] == [group], "Drag silently selected the gripped child")
    for name in (group, "point", "postbox", "courier"):
        point0 = check["document"]["world"][name]["position"]
        point1 = moved["document"]["world"][name]["position"]
        require(dist([x + offset for x, offset in zip(point0, delta)], point1) < 1e-5, (name, point0, point1, delta))
    shot(page, reports / "group-moved.png")
    command(page, run, "undo")
    released = key("Control+Shift+g")
    require(group not in released["document"]["values"]["entities"], "Ungroup left an orphan")
    require(dist(aimed(released, "point", target), origin) < 1e-6, "Ungroup moved a grandchild")
    detached = attach("")
    require(detached["content"] == start["content"], "Detach failed to restore the original lamp")
    command(page, run, "undo")
    command(page, run, "undo")
    require(not inspect(run)["dirty"], "Undo did not return to the saved hierarchy")
    for _ in range(3):
        command(page, run, "undo")
    restored = save(page, run)
    require(restored["stamp"] == original["stamp"] and path.read_bytes() == raw, "Group edits changed source bytes")
