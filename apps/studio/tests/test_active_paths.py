"""A running Studio keeps one set of personal directories until its server exits."""
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from apps.studio.session import Session
from apps.studio.service import StudioServer
from apps.studio import records
from toolchain.workspace import locations
from toolchain.projects.project import Project, Problem, scratch_dir


def request(session, op, **args):
    return session.request({"v": 1, "op": op, "args": args, "session": session.id,
                            "copy": session.project.copy_id, "base": session.revision}, actor="ui")


class ActivePaths(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=scratch_dir())
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.home = self.root / "引擎 home"
        self.home.mkdir()
        self.enterContext(mock.patch.dict(os.environ, IFSCAPE_HOME=str(self.home)))
        self.project = Project.load("skyway")
        self.old = self.home / "userdata"
        self.new = self.root / "新 数据"

    def test_change_reports_active_paths_and_preserves_draft(self):
        first = Session(self.project)
        request(first, "edit", path="/config/speed", value=265)
        first.draft = {"note": "未保存的意见"}
        before = first.state(True)
        op = dict(key="data", path=str(self.new), revision=0)
        ready = request(first, "settings.change", preview=True, **op)["settings"]
        self.assertTrue(ready["canApply"])
        self.assertFalse(locations.settings().exists())
        self.new.mkdir()
        occupied = self.new / "studio"
        occupied.write_bytes(b"marker")
        with self.assertRaises(Problem) as error:
            request(first, "settings.change", **op)
        self.assertEqual(error.exception.code, "not_writable")
        self.assertEqual(first.state(True), before)
        self.assertEqual(first.draft, {"note": "未保存的意见"})
        self.assertEqual(occupied.read_bytes(), b"marker")
        self.assertFalse(locations.settings().exists())
        occupied.unlink()
        applied = request(first, "settings.change", **op)["settings"]
        self.assertEqual(applied["revision"], 1)
        self.assertEqual(first.state(True), before)
        self.assertEqual(first.draft, {"note": "未保存的意见"})
        self.assertEqual(applied["paths"], request(first, "settings")["paths"])
        second = Session(self.project)
        latest = request(second, "settings")["paths"]
        for key in ("data", *locations.PERSISTENT):
            suffix = "" if key == "data" else key
            row = applied["paths"][key]
            self.assertEqual(Path(row["active"]), self.old / suffix)
            self.assertEqual(Path(row["path"]), self.new / suffix)
            self.assertTrue(row["pending"])
            self.assertFalse(latest[key]["pending"])
            self.assertEqual(latest[key]["active"], row["path"])
        self.assertEqual(records.store(first), self.old / "feedback")
        self.assertEqual(records.store(second), self.new / "feedback")
        locations.change("data")
        self.assertFalse(request(first, "settings")["paths"]["studio"]["pending"])
        self.assertTrue(request(second, "settings")["paths"]["studio"]["pending"])

    def test_separate_overrides_do_not_split_session_on_project_load(self):
        first = Session(self.project)
        locations.change("feedback", self.new / "notes")
        middle = Session(self.project)
        locations.change("studio", self.new / "preferences")
        newest = Session(self.project)
        for session, store, folder in ((first, self.old / "feedback", self.old / "studio"),
                                       (middle, self.new / "notes", self.old / "studio"),
                                       (newest, self.new / "notes", self.new / "preferences")):
            session.load(Project.load("tidal"))
            self.assertEqual(records.store(session), store)
            self.assertEqual(session.recovery.parent.parent, folder)
            self.assertEqual(session.shortcut_file.parent, folder)
            self.assertEqual(session.preferences.parent, folder)

    @unittest.skipUnless(os.name == "nt", "Windows directory picker")
    def test_open_current_and_configured_folders_rejects_stale_preferences(self):
        session = Session(self.project)
        locations.change("data", self.new)
        with mock.patch("os.startfile") as launch:
            request(session, "settings.open", key="feedback", active=True, revision=1)
            launch.assert_called_once_with(self.old / "feedback", "explore")
            request(session, "settings.open", key="feedback", revision=1)
            launch.assert_called_with(self.new / "feedback", "explore")
            locations.change("data")
            with self.assertRaises(Problem) as error:
                request(session, "settings.open", key="feedback", revision=1)
            self.assertEqual(error.exception.code, "stale_settings")
            self.assertEqual(launch.call_count, 2)

    def test_registration_failure_leaves_server_private(self):
        session = Session(self.project)
        registry = locations.session_registry()
        registry.write_bytes(b"occupied")
        with StudioServer(session, 0) as server:
            server.register()
            request(session, "collaborate", enabled=True)
            with self.assertRaises(Problem) as error:
                server.register()
            self.assertEqual(error.exception.code, "session_registry")
            self.assertFalse(session.state()["collaborate"])
            self.assertEqual(registry.read_bytes(), b"occupied")
            registry.unlink()
            request(session, "collaborate", enabled=True)
            server.register()
            self.assertTrue(server.registry.is_file())
            request(session, "collaborate", enabled=False)
            server.register()
            self.assertFalse(server.registry.exists())

    def test_writeback_and_latest_receipt_use_original_history(self):
        game = self.root / "工程 副本"
        shutil.copytree(self.project.path, game)
        project = Project.load(str(game))
        model = Session(project)
        locations.change("studio", self.new)
        model.doc.edit({"path": "/config/speed", "value": 266}, "ui")
        saved = model.save({"stamp": model.stamp, "content": model.doc.content}, "ui")["saved"]
        archive = self.old / "studio/history" / project.copy_id / saved["id"]
        self.assertTrue((archive / "saved.json").is_file())
        self.assertFalse((self.new / "history").exists())
        current = Project.load(str(game))
        self.assertFalse(Session(current).recent)
        model.load(current)
        self.assertEqual(model.recent["id"], saved["id"])


if __name__ == "__main__":
    unittest.main()
