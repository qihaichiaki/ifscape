"""Build an editable locomotion setup without replacing any imported asset, recipe or existing prefab."""

from argparse import ArgumentParser
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from tests.cli.test_root_motion import MODEL, variant
from toolchain.assets import art, gait_swing, ragdoll_fit
from toolchain.assets.retarget_io import library
from toolchain.build.package import sha256
from toolchain.projects.project import Problem, Project, scratch_dir, write_json
from toolchain.projects.validate import validate

CORE = ["--idle", "Idle_Loop", "--clip", "Jog", "--clip", "Walk", "--jump", "Jump_Loop"]
FULL = [*CORE, "--clip", "Sprint", "--jab", "Punch_Jab", "--rise", "GroundSit_Exit", "--rise", "Crawl_Exit"]
MODEL_NAME = "assets/models/actor.glb"
TARGET = "assets/actors/巡游者"


def read(path):
    return json.loads(path.read_bytes())


def split_pivots(doc, *, toes=True):
    """Preserve world poses and skin while giving each bend its own translation parent."""
    nodes = doc["nodes"]
    names = {n.get("name"): i for i, n in enumerate(nodes)}
    for side in ("l", "r"):
        for limb in (("thigh", "calf", "foot", "ball"), ("upperarm", "lowerarm", "hand")):
            for root, joint in zip(limb, limb[1:]):
                if joint == "ball" and not toes:
                    continue
                parent = names[f"{root}_{side}"]
                i = names[f"{joint}_{side}"]
                helper = len(nodes)
                nodes.append(dict(name=f"Wrap_{helper}", translation=nodes[i].pop("translation"), children=[i]))
                group = nodes[parent]["children"]
                group[group.index(i)] = helper
                for animation in doc["animations"]:
                    for channel in animation["channels"]:
                        target = channel["target"]
                        if target["node"] == i and target["path"] == "translation":
                            target["node"] = helper


