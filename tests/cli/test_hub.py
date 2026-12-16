"""Use a disposable installation and synthetic library. No SDK, no browser."""
from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools.cli import hub, locations
from tools.cli.app import parser
from tools.cli.project import (Problem, Project, check_id, new_project, projects,
                               read_object, scratch_dir, write_json)
from tools.cli.validate import validate


class HubTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=scratch_dir(), prefix="hub-")
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.home = root / "install"
        self.home.mkdir()
        self.root = root / "work"
        self.library = self.root / "Projects"
        self.library.mkdir(parents=True)
        self.policy = self.home / "userdata/hub/workspace.json"
        self.excluded = self.library / "Excluded"
        self.configure([self.excluded])
        env = patch.dict(os.environ, {"IFSCAPE_HOME": str(self.home), "TMPDIR": str(root)})
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("IFSCAPE_HUB_CONFIG", None)
        locations.change("games", self.library)
        self.parser = parser()

    def configure(self, paths):
        write_json(self.policy, {"root": str(self.root), "exclude": list(map(str, paths))})

    def run_hub(self, *args):
        return hub.dispatch(self.parser.parse_args(["hub", *map(str, args), "--json"]))

    def check_error(self, code, *args):
        with self.assertRaises(Problem) as error:
            self.run_hub(*args)
        self.assertEqual(code, error.exception.code)

    def test_title_does_not_identify_a_copy(self):
        title = "长风 入夜"
        flat = self.run_hub("create", title)
        depth = self.run_hub("create", title, "--parent", self.root / "别处", "--template", "basic3d")
        self.assertNotEqual(flat["copy"], depth["copy"])
        self.assertNotEqual(flat["id"], depth["id"])
        self.assertEqual(Project.load(flat["id"]).path, self.library / title)
        for item in [flat, depth]:
            game = Project.load(item["path"])
            self.assertEqual(game.id, check_id(item["project"]))
            self.assertLessEqual(len(game.id), 24)
            self.assertEqual(title, game.game["title"])
            self.assertTrue(validate(game)["ok"])
            self.assertEqual(1, validate(game)["tests"])
            self.assertEqual(1, validate(game)["assets"])
        self.assertEqual(self.run_hub("library")["games"][0]["copy"], depth["copy"])
        before = (self.library / title / "game.json").read_bytes()
        self.check_error("exists", "create", title)
        self.assertEqual(before, (self.library / title / "game.json").read_bytes())

    def test_collision_with_descriptors_and_saved_ids(self):
        new_project(str(self.library / "first"), "lua", "wind_123456", "Original")
        (locations.location("saves") / "wind_abcdef").mkdir(parents=True)
        with patch("tools.cli.project.secrets.token_hex", side_effect=["123456", "abcdef", "654321"]):
            row = self.run_hub("create", "Wind")
        self.assertEqual(row["id"], "wind_654321")
        self.assertEqual("wind_123456", Project.load("first").id)
        self.assertEqual("garden", new_project("garden", "3d", None, None)["id"])
        self.assertEqual("custom", new_project("sample", "basic3d", "custom", None)["id"])

    def test_safe_filename_and_creation_failure(self):
        for name in ["", " ", " a", "a ", "a.", "a\nb", "bad/name", "..", "CON.txt", "COM1", "aux", "LPT².a", "D:bad"]:
            with self.subTest(name=name):
                self.check_error("invalid_name", "create", name)
        occupied = self.library / "file"
        occupied.write_bytes(b"original")
        self.check_error("create_failed", "create", "Example", "--parent", occupied)
        self.assertEqual(occupied.read_bytes(), b"original")
        self.check_error("protected_path", "create", "Example", "--parent", self.home / "userdata")
        if os.name == "nt":
            with patch("tools.cli.project._populate", side_effect=OSError("disk full")):
                self.check_error("create_failed", "create", "Failure")
            self.assertEqual(list(self.library.iterdir()), [occupied])

    def test_open_move_reopen_and_forget_no_deletion(self):
        row = self.run_hub("create", "微光", "--parent", self.home.parent / "elsewhere")
        path = Path(row["path"])
        renamed = path.with_name("迁移副本")
        path.rename(renamed)
        game = read_object(renamed / "game.json")
        write_json(renamed / "game.json", {**game, "title": "改名后"})
        self.assertIn("error", self.run_hub("library")["games"][0])
        updated = self.run_hub("remember", renamed / "game.json")
        self.assertEqual(updated["id"], row["id"])
        self.assertNotEqual(updated["copy"], row["copy"])
        self.assertEqual(self.run_hub("library")["games"][0]["title"], "改名后")
        self.run_hub("forget", path)
        self.run_hub("forget", renamed)
        self.assertTrue((renamed / "game.json").is_file())
        self.assertFalse(any(g["recent"] for g in self.run_hub("library")["games"]))

    def test_excluded_parent_and_stale_records_are_not_probed(self):
        previous = self.run_hub("create", "previous")
        path = Path(previous["path"])
        self.configure([self.excluded, path])
        original = Path.lstat

        def check(file, *args, **kwargs):
            if file.is_relative_to(self.excluded) or file.is_relative_to(path):
                self.fail("stat called on excluded file")
            return original(file, *args, **kwargs)

        with patch.object(Path, "lstat", check):
            self.check_error("excluded", "create", "another", "--parent", self.excluded)
            self.check_error("excluded", "remember", path)
            self.check_error("excluded", "cover", path)
            self.check_error("excluded", "set-library", path, "--revision", "1")
            with self.assertRaises(Problem):
                Project.load(str(path / "game.json"))
            for data in (projects(), self.run_hub("library"), self.run_hub("space")):
                self.assertNotIn("previous", json.dumps(data))
            with self.assertRaises(Problem):
                locations.change("games", path)

    def test_protected_preferences_and_failed_open_do_not_lose_project(self):
        history = hub._history()
        history.parent.mkdir(parents=True)
        history.write_bytes(b"invalid")
        project = self.run_hub("create", "书签")
        self.assertIn("warning", project)
        self.assertTrue((Path(project["path"]) / "game.json").is_file())
        self.assertEqual(history.read_bytes(), b"invalid")
        self.assertTrue(self.run_hub("library")["issues"])

    def test_game_parent_can_move_separately(self):
        self.run_hub("create", "旧位置")
        revision = self.run_hub("settings")["settingsRevision"]
        new = self.root / "新 目录"
        change = self.run_hub("set-library", new, "--revision", revision)
        self.assertFalse(change["moved"])
        self.check_error("stale_settings", "set-library", self.library, "--revision", revision)
        self.assertTrue((self.library / "旧位置/game.json").is_file())
        created = self.run_hub("create", "新位置")
        self.assertEqual(Path(created["path"]).parent, new)
        self.assertEqual(self.run_hub("settings")["root"], str(self.root))
