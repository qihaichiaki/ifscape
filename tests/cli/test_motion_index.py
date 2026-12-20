"""Author deterministic locomotion databases from the existing CC0 rig and real turn tracks."""

from argparse import ArgumentParser
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from tests.cli.test_actor import MODEL, MODEL_NAME, split_pivots, variant
from toolchain.assets import art
from toolchain.assets.retarget_io import library
from toolchain.build.package import sha256
from toolchain.projects.project import Problem, read_object, scratch_dir, write_json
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
            ("feet", {"left": {"ankle": "foot_l", "hip": "thigh_l"}, "right": "foot_r"}),
            ("feet", {"left": {"ankle": "foot_l", "hip": "thigh_l", "knee": "calf_r"}, "right": "foot_r"}),
            ("feet", {"left": {"ankle": "foot_l", "hip": "thigh_l", "knee": "thigh_l"}, "right": "foot_r"}),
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

    def test_markers_use_native_phase_and_reverse_timing_only_on_bidirectional_loops(self):
        spec = self.profile()
        step = {"name": "step", "tag": "ball_l", "phase": 0.2, "reversePhase": 0.61, "minSpeed": 0.3}
        spec["clips"][1].update(events=[step], bidirectional=True)
        spec["clips"][2]["events"] = [{"name": "done", "phase": 1}]
        spec["settings"] = {"minEventWeight": 0.7}
        out = self.root / "marked.json"
        data = self.bake(spec, out)
        document = read_object(out)
        self.assertEqual(0.7, document["settings"]["minEventWeight"])
        self.assertEqual(data["clips"][1]["events"], [step])
        self.assertEqual(document["clips"][1]["events"], [step])
        for key, value in [
            ("name", ""),
            ("tag", 4),
            ("phase", 1),
            ("phase", False),
            ("minSpeed", -1),
            ("reversePhase", 1),
        ]:
            spec["clips"][1]["events"] = [{**step, key: value}]
            with self.subTest(key=key), self.assertRaises(Problem) as err:
                self.bake(spec)
            self.assertEqual(err.exception.details["path"], f"/clips/1/events/0/{key}")
        spec["clips"][1].update(events=[step], bidirectional=False)
        with self.assertRaises(Problem) as err:
            self.bake(spec)
        self.assertEqual(err.exception.details["path"], "/clips/1/events/0/reversePhase")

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


