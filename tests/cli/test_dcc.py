"""DCC asset contracts, staged replacement and optional real Blender smoke test."""

from argparse import ArgumentParser
import json
import math
import os
from pathlib import Path
import struct
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from toolchain.assets import art, blender, preflight
from toolchain.build.package import sha256
from toolchain.projects.project import ROOT, Problem, scratch_dir, write_json


def model(*, endpoint=-1, weights=(255, 0, 0, 0), joint=0, end=.5, edit=None):
    """One interleaved triangle, normalized bytes and a cubic rotation channel."""
    blob = bytearray()
    views, access = [], []

    def rows(shape, component, fmt, values, stride=None, **extras):
        while len(blob) % 4:
            blob.append(0)
        offset = len(blob)
        for v in values:
            blob.extend(struct.pack("<"+fmt, *v))
        view = {"buffer": 0, "byteOffset": offset, "byteLength": len(blob)-offset}
        if stride:
            view["byteStride"] = stride
        views.append(view)
        access.append(dict(bufferView=len(views)-1, count=len(values), type=shape, componentType=component, **extras))
        return len(access)-1

    positions = rows("VEC3", 5126, "4f", [(0, 0, 0, math.nan), (1, 0, 0, math.nan), (0, 1, 0, math.nan)],
                     16, min=[0, 0, 0], max=[1, 1, 0])
    joints = rows("VEC4", 5121, "4B", [(joint, 0, 0, 0)] * 3)
    weights = rows("VEC4", 5121, "4B", [weights] * 3, normalized=True)
    times = rows("SCALAR", 5126, "f", [(0.,), (end,)], min=[0], max=[end])
    tangent = (0., 0., 0., 0.)
    data = rows("VEC4", 5126, "4f", [tangent, (0, 0, 0, 1), tangent,
                                    tangent, (0, math.sqrt(1-endpoint**2), 0, endpoint), tangent])
    attrs = {"POSITION": positions, "JOINTS_0": joints, "WEIGHTS_0": weights}
    doc = {
        "asset": {"version": "2.0"}, "buffers": [{"byteLength": len(blob)}], "bufferViews": views,
        "accessors": access, "scenes": [{"nodes": [0, 1]}],
        "nodes": [{"mesh": 0, "skin": 0, "name": "pin"}, {"name": "tip"}],
        "skins": [{"joints": [1]}], "materials": [{"name": "brass"}],
        "meshes": [{"primitives": [{"attributes": attrs, "material": 0}]}],
        "animations": [{"name": "wave",
                        "samplers": [{"input": times, "output": data, "interpolation": "CUBICSPLINE"}],
                        "channels": [{"target": {"node": 1, "path": "rotation"}, "sampler": 0}]}]
    }
    if edit:
        edit(doc)
    header = json.dumps(doc).encode()
    header += b" " * (-len(header) % 4)
    return (struct.pack("<4sIII4s", b"glTF", 2, 28+len(header)+len(blob), len(header), b"JSON") + header +
            struct.pack("<I4s", len(blob), b"BIN\0") + blob)


