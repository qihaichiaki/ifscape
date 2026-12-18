"""Preview controls are local preferences. A missing first page must not leak the server."""
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from apps.studio.session import Session
from apps.studio.service import FIRST_PAGE_SECONDS, StudioServer
from toolchain.workspace import locations
from toolchain.projects.project import Project, Problem, read_object, scratch_dir


class Preview(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=scratch_dir())
        self.addCleanup(tmp.cleanup)
        self.enterContext(mock.patch.dict(os.environ, IFSCAPE_HOME=tmp.name))
        self.session = Session(Project.load("skyway"))
        self.path = Path(tmp.name) / "userdata/studio/preview.json"

    def op(self, op, actor="ui", **args):
        s = self.session
        return s.request({"v": 1, "op": op, "args": args, "base": s.revision,
                          "copy": s.project.copy_id, "session": s.id}, actor)

    def test_setting_is_local_and_not_a_project_revision(self):
        before = self.session.state(True)
        self.assertFalse(self.path.exists())
        self.assertEqual(before["preview"], {"v": 1, "revision": 0, "limit": 0, "compact": False})
        saved = self.op("preview.save", limit=30, compact=True, revision=0)
        self.assertEqual(self.session.state(True), {**before, "preview": saved})
        self.assertEqual(Session(Project.load("tidal")).state()["preview"], saved)
        self.assertEqual(self.op("preview.get", "cli"), saved)
        self.assertEqual(read_object(self.path), saved)
        self.assertFalse(self.session.preferences.exists())
        with self.assertRaises(Problem) as err:
            self.op("preview.save", "cli", limit=60, revision=1, compact=False)
        self.assertEqual(err.exception.code, "local_only")
        with self.assertRaises(Problem) as err:
            self.op("preview.save", limit=60, revision=0, compact=False)
        self.assertEqual(err.exception.code, "stale_preview")
        self.assertEqual(read_object(self.path), saved)
        locations.change("studio", self.path.parents[2] / "下次重启")
        self.op("preview.save", limit=24, revision=1, compact=False)
        self.assertEqual(read_object(self.path)["limit"], 24)
        self.assertEqual(Session(Project.load("skyway")).state()["preview"]["limit"], 0)

    def test_recover_and_validate(self):
        self.path.parent.mkdir(parents=True)
        invalid = b'{"v":1,"limit":'
        self.path.write_bytes(invalid)
        self.assertIn("预览", self.session.state()["notice"])
        self.assertEqual(self.op("preview.get")["limit"], 0)
        for value in (None, -1, False, 1, 4, 30.5, "30", 61, 120, []):
            for op in ("preview.limit", "preview.save"):
                with self.subTest(op=op, value=value), self.assertRaises(Problem) as err:
                    self.op(op, limit=value, compact=False, revision=0)
                self.assertEqual(err.exception.code, "invalid_preview")
        self.assertEqual(self.path.read_bytes(), invalid)
        saved = self.op("preview.save", limit=5, revision=0, compact=False)
        self.assertEqual(read_object(self.path), saved)
        self.assertEqual([p.read_bytes() for p in self.path.parent.glob("preview-*.bak")], [invalid])
        with mock.patch.object(locations, "atomic_json", side_effect=OSError("disk full")), self.assertRaises(OSError):
            self.op("preview.save", limit=0, revision=1, compact=True)
        self.assertEqual(read_object(self.path), saved)

    def run_server(self, limit=None, connect=False):
        # Only skip wall-clock waiting. Exercise the server's own lifecycle decisions.
        now = 1000
        def advance():
            nonlocal now
            now += 1
            if connect and now == 1001:
                self.session.last_browser = now
        with StudioServer(self.session, 0) as server, mock.patch("apps.studio.service.time.monotonic", lambda: now):
            server.handle_request = advance
            server.run(lambda data: self.assertEqual(data["firstPageSeconds"], limit or FIRST_PAGE_SECONDS),
                       SimpleNamespace(no_open=True, serve_seconds=limit, begin=now))
        self.assertTrue(self.session.closed)
        return now - 1000

    def test_missing_first_page(self):
        self.assertEqual(self.run_server(), FIRST_PAGE_SECONDS + 1)

    def test_shorter_explicit_timeout(self):
        self.assertEqual(self.run_server(limit=3), 4)

    def test_connected_timeout_unchanged(self):
        self.assertEqual(self.run_server(connect=True), 242)

    def test_last_sample_is_not_live_after_a_crash(self):
        sample = {"state": "running", "fps": 29.9, "intervalMs": 33.4, "stepsPerSecond": 59.8}
        self.session.metrics = {"preview": sample}
        self.session.last_browser = 100
        with mock.patch("apps.studio.session.time.monotonic", return_value=103):
            self.assertEqual(self.session.state(True)["metrics"]["preview"], sample)
        with mock.patch("apps.studio.session.time.monotonic", return_value=120):
            self.assertEqual(self.session.state(True)["metrics"]["preview"],
                             {"state": "offline", "fps": None, "intervalMs": None, "stepsPerSecond": None})


if __name__ == "__main__":
    unittest.main()
