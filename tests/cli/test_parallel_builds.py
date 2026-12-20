"""Pin one engine build while different projects compile and link against it."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from threading import Event
import unittest
from unittest.mock import patch

from toolchain.build import build, identity, locks
from toolchain.projects.project import Problem, ROOT, scratch_dir


class ParallelBuilds(unittest.TestCase):
    def setUp(self):
        temp = self.enterContext(tempfile.TemporaryDirectory(dir=scratch_dir()))
        self.root = Path(temp).resolve()
        self.enterContext(patch.object(locks.locations, "home", return_value=self.root))
        self.engine = self.root / "shared"
        self.inputs = {"CMakeLists.txt": "revision A"}
        self.compile = self.enterContext(patch.object(build, "compile_targets", side_effect=self.compiler))
        self.enterContext(patch.object(identity, "engine_inputs", side_effect=lambda root: self.inputs.copy()))
        self.enterContext(patch.object(build, "cmake_plan", side_effect=lambda *args: (None, None, args[-1])))

    def compiler(self, directory, platform, options, jobs, prepared, *_):
        for name in ("IfscapeTargets.cmake", "build.ninja"):
            (directory / name).touch()
        (directory / "CMakeCache.txt").write_text(f"CMAKE_HOME_DIRECTORY:INTERNAL={ROOT}", encoding="utf-8")
        (directory / ".ifscape-config").write_text(prepared, encoding="ascii")
        return dict(ms=1, configured=True, compiled=1, libraries=["engine.lib"], links=[], objects=["unit.obj"])

    def access(self, project, compiler="tool A"):
        inputs = {**self.inputs, "project/src/game.cpp": project}
        return build._shared_engine(self.engine, "windows", 1, compiler, None, True, False, inputs)

    def second(self, compiler="tool A"):
        with self.access("other", compiler) as result:
            return result

    @contextmanager
    def waiting(self, count=1):
        # Signal actual OS contention. No assumptions about thread scheduling.
        original = locks._try_lock
        event = Event()

        def observe(stream, shared):
            nonlocal count
            acquired = original(stream, shared)
            if not acquired:
                count -= 1
                if count == 0:
                    event.set()
            return acquired

        with patch.object(locks, "_try_lock", side_effect=observe):
            yield event

    def test_same_engine_can_link_concurrently_but_same_project_cannot(self):
        with ThreadPoolExecutor(1) as pool, self.access("first") as result:
            self.assertFalse(result["reused"])
            other = pool.submit(self.second).result(timeout=5)
            self.assertTrue(other["reused"])
            self.assertEqual((other["waitMs"], other["compiled"], self.compile.call_count), (0, 0, 1))
            project = self.root / "project"
            with locks.build_lock(project):
                with self.assertRaises(locks.BuildBusy), locks.build_lock(project):
                    self.fail("Same game output entered twice")

    def test_new_compiler_or_sources_wait_for_old_linkers(self):
        for change in ("compiler", "source"):
            with self.subTest(change=change), ThreadPoolExecutor(1) as pool:
                with self.access("first"), self.waiting(2) as blocked:
                    if change == "source":
                        self.inputs["CMakeLists.txt"] = "revision B"
                    future = pool.submit(self.second, "tool B" if change == "compiler" else "tool A")
                    self.assertTrue(blocked.wait(5))
                    self.assertFalse(future.done())
                result = future.result(timeout=5)
                self.assertFalse(result["reused"])
                self.assertGreater(result["waitMs"], 0)

    def test_inputs_changed_while_queued_cannot_start_the_compiler(self):
        with ThreadPoolExecutor(1) as pool:
            with locks.build_lock(self.engine), self.waiting() as blocked:
                future = pool.submit(self.second)
                self.assertTrue(blocked.wait(5))
                self.inputs["CMakeLists.txt"] = "revision B"
            with self.assertRaises(Problem) as error:
                future.result(timeout=5)
            self.assertEqual(error.exception.code, "stale_build")
            self.compile.assert_not_called()
        self.assertFalse(self.second()["reused"])

    def test_failed_or_changed_engine_never_publishes_a_reader(self):
        def edit(*args):
            self.inputs["CMakeLists.txt"] = "revision B"
            return self.compiler(*args)

        self.compile.side_effect = edit
        with self.assertRaises(Problem) as error:
            self.second()
        self.assertEqual(error.exception.code, "stale_build")
        self.assertTrue((self.engine / ".ifscape-compiling").exists())
        self.compile.side_effect = subprocess.CalledProcessError(1, ["ninja"])
        with self.assertRaises(subprocess.CalledProcessError):
            self.second()
        self.compile.side_effect = self.compiler
        self.assertFalse(self.second()["reused"])
        self.assertFalse((self.engine / ".ifscape-compiling").exists())

    def test_process_exit_releases_admission_and_reader_locks(self):
        code = (
            "import sys, os\nfrom pathlib import Path\nfrom toolchain.build.locks import build_lock\n"
            "root = Path(sys.argv[1])\n"
            "with build_lock(root), build_lock(root / '.ifscape-linkers', shared=True):\n"
            "    os._exit(7)\n"
        )
        env = dict(os.environ, IFSCAPE_HOME=str(self.root))
        result = subprocess.run([sys.executable, "-B", "-c", code, self.engine], cwd=ROOT, env=env, timeout=10)
        self.assertEqual(result.returncode, 7)
        with locks.build_lock(self.engine), locks.build_lock(self.engine / ".ifscape-linkers"):
            pass
