"""Preview controls are local preferences. A missing first page must not leak the server."""
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from apps.studio.session import Session
from apps.studio.native import NativeHost
from apps.studio.hosts import WindowsProcess
from apps.studio.service import FIRST_PAGE_SECONDS, StudioServer
from apps.studio.tests.environment import studio_home, template
from toolchain.workspace import locations
from toolchain.projects.project import Problem, read_object


class Preview(unittest.TestCase):
    def setUp(self):
        home = studio_home(self)
        self.session = Session(template("2d"))
        self.path = home / "userdata/studio/preview.json"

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
        self.assertEqual(Session(template("3d")).state()["preview"], saved)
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
        self.assertEqual(Session(template("2d")).state()["preview"]["limit"], 0)

    def test_recover_and_validate(self):
        self.path.parent.mkdir(parents=True)
        invalid = b'{"v":1,"limit":'
        self.path.write_bytes(invalid)
        self.assertIn("预览", self.session.state()["notice"])
        self.assertEqual(self.op("preview.get")["limit"], 0)
        for value in (None, -1, False, 1, 4, 30.5, "30", 61, 120, []):
            for op in ("preview.limit", "preview.save"):
                with self.subTest(op=op, value=value):
                    with self.assertRaises(Problem) as err:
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

    def test_native_reference_publishes_only_the_acknowledged_inspection(self):
        s = self.session
        s.client = "browser-a"
        s.native = mock.Mock()
        frame = {"scene": s.doc.scene, "frame": 17, "entities": {"avatar": {"id": "avatar"}}}
        s.native.command.return_value = {"session": {"ticks": 21}, "final": frame}
        args = {"kind": "hold", "content": s.doc.content, "stamp": s.stamp}
        self.assertNotIn("runtimeRef", self.op("player", **args))
        key = self.op("player", **args, reference=True)["runtimeRef"]
        ref = {"id": key, "ticks": 21, "playing": False, "content": s.doc.content}
        common = {"copy": s.project.copy_id, "clientId": s.client, "epoch": s.scene_epoch, "revision": s.revision}
        self.assertFalse(s.runtime)
        s.sync({**common, "sample": 1, "runtimeRef": ref})
        self.assertEqual(s.runtime, {**frame, "content": s.doc.content, "ticks": 21, "playing": False})
        self.assertIs(s.runtime["entities"], frame["entities"])
        s.sync({**common, "sample": 3, "runtimeRef": {**ref, "playing": True}})
        s.sync({**common, "sample": 2, "runtimeRef": ref})
        self.assertTrue(s.runtime["playing"])
        for change in ({"id": "missing"}, {"ticks": 22}, {"playing": 1}, {"content": "other"}):
            retry = s.sync({**common, "sample": 4, "runtimeRef": {**ref, **change}})
            self.assertEqual(retry, {"resendRuntime": True})
        self.assertEqual(s.last_sample, 3)
        s.native.command.return_value = {"session": {"ticks": 22}, "final": {**frame, "frame": 18}}
        latest = self.op("player", **args, reference=True)["runtimeRef"]
        self.assertNotEqual(latest, key)
        s.args = SimpleNamespace()
        serial = s.send_command("step", {"frames": 1})["pending"]
        packet = {**common, "sample": 4, "done": [{"id": serial, "ok": True}]}
        self.assertEqual(s.sync({**packet, "runtimeRef": ref}), {"resendRuntime": True})
        self.assertFalse(s.requests[serial][1].is_set())
        s.sync({**packet, "runtime": {**s.runtime, "playing": False}})
        self.assertTrue(s.requests[serial][1].is_set())
        self.assertEqual(s.runtime["frame"], 17)
        self.assertFalse(s.runtime["playing"])
        self.assertEqual(s.last_sample, 4)

    def test_native_reference_does_not_cross_browser_scene_or_resource_boundaries(self):
        s = self.session
        s.client = "browser-a"
        s.native = mock.Mock()
        s.native.command.return_value = {"session": {"ticks": 0}, "final": {"scene": s.doc.scene, "frame": 0}}
        key = self.op("player", kind="mount", reference=True, content=s.doc.content, stamp=s.stamp)["runtimeRef"]
        ref = {"id": key, "ticks": 0, "playing": False, "content": s.doc.content}
        for attr, other in (
            ("scene_epoch", s.scene_epoch + 1),
            ("resource_epoch", s.resource_epoch + 1),
            ("stamp", "external edit"),
            ("client", "browser-b"),
        ):
            with mock.patch.object(s, attr, other):
                result = s.sync({"copy": s.project.copy_id, "clientId": s.client, "sample": 1, "runtimeRef": ref})
                self.assertEqual(result, {"resendRuntime": True}, attr)
        self.assertFalse(s.runtime)
        s.release_resources()
        self.assertIsNone(s.native_sample)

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


