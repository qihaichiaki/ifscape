"""Exercise NTFS reply sharing with a real exclusive file handle."""
from pathlib import Path
import json
import sys
import tempfile
import threading
import time
import unittest
from types import SimpleNamespace

from tests.support.workspace import block_reads
from toolchain.sessions.live import read_reply, request_for, wait_for
from toolchain.projects.project import Problem, scratch_dir, write_json


class DevelopmentSession(unittest.TestCase):
    def request(self, command, **flags):
        options = {"dev": True, "op": [json.dumps(command)], "script": None, "close": False, **flags}
        return request_for(SimpleNamespace(**options), None)

    def test_single_session_control_passes_through_without_becoming_an_input_step(self):
        for command in (
            {"op": "session", "action": "describe"},
            {"op": "session", "action": "describe", "versions": [2, 1]},
            {"op": "session", "action": "status"},
            {"op": "session", "action": "hold", "closePanel": True},
            {"op": "session", "action": "seek", "recording": {"steps": [{"op": "tap", "key": "K"}]}},
            {"op": "session", "action": "observe", "query": {"point": [10, 20]}},
            {"op": "session", "action": "observe", "query": {}, "gameOnly": True},
            {"op": "session", "action": "observe", "query": {"image": False}, "gameOnly": False},
            {"op": "session", "action": "resume", "show": True, "releaseInput": True},
        ):
            with self.subTest(command=command):
                self.assertEqual(self.request(command, close=True), command)

    def test_development_session_refuses_batches_state_edits_and_unrelated_fields(self):
        base = {"op": "session", "action": "status"}
        for versions in (True, 1, [], [True], [0], [2.5], [65536], [1] * 17):
            with self.subTest(versions=versions), self.assertRaises(Problem):
                self.request({**base, "action": "describe", "versions": versions})
        for command in (
            {**base, "show": True},
            {**base, "action": "hold", "closePanel": 1},
            {**base, "action": "observe"},
            {**base, "gameOnly": True},
            {**base, "action": "observe", "query": {}, "gameOnly": 1},
            {**base, "action": "observe", "query": {}, "gameOnly": "true"},
            {**base, "action": "observe", "query": {"point": [10, 20]}, "gameOnly": True},
            {**base, "action": "observe", "gameOnly": True},
            {**base, "action": "seek", "recording": {"steps": [{"op": "quit"}]}},
            {**base, "action": "seek", "recording": {"initial": [], "steps": []}},
        ):
            with self.subTest(command=command), self.assertRaises(Problem):
                self.request(command)
        with self.assertRaises(Problem):
            self.request(base, dev=False)
        with self.assertRaises(Problem):
            self.request(base, op=[json.dumps(base), '{"op":"inspect"}'])


@unittest.skipUnless(sys.platform == "win32", "Windows file sharing")
class LiveTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="reply-", dir=scratch_dir())
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.reply = self.folder / "stopped.json"
        write_json(self.reply, {"sessionActive": False})

    def test_sharing_violation_recovers_without_replaying_command(self):
        with block_reads(self.reply) as unlock:
            with self.assertRaises(PermissionError):
                self.reply.read_bytes()
            free = threading.Timer(0.075, unlock)
            free.start()
            try:
                answer = wait_for(self.folder, self.reply, time.monotonic() + 2, 0)
                self.assertEqual(answer, {"sessionActive": False})
            finally:
                free.join()

    def test_timeout_and_corrupt_data_are_distinct(self):
        with block_reads(self.reply), self.assertRaises(Problem) as failure:
            read_reply(self.reply, time.monotonic() + 0.04)
        self.assertEqual(failure.exception.code, "live_busy")
        self.reply.write_bytes(b"{")
        with self.assertRaises(Problem) as failure:
            read_reply(self.reply, time.monotonic() + 2)
        self.assertEqual(failure.exception.code, "invalid_json")
