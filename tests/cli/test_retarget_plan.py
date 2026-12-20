"""Plan real GLB libraries, narrow incompatible selections and protect original art."""

from argparse import ArgumentParser
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tests.cli.test_actor import split_pivots
from tests.cli.test_root_motion import MODEL, variant
from toolchain.assets import art
from toolchain.assets.retarget_match import role
from toolchain.assets.retarget_io import CONTACTS, Writer, library
from toolchain.assets.retarget_pose import Body
from toolchain.assets.skin_pose import node_matrices, skin_positions, vertex_samples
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


def floor_heights(file, key, count=40):
    """Check the baked, linearly skinned shoe vertices independent of the planner's samples."""
    with library(file) as rig:
        feet = [rig.node(bone + side) for bone in ("foot_", "ball_") for side in "lr"]
        nodes = sorted(i for i in rig.active if "mesh" in rig.nodes[i] and "skin" in rig.nodes[i])
        shoes = []
        for i, attrs, _ in vertex_samples(rig, nodes, {}):
            joints = np.asarray(rig.doc["skins"][rig.nodes[i]["skin"]]["joints"])
            mask = np.isin(joints[attrs["JOINTS_0"]], feet) & (attrs["WEIGHTS_0"] > 0.25)
            if mask.any():
                shoes.append((i, {k: v[mask.any(axis=1)] for k, v in attrs.items()}))
        pose = rig.sample(key, np.arange(count) * rig.length(key) / count)
        result = []
        for frame in range(count):
            world = node_matrices(rig, pose, frame)
            result.append(min(skin_positions(rig, pose, frame, i, world, attrs, [])[:, 1].min() for i, attrs in shoes))
        return np.asarray(result)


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
        with library(MODEL) as source:
            self.assertEqual({"mapped": 65, "unmapped": 0, "clips": len(source.clips)}, result["coverage"])
            self.assertEqual(set(source.clips), set(result["profile"]["clips"]))
        self.assertEqual(result["sourceSha256"], original)
        self.assertIn("Quaternius", result["copyright"]["source"])
        self.assertNotIn("file", result)
        self.assertEqual(["root", "pelvis"], [result["profile"][k] for k in ("root", "pelvis")])
        self.assertNotIn("map", result["profile"])
        self.assertTrue(all(x["method"] == "name" for x in result["pairs"]))
        self.assertEqual(8, len(result["segments"]))
        right = result["hands"][1]
        self.assertEqual(right["contactFit"], {"node": "hand_r"})
        self.assertIn("middle_01_r", right["sourcePoints"])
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

    def test_hand_mapping_distinguishes_the_wrist_from_the_attachment(self):
        def edit(doc, zero=False):
            rename(doc)
            nodes = doc["nodes"]
            ids = {item["name"]: i for i, item in enumerate(nodes)}
            tip = ids["hand.r"]
            arm = nodes[ids["lowerarm.r"]]
            ext = len(nodes)
            arm["children"] = [ext if i == tip else i for i in arm["children"]]
            nodes.append(dict(name="wrist.r", children=[tip], translation=[0, 0 if zero else 0.23, 0]))
            nodes[tip].setdefault("children", []).append(ext + 1)
            nodes.extend([dict(name="handslot.r", children=[ext + 2]), dict(name="item", mesh=0, skin=0)])

        variant(MODEL, self.target, edit)
        report = self.plan("--clip", "Sword_Attack", target=self.target)
        row = report["hands"][1]
        self.assertEqual(row["chain"], ["upperarm_r", "lowerarm_r", "hand_r"])
        self.assertEqual(row["target"], ["upperarm.r", "lowerarm.r", "hand.r"])
        self.assertEqual(row["helpers"], ["wrist.r"])
        self.assertEqual(
            row["contactFit"], {"root": "upperarm.r", "joint": "lowerarm.r", "node": "hand.r", "point": "handslot.r"}
        )
        self.assertNotIn("item", row["targetPoints"])
        self.assertNotIn("hands", report["profile"])
        variant(MODEL, self.target, lambda doc: edit(doc, True))
        right = self.plan("--clip", "Sword_Attack", target=self.target)["hands"][1]
        self.assertEqual(right["contactFit"], row["contactFit"])

        def collapsed(doc):
            edit(doc, True)
            next(n for n in doc["nodes"] if n["name"] == "hand.r")["translation"] = [0, 0, 0]

        variant(MODEL, self.target, collapsed)
        issue = self.fails("retarget_incompatible", "--clip", "Sword_Attack", target=self.target)
        self.assertEqual(issue["child"], "right.hand")

    def test_helpers_across_arms_legs_and_toes_preserve_the_baked_motion(self):
        variant(MODEL, self.target, split_pivots)
        options = ("--clip", "Walk_Loop", "--plant", "Walk_Loop", "--soles", "mesh")

        def bake(target, dest):
            plan = self.plan(*options, target=target)
            hand = plan["hands"][1]
            if target == self.target:
                self.assertEqual(hand["contactFit"], {"root": "upperarm_r", "joint": "lowerarm_r", "node": "hand_r"})
            spec = plan["profile"]
            spec["clips"]["Walk_Loop"]["grips"] = [
                dict(
                    chain=hand["chain"], anchor="spine_03", socket="middle_01_r", follow="middle_01_r", followScale=0.85
                )
            ]
            write_json(self.profile, spec)
            result = self.run_cli("retarget", MODEL, target, "--profile", self.profile, "--out", dest)
            clip = result["transfer"]["clips"][0]
            if target == self.target:
                self.assertEqual([len(l["helpers"]) for l in clip["legs"]], [3, 3])
                self.assertEqual(clip["grips"][0]["helpers"], hand["helpers"])
            with library(dest) as rig:
                chain = ["lowerarm_r", "hand_r", "middle_01_r"]
                chain.extend(b + side for b in ("calf_", "foot_", "ball_") for side in "lr")
                ids = [rig.node(name) for name in chain]
                body = Body(rig, ids, None)
                times = np.linspace(0, rig.length("copy_Walk_Loop"), 97)
                pose = body.fk(rig.sample("copy_Walk_Loop", times), len(times))
                return np.stack([pose[i].p for i in ids])

        direct = bake(MODEL, self.folder / "direct.glb")
        wrapped = bake(self.target, self.out)
        np.testing.assert_allclose(wrapped, direct, rtol=0, atol=1e-6)
        self.assertGreater(floor_heights(self.out, "copy_Walk_Loop").min(), -0.002)

    def test_explicitly_skip_paired_spacers_before_planning_leg_and_wrist_contacts(self):
        variant(MODEL, self.target, split_pivots)
        both = {"source": self.target, "target": self.target}
        options = ("--clip", "Walk_Loop", "--plant", "Walk_Loop", "--soles", "mesh")
        self.assertEqual(self.fails("invalid_retarget", *options, **both)["path"], "/chain")
        with library(self.target) as rig:
            helpers = [rig.label(i) for i in sorted(rig.active) if rig.label(i).startswith("Wrap_")]
            first = f"#{rig.node(helpers[0])}"
        skip = [v for name in [first, *helpers[1:]] for v in ("--omit", name)]
        report = self.plan(*options, *skip, **both)
        self.assertEqual(report["profile"]["map"], dict.fromkeys(helpers))
        self.assertTrue(all(len(hand["helpers"]) == 2 for hand in report["hands"]))
        self.fails("invalid_retarget", "--omit", first, "--map", f"{helpers[0]}={helpers[0]}", **both)
        self.fails("invalid_retarget", "--omit", "root")
        self.fails("retarget_incompatible", "--omit", "calf_l")

    def test_arm_clearance_respects_grips_helpers_and_planted_feet(self):
        variant(MODEL, self.target, split_pivots)
        selected = ("Walk_Loop", "Punch_Jab", "Jump_Loop")
        options = [v for k in selected for v in ("--clip", k, "--arm-clearance", k)]
        plan = self.plan(*options, "--clip", "Idle_Loop", "--plant", "Walk_Loop", target=self.target)
        spec = plan["profile"]
        cfg = spec.pop("armClearance")
        self.assertEqual(cfg["clips"], list(selected))
        self.assertEqual([a["chain"] for a in cfg["arms"]], [hand["chain"] for hand in plan["hands"]])
        self.assertTrue(all(p["radius"] > 0 for p in cfg["body"]))
        spec["clips"]["Punch_Jab"]["grips"] = [
            dict(
                chain=plan["hands"][1]["chain"],
                anchor="spine_03",
                socket="middle_01_r",
                follow="middle_01_r",
                followScale=0.92,
            )
        ]

        def bake(file):
            write_json(self.profile, spec)
            result = self.run_cli("retarget", MODEL, self.target, "--profile", self.profile, "--out", file)
            return {clip["source"]: clip for clip in result["transfer"]["clips"]}

        plain = self.folder / "plain.glb"
        baseline = bake(plain)
        # Simulate bulkier armour with the authored local shapes, keeping the
        # actual source character and motion unchanged for the control pass.
        spec["armClearance"] = cfg
        for sphere in cfg["body"]:
            sphere["radius"] += 0.14
        cfg.update(maxSwing=25, maxExtension=18)
        result = bake(self.out)
        self.assertNotIn("armClearance", result["Idle_Loop"])
        self.assertEqual(result["Walk_Loop"]["legs"], baseline["Walk_Loop"]["legs"])
        for arm in result["Walk_Loop"]["armClearance"]:
            self.assertGreater(arm["before"], 0.05)
            self.assertLess(arm["after"], 0.001)
            self.assertGreater(arm["handShift"], 0.03)
        self.assertTrue(all(a["handShift"] == 0 for a in result["Jump_Loop"]["armClearance"]))
        jab = result["Punch_Jab"]
        left, right = jab["armClearance"]
        self.assertGreater(left["extension"], 2)
        self.assertLessEqual(left["extension"], 18)
        self.assertLessEqual(left["swing"], 25)
        self.assertLess(left["after"], left["before"])
        self.assertEqual(right["preserved"], "grip")
        self.assertEqual(right["handShift"], 0)
        self.assertEqual(jab["grips"], baseline["Punch_Jab"]["grips"])
        with library(plain) as original, library(self.out) as actual:
            for key, row in result.items():
                clip = row["name"]
                times = np.linspace(0, actual.length(clip), 97)
                before, after = original.sample(clip, times), actual.sample(clip, times)
                self.assertEqual(set(before), set(after))
                changed = {
                    actual.label(i)
                    for (i, path), values in after.items()
                    if not np.array_equal(values, before[i, path])
                }
                expected = (
                    {"upperarm_l", "lowerarm_l", "upperarm_r", "lowerarm_r"}
                    if key == "Walk_Loop"
                    else ({"upperarm_l", "lowerarm_l"} if key == "Punch_Jab" else set())
                )
                self.assertEqual(changed, expected)

    def test_clearance_rejects_missing_anatomy_and_unsafe_authored_shapes(self):
        flags = ("--clip", "Walk_Loop", "--arm-clearance", "Walk_Loop")
        self.fails("invalid_retarget", *flags, "--arm-clearance", "Walk_Loop")
        self.fails("invalid_retarget", "--clip", "Walk_Loop", "--arm-clearance", "Sprint_Loop")
        self.assertIn("head", self.fails("retarget_clearance", *flags, "--omit", "Head")["missing"])

        def change(field, value, expected):
            spec = self.plan(*flags)["profile"]
            where = spec["armClearance"]
            for key in field[:-1]:
                where = where[key]
            where[field[-1]] = value
            write_json(self.profile, spec)
            with self.assertRaises(Problem) as exc:
                self.run_cli("retarget", MODEL, MODEL, "--profile", self.profile, "--out", self.out)
            self.assertEqual(exc.exception.code, "invalid_retarget")
            self.assertEqual(exc.exception.details["path"], "/armClearance/" + expected)
            self.assertFalse(self.out.exists())

        change(["maxSwing"], 110, "maxSwing")
        change(["body", 0, "radius"], -0.01, "body/0/radius")
        change(["body", 0, "node"], "hand_l", "body")
        change(["arms", 0, "probes", 0, "node"], "foot_r", "arms/0/probes/0/node")

    def test_bake_ambiguous_wrists_ankles_and_toes_through_plant_and_gait(self):
        ids = {}

        def edit(doc):
            for i, node in enumerate(doc["nodes"]):
                name = node["name"]
                if name in ("hand_l", "hand_r", "foot_l", "foot_r", "ball_l", "ball_r"):
                    ids[name] = f"#{i}"
                    node["name"] = name.split("_")[0]
                elif name == "root":
                    ids[name] = f"#{i}"
                    del node["name"]

        variant(MODEL, self.target, edit)
        with library(self.target) as rig:
            with self.assertRaises(Problem) as ambiguous:
                rig.node("hand")
            self.assertEqual(set(ambiguous.exception.details["candidates"]), {ids["hand_l"], ids["hand_r"]})
            for address in ids.values():
                self.assertEqual(rig.label(rig.node(address)), address)
        overrides = [v for name, address in ids.items() for v in ("--map", f"{name}={address}")]
        plan = self.plan(
            "--clip",
            "Walk_Loop",
            "--plant",
            "Walk_Loop",
            "--clip",
            "Punch_Jab",
            *overrides,
            "--out",
            self.profile,
            target=self.target,
        )
        self.assertEqual(plan["profile"]["map"], ids)
        self.assertEqual(plan["hands"][1]["contactFit"], {"node": ids["hand_r"]})
        self.run_cli("retarget", MODEL, self.target, "--profile", self.profile, "--out", self.out)
        with library(self.out) as rig:
            soles = rig.clips["copy_Walk_Loop"]["extras"][CONTACTS]["soles"]
            self.assertEqual(set(soles), {ids["foot_l"], ids["foot_r"]})
            wrists = [rig.node(ids[k]) for k in ("hand_l", "hand_r")]
            body = Body(rig, wrists, None)
            times = np.linspace(0, rig.length("Punch_Jab"), 41)
            a, b = [body.fk(rig.sample(k, times), len(times)) for k in ("Punch_Jab", "copy_Punch_Jab")]
            for wrist in wrists:
                np.testing.assert_allclose(a[wrist].p, b[wrist].p, atol=0.001)

        cooked = self.folder / "motion.glb"
        self.run_cli("root-motion", self.out, "--root", ids["root"], "--clip", "copy_Walk_Loop", "--out", cooked)
        args = ["gait", cooked, "--clip", "copy_Walk_Loop", "--left", ids["ball_l"], "--right"]
        measured = self.run_cli(*args, ids["ball_r"])
        self.assertEqual("retarget", measured["clips"][0]["contactSource"])
        self.assertEqual([e["tag"] for e in measured["profile"]["events"]], plan["plant"]["targetFeet"])
        with self.assertRaises(Problem) as same:
            self.run_cli(*args, "#00" + ids["ball_l"][1:])
        self.assertEqual("gait", same.exception.code)

        # The same model can be a source library. Explicit pairs with
        # unique named targets supply the missing semantic roles.
        reverse = [v for name, address in ids.items() for v in ("--map", f"{address}={name}")]
        back = self.plan(
            "--root", ids["root"], "--clip", "Walk_Loop", "--plant", "Walk_Loop", *reverse, source=self.target
        )
        self.assertEqual(back["plant"]["targetFeet"], ["ball_l", "ball_r"])
        self.assertEqual(back["hands"][1]["chain"][-1], ids["hand_r"])

    def test_anonymous_roots_cannot_implicitly_match_the_same_number_in_a_different_file(self):
        with library(MODEL) as rig:
            root, knee = rig.node("root"), rig.node("calf_l")

        def edit(doc):
            del doc["nodes"][root]["name"]

        variant(MODEL, self.target, edit)
        address = f"#{root}"
        info = self.fails("invalid_retarget", "--root", address, source=self.target)
        self.assertEqual(info["path"], "/root")
        info = self.fails("invalid_retarget", "--map", "calf_l=calf_l", "--map", f"#{knee}=calf_r")
        self.assertEqual(info["path"], f"/map/#{knee}")
        other = self.folder / "other.glb"
        variant(MODEL, other, edit)
        plan = self.plan(
            "--root",
            address,
            "--map",
            f"{address}={address}",
            "--clip",
            "Walk_Loop",
            "--out",
            self.profile,
            source=self.target,
            target=other,
        )
        self.assertEqual(plan["profile"]["map"], {address: address})
        self.run_cli("retarget", self.target, other, "--profile", self.profile, "--out", self.out)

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

    def test_plant_shorter_legs_distinguishes_motion_and_in_place_and_skips_air(self):
        def shorter(doc):
            rename(doc)
            for node in doc["nodes"]:
                scale = {"lowerleg": 0.67, "foot": 0.4}.get(node["name"].split(".")[0])
                if scale:
                    node["translation"] = [scale * value for value in node["translation"]]

        variant(MODEL, self.target, shorter)
        names = ["Walk_Loop", "Jog", "Sprint", "Jump_Loop", "Turn90_L"]
        clips = [item for key in names for item in ("--clip", key)]
        plant = [item for key in names[:3] for item in ("--plant", key)]
        plan = self.plan(*clips, *plant, "--out", self.profile, target=self.target)
        profile = plan["profile"]
        self.assertEqual(names[:3], profile["legClips"])
        self.assertEqual(["toes.l", "toes.r"], plan["plant"]["targetFeet"])
        self.assertNotIn("travel", profile["clips"]["Walk_Loop"])
        self.assertGreater(profile["clips"]["Jog"]["travel"][1], 5)
        baked = self.run_cli("retarget", MODEL, self.target, "--profile", self.profile, "--out", self.out)
        rows = baked["transfer"]["clips"]
        for row in rows[:3]:
            self.assertEqual(len(row["legs"]), 2)
            for leg in row["legs"]:
                self.assertGreater(leg["slideBefore"], 0.03)
                self.assertLess(leg["slideAfter"], 0.002)
                self.assertLess(leg["penetration"], 0.005)
                self.assertGreater(leg["minimumBend"], 10)
                self.assertTrue(0 <= leg["minimumBendPhase"] <= 1)
        for row in rows[3:]:
            self.assertFalse(row["legs"])
            self.assertNotIn("contactTrack", row)
        self.assertGreater(rows[1]["drop"], 0.001)
        with library(self.out) as rig:
            self.assertNotIn("extras", rig.clips["copy_Jump_Loop"])
            ids = [rig.node(k) for k in ("root", "lowerleg.l", "lowerleg.r")]
            body = Body(rig, ids, None)
            for key in ("copy_Jog", "copy_Sprint"):
                times = np.linspace(0, rig.length(key), 121)
                pose = body.fk(rig.sample(key, times), len(times))
                # The in-place control root must not bob with the pelvis.
                np.testing.assert_allclose(pose[ids[0]].p, 0, atol=1e-5)
                for j in ids[1:]:
                    q = pose[j].q
                    turns = np.abs((q[:-1] * q[1:]).sum(axis=1))
                    self.assertLess(np.degrees(2 * np.arccos(turns.min())), 12)
                # A stance lock can still snap the knee straight one frame
                # before landing. Inspect the baked FK at playback speed.
                times = np.linspace(0, rig.length(key), 1 + round(rig.length(key) * 60))
                pose = body.fk(rig.sample(key, times), len(times))
                for j in ids[1:]:
                    accel = np.diff(pose[j].p, n=2, axis=0) / times[1] ** 2
                    self.assertLess(np.linalg.norm(accel, axis=1).max(), 220)
        cooked = self.folder / "motion.glb"
        self.run_cli("root-motion", self.out, "--root", "root", "--clip", "copy_Walk_Loop", "--yaw", "--out", cooked)
        requested = [v for name in names[:3] for v in ("--clip", "copy_" + name)]
        result = self.run_cli("gait", cooked, "--left", "toes.l", "--right", "toes.r", *requested)
        self.assertEqual(["rootMotion", "contacts", "contacts"], [row["speedSource"] for row in result["clips"]])
        for row, before in zip(result["clips"], plan["plant"]["clips"]):
            self.assertEqual("retarget", row["contactSource"])
            self.assertAlmostEqual(row["speed"], before["speed"] * profile["scale"], delta=0.00001)
            for foot, source in zip(row["contacts"], before["contacts"]):
                self.assertEqual(foot["start"], source["start"])
                self.assertLess(foot["controlledSlide"], 0.007)

        def break_window(doc):
            clip = next(c for c in doc["animations"] if c["name"] == "copy_Jog")
            clip["extras"][CONTACTS]["soles"]["foot.l"]["window"] = [0.9, 9e8]

        stale = self.folder / "stale.glb"
        variant(cooked, stale, break_window)
        with self.assertRaises(Problem) as failure:
            self.run_cli("gait", stale, "--left", "toes.l", "--right", "toes.r", "--clip", "copy_Jog")
        self.assertEqual("gait_contact", failure.exception.code)

    def test_bake_skinned_tread_before_solving_the_leg_and_keep_hand_authored_limits(self):
        names = ("--clip", "Walk_Loop", "--plant", "Walk_Loop")

        def bake(spec, file):
            write_json(self.profile, spec)
            baked = self.run_cli("retarget", MODEL, MODEL, "--profile", self.profile, "--out", file)
            return baked["transfer"]["clips"][0]["legs"]

        default = self.plan(*names)
        self.assertEqual("joints", default["plant"]["soles"])
        self.assertNotIn("shoe", default["profile"]["legs"][0])
        bake(default["profile"], self.target)
        self.assertLess(floor_heights(self.target, "copy_Walk_Loop").min(), -0.02)
        fitted = self.plan(*names, "--soles", "mesh")
        self.assertEqual("mesh", fitted["plant"]["soles"])
        profile = fitted["profile"]
        legs = bake(profile, self.out)
        measured = floor_heights(self.out, "copy_Walk_Loop")
        self.assertGreater(measured.min(), -0.002)
        self.assertLess(measured.max(), 0.005)
        for cfg, result in zip(profile["legs"], legs):
            points = np.asarray(cfg["shoe"]["points"])
            self.assertNotIn("probes", cfg)
            self.assertLessEqual(len(points), 51)
            self.assertTrue(np.any((points[:, 3] > 0) & (points[:, 3] < 1)))
            detail = result["shoe"]
            self.assertEqual(detail["samples"], len(points))
            self.assertGreater(detail["penetrationBefore"], 0.02)
            self.assertGreater(detail["tiltCorrection"], 5)
            self.assertLessEqual(detail["bendAfter"], max(55, detail["bendBefore"]))
            self.assertLess(result["slideAfter"], 0.001)
            self.assertLess(result["penetration"], 0.002)
            cfg["shoe"]["maxBend"] = 0
        for leg in bake(profile, self.folder / "fixed.glb"):
            detail = leg["shoe"]
            self.assertEqual(detail["tiltCorrection"], 0)
            self.assertEqual(detail["bendBefore"], detail["bendAfter"])
            self.assertGreater(detail["lift"], 0.02)

    def test_skinned_tread_requires_a_valid_mapping_and_weighted_vertices(self):
        self.fails("invalid_retarget", "--clip", "Walk_Loop", "--soles", "mesh")
        names = ("--clip", "Walk_Loop", "--plant", "Walk_Loop", "--soles", "mesh")

        def auxiliary(doc):
            toe = next(i for i, n in enumerate(doc["nodes"]) if n.get("name") == "ball_l")
            dummy = len(doc["nodes"])
            doc["nodes"][toe].setdefault("children", []).append(dummy)
            doc["nodes"].append({"name": "sole_aux"})
            for skin in doc["skins"]:
                if toe in skin["joints"]:
                    skin["joints"][skin["joints"].index(toe)] = dummy

        variant(MODEL, self.target, auxiliary)
        self.assertEqual(self.fails("retarget_plant", *names, target=self.target)["toe"], "ball_l")
        self.assertEqual(self.plan(*names[:-2], target=self.target)["plant"]["soles"], "joints")
        profile = self.plan(*names)["profile"]
        for name, fields in {
            "/shoe/points/0/3": {"points": [[0, 0, 0, 1.4], [0, 0, 0.2, 0]]},
            "/shoe/points": {"points": [[0, 0, 0, 0], [0, 0, 0.2, 0.1]]},
            "/shoe/maxBend": {"maxBend": -2},
            "/shoe/toe": {"toe": "ball_r"},
            "/shoe": {},
        }.items():
            spec = json.loads(json.dumps(profile))
            if fields:
                spec["legs"][0]["shoe"].update(fields)
            else:
                spec["legs"][0]["targetSole"] = [0, 0, 0]
            write_json(self.profile, spec)
            with self.subTest(name=name), self.assertRaises(Problem) as err:
                self.run_cli("retarget", MODEL, MODEL, "--profile", self.profile, "--out", self.out)
            self.assertEqual(err.exception.code, "invalid_retarget")
            self.assertEqual(err.exception.details["path"], "/legs/0" + name)
            self.assertFalse(self.out.exists())

    def test_fit_pace_preserves_signed_root_compensation_across_bake_and_extraction(self):
        # Keep the original walk pose and perturb only its root translation.
        # A nominal speed this far off rejects both support windows.
        def moving(factor):
            source = self.folder / f"root-{factor}.glb"
            with library(MODEL) as rig:
                out = Writer(rig)
                clip = rig.clips["Walk_Loop"]
                target = {"node": rig.node("root"), "path": "translation"}
                channel = next(c for c in clip["channels"] if c["target"] == target)
                sampler = clip["samplers"][channel["sampler"]]
                values = rig._rows(sampler["output"], "VEC3")
                values[:, 2] *= factor
                sampler["output"] = out.accessor(values)
                out.save(source)
            return source

        flags = ["--clip", "Walk_Loop", "--plant", "Walk_Loop"]
        source = moving(1.7)
        self.fails("retarget_plant", *flags, source=source)
        reason = self.fails("retarget_plant", *flags, "--pace", "support", source=moving(-1))
        self.assertIn("direction", reason["reason"])
        for factor, model in ((0.4, moving(0.4)), (1.7, source)):
            plan = self.plan(*flags, "--pace", "support", source=model)
            row = plan["plant"]["clips"][0]
            self.assertEqual(row["speedSource"], "support")
            self.assertEqual(row["embeddedTravel"], [0, round(1.3 * factor, 6)])
            self.assertAlmostEqual(row["authoredSpeed"], 0.975 * factor, places=5)
            self.assertAlmostEqual(row["speed"], 0.98172, places=5)
            self.assertEqual(row["compensation"], plan["profile"]["clips"]["Walk_Loop"]["travel"])
            total = np.add(row["embeddedTravel"], row["compensation"])
            np.testing.assert_allclose(total, [0, 1.30896], atol=0.00001)
            if model == source:
                write_json(self.profile, plan["profile"])
        baked = self.run_cli("retarget", source, MODEL, "--profile", self.profile, "--out", self.out)
        clip = baked["transfer"]["clips"][0]
        self.assertTrue(all(leg["slideAfter"] < 0.001 for leg in clip["legs"]))
        self.assertAlmostEqual(clip["contactTrack"]["travel"][1], -0.90104, places=5)
        # Further shape changes using the raw retargeted asset should
        # inherit this correction even in automatic mode.
        repeated = self.plan("--clip", "copy_Walk_Loop", "--plant", "copy_Walk_Loop", source=self.out)
        self.assertAlmostEqual(repeated["profile"]["clips"]["copy_Walk_Loop"]["travel"][1], -0.90104, places=5)
        cooked = self.folder / "adjusted.glb"
        self.run_cli("root-motion", self.out, "--root", "root", "--clip", "copy_Walk_Loop", "--yaw", "--out", cooked)
        for pace in ("auto", "support"):
            gait = self.run_cli(
                "gait", cooked, "--left", "ball_l", "--right", "ball_r", "--clip", "copy_Walk_Loop", "--pace", pace
            )
            step = gait["clips"][0]
            self.assertEqual(step["contactSource"], "retarget")
            self.assertAlmostEqual(step["speed"], 0.98172, delta=0.001)
            self.assertTrue(all(foot["controlledSlide"] < 0.002 for foot in step["contacts"]))

        # An artist may already have extracted a mismatched clip before
        # finding the issue. Fit the playback speed without a second bake.
        raw = self.folder / "unfitted.glb"
        self.run_cli("root-motion", source, "--root", "root", "--clip", "Walk_Loop", "--yaw", "--out", raw)
        direct = self.run_cli(
            "gait", raw, "--left", "ball_l", "--right", "ball_r", "--clip", "Walk_Loop", "--pace", "support"
        )
        self.assertAlmostEqual(direct["clips"][0]["speed"], 0.98172, places=5)

    def test_plant_rejects_ambiguous_clips_and_incomplete_rigs(self):
        for key in ("Turn90_L", "Idle_Loop", "Jump_Loop"):
            info = self.fails("retarget_plant", "--clip", key, "--plant", key)
            self.assertEqual(key, info["clip"])
            self.fails("retarget_plant", "--clip", key, "--plant", key, "--pace", "support")
        self.fails("invalid_retarget", "--pace", "support")
        self.fails("retarget_plant", "--clip", "Walk", "--plant", "Jog")
        self.fails("invalid_retarget", "--plant", "Jog", "--plant", "Jog")
        self.fails("invalid_retarget", "--plant", "Walk", "--clearance", "0")
        self.fails("invalid_retarget", "--clearance", "0.01")

        def missing(doc):
            rename(doc)
            next(n for n in doc["nodes"] if n["name"] == "toes.l")["name"] = "shoe"

        variant(MODEL, self.target, missing)
        info = self.fails("retarget_plant", "--plant", "Walk", target=self.target)
        self.assertEqual(["left.toe"], info["missing"])
        cooked = self.folder / "extracted.glb"
        self.run_cli("root-motion", MODEL, "--root", "root", "--clip", "Walk_Loop", "--out", cooked)
        self.fails("retarget_plant", "--plant", "Walk_Loop", source=cooked)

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
