"""The preview is a frame-sampled prefix, with no commands added to the original."""
import copy
import sys
import unittest
from unittest.mock import patch

from toolchain.projects.project import ROOT, Project, Problem

with patch.object(sys, "path", [str(ROOT / "tests"), *sys.path]):
    from tests.regression.replay_preview import interval


class ClipTests(unittest.TestCase):
    def setUp(self):
        self.game = Project.load(str(ROOT / "tests/fixtures/platform2d"))
        self.input = {"seed": 216, "steps": [
            {"op": "key", "key": "D", "down": True},
            {"op": "advance", "frames": 31},
            {"op": "tap", "key": "SPACE"},
            {"op": "assert", "path": "/frame", "eq": 33},
            {"op": "capture", "name": "t00033"},
            {"op": "step", "frames": 34},
        ]}

    def test_tap_across_sample_batches(self):
        before = copy.deepcopy(self.input)
        result = interval(self.game, self.input, 1, 66)
        self.assertEqual(before, self.input)
        self.assertEqual(result["seed"], 216)
        captures, keys, tick = [], [], 0
        for step in result["steps"]:
            if step["op"] == "capture":
                self.assertTrue(step["gameOnly"])
                self.assertEqual(step["atTick"], tick)
                captures.append(tick)
            elif step["op"] == "key":
                keys.append((tick + 1, step["key"], step["down"]))
            elif step["op"] in ("advance", "step"):
                tick += step["frames"]
        self.assertEqual(keys, [(1, "D", True), (32, "SPACE", True), (33, "SPACE", False)])
        self.assertEqual(captures, list(range(1, 67)))
        self.assertIn(self.input["steps"][3], result["steps"])

    def test_seek_on_second_half_and_end_on_first_half(self):
        steps = interval(self.game, self.input, 33, 33)["steps"]
        self.assertEqual([s["atTick"] for s in steps if s["op"] == "capture"], [33])
        steps = interval(self.game, self.input, 32, 32)["steps"]
        self.assertEqual([s["down"] for s in steps if s.get("key") == "SPACE"], [True])

    def test_fail_before_render(self):
        with self.assertRaises(Problem):
            interval(self.game, self.input, 60, 68)
        for start, end in [(0, 66), (100, 1), (3, 903)]:
            with self.assertRaises(AssertionError):
                interval(self.game, self.input, start, end)
        for step in [{"op": "pause", "value": True}, {"op": "reset"},
                     {"op": "set", "path": "/state/jumps", "value": 1}]:
            with self.assertRaises(AssertionError):
                interval(self.game, {"steps": [step, *self.input["steps"]]}, 1, 12)
