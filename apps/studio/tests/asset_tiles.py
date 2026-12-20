"""Real authored models, a hierarchy, a tiny prop, and a library larger than one viewport."""

from pathlib import Path
import os
import shutil

from apps.studio.tests.environment import ROOT
from toolchain.projects.project import read_object, write_json


def populate(root: Path, count=1000):
    sources = ROOT / "templates/thirdperson/assets/models"
    models = root / "assets/atelier"
    models.mkdir()
    for file in sorted(sources.glob("*.glb")):
        shutil.copyfile(file, models / file.name)
    shutil.copyfile(ROOT / "templates/locomotion/assets/models/actor.glb", models / "actor.glb")
    shutil.copyfile(ROOT / "examples/vale/assets/models/wildflowers.glb", models / "flowers.glb")
    shutil.copyfile(ROOT / "examples/tidal/assets/models/planter.glb", models / "basket.glb")
    write_json(
        root / "assets/kits/小信物.prefab.json", {"mesh": {"model": "assets/atelier/stamp.glb"}, "scale": [0.002] * 3}
    )
    write_json(
        root / "assets/kits/庭院.prefab.json",
        {
            "children": {
                "pot": {"mesh": {"model": "assets/atelier/basket.glb"}},
                "lamp": {"mesh": {"model": "assets/atelier/lamp.glb"}, "position": [0, 0.5, 0]},
            }
        },
    )
    file = root / "game.json"
    data = read_object(file)
    data.update(width=1280, height=720)
    write_json(file, data)
    scene_file = root / data["scene"]
    scene = read_object(scene_file)
    scene["camera3d"].update(eye=[4, 3.2, 8], target=[0, 0.65, 0])
    write_json(scene_file, scene)
    library = root / "assets/stock"
    library.mkdir()
    raw = (models / "lamp.glb").read_bytes()
    for i in range(count):
        (library / f"marker-{i:04}.glb").write_bytes(raw)


