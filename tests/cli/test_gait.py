"""Verify gait calibration against measured Quaternius contacts and unsafe or ambiguous inputs."""

from argparse import ArgumentParser
import json
from pathlib import Path
import tempfile
import unittest

from tests.cli.test_root_motion import MODEL, variant
from toolchain.assets import art
from toolchain.assets.gait_analysis import runs, support
from toolchain.build.package import sha256
from toolchain.projects.project import Problem, scratch_dir
import numpy as np


class Gait(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.parser = ArgumentParser()
        art.register(lambda _, help_text: cls.parser)
        temp = tempfile.TemporaryDirectory(dir=scratch_dir())
        cls.addClassCleanup(temp.cleanup)
        folder = Path(temp.name)
        cls.cooked = folder / "baked.glb"
        fields = ["root-motion", str(MODEL), "--root", "root", "--yaw", "--out", str(cls.cooked)]
        art.dispatch(cls.parser.parse_args(fields))
        cls.stationary = folder / "stationary.glb"

        def strip(doc):
            for clip in doc["animations"]:
                clip.pop("extras", None)

        variant(cls.cooked, cls.stationary, strip)
        cls.profile = folder / "actor" / "gait.motion.json"

    def measure(self, *options, clip="Walk_Loop", source=None):
        fields = ["gait", str(source or self.cooked), "--left", "ball_l", "--right", "ball_r", "--clip", clip]
        return art.dispatch(self.parser.parse_args(fields + list(options)))

    def test_profile_in_motion_order_and_published_separately(self):
        before = sha256(self.cooked)
        output = self.measure(
            "--idle", "Idle_Loop", "--clip", "Sprint_Loop", "--clip", "Jog_Fwd_Loop", "--out", str(self.profile)
        )
        self.assertEqual(output["sourceSha256"], before)
        self.assertEqual(sha256(self.cooked), before)
        self.assertEqual(output["sha256"], sha256(self.profile))
        profile = json.loads(self.profile.read_text(encoding="utf-8"))
        self.assertEqual(output["profile"], profile)
        self.assertEqual(set(profile), {"clips", "events", "sync"})
        self.assertEqual([row["speed"] for row in profile["clips"]], [0, 0.975, 5.357143, 8.25])
        self.assertEqual([row["tag"] for row in profile["events"]], ["ball_l", "ball_r"])
        self.assertTrue(all(0 < event["minSpeed"] < 0.975 for event in profile["events"]))
        for track, expected in zip(profile["clips"][1:], [[0.10, 0.60], [0.05, 0.55], [0.05, 0.60]]):
            np.testing.assert_allclose(track["sync"], expected, atol=0.012)
        self.assertEqual(profile["clips"][0]["stance"], [1, 1])
        for track, row in zip(profile["clips"][1:], output["clips"], strict=True):
            for span, foot in zip(track["stance"], row["contacts"], strict=True):
                self.assertGreater(span, 0)
                self.assertLess(span, 1)
                self.assertAlmostEqual(span, foot["end"] - foot["start"], places=5)
        for row in output["clips"]:
            self.assertEqual(row["speedSource"], "rootMotion")
            self.assertEqual(row["directionXZ"], [0, 1])
            for foot in row["contacts"]:
                self.assertGreater(foot["lift"], 0.12)
                self.assertGreater(foot["seconds"], 0.08)
                self.assertLess(abs(foot["startY"]), 0.03)
        self.assertFalse(output["clips"][0]["warnings"])
        self.assertIn("contactSlide", output["clips"][1]["warnings"])
        with self.assertRaises(Problem):
            self.measure("--out", str(self.profile))
        self.assertEqual(output["sha256"], sha256(self.profile))

    def test_fitted_speed_reduces_measured_sliding(self):
        result = self.measure("--pace", "support", clip="Jog_Fwd_Loop")
        jog = result["clips"][0]
        self.assertEqual(jog["speedSource"], "support")
        self.assertAlmostEqual(jog["authoredSpeed"], 5.357143)
        self.assertAlmostEqual(jog["speed"], 5.862, delta=0.005)
        for foot in jog["contacts"]:
            self.assertGreater(foot["slide"], 0.06)
            self.assertLess(foot["controlledSlide"], 0.025)
        self.assertTrue(all("minSpeed" not in event for event in result["profile"]["events"]))

    def test_detects_unbaked_translation_and_in_place_sources(self):
        raw = self.measure(source=MODEL)["clips"][0]
        self.assertEqual(raw["speedSource"], "source")
        self.assertIn("motionInPose", raw["warnings"])
        self.assertAlmostEqual(raw["speed"], 0.975)
        with self.assertRaises(Problem):
            self.measure("--pace", "support", source=MODEL)
        fixed = self.measure(source=self.stationary, clip="Sprint_Loop")["clips"][0]
        self.assertIn("estimatedSpeed", fixed["warnings"])
        self.assertIsNone(fixed["authoredSpeed"])
        self.assertAlmostEqual(fixed["speed"], 8.83, delta=0.03)
        self.assertEqual(fixed["speedSource"], "support")

    def test_cyclic_stance_and_repeated_gaits(self):
        wrap = np.arange(100)
        on = ((wrap >= 82) | (wrap < 21)) & (wrap != 91)
        self.assertEqual(runs(on), [(82, 91), (92, 121)])
        np.testing.assert_array_equal(support(on, "walk", "left"), np.arange(82, 121))
        for mask in (wrap < 0, wrap >= 0, wrap % 50 < 25, wrap < 3):
            with self.assertRaises(Problem):
                support(mask, "walk", "left")

    def test_half_blend_measures_both_feet_after_joint_interpolation(self):
        result = self.measure("--clip", "Jog_Fwd_Loop", "--pace", "support")
        walk, jog = result["profile"]["clips"]
        fit = result["clips"][0]["midpoint"]
        self.assertTrue(fit["accepted"])
        self.assertEqual(fit["to"], jog["clip"])
        self.assertEqual(walk["midStride"], fit["fittedStride"])
        self.assertNotIn("midStride", jog)
        self.assertAlmostEqual(walk["midStride"], 3.645, delta=0.005)
        self.assertGreater(walk["midStride"], fit["linearStride"] + 0.2)
        self.assertLess(fit["fittedSlide"], fit["linearSlide"] * 0.8)

    def test_extracted_motion_can_match_controller_distance_without_refitting_speeds(self):
        options = ("--clip", "Jog_Fwd_Loop")
        raw = self.measure(*options, source=MODEL)
        self.assertNotIn("midStride", raw["profile"]["clips"][0])
        result = self.measure(*options)
        walk, jog = result["profile"]["clips"]
        self.assertEqual([walk["speed"], jog["speed"]], [0.975, 5.357143])
        self.assertTrue(all(row["speedSource"] == "rootMotion" for row in result["clips"]))
        fit = result["clips"][0]["midpoint"]
        self.assertEqual(walk["midStride"], fit["fittedStride"])
        self.assertLess(fit["fittedSlide"], fit["linearSlide"] * 0.55)

    def test_invalid_inputs(self):
        for args in (
            ("--left", "ball_r"),
            ("--left", "not_here"),
            ("--clip", "Walk_Loop"),
            ("--idle", "Sprint_Loop"),
            ("--idle", "Walk_Loop"),
            ("--clearance", "nan"),
            ("--clearance", "0"),
            ("--out", str(self.cooked)),
        ):
            with self.subTest(args=args), self.assertRaises(Problem):
                self.measure(*args)
        for name in ("Idle_Loop", "Turn90_L", "missing"):
            with self.subTest(name=name), self.assertRaises(Problem):
                self.measure(clip=name)

    def test_template_profile_rebuilds_without_the_original_download(self):
        saved = json.loads((MODEL.parents[1] / "gait.motion.json").read_text(encoding="utf-8"))
        generated = self.measure("--idle", "Idle_Loop", "--clip", "Jog", "--clip", "Sprint", clip="Walk", source=MODEL)
        self.assertEqual(generated["profile"]["events"], saved["events"])
        self.assertEqual(generated["profile"]["sync"], saved["sync"])
        for clip, actual in zip(saved["clips"], generated["profile"]["clips"], strict=True):
            self.assertEqual(clip["clip"], actual["clip"])
            self.assertAlmostEqual(clip["speed"], actual["speed"], places=5)
            self.assertEqual(clip.get("sync"), actual.get("sync"))
            self.assertAlmostEqual(clip.get("midStride", 0), actual.get("midStride", 0), places=5)
