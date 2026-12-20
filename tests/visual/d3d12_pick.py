"""Check the native editor's visible-pixel contract on an actual D3D12 device."""

from __future__ import annotations

import argparse
import base64
from io import BytesIO
import os
from pathlib import Path
import shutil
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tests.support.host import ROOT, require, released
from tests.visual.d3d12 import fixture
from tests.visual.player_keys import until, window
from toolchain.projects.project import read_object, write_json
from toolchain.sessions.player import WindowsPlayer
from PIL import Image
import numpy as np


def prepare(folder):
    fixture(folder)
    game = read_object(folder / "game.json")
    game.update(title="Ifscape player keys", player={"windowsRenderer": "d3d12", "screenshots": True}, pixelArt=True)
    write_json(folder / "game.json", game)
    (folder / game["script"]).write_text(
        'return {start=function(c) c.region("zone",0,0,40,40,4) end, update=function() end}', encoding="utf-8"
    )
    scene = read_object(folder / game["scene"])
    scene["camera3d"]["eye"] = [0, 0, 5]
    scene["camera2d"] = {"center": [300, 200]}
    scene["environment"]["shadows"] = False
    scene["entities"][0]["mesh"].update(color="#162947", unlit=True)
    scene["entities"][1]["mesh"].update(color="#44f6a0", unlit=True)
    scene["entities"].extend(
        [
            dict(
                id="film", position=[1.75, 0.65, 2], scale=[0.7, 0.7, 0.2], mesh=dict(model="@cube", color="#ff77007f")
            ),
            dict(
                id="ghost", position=[1.75, 0.65, 3], scale=[0.7, 0.7, 0.2], mesh=dict(model="@cube", color="#ff770000")
            ),
            dict(id="hud", position=[300, 200, 0], sprite=dict(size=[40, 30], color="#ff99ee", layer=4)),
            dict(id="badge", position=[300, 200, 0], sprite=dict(texture="assets/badge.png", size=[40, 30], layer=5)),
            dict(
                id="holder",
                position=[20, 0, 0],
                mesh=dict(model="assets/actor.glb", animation="Idle_Loop", time=0.46),
            ),
            dict(
                id="grip",
                parent="holder",
                parentNode="hand_r",
                scale=[0.25, 0.25, 0.25],
                mesh=dict(model="@cube", color="#ff00ff", unlit=True),
            ),
        ]
    )
    badge = Image.new("RGBA", (2, 1))
    badge.putpixel((1, 0), (240, 208, 33, 255))
    badge.save(folder / "assets/badge.png")
    shutil.copyfile(ROOT / "templates/locomotion/assets/models/actor.glb", folder / "assets/actor.glb")
    write_json(folder / game["scene"], scene)
    return game


def rollback(player):
    """A hidden, animated owner still drives the visible prop during a gesture."""
    baseline = player.session("hold")
    query = dict(
        hidden=["holder", "hud", "badge"],
        camera3d=dict(eye=[20, 1, 5], target=[20, 1, 0], ortho=True, height=4),
    )
    image = player.session("observe", query=query)["image"]
    rgb = np.asarray(Image.open(BytesIO(base64.b64decode(image.split(",")[1]))).convert("RGB"))
    y, x = np.nonzero((rgb[:, :, 0] > 200) & (rgb[:, :, 2] > 200) & (rgb[:, :, 1] < 100))
    require(len(x) > 10, "Could not locate animated prop")
    point = [int(np.mean(x)), int(np.mean(y))]
    offset = 0.75
    after = [point[0] + offset * rgb.shape[0] / 4, point[1]]
    move = dict(id="holder", position=[20 + offset, 0, 0])
    for pixel, patch in ((point, {}), (after, {"preview": move}), (point, {})):
        hit = player.session("observe", query={**query, "point": pixel, **patch})
        require(hit["pick"]["id"] == "grip", hit)
    edits = [move, dict(id="grip", rotation=[20, 70, 0], scale=[1, 1, 1])]
    for broken in (
        dict(hidden=["gates", "gates", "curtain", 7]),
        dict(hidden=["gates", "curtain"], point=point, rect=[-1, 1, 1, 1]),
    ):
        reply = player.session("observe", query={**query, "previews": edits, **broken})
        require(not reply["ok"], "Malformed observer request accepted")
        held = player.session("hold")
        require(held["final"]["entities"] == baseline["final"]["entities"], "Preview changed gameplay entities")
        require(held["session"] == baseline["session"], "Preview changed gameplay time")
        require(player.session("observe", query=query)["image"] == image, "Stale attachment or visibility")