def exercise(page, run, game, reports):
    import base64
    from io import BytesIO
    from PIL import Image
    from browser import require, shot
    from editing import press, inspect, point, command
    from toolchain.build.identity import identify

    def card(name):
        return page.locator(f'.assetgrid [data-source="{name}"]')

    def lookup(word):
        page.fill("#assetSearch", word)

    def thumbnail(name):
        canvas = card(name).locator("canvas[data-key]")
        canvas.wait_for()
        return canvas

    files = identify(game)
    original = inspect(run)
    actor = "assets/atelier/actor.glb"
    flowers = "assets/atelier/flowers.glb"
    lamp = "assets/atelier/lamp.glb"
    marker = "assets/stock/marker-0999.glb"
    yard = "prefab:庭院"
    tiny = "prefab:小信物"
    desc = run.op("describe")
    require(desc["catalog"]["thumbnails"]["limit"] == 12, "Missing player thumbnail capability")
    press(page, "filter:cube")
    require(page.locator(".assetgrid .placeable").count() < 150, "Entire model library was instantiated")
    require(thumbnail(flowers).get_attribute("data-detail") is not None, "Flower field was shown as dots")
    thumbnail(actor)
    card(actor).hover()
    require("骨骼" in page.inner_text(".asset-meta"), "Actor properties missing")
    shot(page, reports / "catalogue.png")
    page.locator(".assetgrid").evaluate("el=>el.scrollTop=el.scrollHeight")
    thumbnail(marker)
    shot(page, reports / "last-row.png")
    query = "蒙皮 Idle_Loop M_Joints"
    lookup(query)
    thumbnail(actor)
    require(page.locator(".assetgrid .placeable").count() == 1, "Metadata filter lost")
    found = run.op("catalog", {"query": query})
    require(
        found["total"] == 1 and found["items"][0]["source"] == actor and found["items"][0]["geometry"]["joints"] == 65,
        found,
    )
    card(actor).click()
    view = page.locator('#modelView[aria-busy="false"]')
    view.wait_for()
    before = view.evaluate("c=>c.toDataURL()")
    page.click("#opposite")
    view.wait_for()
    require(
        view.evaluate("c=>c.toDataURL()") != before and page.input_value("#placeYaw") == "0", "Camera changed placement"
    )
    shot(page, reports / "actor.png")
    press(page, "dismiss")
    press(page, "filter:prefab")
    lookup("")
    thumbnail(yard)
    thumbnail(tiny)
    card(yard).hover()
    require("3 个节点" in page.inner_text(".asset-meta"), "Prefab group summary missing")
    shot(page, reports / "composites.png")

    sources = [actor, flowers, lamp, marker, yard, tiny]

    def read():
        reply = run.op("catalog.thumbnails", {"sources": sources})
        require([row["source"] for row in reply["items"]] == sources, "Image order changed")
        for row in reply["items"]:
            require("image" in row, row.get("reason"))
            raw = base64.b64decode(row["image"].split(",")[-1])
            with Image.open(BytesIO(raw)) as image:
                require(
                    image.size == (192, 144) and len(image.getcolors(192 * 144) or []) > 12,
                    "Empty frame " + row["source"],
                )
        return dict(zip(sources, reply["items"])), reply["stats"]

    keys, stats = read()
    again, hit = read()
    require(keys == again and stats["unique"] == 5 and hit["hits"] == 5, hit)
    require(
        keys[flowers]["framing"] == "detail" and keys[lamp]["key"] == keys[marker]["key"],
        "Wrong framing or deduplication",
    )
    require(0 < max(keys[tiny]["size"]) < 0.01 and keys[yard]["nodes"] == 3, "Lost authored dimensions")
    require(identify(game) == files and run.state()["content"] == original["content"], "Preview changed author data")
    box = card(yard).bounding_box()
    scene = """() => {
        const canvas=document.createElement('canvas');
        canvas.width=96;canvas.height=54;
        canvas.getContext('2d').drawImage(document.querySelector('#scenePixels'),0,0,96,54);
        return canvas.toDataURL();
    }"""
    baseline = page.evaluate(scene)
    page.mouse.move(box["x"] + 25, box["y"] + 20)
    page.mouse.down()
    page.mouse.move(*point(page, 680, 475), steps=10)
    page.wait_for_selector("#placeHint")
    page.wait_for_function("() => document.querySelector('#statusInfo').textContent.includes('落在 ')")
    page.wait_for_function(f"image=>({scene})()!==image", arg=baseline)
    require(run.state()["content"] == original["content"], "Hover published a draft")
    shot(page, reports / "placing.png")
    page.mouse.up()
    page.wait_for_function("()=>document.querySelectorAll('[data-node]').length>=4")
    placed = inspect(run)
    require(
        placed["dirty"]
        and any(
            c.get("value", {}).get("prefab") == "庭院" for c in placed["changes"] if isinstance(c.get("value"), dict)
        ),
        "Lost prefab",
    )
    command(page, run, "undo")
    require(not inspect(run)["dirty"] and identify(game) == files, "Undo left a registration or files behind")

    # Same filename, same timestamp, different bytes. Both a direct model
    # and the independently authored hierarchy containing it must refresh.
    path = game.path / lamp
    prior = path.stat()
    path.write_bytes((game.path / "assets/atelier/bell.glb").read_bytes())
    os.utime(path, ns=(prior.st_atime_ns, prior.st_mtime_ns))
    target = run.op("resources.scan")["target"]
    result = command(page, run, "resources.reload", {"target": target, "resetHistory": True})
    require(result["stamp"] == target and not result["previewError"], "Stale resources")
    refreshed, stats = read()
    for key in sources:
        require(
            (keys[key]["key"] != refreshed[key]["key"]) == (key in (lamp, yard)), "Wrong dependency invalidation " + key
        )
    press(page, "filter:prefab")
    lookup("庭院")
    require(thumbnail(yard).get_attribute("data-key") == refreshed[yard]["key"], "Visible stale card")
    print("Catalogue cache", hit, stats)