class Actor(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory(dir=scratch_dir())
        self.addCleanup(work.cleanup)
        self.project = Path(work.name) / "试装"
        shutil.copytree(MODEL.parents[2], self.project)
        self.parser = ArgumentParser()
        art.register(lambda _, help: self.parser)

    def prepare(self, *extra, model=MODEL_NAME, flags=CORE):
        args = self.parser.parse_args(["actor", str(self.project), model, *flags, *extra])
        return art.dispatch(args)

    def failed(self, code, *extra, **opts):
        with self.assertRaises(Problem) as issue:
            self.prepare("--out", TARGET, *extra, **opts)
        self.assertEqual(issue.exception.code, code)
        self.assertFalse((self.project / TARGET).exists())
        return issue.exception.details

    def test_generate_switch_and_validate(self):
        recipe = self.project / "art/actor.lock.json"
        write_json(recipe, {"inputs": {"source": "unchanged"}})
        saved = {p: sha256(p) for p in self.project.rglob("*") if p.is_file()}
        report = self.prepare(flags=FULL)
        self.assertFalse(report["written"])
        self.assertEqual(report["sourceSha256"], saved[self.project / MODEL_NAME])
        self.assertIn("Quaternius", report["copyright"])
        self.assertEqual(report["status"], "ready")
        self.assertEqual(report["landing"]["lead"], "right")
        self.assertLess(report["swing"]["lowShare"], 0.05)
        self.assertAlmostEqual(report["bounds"]["max"][1], 1.78, delta=0.02)
        self.assertEqual(set(saved), {p for p in self.project.rglob("*") if p.is_file()})
        model = self.prepare("--out", TARGET, flags=FULL)
        self.assertTrue(model["written"])
        self.assertEqual(model["entry"], TARGET + "/actor.prefab.json")
        self.assertEqual(len(model["files"]), 4)
        prefab = read(self.project / model["entry"])
        self.assertEqual(prefab, model["prefab"])
        self.assertEqual(prefab["mesh"]["model"], MODEL_NAME)
        cfg = prefab["properties"]["locomotion"]
        self.assertEqual(cfg["schema"], "ifscape.locomotion/1")
        self.assertEqual(cfg["jab"]["clip"], "Punch_Jab")
        self.assertEqual(cfg["jab"]["root"], "spine_01")
        self.assertEqual(cfg["impact"], "spine_02")
        self.assertAlmostEqual(cfg["landing"][0], 0.17, delta=0.01)
        self.assertEqual(cfg["landing"][1], 0.5)
        self.assertEqual([side["ankle"] for side in cfg["feet"]], ["foot_l", "foot_r"])
        self.assertAlmostEqual(cfg["feet"][0]["ball"][1], 0.181, delta=0.005)
        self.assertAlmostEqual(cfg["support"][0][0], 0.405, delta=0.005)
        self.assertNotIn("swing", cfg)
        bodies = read(self.project / cfg["ragdoll"])["bones"]
        self.assertEqual(len(bodies), 15)
        self.assertIn(cfg["impact"], [b["node"] for b in bodies])
        states = read(self.project / cfg["graph"])["states"]
        self.assertEqual(states["air"]["clip"], "Jump_Loop")
        for state in ("rest", "move", "approach"):
            self.assertEqual(states[state]["motion"], TARGET + "/gait.motion.json")
        self.assertEqual(read(self.project / states["move"]["motion"]), read(self.project / "assets/gait.motion.json"))
        self.assertTrue(all(sha256(path) == prior for path, prior in saved.items()))
        scene = self.project / "scenes/main.json"
        data = read(scene)
        data["prefabs"]["actor"]["source"] = model["entry"]
        write_json(scene, data)
        result = validate(Project.load(str(self.project)))
        self.assertTrue(result["ok"], result["issues"])
        with self.assertRaises(Problem) as issue:
            self.prepare("--out", TARGET)
        self.assertEqual(issue.exception.code, "exists")
        self.assertEqual(read(self.project / model["entry"]), prefab)

    def test_custom_joint_and_optional_layers(self):
        def edit(doc):
            for joint in doc["nodes"]:
                if joint.get("name") == "calf_l":
                    joint["name"] = "近侧胫骨"
            for clip in doc["animations"]:
                if clip["name"] == "Walk":
                    clip["name"] = "行"

        name = "assets/models/异名.glb"
        variant(MODEL, self.project / name, edit)
        flags = ["行" if arg == "Walk" else arg for arg in CORE]
        self.failed("ragdoll_roles", model=name, flags=flags)
        report = self.prepare("--map", "left.calf=近侧胫骨", "--out", TARGET, model=name, flags=flags)
        self.assertEqual(len(report["files"]), 3)
        cfg = report["prefab"]["properties"]["locomotion"]
        self.assertEqual(cfg["feet"][0]["knee"], "近侧胫骨")
        self.assertNotIn("jab", cfg)
        self.assertNotIn("ragdoll", cfg)
        self.assertEqual(read(self.project / TARGET / "gait.motion.json")["clips"][1]["clip"], "行")

    def test_helper_nodes_preserve_authored_leg_bindings(self):
        before = self.prepare(flags=FULL)
        variant(MODEL, self.project / MODEL_NAME, split_pivots)
        after = self.prepare("--out", TARGET, flags=FULL)
        self.assertEqual(after["status"], "ready")
        self.assertEqual(after["warnings"], [])
        self.assertEqual(
            after["prefab"]["properties"]["locomotion"]["feet"], before["prefab"]["properties"]["locomotion"]["feet"]
        )

    def test_bad_options_never_write(self):
        self.failed("actor_path", model="assets/../actor.glb")
        self.failed("actor_path", "--out", "assets/actors/../other")
        self.failed("actor_path", "--out", "art/derived")
        self.failed("actor_option", "--axis", "left.calf=1,0,0")
        self.failed("actor_option", "--clearance", "nan")
        self.failed("actor_clip", "--jab", "unknown")
        self.failed("actor_clip", "--rise", "Jog")
        self.failed("model_node", "--hide", "NoSuchJoint")
        self.failed("ragdoll_skin", "--hide", "Mannequin")
        self.failed("actor_node", "--hide", "*")
        self.failed("actor_option", "--jab-root", "spine_01")
        for invalid in ("pelvis", "thigh_l", "Head"):
            self.failed("actor_jab_root", "--jab", "Punch_Jab", "--jab-root", invalid)

    def test_arm_layer_uses_a_separate_deforming_torso_node(self):
        def root(*flags, **kwargs):
            report = self.prepare("--jab", "Punch_Jab", *flags, **kwargs)
            return report["prefab"]["properties"]["locomotion"]["jab"]["root"]

        self.assertEqual(root("--jab-root", "spine_03"), "spine_03")
        name = "assets/models/重名.glb"
        with library(MODEL) as rig:
            first = rig.node("spine_01")
            other = rig.node("spine_03")

        def duplicate(doc):
            doc["nodes"][other]["name"] = "spine_01"

        variant(MODEL, self.project / name, duplicate)
        self.assertEqual(root(model=name), f"#{first}")
        self.assertEqual(root("--jab-root", f"#{other}", model=name), f"#{other}")
        self.failed("ragdoll_joint", "--jab", "Punch_Jab", "--jab-root", "spine_01", model=name)

        def helper(doc):
            doc["nodes"][first]["name"] = "spine_twist"

        variant(MODEL, self.project / name, helper)
        self.assertEqual(root(model=name), "spine_02")

    def test_resampled_stride_noise_does_not_mask_real_speed_limits(self):
        path = self.project / "game.json"
        project = read(path)
        speed = self.prepare(flags=FULL)["gait"]["clips"][-1]["speed"]
        for difference, expected in ((0.000006, False), (0.01, True)):
            project["config"]["motion"]["speed"] = speed - difference
            write_json(path, project)
            issues = self.prepare(flags=FULL)["warnings"]
            self.assertEqual(any("speed cap" in row["message"] for row in issues), expected)

    def test_edited_during_analysis(self):
        with patch("toolchain.assets.actor.sha256", side_effect=["initial", "replacement"]):
            self.failed("changed")

    def test_reversed_recovery_and_air_loop_need_review(self):
        report = self.prepare("--rise", "Punch_Jab", "--jump", "GroundSit_Exit")
        self.assertEqual(report["status"], "review")
        self.assertGreater(report["landing"]["seam"], 0.5)
        names = {w["clip"] for w in report["warnings"] if "clip" in w}
        self.assertEqual(names, {"Punch_Jab", "GroundSit_Exit"})

    def test_long_shoe_swing(self):
        # Use the same real gait with different boot measurements. A single
        # fixed lift cannot safely clear the long tip on a folded knee.
        report = self.prepare(flags=FULL)
        cfg = report["prefab"]["properties"]["locomotion"]
        with library(MODEL) as rig:
            body, joints, *_ = ragdoll_fit.measure(rig, {})
            for extent in (0.25, 0.5):
                cfg.pop("swing", None)
                for foot in cfg["feet"]:
                    foot["tip"][1] = extent
                warnings = []
                measured = gait_swing.fit(body, joints, report["gait"]["clips"], cfg, warnings, 0.35)
                self.assertGreater(measured["lowShare"], 0.2)
                if extent == 0.25:
                    self.assertFalse(warnings)
                    self.assertGreater(cfg["swing"]["toe"], 0)
                    self.assertGreater(cfg["swing"]["ankle"], 0)
                    self.assertGreaterEqual(measured["trials"][-1]["kneeMargin"], 0.01)
                    self.assertLessEqual(measured["trials"][-1]["legTurn"], 25)
                else:
                    self.assertTrue(warnings)
                    self.assertNotIn("swing", cfg)
