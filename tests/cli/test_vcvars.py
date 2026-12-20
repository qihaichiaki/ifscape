"""The reusable tool environment contains only known compiler additions."""

from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from tests.support.workspace import isolated_home
from toolchain.build import toolchain
from toolchain.projects.project import scratch_dir


class ToolEnvironmentTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=scratch_dir(), prefix="tool-environment-")
        self.addCleanup(temp.cleanup)
        base = Path(temp.name)
        self.home = base / "installation"
        isolated_home(self.home)
        context = patch.dict(os.environ, IFSCAPE_HOME=str(self.home))
        context.start()
        self.addCleanup(context.stop)
        os.environ.pop("IFSCAPE_HUB_CONFIG", None)
        self.vs = base / "某版 Visual Studio"
        self.sdk = base / "Windows Kits"
        self.tools = self.vs / "VC/Tools/MSVC/14"
        self.prefix = str(self.tools / "bin/Hostx64/x64")
        self.cache = self.home / ".local/cache/toolchains/vcvars-x64.json"
        self.path = str(base / "local-bin")
        self.payload = "\r\n".join(
            [
                "VSCMD_ARG_TGT_ARCH=x64",
                "WINDOWSSDKDIR=" + str(self.sdk),
                "VSINSTALLDIR=" + str(self.vs),
                "VCTOOLSINSTALLDIR=" + str(self.tools),
                "PATH=" + self.prefix + os.pathsep + self.path,
                "NOT_A_BUILD_SETTING=secret",
            ]
        ).encode("utf-16le")

    def discover(self, *, extra=None):
        env = {"PATH": self.path, **(extra or {})}
        toolchain._vcvars(self.vs, env, self.cache)
        self.assertEqual(env["PATH"], self.prefix + os.pathsep + self.path)
        self.assertNotIn("NOT_A_BUILD_SETTING", env)
        return env

    def test_reuse_and_repair_without_copying_the_callers_path(self):
        with patch.object(toolchain.subprocess, "check_output", return_value=self.payload) as call:
            original = self.discover()
            self.assertEqual(original, self.discover())
            self.assertEqual(call.call_count, 1)
            raw = self.cache.read_text(encoding="utf-8")
            self.assertNotIn("secret", raw)
            self.assertNotIn("local-bin", raw)
            changed = json.loads(raw)
            changed["prefix"] = str(self.home / "other-bin") + os.pathsep
            self.cache.write_text(json.dumps(changed), encoding="utf-8")
            self.assertEqual(self.discover(), original)
            self.assertEqual(call.call_count, 2)
            self.discover(extra={"INCLUDE": "other"})
            self.assertEqual(call.call_count, 3)
            (self.sdk / "Include").mkdir(parents=True)
            self.discover(extra={"INCLUDE": "other"})
            self.assertEqual(call.call_count, 4)
            self.cache.write_bytes(b"{")
            self.discover()
            self.assertEqual(call.call_count, 5)

    def test_two_simultaneous_projects_publish_one_complete_environment(self):
        sync = threading.Barrier(2)

        def prepare(*args, **kwargs):
            sync.wait(timeout=10)
            return self.payload

        with (
            patch.object(toolchain.subprocess, "check_output", side_effect=prepare),
            ThreadPoolExecutor(max_workers=2) as pool,
        ):
            tasks = [pool.submit(self.discover) for _ in range(2)]
            first, second = [future.result(timeout=20) for future in tasks]
        with patch.object(toolchain.subprocess, "check_output", side_effect=AssertionError("lost cache")):
            self.assertEqual(first, second)
            self.assertEqual(first, self.discover())
