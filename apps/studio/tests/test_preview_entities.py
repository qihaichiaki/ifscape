"""The browser may reuse rows, while Studio and all CLI reads retain a complete frame."""

import unittest
from unittest.mock import Mock

from apps.studio.native import NativeHost
from apps.studio.session import Session
from apps.studio.tests.environment import studio_home, template
from toolchain.projects.project import Problem


class EntityFrames(unittest.TestCase):
    def setUp(self):
        studio_home(self)
        s = self.s = Session(template("basic3d"))
        s.client = "browser-a"
        s.native = Mock()
        self.status = {"frame": 0, "ticks": 0, "generation": 1, "scene": s.doc.scene, "paused": True}
        self.rows = {"a": {"id": "a", "visible": False}, "b": {"id": "b", "visible": True}}
        self.first = "1" * 32
        self.second = "2" * 32

    def call(self, **args):
        s = self.s
        return s.request(
            {
                "v": 1,
                "op": "player",
                "session": s.id,
                "copy": s.project.copy_id,
                "args": {"content": s.doc.content, "stamp": s.stamp, **args},
            },
            "ui",
            native_view=True,
        )

    def frame(self, request, frame, rows):
        self.s.native.command.return_value = {
            "session": self.status,
            "entityFrame": frame,
            "final": {"scene": self.s.doc.scene, "frame": 0, "entities": rows},
        }
        return self.call(kind="mount", reference=True, entityBase=request)

    def prime(self):
        first = self.frame("", {"id": self.first, "count": 2}, self.rows)
        self.assertEqual(first["runtimeRef"], self.first)
        self.assertNotIn("entityFrame", first)
        self.assertNotIn("entityPatch", first)

    def test_delta_preserves_previous_immutable_rows_and_recovery_reads_same_frame(self):
        self.prime()
        self.s.doc.edit({"path": "/entities/cube/visible", "value": False}, "cli")
        delta = {"a": {"id": "a", "visible": True}}
        second = self.frame(self.first, {"id": self.second, "count": 2, "base": self.first}, delta)
        self.assertEqual(second["entityPatch"], {"base": self.first, "count": 2})
        self.assertEqual(second["final"]["entities"], delta)
        recover = self.call(kind="snapshot", id=self.second)
        self.assertEqual(recover["final"]["entities"], {**self.rows, **delta})
        self.assertIs(recover["final"]["entities"]["b"], self.rows["b"])
        self.assertFalse(self.rows["a"]["visible"])
        self.assertEqual(self.s.native.command.call_count, 2)
        ref = {"content": self.s.doc.content, "ticks": 0, "playing": False, "id": self.second}
        self.assertEqual(self.s.native_runtime(ref)["entities"], recover["final"]["entities"])
        for old in (self.first, "invalid"):
            with self.assertRaises(Problem) as problem:
                self.call(kind="snapshot", id=old)
            self.assertEqual(problem.exception.code, "stale_frame")
        self.s.resource_epoch += 1
        with self.assertRaises(Problem):
            self.call(kind="snapshot", id=self.second)
        self.frame(self.second, {"id": self.first, "count": 2}, self.rows)
        self.assertEqual(self.s.native.command.call_args.args[0]["entityBase"], "")

    def test_malformed_delta_recovers_without_replaying_a_mount(self):
        valid = {"id": self.second, "count": 2, "base": self.first}
        full = {"frame": 0, "scene": self.s.doc.scene, "entities": self.rows}
        self.s.native.full_snapshot.return_value = full
        for frame, rows in (
            (None, {}),
            ({**valid, "count": True}, {}),
            ({**valid, "base": "expired"}, {}),
            ({**valid, "id": self.first}, {}),
            (valid, {"a": {"id": "b"}}),
            (valid, {"c": {"id": "c"}}),
            ({"id": self.second, "count": 2}, {"a": {"id": "a"}}),
        ):
            self.prime()
            self.s.native.reset_mock()
            response = self.frame(self.first, frame, rows)
            self.s.native.command.assert_called_once()
            self.s.native.full_snapshot.assert_called_once_with(self.status)
            self.assertIs(response["final"], full)
            self.assertNotIn("entityPatch", response)
            self.assertNotEqual(response["runtimeRef"], self.first)

    def test_recovery_rejects_an_advanced_player_and_feature_is_opt_in(self):
        host = Mock(shown=False)
        host.player.supports_preview.return_value = False
        self.assertEqual(NativeHost.entities(host, ""), {})
        host.player.supports_preview.return_value = True
        self.assertEqual(NativeHost.entities(host, None), {})
        self.assertEqual(NativeHost.entities(host, self.first), {"entityBase": self.first})
        host.shown = True
        self.assertEqual(NativeHost.entities(host, self.first), {})
        for update in ({"paused": False}, {"frame": 1}, {"generation": 2}, {"scene": "other"}):
            host.player.request.return_value = {"ok": True, "final": {**self.status, **update}}
            with self.assertRaises(Problem) as problem:
                NativeHost.full_snapshot(host, self.status)
            self.assertEqual(problem.exception.code, "stale_frame")