class Remount(unittest.TestCase):
    def setUp(self):
        home = studio_home(self)
        project = SimpleNamespace(game={"scene": "scene.json"})
        self.preview = {"game.json": b"new game", "scene.json": b"new scene"}
        doc = SimpleNamespace(content="new", scene="scene.json", preview=lambda: self.preview)
        session = SimpleNamespace(doc=doc, project=project, editor_arrival={}, versions={"resources": {}})
        host = self.host = NativeHost(session, WindowsProcess)
        host.prepare = mock.Mock()
        host.data = home
        host.content = "old"
        host.player = self.player = mock.Mock(pid=10)
        host.launch = mock.Mock(return_value=mock.Mock(pid=11))
        host.hold = mock.Mock(return_value={"pid": 11})
        host.held = True
        self.before = {"game.json": b"old game", "scene.json": b"old scene", "engine/playtest.json": b"stamp"}
        (home / "engine").mkdir()
        for name, raw in self.before.items():
            (home / name).write_bytes(raw)

    def test_partial_staging_failure_restores_private_files(self):
        with mock.patch("apps.studio.native.write_json", side_effect=OSError("full")), self.assertRaises(OSError):
            self.host.command({"kind": "mount"})
        self.player.session.assert_not_called()
        self.player.close.assert_not_called()
        self.assertEqual(self.host.content, "old")
        for name, raw in self.before.items():
            self.assertEqual((self.host.data / name).read_bytes(), raw)

    def test_unknown_protocol_starts_a_fresh_player(self):
        self.player.session.return_value = {"ok": False, "errors": ["unknown session action"]}
        self.assertEqual(self.host.command({"kind": "mount"})["pid"], 11)
        self.player.close.assert_called_once()
        self.assertEqual(self.host.content, "new")
        self.assertEqual((self.host.data / "scene.json").read_bytes(), b"new scene")

    def test_ambiguous_timeout_retires_the_old_player(self):
        self.player.session.side_effect = Problem("live_timeout", "timeout")
        self.player.close.side_effect = Problem("stopped", "stopped")
        self.assertEqual(self.host.command({"kind": "mount"})["pid"], 11)
        self.player.close.assert_called_once()
        self.assertEqual((self.host.data / "game.json").read_bytes(), b"new game")

    def test_previously_shown_window_cannot_reuse_a_preview(self):
        self.host.shown = True
        self.assertEqual(self.host.command({"kind": "mount"})["pid"], 11)
        self.player.session.assert_not_called()
        self.player.close.assert_called_once()
        self.assertFalse(self.host.shown)

    def test_resuming_hidden_play_invalidates_the_last_hold(self):
        self.host.s.doc.content = self.host.content
        self.host.s.args = SimpleNamespace(hidden=True)
        self.player.session.return_value = {"ok": True}
        self.host.command({"kind": "play"})
        self.assertFalse(self.host.can_remount(self.host.s, None))


if __name__ == "__main__":
    unittest.main()