class AssetChecks(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=scratch_dir())
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.file = self.folder / "model.glb"
        self.rule = {"sockets": ["tip"], "materials": ["brass"],
                     "clips": {"wave": {"duration": .5, "loop": True}},
                     "budget": {"triangles": 1, "draws": 1, "joints": 1}}

    def inspect(self, **kwargs):
        self.file.write_bytes(model(**kwargs))
        return preflight.inspect(self.file, self.rule)

    def test_cubic_quaternion_covers(self):
        report = self.inspect()
        self.assertEqual(["tip"], report["sockets"])
        self.assertEqual([["tip"]], report["skinJoints"])
        self.assertEqual(0., report["clips"][0]["seam"]["rotationDegrees"])
        self.assertEqual([], report["warnings"])
        self.assertEqual(1, report["draws"])
        self.assertEqual(1, report["triangles"])

    def test_contract_issues_are_located(self):
        self.rule.update(sockets=["missing"], materials=["copper"], budget={"bytes": 64})
        self.rule["clips"]["turn"] = {}
        with self.assertRaises(Problem) as error:
            self.inspect(endpoint=.5, end=1)
        issues = error.exception.details["issues"]
        self.assertEqual({"/nodes", "/materials", "/budget/bytes", "/animations", "/animations/0",
                          "/animations/0/channels/0"}, {i["path"] for i in issues})
        self.assertAlmostEqual(120., next(i["delta"] for i in issues if "delta" in i), places=4)

    def test_skin_joint_budget(self):
        def extend(count):
            def edit(data):
                data["nodes"].extend({"name": f"joint_{i}"} for i in range(1, count))
                data["nodes"][1]["children"] = list(range(2, count + 1))
                data["skins"][0]["joints"] = list(range(1, count + 1))

            return edit

        self.rule["budget"]["joints"] = 256
        self.assertEqual(self.inspect(edit=extend(256), joint=255)["joints"], [256])
        with self.assertRaises(Problem) as error:
            self.inspect(edit=extend(257), joint=255)
        self.assertIn("1..256 joints", str(error.exception.details))

    def test_engine_limits_and_corruption(self):
        cases = (
            {"weights": (0, 0, 0, 0)},
            {"joint": 1},
            {"end": 0},
            {"edit": lambda d: d["accessors"][0].update(count=7000000)},
            {"edit": lambda d: d["bufferViews"][0].update(byteStride=3)},
            {"edit": lambda d: d["nodes"][0].update(name="tip")},
            {"edit": lambda d: d["nodes"][1].update(children=[1])},
            {"edit": lambda d: d["skins"][0].update(joints=[1, 1])},
            {"edit": lambda d: d["meshes"][0]["primitives"][0].update(targets=[{"POSITION": 1}])},
            {"edit": lambda d: d["meshes"][0]["primitives"][0]["attributes"].update(JOINTS_1=1)},
            {"edit": lambda d: d.update(images=[{"uri": "absent.png"}])},
            {"edit": lambda d: d.update(extensionsRequired=["KHR_draco_mesh_compression"])},
        )
        for case in cases:
            with self.subTest(case=case), self.assertRaises(Problem):
                self.inspect(**case)


    def test_instance_budget_counts_visible_meshes(self):
        def instance(doc):
            doc["nodes"].append({"mesh": 0, "skin": 0})
            doc["scenes"][0]["nodes"].append(2)

        self.rule["budget"] = {}
        report = self.inspect(edit=instance)
        self.assertEqual((2, 2), (report["draws"], report["triangles"]))

    def test_material_on_inactive_scene_does_not_satisfy_contract(self):
        def hidden(doc):
            doc["materials"].append({"name": "unused"})
            doc["meshes"][0]["primitives"][0]["material"] = 1
            copy = dict(doc["meshes"][0]["primitives"][0], material=0)
            doc["meshes"].append({"primitives": [copy]})
            doc["nodes"].append({"mesh": 1})
            doc["scenes"].append({"nodes": [2]})

        with self.assertRaises(Problem) as error:
            self.inspect(edit=hidden)
        self.assertEqual("brass", error.exception.details["issues"][0]["material"])

    def test_recipe_typos(self):
        file = self.folder / "rules.json"
        for spec in ({"joint": 64}, {"clips": {"wave": {"loop": 1}}}, {"materials": ["gold", "gold"]},
                     {"budget": {"joints": True}}, {"animations": "none", "clips": {"walk": {}}}):
            write_json(file, spec)
            with self.subTest(spec=spec), self.assertRaises(Problem) as error:
                preflight.recipe(file)
            self.assertEqual(error.exception.code, "invalid_recipe")

    def test_command_and_failed_rebuild_preserve_existing_files(self):
        parser = ArgumentParser()
        actions = parser.add_subparsers(dest="cmd")
        art.register(lambda command, text: actions.add_parser(command))
        fixtures = self.folder / "art"
        write_json(self.folder / "game.json", {})
        recipe = fixtures / "pin.json"
        rule = dict(self.rule, source="pin.blend", output="assets/props/pin.glb")
        write_json(recipe, rule)
        source = fixtures / "pin.blend"
        source.write_bytes(b"mock source")
        binary = self.folder / ("blender.exe" if os.name == "nt" else "blender")
        binary.touch()
        command = ["asset", "blender", str(recipe), "--blender", str(binary)]
        target = self.folder / "assets/props/pin.glb"
        payload = model()
        concurrent_edit = False

        def run(cmd, **options):
            self.assertEqual(cmd[0], binary)
            self.assertIn("--disable-autoexec", cmd)
            self.assertIn("--factory-startup", cmd)
            self.assertIn("--background", cmd)
            self.assertNotIn(source, cmd)
            self.assertFalse(options.get("shell"))
            path = options["cwd"]
            job = json.loads((path / "job.json").read_bytes())
            self.assertEqual(job["source"], str(source))
            self.assertNotEqual(job["destination"], str(target))
            Path(job["destination"]).write_bytes(payload)
            write_json(path / "status.json", {"version": "test"})
            if concurrent_edit:
                target.write_bytes(b"newer edit")
            return SimpleNamespace(returncode=0)

        with patch.object(blender.subprocess, "run", side_effect=run) as process:
            for invalid in ("../pin.glb", "assets/../pin.glb", "assets/props/pin.blend", "assets/C:/pin.glb"):
                write_json(recipe, dict(rule, output=invalid))
                with self.subTest(output=invalid), self.assertRaises(Problem):
                    art.dispatch(parser.parse_args(command))
            write_json(recipe, rule)
            process.assert_not_called()
            report = art.dispatch(parser.parse_args(command))
            self.assertEqual(report["sha256"], sha256(target))
            checked = art.dispatch(parser.parse_args(["asset", "preflight", str(target), "--recipe", str(recipe)]))
            self.assertEqual(checked["clips"], report["clips"])
            before = target.read_bytes()
            for options in ([], ["--replace", "f"*64]):
                with self.assertRaises(Problem):
                    art.dispatch(parser.parse_args(command+options))
            self.assertEqual(1, process.call_count)
            payload = model(weights=(0, 0, 0, 0))
            update = command + ["--replace", report["sha256"]]
            with self.assertRaises(Problem):
                art.dispatch(parser.parse_args(update))
            self.assertEqual(before, target.read_bytes())
            payload = model(edit=lambda d: d["asset"].update(generator="fresh"))
            result = art.dispatch(parser.parse_args(update))
            self.assertEqual(payload, target.read_bytes())
            self.assertNotEqual(result["sha256"], report["sha256"])
            self.assertEqual(b"mock source", source.read_bytes())
            concurrent_edit = True
            with self.assertRaises(Problem) as error:
                art.dispatch(parser.parse_args(command + ["--replace", result["sha256"]]))
            self.assertEqual("changed", error.exception.code)
            self.assertEqual(b"newer edit", target.read_bytes())

    @unittest.skipUnless(os.getenv("IFSCAPE_TEST_BLENDER"), "Set IFSCAPE_TEST_BLENDER for a local DCC round trip")
    def test_real_blender_collections(self):
        exe = Path(os.environ["IFSCAPE_TEST_BLENDER"])
        generator = ROOT / "tests/fixtures/dcc/make_swift.py"
        folder = self.folder / "flight"
        subprocess.run([exe, "--background", "--factory-startup", "--disable-autoexec", "--python-exit-code",
                        "1", "--python", generator, "--", folder], cwd=self.folder, check=True, timeout=90)
        original = sha256(folder / "swallow.blend")
        args = SimpleNamespace(blender=exe, recipe=folder / "swallow.json", replace=None)
        bird = blender.dispatch(args)
        self.assertCountEqual(["flap", "soar"], bird["animations"])
        self.assertEqual([13], bird["joints"])
        self.assertEqual(2, bird["images"])
        self.assertEqual(6, bird["draws"])
        args.replace = bird["sha256"]
        second = blender.dispatch(args)
        self.assertEqual(bird["sha256"], second["sha256"])
        args.recipe, args.replace = folder / "perch.json", None
        stand = blender.dispatch(args)
        self.assertEqual([], stand["animations"])
        self.assertEqual([], stand["joints"])
        self.assertEqual(original, sha256(folder / "swallow.blend"))


if __name__ == "__main__":
    unittest.main()
