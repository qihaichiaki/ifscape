"""Fit a real skinned biped, exercise manual overrides and check unsafe or incomplete authoring."""

from argparse import ArgumentParser
import json
import math
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tests.cli.test_root_motion import MODEL, variant
from toolchain.assets import art
from toolchain.assets.retarget_io import library
from toolchain.build.package import sha256
from toolchain.projects.project import Problem, scratch_dir


class Ragdoll(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=scratch_dir())
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.model = self.folder / "variant.glb"
        self.out = self.folder / "physics.json"
        self.parser = ArgumentParser()
        art.register(lambda _, help_text: self.parser)

    def prepare(self, *extra, source=MODEL):
        return art.dispatch(self.parser.parse_args(["ragdoll", str(source), *map(str, extra)]))

    def fails(self, code, *extra, source=MODEL):
        with self.assertRaises(Problem) as caught:
            self.prepare(*extra, "--out", self.out, source=source)
        self.assertEqual(caught.exception.code, code)
        self.assertFalse(self.out.exists())
        return caught.exception.details

    @staticmethod
    def bodies(report):
        rows = {row["node"]: row for row in report["profile"]["bones"]}
        return {role: rows[name] for role, name in report["joints"].items() if name in rows}

    def test_actual_actor(self):
        prior = sha256(MODEL)
        result = self.prepare("--mass", 62)
        self.assertNotIn("file", result)
        self.assertEqual(result["status"], "ready")
        self.assertEqual(result["sourceSha256"], prior)
        self.assertIn("Quaternius", result["copyright"])
        with library(MODEL) as rig:
            self.assertEqual(set(result["clips"]), set(rig.clips))
        self.assertEqual(result["reference"], {"clip": "Idle_Loop", "time": 0})
        bodies = self.bodies(result)
        self.assertEqual(len(bodies), 15)
        self.assertAlmostEqual(sum(b["mass"] for b in bodies.values()), 62, places=5)
        self.assertNotIn("joint", bodies["pelvis"])
        self.assertEqual(bodies["spine"]["node"], "spine_02")
        self.assertAlmostEqual(bodies["spine"]["radius"], 0.154, delta=0.005)
        for role, entry in result["segments"].items():
            self.assertGreater(entry["vertices"], 30)
            self.assertAlmostEqual(math.dist(entry["start"], entry["end"]), entry["length"], places=5)
            self.assertAlmostEqual(math.hypot(*entry["direction"]), 1, places=5)
            if role.endswith((".hand", ".foot")):
                self.assertEqual(bodies[role]["joint"], "fixed")
                self.assertEqual(len(bodies[role]["tip"]), 3)
            if role.endswith((".calf", ".lowerArm")):
                self.assertEqual(bodies[role]["joint"], "hinge")
                self.assertGreater(bodies[role]["axis"][0], 0.98)
                self.assertGreater(entry["bend"]["bentSamples"], 10)
                self.assertGreater(entry["bend"]["bendDegrees"][1], 90)
                self.assertIn(entry["bend"]["peak"]["clip"], result["clips"])
        published = self.prepare("--mass", 62, "--out", self.out)
        self.assertEqual(published["sha256"], sha256(self.out))
        self.assertEqual(json.loads(self.out.read_bytes()), result["profile"])
        with self.assertRaises(Problem) as caught:
            self.prepare("--out", self.out)
        self.assertEqual(caught.exception.code, "ragdoll_output")
        self.assertEqual(sha256(MODEL), prior)

    def test_unknown_name_index_and_mirrored_limb_error(self):
        indices = {}

        def rename(doc):
            for i, node in enumerate(doc["nodes"]):
                if node.get("name") in ("lowerarm_l", "lowerarm_r"):
                    indices[node["name"]] = i
                    node["name"] = "Codo"

        variant(MODEL, self.model, rename)
        details = self.fails("ragdoll_roles", source=self.model)
        self.assertEqual(set(details["roles"]), {"left.lowerArm", "right.lowerArm"})
        left, right = (f"#{indices['lowerarm_' + s]}" for s in ("l", "r"))
        result = self.prepare("--map", "left.lowerArm=" + left, "--map", "right.lowerArm=" + right, source=self.model)
        self.assertEqual(self.bodies(result)["left.lowerArm"]["node"], left)
        self.fails(
            "ragdoll_chain", "--map", "left.lowerArm=" + right, "--map", "right.lowerArm=" + left, source=self.model
        )
        self.fails("ragdoll_joint", "--map", "left.lowerArm=Codo", source=self.model)

    def test_rotation_and_uniform_scale_preserve_the_local_axes(self):
        def transform(doc):
            roots = doc["scenes"][doc.get("scene", 0)]
            parent = dict(children=roots["nodes"], scale=[1.5] * 3, rotation=[0, math.sqrt(0.5), 0, math.sqrt(0.5)])
            roots["nodes"] = [len(doc["nodes"])]
            doc["nodes"].append(parent)

        variant(MODEL, self.model, transform)
        original = self.bodies(self.prepare())
        changed = self.bodies(self.prepare(source=self.model))
        for role, row in original.items():
            self.assertAlmostEqual(changed[role]["radius"], row["radius"] * 1.5, places=5)
            if "axis" in row:
                self.assertLess(math.dist(changed[role]["axis"], row["axis"]), 1e-5)

    def test_straight_rig_and_explicit_axis(self):
        variant(MODEL, self.model, lambda doc: doc.pop("animations"))
        report = self.prepare(source=self.model)
        self.assertEqual(report["status"], "review")
        self.assertFalse(report["clips"])
        self.assertNotIn("axis", self.bodies(report)["left.calf"])
        self.assertTrue(report["segments"]["left.calf"]["bend"]["issue"])
        explicit = self.prepare("--axis", "left.calf=2,0,0", source=self.model)
        self.assertEqual(self.bodies(explicit)["left.calf"]["axis"], [1, 0, 0])
        self.assertEqual(explicit["segments"]["left.calf"]["bend"]["axisSource"], "explicit")

    def test_refuse_bad_clips_axes_mass_or_changed_source(self):
        self.fails("ragdoll_clip", "--clip", "unknown")
        self.fails("ragdoll_clip", "--clip", "Jog", "--clip", "Jog")
        self.fails("ragdoll_option", "--mass", "nan")
        self.fails("ragdoll_option", "--axis", "left.calf=0,0,0")
        self.fails("ragdoll_option", "--axis", "head=0,1,0")
        self.fails("ragdoll_option", "--map", "wrong=hand_r")
        self.fails("ragdoll_axis", "--axis", "left.lowerArm=0,1,0")
        bad = self.fails("ragdoll_axis", "--clip", "Jog", "--axis", "left.calf=-1,0,0")
        self.assertEqual(bad["clip"], "Jog")
        self.assertLess(bad["angle"], -10)
        with patch("toolchain.assets.ragdoll.sha256", side_effect=["a", "b"]):
            self.fails("changed", "--clip", "Walk")