class ActorIndex(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=scratch_dir())
        self.addCleanup(temp.cleanup)
        self.project = Path(temp.name) / "重装"
        shutil.copytree(MODEL.parents[2], self.project)
        self.actor = "assets/actor.prefab.json"
        self.profile = self.project / "art/draft.json"
        self.target = self.project / "assets/player.match.json"
        self.parser = ArgumentParser()
        art.register(lambda _, help_text: self.parser)

    def run_asset(self, *args):
        return art.dispatch(self.parser.parse_args(list(map(str, args))))

    def bake(self, *options):
        return self.run_asset("motion-index", self.project, "--actor", self.actor, *options)

    def test_prefab_recipe_is_editable_and_matches_the_manual_database(self):
        before = {p: sha256(p) for p in self.project.rglob("*") if p.is_file()}
        preview = self.bake()
        self.assertEqual(before, {p: sha256(p) for p in self.project.rglob("*") if p.is_file()})
        manual = read_object(self.project / "art/motion-index.json")
        manual["clips"] = [clip for clip in manual["clips"] if "next" not in clip]
        self.assertEqual(preview["recipe"], manual)
        self.assertEqual([e["reversePhase"] for e in manual["clips"][1]["events"]], [0.495327, 0.996262])
        self.assertEqual(preview["actor"]["hipsSource"], "prefab")
        self.assertIsNone(preview["profile"])
        saved = self.bake("--save-profile", self.profile)
        self.assertEqual(read_object(self.profile), manual)
        self.assertEqual(saved["sha256"], sha256(self.profile))
        generated = self.bake("--out", self.target)
        baked = self.run_asset(
            "motion-index", preview["source"], "--profile", self.profile, "--out", self.project / "other.json"
        )
        self.assertEqual(generated["sha256"], baked["sha256"])
        for flag, path in (("--out", self.target), ("--save-profile", self.profile)):
            with self.assertRaises(Problem) as failure:
                self.bake(flag, path)
            self.assertEqual(failure.exception.code, "motion_output")
        self.assertTrue(all(sha256(p) == digest for p, digest in before.items()))

    def test_generated_actor_without_physics_and_additional_support_velocity(self):
        target = "assets/actors/步行者"
        created = self.run_asset(
            "actor",
            self.project,
            "assets/models/actor.glb",
            "--idle",
            "Idle_Loop",
            "--clip",
            "Walk",
            "--clip",
            "Jog",
            "--jump",
            "Jump_Loop",
            "--out",
            target,
        )
        self.actor = created["entry"]
        auto = self.bake("--loop", "Sprint")
        self.assertEqual(auto["actor"]["hipsSource"], "commonAncestor")
        self.assertEqual(auto["nodes"], ["ball_l", "ball_r", "pelvis"])
        self.assertEqual(auto["actor"]["measured"][0]["clip"], "Sprint")
        self.assertEqual(
            [e["phase"] for e in auto["recipe"]["clips"][-1]["events"]],
            [p["start"] for p in auto["actor"]["measured"][0]["contacts"]],
        )
        np.testing.assert_allclose(auto["recipe"]["clips"][-1]["velocity"], [0, 8.830779], atol=0.001)
        self.assertNotIn("stance", auto["recipe"]["clips"][-1])
        self.assertTrue(auto["feet"]["settle"])
        # With no measured soles, prefer the gait event tags and keep the
        # index usable without guessing a parent chain for foot correction.
        path = self.project / self.actor
        prefab = read_object(path)
        del prefab["properties"]["locomotion"]["feet"]
        write_json(path, prefab)
        tags = self.bake()
        self.assertEqual(tags["nodes"], auto["nodes"])
        self.assertNotIn("feet", tags)
        self.assertEqual(tags["actor"]["warnings"], ["noAnkleCorrection"])

    def test_helper_rig_keeps_sampled_motion_and_identifies_the_ambiguous_short_form(self):
        source = self.project / MODEL_NAME
        baseline = self.project / "base.json"
        self.bake("--out", baseline)
        variant(MODEL, source, split_pivots)
        result = self.bake("--out", self.target)
        self.assertEqual(result["feet"]["left"], {"hip": "thigh_l", "knee": "calf_l", "ankle": "foot_l"})
        self.assertEqual(read_object(baseline)["clips"], read_object(self.target)["clips"])
        # With a direct toe child, a name-only recipe would still appear
        # valid even though the default knee now coincides with the ankle.
        variant(MODEL, source, lambda doc: split_pivots(doc, toes=False))
        recipe = result["recipe"]
        recipe["feet"]["left"] = "foot_l"
        write_json(self.profile, recipe)
        with self.assertRaises(Problem) as failure:
            self.run_asset("motion-index", source, "--profile", self.profile)
        self.assertEqual(failure.exception.details["path"], "/feet/left")
        self.assertIn("zero-length", str(failure.exception))
        self.assertEqual(failure.exception.details["clip"], "Idle_Loop")

    def test_actor_steps_unwrap_long_stances_and_flag_custom_gait_events(self):
        actor = read_object(self.project / self.actor)
        cfg = actor["properties"]["locomotion"]
        cfg["support"][0] = [0.6, 0.55]
        write_json(self.project / self.actor, actor)
        gait = self.project / "assets/gait.motion.json"
        profile = read_object(gait)
        profile["clips"][1]["sync"] = [0.8, 0.2]
        write_json(gait, profile)
        events = self.bake()["recipe"]["clips"][1]["events"]
        self.assertEqual([e["reversePhase"] for e in events], [0.32, 0.84])
        profile["events"][0]["phase"] = 0.1
        write_json(gait, profile)
        custom = self.bake()
        self.assertIn("manualStepTiming", custom["actor"]["warnings"])
        self.assertTrue(all("events" not in clip for clip in custom["recipe"]["clips"]))

    def test_reject_bad_paths_ambiguous_feet_or_unfit_extra_motion(self):
        path = self.project / self.actor
        for extra in ("Walk", "Jump_Loop", "Turn90_L", "missing"):
            with self.subTest(extra=extra), self.assertRaises(Problem):
                self.bake("--loop", extra, "--out", self.target)
        original = read_object(path)
        for field, value in (
            ("graph", "assets/../game.json"),
            ("graph", "assets/missing.json"),
            ("feet", [{}, None]),
            ("pelvis", "thigh_l"),
            ("schema", "other"),
        ):
            prefab = read_object(path)
            prefab["properties"]["locomotion"][field] = value
            write_json(path, prefab)
            with self.subTest(field=field), self.assertRaises(Problem):
                self.bake("--out", self.target)
            write_json(path, original)
        self.assertFalse(self.target.exists())

    def test_paired_lateral_loops_keep_both_short_steps_when_only_one_is_below_the_cutoff(self):
        from toolchain.assets.retarget_io import Writer
        from toolchain.assets.retarget_pose import product

        # Rotate the existing walk in either direction and retime it.
        # Use opaque names to exercise the actual foot trajectory analysis.
        variations = [
            ("A", 90, 1.3),
            ("B", -90, 1.64),
            ("C", -90, 2.4),
            ("D", 0, 1.75),
            ("E", -45, 1.7),
            ("F", -90, 1.1),
        ]
        path = "assets/models/pairs.glb"
        with library(MODEL) as rig:
            output = Writer(rig)
            joint = rig.node("root"), "rotation"
            times = np.linspace(0, rig.length("Walk"), 61)
            original = rig.sample("Walk", times)
            for name, yaw, rate in variations:
                local = original.copy()
                rad = np.radians(yaw * 0.5)
                turn = np.array([0, np.sin(rad), 0, np.cos(rad)])
                local[joint] = product(turn, original.get(joint, np.array([0, 0, 0, 1.0])))
                output.clip(name, times / rate, local)
            output.save(self.project / path)
        actor = read_object(self.project / self.actor)
        actor["mesh"]["model"] = path
        write_json(self.project / self.actor, actor)
        for order in ("ABCDE", "EDCBA", "BCDE", "ABCDEF"):
            auto = self.bake(*(value for name in order for value in ("--loop", name)))
            data = {r["clip"]: r for r in auto["actor"]["measured"]}
            clips = {r["clip"]: r for r in auto["recipe"]["clips"] if r["clip"] in order}
            paired = "A" in order and "F" not in order
            self.assertEqual(data["B"].get("stancePair"), "A" if paired else None)
            self.assertEqual(clips["B"].get("stance"), "Idle_Loop" if paired else None)
            self.assertAlmostEqual(clips["B"]["velocity"][0], -1.61, delta=0.01)
            for other in "CDE":
                self.assertNotIn("stance", clips[other])

    def test_changed_input_cannot_publish_a_stale_profile(self):
        from toolchain.assets.motion_features import bake

        def changed(rig, config):
            graph = self.project / "assets/actor.graph.json"
            graph.write_bytes(graph.read_bytes() + b" ")
            return bake(rig, config)

        with patch("toolchain.assets.motion_features.bake", side_effect=changed), self.assertRaises(Problem) as failure:
            self.bake("--save-profile", self.profile)
        self.assertEqual(failure.exception.code, "changed")
        self.assertFalse(self.profile.exists())
