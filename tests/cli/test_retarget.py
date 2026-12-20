"""Motion library transfer, sampled contacts, rig calibration and safe publication."""

from argparse import ArgumentParser
from copy import deepcopy
import json
from pathlib import Path
from runpy import run_path
import tempfile
import unittest
from unittest.mock import patch

from toolchain.assets import art
from toolchain.build.package import sha256
from toolchain.projects.project import ROOT, Problem, scratch_dir, write_json

fixture = run_path(str(ROOT / "tests" / "fixtures" / "dcc" / "make_automaton.py"))
import numpy as np
from toolchain.assets.gltf import quaternion
from toolchain.assets.retarget_io import library
from toolchain.assets.retarget_pose import Body, interpolate, lock_sole, rotate


class Motion(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=scratch_dir())
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "take"
        fixture["make"](self.path)
        self.source, self.target = self.path / "courier.glb", self.path / "automaton.glb"
        self.profile = self.path / "profile.json"
        self.out = self.path / "playable.glb"
        self.cfg = json.loads(self.profile.read_bytes())
        parser = ArgumentParser()
        art.register(lambda _, help_text: parser)
        self.args = parser.parse_args(["retarget", str(self.source), str(self.target), "--profile",
                                       str(self.profile), "--out", str(self.out), "--json"])

    def bake(self):
        write_json(self.profile, self.cfg)
        return art.dispatch(self.args)

    def fails(self, code):
        with self.assertRaises(Problem) as problem:
            self.bake()
        self.assertEqual(code, problem.exception.code)
        return problem.exception.details

    def test_motion_only_library_taller_actor_original_channels_and_binary(self):
        before = [sha256(self.source), sha256(self.target)]
        r = self.bake()
        self.assertEqual(before, [sha256(self.source), sha256(self.target)])
        self.assertEqual(before, [r["sourceSha256"], r["targetSha256"]])
        self.assertEqual(r["sha256"], sha256(self.out))
        self.assertEqual(["pulse", "patrol", "raise"], r["animations"])
        xfer = r["transfer"]
        self.assertEqual("boot.R", xfer["map"]["foot.R"])
        self.assertIn("spine", xfer["unmapped"])
        self.assertAlmostEqual(1.3260015, xfer["scale"], places=5)
        self.assertAlmostEqual(1.1*xfer["scale"], xfer["clips"][0]["travel"][1])
        with library(self.out) as actor, library(self.target) as base:
            n = base.doc["buffers"][0]["byteLength"]
            for field in ("nodes", "skins", "meshes", "materials", "animations", "bufferViews", "accessors"):
                self.assertEqual(base.doc[field], actor.doc[field][:len(base.doc[field])])
            a, b = actor.streams, base.streams
            self.assertEqual(a.data[a.start:a.start+n], b.data[b.start:b.start+n])
            sample = actor.sample("patrol", np.array([0., .5, 1.]))
            np.testing.assert_allclose(sample[actor.node("lamp"), "scale"][:, 0], [1., 1.45, 1.])
            self.assertNotIn((actor.node("boot.L"), "translation"), sample)
        self.args.replace = r["sha256"]
        self.assertEqual(self.bake()["sha256"], r["sha256"])

    def test_stance_and_grips_including_interpolated_playback(self):
        walk, raise_clip = self.bake()["transfer"]["clips"]
        self.assertGreater(min(x["slideBefore"] for x in walk["legs"]), .005)
        self.assertLess(max(x["slideAfter"] for x in walk["legs"]), .00002)
        self.assertLess(max(x["penetration"] for x in walk["legs"]), .00004)
        self.assertGreater(min(x["before"] for x in raise_clip["grips"]), .4)
        self.assertLess(max(x["after"] for x in raise_clip["grips"]), .00001)
        with library(self.out) as actor:
            def pose(clip, times):
                model = Body(actor, [actor.node(k) for k in ("boot.R", "hand.L", "baton")], None)
                return model.fk(actor.sample(clip, times), len(times))

            t = np.linspace(.023, .409, 179)
            p = pose("patrol", t)
            shoe = p[actor.node("boot.R")].point([0, -.105, .09])
            shoe[:, 2] += t * walk["travel"][1]
            self.assertLess(np.ptp(shoe[:, 2]), .00002)
            self.assertLess(np.abs(shoe[:, 1]).max(), .00004)
            p = pose("raise", np.linspace(.64, .8, 37))
            np.testing.assert_allclose(p[actor.node("hand.L")].p,
                                       p[actor.node("baton")].point([0, 0, .44]), atol=.00001)
            np.testing.assert_allclose(p[actor.node("hand.R")].p,
                                       p[actor.node("chest")].point([-.22, -.1, .44]), atol=.00001)
            # An explicit elbow pole may not rotate an inactive arm.
            p = pose("raise", np.array([0.]))
            np.testing.assert_allclose(p[actor.node("elbow.R")].p[0], [-.33, 1.4, -.085], atol=1e-6)

    @staticmethod
    def spacer(target):
        # Preserve the hand's bind position, but add a wrist joint like KayKit's.
        nodes = target.doc["nodes"]
        wrist = len(nodes)
        nodes[8]["children"] = [wrist]
        nodes[9]["translation"] = [0, -0.26, 0.105]
        nodes.append(dict(name="wrist.R", translation=[0, -0.08, 0], children=[9]))

    def test_follow_source_trajectory_on_animated_prop_over_spacer_bone(self):
        actor = fixture["actor"](True)
        self.spacer(actor)
        clip = actor.doc["animations"][0]
        clip["channels"][0]["target"] = {"node": 10, "path": "rotation"}
        clip["samplers"][0]["output"] = actor.accessor([quaternion(), quaternion(z=72), quaternion()], "VEC4")
        actor.doc["buffers"][0]["byteLength"] = len(actor.data)
        self.target.write_bytes(actor.bytes())
        offset = [0.043, 0.028, 0]
        grip = dict(
            chain=["arm.R", "elbow.R", "hand.R"],
            anchor="chest",
            socket="baton",
            offset=offset,
            follow="baton",
            followScale=0.55,
            point=[0, 0.05, 0.24],
            engage=[0.07, 0.18],
            release=[0.76, 0.91],
        )
        self.cfg = dict(
            root="pelvis",
            yaw=35,
            map={**self.cfg["map"], "baton": None},
            fps=120,
            clips={"step": {"base": "pulse", "as": "hold", "grips": [grip]}},
        )
        report = self.bake()["transfer"]["clips"][0]["grips"][0]
        self.assertEqual(report["helpers"], ["wrist.R"])
        self.assertEqual(report["socket"], "baton")
        self.assertGreater(report["before"], 0.2)
        self.assertLess(report["heldError"], 0.00015)
        self.assertTrue(0 <= report["peakPhase"] <= 1)
        with library(self.source, True) as src, library(self.out) as dst:
            t = np.linspace(0.18, 0.76, 137)

            def points(rig, name):
                body = Body(rig, [rig.node("baton")], None)
                frames = body.fk(rig.sample(name, t), len(t))
                return frames[rig.node("baton")], frames[rig.node("chest")]

            original, anchor = points(src, "step")
            prop, chest = points(dst, "hold")
            expected = chest.point(grip["point"]) + 0.55 * rotate(np.asarray(quaternion(y=35)), original.p - anchor.p)
            np.testing.assert_allclose(prop.point(offset), expected, atol=0.00016)
            self.assertNotIn((dst.node("wrist.R"), "rotation"), dst.sample("hold", t))

    def test_rejects_crossed_grips_and_independently_driven_helpers(self):
        for bad, key in [
            ({"socket": "hand.L"}, "socket"),
            ({"follow": "hand.L"}, "follow"),
            ({"followScale": 1}, "followScale"),
            ({"follow": "hand.R", "followScale": 0}, "followScale"),
        ]:
            self.cfg = fixture["profile"]()
            self.cfg["clips"]["raise"]["grips"][0].update(bad)
            self.assertEqual(self.fails("invalid_retarget")["path"], "/clips/raise/grips/0/" + key)
        self.cfg = fixture["profile"]()
        self.cfg["clips"]["raise"]["grips"][0].update(anchor="lamp", follow="hand.R")
        self.assertEqual(self.fails("invalid_retarget")["path"], "/clips/raise/grips/0/anchor")
        self.cfg = fixture["profile"]()
        for tall, path in ((True, self.target), (False, self.source)):
            rig = fixture["actor"](tall)
            self.spacer(rig)
            path.write_bytes(rig.bytes())
        with self.assertRaisesRegex(Problem, "wrist.R"):
            self.bake()
        self.assertFalse(self.out.exists())

    def test_distinct_reference_poses_include_unmapped_spine(self):
        target = fixture["actor"](True)
        pulse = target.doc["animations"][0]
        pulse["channels"][0]["target"] = {"node": 1, "path": "rotation"}
        pulse["samplers"][0]["output"] = target.accessor(
            [quaternion(), quaternion(x=-31), quaternion()], "VEC4")
        target.doc["buffers"][0]["byteLength"] = len(target.data)
        self.target.write_bytes(target.bytes())
        self.cfg = {"root": "pelvis", "map": self.cfg["map"], "clips": {"raise": {}},
                    "sourcePose": {"clip": "raise", "time": .32}, "targetPose": {"clip": "pulse", "time": 1}}
        self.bake()
        with library(self.out) as actor:
            chest = actor.node("chest")
            t = np.array([.32, .8])
            q = actor.sample("raise", t)[chest, "rotation"]
            # Delta +33 degrees about model Y, composed *above* the target's X tilt.
            expected = np.array([quaternion(x=-31), quaternion(x=-31, y=33)])
            np.testing.assert_allclose(rotate(q, np.array([0., 0., 1.])),
                                       rotate(expected, np.array([0., 0., 1.])), atol=.006)

    def test_uniform_matrix_ancestor_yaw_scale_and_motion_root_only(self):
        source = fixture["actor"](False)
        source.doc["scenes"][0]["nodes"] = [len(source.doc["nodes"])]
        source.doc["nodes"].append({"children": [0], "matrix": [0, 0, -2, 0, 0, 2, 0, 0, 2, 0, 0, 0, 5, 2, 1, 1]})
        step = source.doc["animations"][0]
        step["samplers"][0]["output"] = source.accessor([(i*.003, 1., 0) for i in range(61)], "VEC3")
        source.doc["buffers"][0]["byteLength"] = len(source.data)
        self.source.write_bytes(source.bytes())
        self.cfg = {"root": "pelvis", "map": self.cfg["map"], "clips": {"step": {"travel": [0, 1]}},
                    "yaw": -90, "scale": .5}
        r = self.bake()
        np.testing.assert_allclose(r["transfer"]["clips"][0]["travel"], [-.5, 0], atol=1.e-7)
        with library(self.out) as actor:
            sample = actor.sample("step", np.array([0., .5, 1.]))
            np.testing.assert_allclose(sample[actor.node("hips"), "translation"],
                                       [[0, 1.3, 0], [.09, 1.3, 0], [.18, 1.3, 0]], atol=1.e-6)

    def test_independent_pelvis_preserves_real_walk_run_and_turn(self):
        model = ROOT / "templates/locomotion/assets/models/actor.glb"
        self.args.source = self.args.target = model
        clips = ("Walk_Loop", "Jog_Fwd_Loop", "Turn90_L", "Sprint")
        self.cfg = {"root": "root", "pelvis": "pelvis", "clips": {n: {"as": "copy_" + n} for n in clips}}
        self.bake()
        with library(self.out) as actor:
            ids = [actor.node(k) for k in ("root", "pelvis", "Head", "hand_l", "foot_r", "ball_l")]
            body = Body(actor, ids, None)
            for name in clips:
                times = np.linspace(0, actor.length(name), 81)
                a, b = [body.fk(actor.sample(clip, times), len(times)) for clip in (name, "copy_" + name)]
                self.assertGreater(np.ptp(a[ids[1]].p[:, 1]), 0.005)
                for node in ids:
                    np.testing.assert_allclose(a[node].p, b[node].p, atol=0.00001, err_msg=(name, actor.label(node)))

    def test_rotating_roots_keep_independent_hip_offsets_and_scale_only_motion(self):
        for tall, path, offset in ((False, self.source, 0.21), (True, self.target, -0.17)):
            scene = fixture["actor"](tall)
            nodes = scene.doc["nodes"]
            nodes[0]["translation"] = (offset, *nodes[0]["translation"][1:])
            root = len(nodes)
            nodes.append({"name": "root", "children": [0]})
            scene.doc["scenes"][0]["nodes"] = [root if j == 0 else j for j in scene.doc["scenes"][0]["nodes"]]
            if not tall:
                step = scene.doc["animations"][0]
                turn = scene.accessor([quaternion(y=90 * i / 60) for i in range(61)], "VEC4")
                step["channels"].append(
                    {"target": {"node": root, "path": "rotation"}, "sampler": len(step["samplers"])}
                )
                step["samplers"].append({"input": step["samplers"][0]["input"], "output": turn})
                step["samplers"][0]["output"] = scene.accessor(
                    [(offset + i / 600, 1.0 - i / 300, 0.0) for i in range(61)], "VEC3"
                )
                scene.doc["buffers"][0]["byteLength"] = len(scene.data)
            path.write_bytes(scene.bytes())
        self.cfg = {
            "root": "root",
            "pelvis": "pelvis",
            "map": self.cfg["map"],
            "scale": 2.0,
            "yaw": 90.0,
            "clips": {"step": {}},
        }
        self.bake()
        with library(self.out) as actor:
            sample = actor.sample("step", np.array([0.0, 0.5, 1.0]))
            np.testing.assert_allclose(
                sample[actor.node("hips"), "translation"],
                [[-0.17, 1.3, 0.0], [-0.17, 1.1, -0.1], [-0.17, 0.9, -0.2]],
                atol=0.00001,
            )

    def test_wrapped_and_adjacent_contacts(self):
        phase = np.linspace(0., 1., 101)
        points = np.column_stack((phase, phase, phase))
        floor = np.repeat(.1, len(phase))
        stride = np.array([0., 0., 1.])
        locked, _ = lock_sole(points, phase, [(.8, .1), (.12, .32)], floor, stride, True)
        np.testing.assert_allclose(locked[[0, 10, 80, 100], 1], .1)
        np.testing.assert_allclose(locked[0], locked[-1])
        self.assertAlmostEqual(locked[10, 2]+.1, locked[80, 2]-.2)
        self.assertAlmostEqual(locked[12, 2]+.12, locked[32, 2]+.32)
        with self.assertRaises(Problem):
            lock_sole(points, phase, [(.8, .1), (.05, .32)], floor, stride, True)

    def test_wrapped_contact_counts_baked_and_controller_travel_once_each(self):
        phase = np.linspace(0, 1, 101)
        motion = np.array([0.4, 0.0, 1.8])
        extra = np.array([0.1, 0.0, 0.5])
        points = phase[:, None] * motion
        locked, _ = lock_sole(points, phase, [(0.85, 0.08)], np.zeros_like(phase), extra, True, motion)
        np.testing.assert_allclose(locked[-1] - locked[0], motion)
        held = locked + phase[:, None] * extra
        held[:9] += motion + extra
        np.testing.assert_allclose(np.ptp(held[(phase <= 0.08) | (phase >= 0.85)], axis=0), 0, atol=1.0e-8)

    def test_pelvis_drop_is_bounded_and_a_budget_can_reject_unreachable_contacts(self):
        contact = self.cfg["clips"]["step"]
        contact["travel"] = [0., 2.38]
        self.cfg["clips"] = {"step": contact}
        self.cfg["maxDrop"] = .11
        del self.cfg["maxError"]
        report = self.bake()["transfer"]["clips"][0]
        self.assertGreater(report["drop"], .02)
        self.assertLessEqual(report["drop"], .11)
        self.cfg.update(maxError=.003, maxDrop=0)
        self.args.replace = sha256(self.out)
        error = self.fails("retarget_reach")
        self.assertIn(error["node"], ("boot.L", "boot.R"))
        self.assertEqual("step", error["animation"])
        self.assertEqual(sha256(self.out), self.args.replace)

    def test_held_keys_and_cubic_tangents_in_seconds(self):
        keys = np.array([1., 3.])
        rows = np.array([[2., 0, 0], [6., 0, 0]])
        times = np.arange(5.)
        sampled = interpolate(keys, rows, times, "STEP", "translation")
        np.testing.assert_allclose(sampled[:, 0], [2, 2, 2, 6, 6])
        tangents = np.zeros((6, 3))
        tangents[1::3] = rows
        tangents[2, 0] = 4.
        tangents[3, 0] = 2.
        cubic = interpolate(keys, tangents, times, "CUBICSPLINE", "translation")
        np.testing.assert_allclose(cubic[:, 0], [2, 2, 4.5, 6, 6])
        antipodal = np.array([quaternion(), np.negative(quaternion())])
        rotation = interpolate(keys, antipodal, times, "LINEAR", "rotation")
        np.testing.assert_allclose(rotation[:, 3], 1.)


    def test_source_skin_can_exceed_target_budget_and_step_keys_are_held(self):
        source = fixture["actor"](False)
        nodes = source.doc["nodes"]
        nodes[0]["children"].extend(range(len(nodes), 80))
        nodes.extend({"name": f"extra_{i}"} for i in range(len(nodes), 80))
        source.doc["skins"] = [{"joints": list(range(80))}]
        source.doc["animations"][1]["samplers"][0]["interpolation"] = "STEP"
        self.source.write_bytes(source.bytes())
        self.cfg = {"root": "pelvis", "map": self.cfg["map"], "clips": {"raise": {}}}
        self.bake()
        with library(self.out) as actor:
            edge = np.float32(.32)
            t = np.array([np.nextafter(edge, np.float32(0)), edge])
            q = actor.sample("raise", t)[actor.node("chest"), "rotation"]
            np.testing.assert_allclose(q, [quaternion(), quaternion(y=-25)], atol=1.e-6)

    def test_invalid_profile_points_to_bad_key_or_chain(self):
        for key, value, path in (
            ("fps", 0, "/fps"),
            ("pelvis", "pelvis", "/pelvis"),
            ("pelvis", "spine", "/pelvis"),
            ("pelvis", [], "/pelvis"),
            ("rotate", 3, "/rotate"),
            ("maxError", -1, "/maxError"),
            ("sourcePose", {"clip": "raise", "time": 5}, "/reference"),
            ("clips", {"step": {"as": "pulse"}}, "/clips"),
            ("clips", {"step": {"contacts": {"foot.R": [[0.9, 0.1]]}}}, "/clips/step/contacts/foot.R"),
            ("map", {**self.cfg["map"], "hip.R": "boot.R"}, "/map/foot.R"),
            ("map", {**self.cfg["map"], "hip.R": "arm.R", "arm.R": None}, "/map/hip.R"),
        ):
            with self.subTest(key=key, value=value):
                self.cfg = fixture["profile"]()
                self.cfg[key] = value
                self.assertEqual(path, self.fails("invalid_retarget")["path"])
        self.cfg = fixture["profile"]()
        self.cfg["clips"]["raise"]["grips"].reverse()
        self.assertEqual("/grips", self.fails("invalid_retarget")["path"])
        self.assertFalse(self.out.exists())

    def test_unknown_and_duplicate_bones_unknown_clip_scale_and_broken_loop(self):
        good = deepcopy(self.cfg)
        self.cfg["map"]["foot.L"] = "absent"
        self.assertEqual(0, self.fails("retarget_joint")["matches"])
        self.cfg = deepcopy(good)
        self.cfg["clips"] = {"unknown": {}}
        self.assertEqual(["step", "raise"], self.fails("retarget_clip")["available"])
        self.cfg = deepcopy(good)
        self.cfg["clips"]["raise"]["loop"] = True
        self.assertEqual("raise", self.fails("preflight_failed")["issues"][0]["animation"])
        self.cfg = good
        target = fixture["actor"](True)
        target.doc["nodes"].append({"name": "elbow.L"})
        self.target.write_bytes(target.bytes())
        self.assertEqual(2, self.fails("retarget_joint")["matches"])
        target.doc["nodes"].pop()
        target.doc["nodes"][0]["scale"] = [1., 2., 1.]
        self.target.write_bytes(target.bytes())
        self.assertEqual("hips", self.fails("retarget_scale")["node"])
        self.assertFalse(self.out.exists())

    def test_indexed_chains_and_contacts_share_identity_even_with_named_aliases(self):
        with library(self.source, motion_only=True) as src:
            foot = f"#{src.node('foot.R')}"
            knee = f"#{src.node('knee.L')}"
            arm = f"#{src.node('arm.R')}"
        contacts = self.cfg["clips"]["step"]["contacts"]
        contacts[foot] = contacts["foot.R"]
        self.assertEqual("/clips/step/contacts/" + foot, self.fails("invalid_retarget")["path"])
        del contacts["foot.R"]
        self.cfg["legs"][1]["chain"][1] = knee
        self.cfg["clips"]["raise"]["grips"][0]["chain"][0] = arm
        self.cfg["map"][foot] = self.cfg["map"].pop("foot.R")
        legs = self.bake()["transfer"]["clips"][0]["legs"]
        self.assertGreater(min(x["slideBefore"] for x in legs), 0.005)
        self.assertLess(max(x["slideAfter"] for x in legs), 0.00002)

    def test_cannot_overwrite_either_original_or_an_alias(self):
        for original in (self.source, self.target):
            before = sha256(original)
            self.args.out, self.args.replace = original, before
            self.fails("original")
            self.assertEqual(sha256(original), before)
        self.out.hardlink_to(self.target)
        self.args.out = self.out
        with self.assertRaises(Problem) as caught:
            self.bake()
        self.assertIn(caught.exception.code, ("original", "linked_path"))
        self.assertEqual(sha256(self.target), self.args.replace)

    def test_recheck_input_hashes_and_replace_digest_before_publish(self):
        from toolchain.assets.preflight import inspect

        def edit_profile(*a, **kw):
            ready = inspect(*a, **kw)
            self.profile.write_text("{}", encoding="utf-8")
            return ready

        with patch("toolchain.assets.preflight.inspect", side_effect=edit_profile):
            self.fails("changed")
        self.assertFalse(self.out.exists())
        self.out.write_bytes(b"artist's work")
        self.fails("exists")
        self.args.replace = "0"*64
        self.fails("changed")
        self.assertEqual(self.out.read_bytes(), b"artist's work")


if __name__ == "__main__":
    unittest.main()