def check(player, reports):
    original = player.session("hold")
    device = original["final"]["resources"]["gpu"]["device"]
    require(device["path"] == "d3d12", device)
    queries = {}

    def pick(name, x, y, **extra):
        reply = player.session("observe", query={"point": [x, y], **extra})
        require(reply["ok"] and "image" not in reply, reply.get("errors"))
        queries[name] = hit = reply["pick"]
        return hit

    def image():
        reply = player.session("observe", query={})
        return base64.b64decode(reply["image"].partition(",")[2], validate=True)

    source = image()
    (reports / "selection.png").write_bytes(source)
    frame = Image.open(BytesIO(source)).convert("RGBA")
    raw = player.preview("observe", frame.size, query={})
    require(raw["image"] == frame.tobytes(), "shared RGBA8 differs from PNG or D3D row pitch leaked")
    region = pick("region", 10, 10)
    require(region["id"] == "zone" and region["region"]["layer"] == 4 and not region["surface"], region)
    gate = pick("gate", 212, 200, rect=[0, 0, 600, 400])
    surface = gate["surface"]
    require(gate["id"] == "gates" and gate["bounds"] == [187, 150, 226, 100], gate)
    require((surface["material"], surface["node"], surface["nodeIndex"]) == ("clay", "panel", 0), surface)
    require(surface["decalMask"] == 1 and np.allclose(surface["faceNormal"], [0, 0, 1], atol=2e-5), surface)
    require(
        surface["usedModel"] == "assets/gate.glb" and np.allclose(surface["world"], [-0.875, -0.005, 2], atol=2e-6),
        surface,
    )
    require(abs(surface["local"][2]) < 2e-6 and abs(surface["depth"] - (3 - 0.05) / (30 - 0.05)) < 2e-6, surface)
    require(gate["regions"] == [{"id": "zone", "layer": 4, "order": 0, "area": 1600}], gate)
    coverage = {item["id"]: item["pixels"] for item in gate["coverage"]}
    require(coverage == dict(wall=223900, gates=10000, film=4900, hud=600, badge=600), coverage)
    # Match the rendered green silhouette and the point hit, independent of the ID output.
    pixels = np.asarray(frame)
    green = (pixels[:, :, 1] > pixels[:, :, 0]) & (pixels[:, :, 1] > pixels[:, :, 2])
    require(green.sum() == coverage["gates"] and green[200, 212] and not green[200, 163], green.sum())
    require(pick("hole", 163, 200)["id"] == "wall", queries)
    require(pick("other", 388, 200)["id"] == "gates", queries)
    require(pick("transparent", 475, 135)["id"] == "film", queries)
    require(pick("hidden", 212, 200, hidden=["gates"])["id"] == "wall", queries)
    sprite = pick("sprite", 289, 200, rect=[280.5, 185.5, 20, 30])
    require(sprite["id"] == "hud" and sprite["surface"]["kind"] == "sprite", sprite)
    require(sprite["coverage"] == [{"id": "hud", "pixels": 600}], sprite)
    require(pick("badge", 310, 200)["id"] == "badge", queries)
    require(pick("empty", 212, 200, hidden=["gates", "wall"])["id"] == "", queries)
    moved = pick("moved", 212, 200, preview=dict(id="gates", position=[0.8, 0, 2]))
    require(moved["id"] == "wall", moved)
    far = dict(id="lod", mesh=dict(model="@cube", lodModel="assets/gate.glb", lodDistance=1))
    lod = pick(
        "lod",
        300,
        200,
        isolated=True,
        additions=[far],
        camera3d=dict(eye=[0, 0, 5], target=[0, 0, 0], ortho=True, height=4),
    )
    require(lod["surface"]["model"] == "@cube" and lod["surface"]["usedModel"] == "assets/gate.glb", lod)
    pose = []
    for at in (0, 0.46):
        actor = dict(
            id="skin", rotation=[0, 180, 0], mesh=dict(model="assets/actor.glb", animation="Idle_Loop", time=at)
        )
        camera = dict(eye=[0, 0.98, 4], target=[0, 0.98, 0], ortho=True, height=2.2)
        item = pick(f"pose-{at}", 300, 200, isolated=True, additions=[actor], camera3d=camera)
        require(item["id"] == "skin" and item["surface"]["usedModel"] == "assets/actor.glb", item)
        pose.append(item["surface"]["world"])
    require(not np.allclose(*pose), pose)
    rollback(player)
    require(image() == source, "observer gestures changed the original image")
    require(player.session("hold")["session"] == original["session"], "picking advanced the player")
    require(player.request({"op": "step", "frames": 1})["ok"], "failed to advance after picking")
    gpu = player.session("hold")["final"]["resources"]["gpu"]
    require(0 < gpu["previewReadbackBytes"] <= 64 * 1024**2, gpu)
    require(gpu["picking"]["readbackBytes"] == 32, gpu["picking"])
    write_json(
        reports / "selection.json",
        dict(device=device, hits=queries, picking=gpu["picking"], readback=gpu["previewReadbackBytes"]),
    )


