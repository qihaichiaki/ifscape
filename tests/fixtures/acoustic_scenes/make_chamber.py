"""Generate an editable Ifscape spatial audio example. Run from the SDK source tree with NumPy."""

import argparse
from math import cos, pi, sin, tau
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))
from toolchain.assets import BinaryScene, Mesh
from toolchain.projects.project import write_json
from score import render

INK, TEAL, GOLD, LIGHT, IVORY = "172841", "185569", "f9aa46", "fff6ce", "e8d2b5"
Y, Z = (0, 1, 0), (0, 0, 1)


def nave():
    m = Mesh("Tide")
    m.box((0, -.27, 3), (27, .4, 7), INK)
    for k in range(-13, 14):
        for row in range(7):
            shade = ("b3c8cd", "cbcac4", "b0bdc1")[(row * k + k) % 3]
            m.box((k, -.045, row), (.993, .09, .993), shade, bottom=False)
        m.box((k, .005, .6), (.14, .01, .14), TEAL, pi / 4)
    for z in (.44, .76, 3.12, 3.32):
        m.box((0, .004, z), (27, .011, .04), TEAL)
    for x in (-11, 0, 11):
        for r in (.67, .76):
            m.hoop((x, .002, 1.84), Y, r, .014, TEAL, 32, 4)
    for x in (-5, 0, 5):
        for radius, width, colour in ((2.5, .19, TEAL), (2.3, .046, GOLD), (2.18, .025, IVORY)):
            for i in range(16):
                def p(n):
                    angle = n * pi / 16
                    return x + radius * cos(angle), 2.05 + radius * sin(angle), 1.08
                m.beam(p(i), p(i + 1), width, colour, width * 1.8)
        for strip in range(-2, 3):
            y = 4.55 - .085 * strip**2
            m.box((x + strip, y, 1.08), (.92, .085, .37), INK)
    m.box((0, 4.85, 3.5), (16, .38, 5.7), TEAL)
    m.box((0, 4.63, 1.1), (15.5, .066, .6), GOLD)
    for x in (-14, -9.5, 9.5, 14):
        for k in range(2):
            h = 1.9 - k * 1.2
            m.lathe((x, h, -3 - 2 * k), [(-5, .35), (-.19, .59), (-.13, .64, GOLD), (0, .5)], TEAL, 8)
            m.mat = "glow"
            m.oval((x, h + .18, -3 - 2 * k), (.24, .33, .24), LIGHT)
            m.mat = "clay"
    for i in range(-17, 18):
        h = 5 + 4 * sin(i * 3.9) + 2 * cos(i * .8)
        m.post((i * 2.22, -3, -26 + i % 4), (i * 2.22, h, -26 + i % 4), 2.8, "62606f", .36)
        if i % 2:
            m.post((i * 2.22, h, -26 + i % 4), (i * 2.22, h + 2.4, -26 + i % 4), .23, INK, .028)
    return m


def pier():
    m = Mesh("Gilded pier")
    for y, span, height, tint in ((.43, 1.04, .86, TEAL), (.86, .96, .11, GOLD),
                                  (2.37, .84, 3, IVORY), (4.12, 1.03, .68, TEAL)):
        m.box((0, y, 0), (span, height, span), tint)
    for side in (-1, 1):
        m.box((side * .32, 2.325, .425), (.031, 2.9, .024), GOLD)
    m.box((0, 2.325, .428), (.3, 2.96, .04), TEAL)
    for y, width in ((1.55, .022), (2.4, .057), (3.25, .022)):
        m.hoop((0, y, .484), Z, .254, width, GOLD, 4, 4)
    m.mat = "glow"
    m.oval((0, 2.4, .5), (.116, .264, .124), LIGHT)
    return m


def bell():
    m = Mesh("Singing sun")
    m.mat = "brass"
    for r, w in ((1.17, .046), (1.31, .022), (1.55, .023)):
        m.hoop((0, 0, 0), Z, r, w, GOLD, 40)
    for i in range(16):
        angle = tau * i / 16
        x, y = cos(angle), sin(angle)
        m.post((1.2*x, 1.2*y, 0), (1.66*x, 1.66*y, 0), .062, GOLD, .012)
    m.lathe((0, 0, 0), [(-.52, .82), (-.4, .8), (-.3, .66, TEAL), (.22, .49, TEAL), (.26, .5),
                         (.28, .48), (.55, .44, TEAL), (.69, .29), (.71, .25)], GOLD, 24)
    m.hoop((0, .88, 0), Z, .2, .052, GOLD, 12)
    m.mat = "glow"
    m.hoop((0, -.5, 0), Y, .82, .026, LIGHT, 24)
    m.oval((0, -.73, 0), (.12, .27, .12), LIGHT)
    for y, width in ((-.22, .13), (.34, .045)):
        m.oval((0, y, .65 - (y + .22) * .35), (width, 1.84*width, width), LIGHT)
    return m


