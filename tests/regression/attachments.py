"""Mounted and runtime glTF attachments share the true pose under animation and streaming."""

from __future__ import annotations

import base64
from math import dist
import os
from pathlib import Path
import shutil

from tests.support.host import ROOT, released, require
from toolchain.projects.project import Project, write_json
from toolchain.projects.validate import validate
from toolchain.sessions.player import WindowsPlayer

ACTOR = "assets/actor.glb"
HAND = "hand_r"
SCENE = "scenes/entry.json"
SCRIPT = """
local function mark(c,id)
    return {c.worldPoint(id,{0,0,0}),c.worldPoint(id,{1,0,0}),c.worldPoint(id,{0,1,0}),c.worldPoint(id,{0,0,1})}
end
local function same(c,id,a)
    local b=mark(c,id)
    for j=1,4 do for i=1,3 do
        assert(math.abs(a[j][i]-b[j][i])<0.00005,"jump at "..id.." frame "..c.frame)
    end end
end
return {
    start=function(c)
        assert(c.entity("watch/lamp").parentNode=="hand_r")
        c.state.original=mark(c,"watch/lamp")
    end,
    update=function(c)
        if c.pressed("Q") then c.attach3D("free","watch","missing") end
        if c.pressed("E") then c.attach3D("watch","watch/lamp","Lantern",{}) end
        if c.pressed("R") then c.detach3D("angled") end
        if c.pressed("T") then c.attach3D("solid","watch","hand_r",{}) end
        if c.frame==2 then
            local old=mark(c,"free")
            c.attach3D("free","watch","#22")
            same(c,"free",old)
        elseif c.frame==4 then
            c.attach3D("free","watch","hand_l",{})
            assert(c.entity("free").position[1]==0)
        elseif c.frame==8 then
            c.state.drop=mark(c,"watch/lamp")
            c.detach3D("watch/lamp")
            same(c,"watch/lamp",c.state.drop)
            assert(c.entity("watch/lamp").parent=="" and not c.entity("watch/lamp").parentNode)
        elseif c.frame==10 then
            c.set("watch",{position={0.45,0,0.1}, rotation={0,25,0}})
            c.stream3D({{500,0,0}})
        elseif c.frame==12 then
            c.stream3D({{0,0,0}})
        end
    end,
    afterPhysics=function(c)
        if c.state.drop then same(c,"watch/lamp",c.state.drop) end
        c.state.hand=c.socket("watch","hand_r")
        c.state.left=c.socket("watch","#22")
    end
}
"""


def fixture(root):
    (root / "assets/scripts").mkdir(parents=True)
    (root / "assets/scripts/main.lua").write_text(SCRIPT, encoding="utf8")
    for name, game in (("actor", "locomotion"), ("lamp", "thirdperson")):
        shutil.copyfile(ROOT / "templates" / game / f"assets/models/{name}.glb", root / f"assets/{name}.glb")
    game = {
        "id": "mounts",
        "title": "Lamp",
        "width": 960,
        "height": 540,
        "scene": SCENE,
        "script": "assets/scripts/main.lua",
        "player": {"windowsRenderer": "d3d12"},
    }
    write_json(root / "game.json", game)
    link = {"parentNode": HAND, "scale": [0.36] * 3, "mesh": {"model": "assets/lamp.glb"}}
    actor = {"mesh": {"model": ACTOR, "animation": "Walk_Loop", "time": 0.15}, "children": {"lamp": link}}
    write_json(root / "assets/watch.prefab.json", actor)
    write_json(
        root / "scenes/extra.json",
        {
            "name": "extra",
            "entities": [
                {"id": "tag", "parent": "other", "parentNode": "#46", "mesh": {"model": "@cube"}, "scale": [0.1] * 3},
                {"id": "other", "mesh": {"model": ACTOR, "animation": "Jog"}},
            ],
        },
    )
    doc = {
        "name": "dusk",
        "camera3d": {"eye": [-1.6, 1.4, 3.2], "target": [0, 0.97, 0], "fov": 36},
        "environment": {"sky": "#242954", "horizon": "#bd8971", "sun": "#ffdfab", "ambient": "#8995c3"},
        "partition": {"cells": [{"id": "pier", "scene": "scenes/extra.json", "origin": [2, 0, -1]}]},
        "prefabs": {"Walker": {"source": "assets/watch.prefab.json"}},
        "entities": [
            {"id": "watch", "prefab": "Walker", "parent": "base"},
            {"id": "base", "position": [0.2, 0, 0], "rotation": [0, -17, 0]},
            {
                "id": "light",
                "parent": "watch/lamp",
                "position": [0, 0.65, 0],
                "light": {"color": "#ffc067", "intensity": 2},
            },
            {"id": "free", "position": [1, 2, -1], "scale": [-0.2, 0.2, 0.2], "rotation": [17, 90, 62]},
            {"id": "wide", "scale": [3, 1, 1]},
            {"id": "angled", "parent": "wide", "rotation": [0, 43, 0]},
            {"id": "solid", "body3d": {"type": "static"}, "position": [0, -1, 0]},
            {
                "id": "floor",
                "mesh": {"model": "@cube", "color": "#567085"},
                "position": [0, -0.1, 0],
                "scale": [8, 0.2, 8],
            },
        ],
    }
    write_json(root / SCENE, doc)
    return Project.load(str(root)), doc


