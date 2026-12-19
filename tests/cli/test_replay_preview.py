"""Check replay sampling and the preview's matching Studio audio modules."""

import copy
from pathlib import Path
import tempfile
import unittest

from tests.regression.replay_preview import interval
from tests.support.studio_audio import frontend
from toolchain.build.package import sha256
from toolchain.projects.project import ROOT, Project, Problem, scratch_dir, write_json


class MonitorTests(unittest.TestCase):
    @unittest.skipUnless((ROOT / "apps/studio/service.py").is_file(), "Studio is optional")
    def test_source_uses_the_studio_server_files(self):
        from apps.studio.service import STATIC

        self.assertEqual(frontend(), STATIC)
        for name in ("sound.js", "ui.js"):
            self.assertTrue((frontend() / name).is_file(), name)

    def test_selected_workbench_never_falls_back_to_other_modules(self):
        with tempfile.TemporaryDirectory(dir=scratch_dir()) as tmp:
            for folder in ("studio/web", "apps/studio/frontend"):
                with self.subTest(folder=folder):
                    cli = Path(tmp) / folder / "Ifscape.Cli.exe"
                    engine = cli.parent / "Engine"
                    root = engine / folder
                    root.mkdir(parents=True)
                    files = {}
                    for name in ("sound.js", "ui.js"):
                        (root / name).write_bytes(b"original")
                        files[f"{folder}/{name}"] = sha256(root / name)
                    studio = engine / "Studio.json"
                    write_json(studio, {"component": "Studio", "files": files})
                    self.assertEqual(frontend(cli), root)
                    manifest = cli.parent / "package.json"
                    write_json(manifest, {"sha256": {}})
                    with self.assertRaisesRegex(AssertionError, "Studio.json"):
                        frontend(cli)
                    write_json(manifest, {"sha256": {"Engine/Studio.json": sha256(studio)}})
                    self.assertEqual(frontend(cli), root)
                    (root / "ui.js").write_bytes(b"altered")
                    with self.assertRaisesRegex(AssertionError, "ui.js"):
                        frontend(cli)
                    files[f"{folder}/ui.js"] = sha256(root / "ui.js")
                    write_json(studio, {"component": "Studio", "files": files})
                    with self.assertRaisesRegex(AssertionError, "Studio.json"):
                        frontend(cli)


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
