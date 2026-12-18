"""Exercise NTFS reply sharing with a real exclusive file handle."""
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest

from tests.support.workspace import block_reads
from toolchain.sessions.live import read_reply, wait_for
from toolchain.projects.project import Problem, scratch_dir, write_json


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
