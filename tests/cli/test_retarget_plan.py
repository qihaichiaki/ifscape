"""Plan real GLB libraries, narrow incompatible selections and protect original art."""

from argparse import ArgumentParser
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tests.cli.test_root_motion import MODEL, variant
from toolchain.assets import art
from toolchain.assets.retarget_match import role
from toolchain.assets.retarget_io import library
from toolchain.assets.retarget_pose import Body
from toolchain.build.package import sha256
from toolchain.projects.project import Problem, scratch_dir, write_json
import numpy as np


def rename(doc):
    aliases = {"pelvis": "hips", "spine_01": "spine", "spine_02": "aux", "spine_03": "chest", "Head": "head"}
    for side in ("l", "r"):
        for source, target in (
            ("thigh", "upperleg"),
            ("calf", "lowerleg"),
            ("foot", "foot"),
            ("ball", "toes"),
            ("upperarm", "upperarm"),
            ("lowerarm", "lowerarm"),
            ("hand", "hand"),
        ):
            aliases[source + "_" + side] = target + "." + side
    for node in doc["nodes"]:
        if node["name"] not in {"Mannequin", "Armature", "root"}:
            node["name"] = aliases.get(node["name"], "aux_" + node["name"])


class Plan(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=scratch_dir())
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.target = self.folder / "target.glb"
        self.profile = self.folder / "library.json"
        self.out = self.folder / "actor.glb"
        self.parser = ArgumentParser()
        art.register(lambda _, help_text: self.parser)

    def run_cli(self, *args):
        return art.dispatch(self.parser.parse_args(list(map(str, args))))

    def plan(self, *extra, source=MODEL, target=MODEL):
        return self.run_cli("retarget-plan", source, target, "--prefix", "copy_", *extra)

    def fails(self, code, *args, **kwargs):
        with self.assertRaises(Problem) as caught:
            self.plan(*args, "--out", self.profile, **kwargs)
        self.assertEqual(code, caught.exception.code)
        self.assertFalse(self.profile.exists())
        return caught.exception.details

    def test_all_clips_read_only_and_safe_profile(self):
        original = sha256(MODEL)
        result = self.plan()
        self.assertEqual("ready", result["status"])
        self.assertEqual({"mapped": 65, "unmapped": 0, "clips": 11}, result["coverage"])
        self.assertEqual(result["sourceSha256"], original)
        self.assertIn("Quaternius", result["copyright"]["source"])
        self.assertNotIn("file", result)
        self.assertEqual(["root", "pelvis"], [result["profile"][k] for k in ("root", "pelvis")])
        self.assertNotIn("map", result["profile"])
        self.assertTrue(all(x["method"] == "name" for x in result["pairs"]))
        self.assertEqual(8, len(result["segments"]))
        self.assertTrue(all(x["moving"] == x["contributing"] for x in result["clips"]))
        selected = self.plan("--clip", "Walk", "--clip", "Jog", "--out", self.profile)
        self.assertEqual(selected["profile"], json.loads(self.profile.read_bytes()))
        self.assertEqual({"Walk", "Jog"}, set(selected["profile"]["clips"]))
        self.assertEqual("copy_Jog", selected["profile"]["clips"]["Jog"]["as"])
        with self.assertRaises(Problem) as error:
            self.plan("--out", self.profile)
        self.assertEqual("retarget_output", error.exception.code)
        self.assertEqual(selected["sha256"], sha256(self.profile))
        self.assertEqual(original, sha256(MODEL))

    def test_renamed_bones_shorter_spine_and_helper_rotations(self):
        variant(MODEL, self.target, rename)
        result = self.plan("--clip", "Jog_Fwd_Loop", "--clip", "Turn90_L", "--out", self.profile, target=self.target)
        self.assertEqual("review", result["status"])
        self.assertEqual(19, result["coverage"]["mapped"])
        profile = result["profile"]
        self.assertEqual("hips", profile["map"]["pelvis"])
        self.assertEqual("spine", profile["map"]["spine_01"])
        self.assertEqual("chest", profile["map"]["spine_03"])
        self.assertNotIn("spine_02", profile["map"])
        self.assertEqual("toes.l", profile["map"]["ball_l"])
        self.assertEqual("lowerarm.r", profile["map"]["lowerarm_r"])
        report = self.run_cli("retarget", MODEL, self.target, "--profile", self.profile, "--out", self.out)
        self.assertFalse(report["transfer"]["warnings"])
        with library(self.out) as rig:
            ids = [rig.node(k) for k in ("hips", "toes.l", "hand.r", "head")]
            body = Body(rig, ids, None)
            for name in profile["clips"]:
                times = np.linspace(0, rig.length(name), 81)
                a, b = [body.fk(rig.sample(k, times), len(times)) for k in (name, "copy_" + name)]
                for i in ids:
                    # Auxiliary joints still contribute rotations, while their own lengths stay fixed.
                    if rig.label(i) in {"hips", "toes.l"}:
                        np.testing.assert_allclose(a[i].p, b[i].p, atol=0.00002)
                    np.testing.assert_allclose(np.abs(np.sum(a[i].q * b[i].q, axis=1)), 1.0, atol=0.00002)

    def test_explicit_missing_leg_report_in_plan_and_safe_warning_in_baker(self):
        def edit(doc):
            rename(doc)
            next(n for n in doc["nodes"] if n["name"] == "foot.l")["name"] = "shoe7"

        variant(MODEL, self.target, edit)
        error = self.fails("retarget_incompatible", target=self.target)
        self.assertEqual({"left.foot": ["foot_l"]}, error["missing"])
        fixed = self.plan("--map", "foot_l=shoe7", target=self.target)
        self.assertEqual("shoe7", fixed["profile"]["map"]["foot_l"])
        write_json(self.profile, {"root": "root", "clips": {"Walk_Loop": {"as": "broken"}}})
        report = self.run_cli("retarget", MODEL, self.target, "--profile", self.profile, "--out", self.out)
        self.assertEqual({"retarget_legs", "retarget_pelvis"}, {w["code"] for w in report["warnings"] if "code" in w})
        self.assertEqual({"root": "root"}, report["transfer"]["map"])

    def test_intentional_single_joint_and_inactive_motion(self):
        def edit(doc):
            # An articulated accessory with only one moving joint.
            clip = next(c for c in doc["animations"] if c["name"] == "Walk_Loop")
            clip["channels"] = clip["channels"][:1]
            clip["samplers"] = clip["samplers"][:1]
            doc["animations"] = [clip]
            for i, node in enumerate(doc["nodes"]):
                node["name"] = "hinge" if node["name"] == "root" else f"link{i}"

        variant(MODEL, self.target, edit)
        plan = self.plan("--root", "hinge", "--map", "hinge=root", "--out", self.profile, source=self.target)
        self.assertEqual(1, plan["coverage"]["mapped"])
        report = self.run_cli("retarget", self.target, MODEL, "--profile", self.profile, "--out", self.out)
        self.assertFalse(report["transfer"]["warnings"])
        self.assertEqual(1, len(report["transfer"]["map"]))

    def test_ambiguous_joint_conflict_and_empty_coverage(self):
        def edit(doc):
            rename(doc)
            next(n for n in doc["nodes"] if n["name"] == "aux")["name"] = "LeftFoot"

        variant(MODEL, self.target, edit)
        info = self.fails("retarget_ambiguous", target=self.target)
        self.assertEqual("left.foot", info["role"])
        self.assertEqual({"LeftFoot", "foot.l"}, set(info["candidates"]))
        self.assertIn("Walk", self.fails("retarget_conflict", "--prefix", "")["conflicts"])
        self.fails("retarget_clip", "--clip", "typo")
        self.fails("invalid_retarget", "--map", "pelvis=")
        self.fails("invalid_retarget", "--clip", "Walk", "--clip", "Walk")

        def only_leg(doc):
            clip = next(c for c in doc["animations"] if c["name"] == "Jog_Fwd_Loop")
            channel = next(
                c
                for c in clip["channels"]
                if doc["nodes"][c["target"]["node"]]["name"] == "thigh_l" and c["target"]["path"] == "rotation"
            )
            clip["channels"] = [channel]
            clip["samplers"] = [clip["samplers"][channel["sampler"]]]
            channel["sampler"] = 0
            doc["animations"] = [clip]

        variant(MODEL, self.target, only_leg)
        self.fails("retarget_incompatible", "--root", "index_04_leaf_l", source=self.target)

    def test_scale_pose_yaw_and_input_changes(self):
        def edit(doc):
            rename(doc)
            nodes = {n["name"]: n for n in doc["nodes"]}
            nodes["Armature"].update(rotation=[0, 2**-0.5, 0, 2**-0.5], scale=[0.7, 0.7, 0.7])
            nodes["lowerarm.l"]["translation"] = [0.15, 0.15, 0.05]

        variant(MODEL, self.target, edit)
        result = self.plan(target=self.target)
        self.assertAlmostEqual(0.7, result["profile"]["scale"], places=5)
        self.assertAlmostEqual(90.0, result["profile"]["yaw"], places=4)
        self.assertTrue({"pose", "heading", "proportions"} <= {x["code"] for x in result["warnings"]})
        with patch("toolchain.assets.retarget_plan.sha256", side_effect=["a", "b", "a", "c"]):
            self.fails("changed", target=self.target)

    def test_full_names_keep_lateral_roles_distinct_from_controls(self):
        for key, expected in {
            "mixamorig:LeftUpLeg": "left.thigh",
            "Bip01 R Calf": "right.calf",
            "DEF-hand.L": "left.hand",
            "LeftLeg": "left.calf",
            "rig|Spine2": "spine",
            "lowerarm_r": "right.lowerArm",
            "ball_leaf_l": None,
            "control-foot-roll.l": None,
            "handslot.r": None,
            "handIK.l": None,
        }.items():
            self.assertEqual(expected, role(key), key)


if __name__ == "__main__":
    unittest.main()
