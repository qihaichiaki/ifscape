"""Record, trim and audition an InputTrack without disturbing the live Studio or F8 player."""

import argparse
import base64
import json
from pathlib import Path

from browser import ROOT, browser, page_for, require, server, shot, write_json
from editing import command, inspect, press
from fixtures import build_web
from apps.studio.examples import copy_game
from toolchain.build.identity import digest

LIVE = "assets/inputs/Parade.json"
NEW = "assets/inputs/镜台.json"
FOREIGN = "assets/sequences/镜台.json"
PRIVATE = "assets/inputs/Creator.json"
INVALID = "assets/inputs/Other.json"
ORIGINAL = [{"op": "tap", "key": "Q"}, {"op": "advance", "frames": 58}]
STEPS = [
    {"op": "key", "key": "W", "down": True},
    {"op": "mouse", "button": "LEFT", "x": 300, "y": 210, "down": True},
    {"op": "pad", "buttons": ["LB"], "left": [0.25, 0.8], "rt": 0.7},
    {"op": "advance", "frames": 4},
    {"op": "pad", "buttons": ["LB"], "left": [0.4, 0.2], "rt": 0.5},
    {"op": "advance", "frames": 8},
    {"op": "mouse", "x": 317, "y": 204, "wheel": -1.25},
    {"op": "key", "key": "Q", "down": True},
    {"op": "key", "key": "Q", "down": False},
    {"op": "advance", "frames": 12},
    {"op": "pad", "buttons": [], "left": [0.5, -0.1], "rt": 0.3},
    {"op": "advance", "frames": 6},
    {"op": "clear"},
    {"op": "advance", "frames": 15},
]
SCENES = [
    {"op": "key", "key": "W", "down": True},
    {"op": "advance", "frames": 9},
    {"op": "key", "key": "E", "down": True},
    {"op": "advance", "frames": 11},
    {"op": "key", "key": "D", "down": True},
    {"op": "advance", "frames": 8},
]
SCRIPT = """
return {
    start = function(c)
        local n = c.inputTrack("ghost", c.readJson("assets/inputs/Parade.json"))
        if n > 240 then error("intro exceeds four seconds") end
        c.state = {duration=n, x=0, q=0, first=false, virtual=false, jump=false}
    end,
    update = function(c)
        local s = c.state
        local g = c.playInput("ghost")
        s.virtual = g.held.W or false
        s.jump = g.pressed.W or false
        if c.pressed("E") then c.scene("scenes/main.json", {gate="side"}) end
        if c.pressed("W") then s.first=true end
        if c.held("W") then s.x=s.x+0.05 end
        if c.pressed("Q") then s.q=s.q+1 end
        c.set("cube",{position={s.x, s.first and 1.3 or .9, 0}, rotation={0,s.x*25,0}})
    end
}
"""


def fixture(work):
    game = copy_game(ROOT / "templates/basic3d", work / "game")
    (game.path / game.game["script"]).write_text(SCRIPT, encoding="utf-8")
    write_json(game.path / LIVE, ORIGINAL)
    write_json(game.path / FOREIGN, [{"at": 0, "camera3d": {"fov": 36}}])
    write_json(game.path / PRIVATE, {"author": "creator", "steps": ORIGINAL})
    write_json(game.path / INVALID, [{"op": "set", "path": "/state/x", "value": 22}])
    return game