def run(exe: Path, work: Path, reports: Path):
    project, doc = fixture(work / "game")
    reports.mkdir(exist_ok=True, parents=True)
    checked = validate(project)
    require(checked["ok"], checked["issues"])
    path = project.path / SCENE
    for node in ("miss", "#99999", "*", 0):
        doc["entities"][0]["children"] = {"lamp": {"parentNode": node}}
        write_json(path, doc)
        issues = validate(project)["issues"]
        require(issues and "parentNode" in str(issues), (node, issues))
    del doc["entities"][0]["children"]
    write_json(path, doc)
    (work / "home").mkdir()
    host = WindowsPlayer.launch(
        exe.resolve(),
        work / "controls",
        project=project.path.resolve(),
        hidden=True,
        paused=True,
        env={**os.environ, "IFSCAPE_HOME": str((work / "home").resolve())},
    )
    try:
        host.ready()
        host.negotiate()
        exercise(host, reports, path, doc)
    finally:
        closed = host.close()
    released(closed)
    print("GLTF attachment transforms, glTF node validation, partition, seek and detach passed", flush=True)


def exercise(host, reports, path, doc):
    def inspect(ticks):
        state = host.session("seek", recording={"steps": [{"op": "advance", "frames": ticks}]})
        require(state["ok"], state["errors"])
        return state["final"]

    def observe(**query):
        result = host.session("observe", query=query)
        require(result["ok"], result["errors"])
        return result

    first = host.session("hold")["final"]
    held = first["entities"]["watch/lamp"]
    require(held["parentNode"] == HAND and "parentNodeFrame" in held, held)
    probe = observe(onlyMotion=True, motion={"id": "watch", "nodeFrames": [HAND, "#46"]})["motion"]
    frames = probe["nodeFrames"]
    require(frames[HAND] == frames["#46"] and dist(frames[HAND][3], held["worldPosition"]) < 1e-5, frames)
    start = observe()["image"]
    (reports / "held.png").write_bytes(base64.b64decode(start.split(",")[1]))
    for tick in (1, 2, 4, 7, 8, 10, 12, 20, 4):
        world = inspect(tick)
        obj = world["entities"]
        hand = world["state"]["hand"]
        lamp = obj["watch/lamp"]
        expected = hand["position"] if tick < 8 else world["state"]["drop"][0]
        require(dist(lamp["worldPosition"], expected) < 1e-5, (tick, lamp, expected))
        if tick >= 4:
            require(dist(obj["free"]["worldPosition"], world["state"]["left"]["position"]) < 1e-5, tick)
        if tick in (1, 4, 12, 20):
            other = observe(onlyMotion=True, motion={"id": "pier/other", "nodeFrames": [HAND]})
            require(dist(other["motion"]["nodeFrames"][HAND][3], obj["pier/tag"]["worldPosition"]) < 1e-5, tick)
        if tick == 10:
            require("pier/tag" not in obj, "Departed cell left a ghost")
        if tick in (7, 20):
            (reports / f"t{tick}.png").write_bytes(base64.b64decode(observe()["image"].split(",")[1]))
    old = host.session("hold")["final"]["entities"]
    for key, why in (("Q", "missing"), ("E", "cyclic"), ("R", "shear"), ("T", "root")):
        invalid = host.session("seek", recording={"steps": [{"op": "tap", "key": key}]})
        require(not invalid["ok"] and why in str(invalid["errors"]), (key, invalid.get("errors")))
        require(host.session("hold")["final"]["entities"] == old, "A rejected attachment changed the player")
    doc["entities"][0]["children"] = {"lamp": {"parentNode": "none"}}
    write_json(path, doc)
    invalid = host.session("remount", scene=SCENE)
    require(not invalid["ok"] and "watch/lamp" in str(invalid["errors"]), invalid.get("errors"))
    require(host.session("hold")["final"]["entities"] == old, "A failed remount changed the player")
    del doc["entities"][0]["children"]
    entity_deltas(host, path, doc)


def entity_deltas(host, path, doc):
    """Identical authored children may change through a cell or skeletal ancestor."""
    doc["entities"].extend({"id": f"buoy{i}"} for i in range(256))

    def mount(base=""):
        write_json(path, doc)
        receipt = host.session("remount", scene=SCENE, entityBase=base)
        require(receipt["ok"], receipt["errors"])
        frame = receipt["entityFrame"]
        require(frame.get("base", "") == base, frame)
        return frame["id"], receipt["final"]["entities"]

    token, full = mount()
    token, delta = mount(token)
    require(not delta, "unchanged partition retransmitted")
    shutil.copyfile(path.parent / "extra.json", path.parent / "other.json")
    doc["partition"]["cells"][0]["scene"] = "scenes/other.json"
    token, delta = mount(token)
    require(set(delta) == {"pier/other", "pier/tag"}, list(delta))
    require({**full, **delta} == host.session("hold")["final"]["entities"], "cell source missing from frame")
    del doc["partition"]
    token, full = mount()
    doc["entities"][0]["mesh"] = {"time": 0.6}
    token, delta = mount(token)
    require(set(delta) == {"watch", "watch/lamp", "light"}, list(delta))
    require(full["watch/lamp"]["parentNodeFrame"] != delta["watch/lamp"]["parentNodeFrame"], "stale socket")
    require({**full, **delta} == host.session("hold")["final"]["entities"], "child transform missing from frame")