def lantern():
    m = Mesh("Moon kite")
    m.mat = "moon"
    m.oval((0, 0, 0), (.13, .23, .13), "bcfaff", 8)
    m.mat = "brass"
    m.hoop((0, 0, 0), Z, .29, .026, GOLD, 4)
    for s in (-1, 1):
        m.beam((.075*s, .04, 0), (.43*s, .17, 0), .042, IVORY)
        m.beam((0, -.29, 0), (.06*s, -.59, 0), .016, GOLD)
    return m


def generate(out):
    out.mkdir(parents=True, exist_ok=False)
    assets = out / "assets"
    models = assets / "models"
    models.mkdir(parents=True)
    for model in (nave, pier, bell, lantern):
        data = BinaryScene(model(), materials={"moon": {"emissive": [.25, 1, 1]}}).bytes()
        (models / f"{model.__name__}.glb").write_bytes(data)
    render(assets / "sound")
    (assets / "scripts").mkdir()
    (assets / "scripts/walk.lua").write_bytes((HERE / "walk.lua").read_bytes())
    write_json(out / "game.json", {
        "title": "回音踏廊", "id": "chamber", "width": 1024, "height": 576,
        "scene": "scenes/main.json", "script": "assets/scripts/walk.lua",
        "preload": [f"assets/sound/{name}.wav" for name in ("bell", "lantern", "breeze")]})
    write_json(out / "scenes/main.json", {
        "name": "colonnade",
        "camera3d": {"eye": [0, 1.69, 5.6], "target": [0, 1.87, -1.8], "fov": 54},
        "environment": {
            "sky": "#23477e", "horizon": "#ffbe97", "ground": "#a1c7ee", "clouds": .35,
            "ambient": "#a3c7fd", "sun": "#ffcca8", "intensity": 3.8, "direction": [.78, .55, -.4],
            "fogStart": 8, "fogEnd": 43, "haze": .21, "shadowSize": 18, "shadowCascades": 2,
            "ambientOcclusion": .65, "bloom": .28, "vignette": .19, "saturation": 1.13, "samples": 4},
        "ocean": {"height": -.8, "deep": "#164569", "shallow": "#57b6af", "waveHeight": .13, "speed": .65},
        "prefabs": {"pier": {"mesh": {"model": "assets/models/pier.glb"},
                             "body3d": {"size": [.84, 4.5, .84], "offset": [0, 2.25, 0], "category": 1}}},
        "entities": [
            {"id": "nave", "mesh": {"model": "assets/models/nave.glb"}},
            *[{"id": f"pier{i}", "prefab": "pier", "position": [x, 0, 1.08]}
              for i, x in enumerate((-7.5, -2.5, 2.5, 7.5))],
            {"id": "bell", "mesh": {"model": "assets/models/bell.glb"}, "position": [0, 2.1, -1.8],
             "emitter3d": {"file": "assets/sound/bell.wav", "range": 30, "gain": .54, "send": 1,
                           "radius": .48, "priority": 2, "mask": 1}},
            {"id": "wind", "position": [-7.4, 1, 3],
             "emitter3d": {"file": "assets/sound/breeze.wav", "range": 28, "gain": .18, "send": .21, "mask": 0}},
            {"id": "carrier", "position": [-1.4, 2.1, -.5]},
            {"id": "kite", "parent": "carrier", "mesh": {"model": "assets/models/lantern.glb"},
             "emitter3d": {"file": "assets/sound/lantern.wav", "range": 21, "gain": .26,
                           "send": .9, "radius": .13, "mask": 1}},
            {"id": "hall", "position": [0, 2, 4],
             "acousticZone": {"size": [16, 8, 9], "fade": 2.2, "dry": .72,
                              "reverb": {"gain": .94, "hfRatio": .61, "decay": 4, "preDelay": .04}}},
            {"id": "niche", "position": [4.3, 2, 4],
             "acousticZone": {"size": [4.5, 5, 7], "fade": 1.3, "priority": 1, "dry": .96,
                              "reverb": {"gain": .34, "decay": .9, "preDelay": .008}}},
        ]})
    write_json(out / "walk.json", {"steps": [{"op": "advance", "frames": 1320}]})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="A new project directory")
    generate(parser.parse_args().out)
