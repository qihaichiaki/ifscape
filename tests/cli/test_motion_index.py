"""Author deterministic locomotion databases from the existing CC0 rig and real turn tracks."""

from argparse import ArgumentParser
import json
from pathlib import Path
import tempfile
import unittest

from tests.cli.test_root_motion import MODEL
from toolchain.assets import art
from toolchain.assets.retarget_io import library
from toolchain.build.package import sha256
from toolchain.projects.project import Problem, scratch_dir
import numpy as np


class MotionIndex(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.parser = ArgumentParser()
        art.register(lambda _, help_text: cls.parser)
        temp = tempfile.TemporaryDirectory(dir=scratch_dir())
        cls.addClassCleanup(temp.cleanup)
        cls.root = Path(temp.name)
        cls.model = cls.root / "turn.glb"
        art.dispatch(
            cls.parser.parse_args(
                ["root-motion", str(MODEL), "--root", "root", "--yaw", "--clip", "Turn90_L", "--out", str(cls.model)]
            )
        )

    def profile(self):
        return dict(
            left="ball_l",
            right="ball_r",
            hips="pelvis",
            clips=[
                dict(clip="Idle_Loop", velocity=[0, 0]),
                dict(clip="Walk", velocity=[0, 0.98172]),
                dict(clip="Turn90_L", next="Walk"),
            ],
        )

    def bake(self, config, out=None):
        path = self.root / "profile.json"
        path.write_text(json.dumps(config), encoding="utf8")
        args = ["motion-index", str(self.model), "--profile", str(path)]
        if out:
            args.extend(["--out", str(out)])
        return art.dispatch(self.parser.parse_args(args))

    def test_contact_features_future_horizon_and_one_shot(self):
        before = sha256(self.model)
        target = self.root / "assets/locomotion.match.json"
        stats = self.bake(self.profile(), target)
        self.assertEqual(before, sha256(self.model))
        self.assertEqual(stats["sha256"], sha256(target))
        db = json.loads(target.read_text(encoding="utf8"))
        self.assertEqual(db["version"], 1)
        self.assertEqual(db["modelSha256"], before)
        self.assertEqual(db["nodes"], ["ball_l", "ball_r", "pelvis"])
        _, walk, turn = [np.asarray(clip["rows"]) for clip in db["clips"]]
        self.assertEqual(walk.shape, (41, 35))
        np.testing.assert_allclose(walk[0], walk[-1], atol=1e-5)
        np.testing.assert_allclose(walk[:, 18:21], np.tile([0, 0.98172, 0], (len(walk), 1)), atol=1e-6)
        np.testing.assert_allclose(walk[:, 26], 0.98172 * 0.6, atol=1e-6)
        self.assertTrue(all(0.2 < x < 0.7 for x in stats["clips"][1]["support"]))
        self.assertAlmostEqual(stats["clips"][2]["travel"][2], 90, places=4)
        self.assertGreater(np.max(turn[:, 20]), 80)
        self.assertEqual(stats["clips"][1]["warnings"], [])
        # The one-shot ends facing +X, but the future trajectory is expressed
        # in the *current* local frame, hence +Z at the end of the turn.
        np.testing.assert_allclose(turn[-1, 25:27], [0, 0.98172 * 0.6], atol=1e-5)
        self.assertTrue(np.isfinite(turn).all())
        self.assertTrue(all(x > 0 for x in db["scales"].values()))
        second = self.root / "second.json"
        self.bake(self.profile(), second)
        self.assertEqual(target.read_bytes(), second.read_bytes())
        with self.assertRaises(Problem):
            self.bake(self.profile(), target)
        self.assertEqual(stats["sha256"], sha256(target))

    def test_invalid_profile_has_specific_location(self):
        for key, value in [
            ("feet", {"left": "foot_l", "right": "foot_l"}),
            ("feet", {"left": "foot_r", "right": "foot_l"}),
            ("feet", {"left": "foot_l", "right": "calf_r"}),
            ("feet", {"left": "foot_l", "right": "foot_r", "maxShift": -1}),
            ("feet", {"left": "foot_l", "right": "foot_r", "lead": 0.5}),
            ("feet", {"left": "foot_l", "right": "foot_r", "settle": 1}),
            ("feet", {"left": "foot_l", "right": "#9999999999999999999999"}),
            ("sampleRate", 9),
            ("left", "ball_r"),
            ("hips", None),
            ("horizons", [0.1, 0.1, 0.5]),
            ("weights", {"pose": -2}),
            ("settings", {"minRate": 1.1}),
            ("clips", []),
            ("clips", [{"clip": "Walk", "next": "Walk"}]),
            ("clips", [{"clip": "Walk", "velocity": [True, 0]}]),
        ]:
            recipe = self.profile()
            recipe[key] = value
            with self.subTest(key=key, value=value), self.assertRaises(Problem) as failure:
                self.bake(recipe)
            self.assertTrue(failure.exception.details["path"].startswith("/"))

    def test_short_stride_requires_a_named_stationary_loop(self):
        profile = self.profile()
        profile["clips"][1]["stance"] = "Idle_Loop"
        out = self.root / "short.json"
        report = self.bake(profile, out)
        self.assertEqual(report["clips"][1]["stance"], "Idle_Loop")
        self.assertEqual(json.loads(out.read_text(encoding="utf8"))["clips"][1]["stance"], "Idle_Loop")
        for i, target in ((0, "Idle_Loop"), (1, "Walk"), (2, "Idle_Loop"), (1, "missing"), (1, [])):
            recipe = self.profile()
            recipe["clips"][i]["stance"] = target
            with self.subTest(i=i, target=target), self.assertRaises(Problem) as error:
                self.bake(recipe)
            self.assertEqual(error.exception.details["path"], f"/clips/{i}/stance")

    def test_bidirectional_uses_the_same_rows_and_only_accepts_moving_loops(self):
        recipe = self.profile()
        usual = self.root / "normal.json"
        self.bake(recipe, usual)
        recipe["clips"][1]["bidirectional"] = True
        out = self.root / "reversible.json"
        report = self.bake(recipe, out)
        self.assertIs(report["clips"][1]["bidirectional"], True)

        def rows(path):
            return json.loads(path.read_text(encoding="utf8"))["clips"][1]["rows"]

        self.assertEqual(rows(usual), rows(out))
        for i, flag in [(0, True), (2, True), (1, "true"), (1, 1)]:
            profile = self.profile()
            profile["clips"][i]["bidirectional"] = flag
            with self.subTest(i=i, flag=flag), self.assertRaises(Problem) as error:
                self.bake(profile)
            self.assertEqual(error.exception.details["path"], f"/clips/{i}/bidirectional")

    def test_optional_foot_binding(self):
        profile = self.profile()
        profile["feet"] = dict(left="foot_l", right="foot_r")
        out = self.root / "feet.json"
        report = self.bake(profile, out)
        self.assertEqual(report["feet"], dict(left="foot_l", right="foot_r", lead=0.12, maxShift=0.24))
        self.assertEqual(json.loads(out.read_text(encoding="utf8"))["feet"], report["feet"])
        profile["feet"]["settle"] = True
        self.assertIs(self.bake(profile)["feet"]["settle"], True)

    def test_node_addresses_are_equivalent_and_aliases_do_not_claim_two_slots(self):
        profile = self.profile()
        profile["feet"] = dict(left="foot_l", right="foot_r")
        with library(self.model) as rig:
            addresses = {k: f"#00{rig.node(k)}" for k in ("ball_l", "ball_r", "pelvis", "foot_l", "foot_r")}
        named = self.bake(profile)
        numbered = {**profile, **{k: addresses[profile[k]] for k in ("left", "right", "hips")}}
        numbered["feet"] = {k: addresses[name] for k, name in profile["feet"].items()}
        self.assertEqual(self.bake(numbered)["clips"], named["clips"])
        for key, name in (("right", "ball_l"), ("hips", "foot_l")):
            with self.subTest(key=key), self.assertRaises(Problem) as error:
                self.bake({**profile, key: addresses[name]})
            self.assertIn(error.exception.details["path"], ("/right", "/feet/left"))

    def test_bad_stride_has_actionable_contact_evidence(self):
        recipe = self.profile()
        recipe["clips"][1]["velocity"] = [0, 6]
        row = self.bake(recipe)["clips"][1]
        self.assertEqual(row["warnings"], ["travelMismatch", "weakContact"])
        np.testing.assert_allclose(row["lowFootVelocity"], [[0, 0.982], [0, 0.982]], atol=0.03)

    def test_incompatible_clips_cannot_silently_become_stationary(self):
        for track in [
            dict(clip="Walk"),
            dict(clip="Turn90_L", velocity=[0, 0]),
            dict(clip="Walk_Loop", velocity=[0, 1]),
        ]:
            recipe = self.profile()
            recipe["clips"] = [track]
            with self.subTest(track=track), self.assertRaises(Problem) as failure:
                self.bake(recipe)
            self.assertIn("/clips/0", failure.exception.details["path"])

    def test_circular_turn_powers_include_the_rotated_displacement(self):
        from toolchain.assets.motion_features import Track

        class Rig:
            clips = {"arc": {"extras": {"ifscapeRootMotion": {"keys": [[0, 0, 0, 0], [1, 0, 1, 90]]}}}}

            @staticmethod
            def length(name):
                return 0.4

        track = Track(Rig(), {"clip": "arc"}, 30, "/test")
        path, yaw = track.at(np.arange(5) * 0.4)
        np.testing.assert_allclose(path, [0, 1, 1 + 1j, 1j, 0], atol=1e-6)
        np.testing.assert_allclose(np.degrees(yaw), [0, 90, 180, 270, 360], atol=1e-6)