def screenshot(player, folder, reports):
    # Send F10 only to this hidden test window. Its development hint appears
    # at the top left. The rest of the screenshot must match the observer.
    press, _ = window(player.pid)
    press(0x79)
    photo = until(lambda: next((path for path in folder.glob("*.png") if path.stat().st_size), None))
    with Image.open(photo) as shot, Image.open(reports / "selection.png") as source:
        require(shot.size == source.size, shot.size)
        crop = (0, 40, *shot.size)
        require(shot.crop(crop).tobytes() == source.crop(crop).tobytes(), "F10 changed player pixels")


def tiled(player, reports):
    # Start on the last tile. A hidden GLFW window may still be capped by
    # Windows. Counts refer to actual viewport pixels, not design pixels.
    bounds = [0, 0, 3300, 2200]
    request = {"point": [3200, 2111], "rect": bounds}
    item = player.session("observe", query=request)["pick"]
    png = player.session("observe", query={})["image"]
    size = Image.open(BytesIO(base64.b64decode(png.partition(",")[2]))).size
    scale = min(size[0] / 3300, size[1] / 2200)
    width, height = int(3300 * scale + 0.5), int(2200 * scale + 0.5)
    require(item["id"] == "wall" and np.allclose(item["bounds"], bounds), item)
    require(sum(x["pixels"] for x in item["coverage"]) == width * height, item)
    write_json(reports / "tiles.json", dict(output=size, viewport=[width, height], hit=item))


def run(exe, work, reports):
    reports.mkdir(exist_ok=True, parents=True)
    folder = work / "game"
    game = prepare(folder)
    (work / "local").mkdir()
    for name, operation in (("standard", check), ("tiled", tiled)):
        if name == "tiled":
            game.update(width=3300, height=2200)
            write_json(folder / "game.json", game)
        player = WindowsPlayer.launch(
            exe.resolve(),
            work / name,
            project=folder.resolve(),
            paused=True,
            hidden=True,
            env={**os.environ, "IFSCAPE_HOME": str((work / "local").resolve())},
        )
        try:
            player.ready()
            player.negotiate()
            operation(player, reports)
            if name == "standard":
                screenshot(player, work / "local/userdata/photos" / game["id"], reports)
        finally:
            result = player.close()
        released(result)
    print("D3D12 pixel picking, animation, regions, image transport and tiling passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--reports", type=Path, required=True)
    args = parser.parse_args()
    run(args.exe, args.work, args.reports)
