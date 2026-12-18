"""Exercise NTFS reply sharing with a real exclusive file handle."""
import ctypes
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest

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
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.CreateFileW.argtypes = [ctypes.c_wchar_p, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_void_p,
                                       ctypes.c_ulong, ctypes.c_ulong, ctypes.c_void_p]
        kernel.CreateFileW.restype = ctypes.c_void_p
        handle = kernel.CreateFileW(str(self.reply), 0x80000000, 0, None, 3, 0, None)
        self.assertNotIn(handle, [None, ctypes.c_void_p(-1).value])
        self.handle = handle

    def unlock(self):
        if self.handle:
            ctypes.WinDLL("kernel32").CloseHandle(ctypes.c_void_p(self.handle))
            self.handle = None

    def tearDown(self):
        self.unlock()

    def test_sharing_violation_recovers_without_replaying_command(self):
        with self.assertRaises(PermissionError):
            self.reply.read_bytes()
        free = threading.Timer(.075, self.unlock)
        free.start()
        try:
            answer = wait_for(self.folder, self.reply, time.monotonic() + 2, 0)
            self.assertEqual(answer, {"sessionActive": False})
        finally:
            free.join()

    def test_timeout_and_corrupt_data_are_distinct(self):
        with self.assertRaises(Problem) as failure:
            read_reply(self.reply, time.monotonic() + .04)
        self.assertEqual(failure.exception.code, "live_busy")
        self.unlock()
        self.reply.write_bytes(b"{")
        with self.assertRaises(Problem) as failure:
            read_reply(self.reply, time.monotonic() + 2)
        self.assertEqual(failure.exception.code, "invalid_json")
