"""Synthetic PMX reader, private material selection and GLB conversion."""

from argparse import ArgumentParser
from dataclasses import replace
from pathlib import Path
from struct import pack
import tempfile
import unittest

import numpy as np
from PIL import Image

from toolchain.assets import art, pmx
from toolchain.assets.pmx_glb import PmxScene, texture_path, toon_curve
from toolchain.projects.project import Problem, scratch_dir, write_json


def ribbon(version=2.1, utf8=True):
    """An independent three-vertex pennant with a short chain and one morph."""
    def text(s):
        data = s.encode("utf-8" if utf8 else "utf-16-le")
        return pack("<i", len(data)) + data

    def count(n):
        return pack("<i", n)

    data = bytearray(pack("<4sfB8B", b"PMX ", version, 8, utf8, 0, 1, 1, 1, 1, 1, 1))
    data += text("风铃") + text("Bell") + text("") * 2
    data += count(3)
    for point, uv, deform in [
        ((0, 2, 0), (0, 0), bytes([0, 0])),
        ((1, 1, 0), (1, 0), pack("<Bbbf", 1, 0, 1, .3)),
        ((0, 1, 1), (0, 1), pack("<B4b4f", 2, 1, 0, -1, -1, .8, .2, 0, 0)),
    ]:
        data += pack("<8f", *point, 0, 0, -1, *uv) + deform + pack("<f", 1)
    data += count(3) + bytes([0, 1, 2])
    data += count(2) + text("paint\\ink.png") + text("unselected.bmp")
    data += count(1) + text("Silk") + text("")
    data += pack("<4f7fB5f2b3B", *([1.] * 4), *([0.] * 7), 1, *([0.] * 5), 0, -1, 0, 1, 0)
    data += text("") + count(3)
    data += count(2)
    for name, parent, y in (("Top", -1, 2), ("Edge", 0, 1)):
        data += text(name) + text("") + pack("<3fbiH3f", 0, y, 0, parent, 0, 0, 0, -1, 0)
    data += count(1) + text("Curl") + text("") + bytes([1, 1]) + count(1) + pack("<B3f", 2, 0, .25, .5)
    data += count(0) + count(1) + text("Pole") + text("")
    data += pack("<bBHB14fB", 0, 2, 0, 2, .3, 1, 0, 0, 1, 0, 0, 0, 0, 1, .5, .5, 0, .1, 0)
    data += count(0)
    if version > 2:
        data += count(0)
    return bytes(data)


class PmxTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=scratch_dir())
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        self.source = base / "bell.pmx"
        self.dest = base / "assets" / "bell.glb"
        self.recipe = base / "convert.json"
        self.source.write_bytes(ribbon())
        (base / "paint").mkdir()
        Image.new("RGBA", (2, 2), "blue").save(base / "paint" / "ink.png")

    def run_asset(self, *args):
        parser = ArgumentParser()
        art.register(lambda *unused: parser)
        return art.dispatch(parser.parse_args(["pmx", str(self.source), "--json", *map(str, args)]))

    @staticmethod
    def read_array(scene, index, dtype="<f4"):
        accessor = scene.accessors[index]
        view = scene.views[accessor["bufferView"]]
        return np.frombuffer(scene.data[view["byteOffset"]:][:view["byteLength"]], dtype).reshape(accessor["count"], -1)

    def test_formats_and_bind_conversion(self):
        for version in (2., 2.1):
            for utf8 in (True, False):
                self.source.write_bytes(ribbon(version, utf8))
                model = pmx.load(self.source)
                self.assertEqual((model.version, model.name), (version, "风铃"))
                scene = PmxScene(model, scale=.5, origin=(0, 1, 0))
                shape = scene.collider(0)
                np.testing.assert_allclose(shape["a"], (0, -.75, 0))
                np.testing.assert_allclose(shape["b"], (0, -.25, 0))
                scene.add_mesh("Flag", {"Fabric": (scene.triangles(0), {})}, expressions={"Flap": 0})
                part = scene.doc["meshes"][0]["primitives"][0]
                pos = self.read_array(scene, part["attributes"]["POSITION"])
                np.testing.assert_allclose(pos[2], (0, 0, -.5))
                np.testing.assert_allclose(self.read_array(scene, part["indices"], "<u2").ravel(), (2, 1, 0))
                np.testing.assert_allclose(self.read_array(scene, part["targets"][0]["POSITION"])[2], (0, .125, -.25))
                weights = self.read_array(scene, part["attributes"]["WEIGHTS_0"])
                np.testing.assert_allclose(weights[1], (.3, .7, 0, 0))
                np.testing.assert_allclose(weights.sum(axis=1), 1)

    def test_sparse_skin_and_new_geometry(self):
        model = pmx.load(self.source)
        model.skeleton.extend(replace(model.skeleton[1], name=f"Joint_{i}") for i in range(300))
        model.bones[model.bones == 1] = 301
        scene = PmxScene(model, scale=1)
        copies = scene.duplicate_vertices(np.array([[0, 1, 2]]))
        scene.positions[copies, 1] += .12
        scene.add_mesh("Edge trim", {"Thread": (copies, {})})
        self.assertEqual(scene.doc["skins"][0]["joints"], [0, 301])
        self.assertEqual(len(model.weights), 3)
        scene.clip("Gust", [0, 1], {301: [[0, 0, 0, 1], [0, .1, 0, .99]]})
        self.assertTrue(scene.bytes().startswith(b"glTF"))
        many = scene.duplicate_vertices(np.zeros((86, 3), dtype=int))
        scene.joints[many.ravel(), 0] = np.arange(258)
        with self.assertRaisesRegex(ValueError, "256"):
            scene.add_mesh("Overflow", {"Too many": (many, {})})
        with self.assertRaises(ValueError):
            scene.clip("Invalid", [0, np.nan], {301: [[0, 0, 0, 1], [0, .1, 0, .99]]})

    def test_external_toon_orientation_and_sampling(self):
        model = pmx.load(self.source)
        image = Image.new("RGB", (3, 2), "#101050")
        image.putpixel((1, 0), (255, 255, 255))
        image.putpixel((1, 1), (0, 0, 0))
        image.save(self.source.parent / "paint" / "ink.png")
        row = toon_curve(self.source.parent, model, 0, samples=3)
        np.testing.assert_allclose(row, [[0]*3, [.5]*3, [1]*3])
        with self.assertRaises(ValueError):
            toon_curve(self.source.parent, model, -1)

    def test_read_only_inventory_and_deliberate_conversion(self):
        before = self.source.read_bytes()
        inventory = self.run_asset("--details")
        self.assertEqual(inventory["details"]["bones"][1]["parent"], 0)
        surface = inventory["details"]["materials"][0]
        self.assertEqual((surface["sharedToon"], surface["toon"]), (True, 0))
        self.assertEqual((surface["sphereMode"], surface["sphere"]), (0, -1))
        self.assertFalse(self.dest.exists())
        recipe = {"schema": "ifscape.pmx/1", "scale": .5, "names": {"0": "Root"},
                  "meshes": {"Flag": {"surfaces": {"Fabric": {"source": [0], "texture": 0}},
                                      "expressions": {"Blown": 0}}}}
        write_json(self.recipe, recipe)
        options = ("--profile", self.recipe, "--out", self.dest)
        output = self.run_asset(*options)["output"]
        self.assertEqual((output["triangles"], output["images"], output["joints"]), (1, 1, [2]))
        self.assertNotIn(b"unselected", self.dest.read_bytes())
        with self.assertRaises(Problem):
            self.run_asset(*options)
        self.assertEqual(self.run_asset(*options, "--replace", output["sha256"])["output"], output)
        self.assertEqual(before, self.source.read_bytes())

    def test_bad_input_and_texture_paths(self):
        model = pmx.load(self.source)
        for path in ("..\\outside.png", r"C:\asset.png", r"\outside.png", "ink.png:alt"):
            model.textures[0] = path
            with self.assertRaises(ValueError):
                texture_path(self.source.parent, model, 0)
        data = ribbon()
        for bad in (b"", b"not a model", data[:-4], data[:-33], data + b"unknown"):
            self.source.write_bytes(bad)
            with self.assertRaises(Problem):
                self.run_asset()
        self.assertFalse(self.dest.exists())

    def test_invalid_geometry_and_tracks(self):
        model = pmx.load(self.source)
        for origin in ((1,), (1, 2), (0, np.inf, 0)):
            with self.assertRaisesRegex(ValueError, "origin"):
                PmxScene(model, scale=1, origin=origin)
        scene = PmxScene(model, scale=1)
        with self.assertRaisesRegex(ValueError, "track"):
            scene.clip("Wrong index", [0], {1.5: [[0, 0, 0, 1]]})

        raw = ribbon()
        needle = pack("<B3f", 2, 0, .25, .5)
        for row in (pack("<B3f", 2, 0, np.nan, .5), pack("<B3f", 3, 0, .25, .5)):
            self.source.write_bytes(raw.replace(needle, row))
            with self.assertRaises(Problem):
                self.run_asset("--details")
        self.source.write_bytes(raw.replace(pack("<4f", 1, 1, 1, 1), pack("<4f", 1, 1, 1, np.inf)))
        with self.assertRaises(Problem):
            self.run_asset("--details")
        self.assertFalse(self.dest.exists())
