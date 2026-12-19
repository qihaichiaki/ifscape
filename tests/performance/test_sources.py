"""Check benchmark input selection and Ninja logs without building a player."""

from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from tests.performance import iteration, sdk_shared
from tests.performance.sources import select_inputs
from toolchain.projects.project import ROOT, scratch_dir


class SourceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=scratch_dir(), prefix="inputs-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def write(self, name, data="fixture"):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(data, encoding="utf-8")

    def test_workspace_needs_no_git_and_keeps_only_build_inputs(self):
        files = {
            "ifscape.py",
            "CMakeLists.txt",
            "engine/Player.cmake",
            "third_party/lib.h",
            "apps/cli/app.py",
            "toolchain/build/build.py",
            "scripts/bootstrap.py",
            "licenses/README.md",
            "templates/2d/game.json",
        }
        for name in files | {
            "apps/__pycache__/a.pyc",
            "templates/2d/feedback/record.json",
            ".local/tools/compiler",
            "userdata/saves/game.json",
            "games/custom/game.json",
        }:
            self.write(name)
        with patch.object(iteration, "ROOT", self.root):
            source, info = iteration.save_inputs(None, self.root / "work")
            self.assertEqual(info["ref"], "workspace")
            self.assertEqual({p.relative_to(source).as_posix() for p in source.rglob("*") if p.is_file()}, files)
            with self.assertRaisesRegex(ValueError, "checkout"):
                iteration.save_inputs("HEAD", self.root / "other")

    @unittest.skipUnless((ROOT / ".git").exists(), "Requires the source checkout")
    def test_archive_paths_exist_in_the_measured_revision(self):
        for sdk in (False, True):
            revision, paths = select_inputs(ROOT, "HEAD", sdk=sdk)
            self.assertRegex(revision, r"^[0-9a-f]{40}$")
            actual = subprocess.check_output(["git", "ls-tree", "--name-only", "-z", revision, "--", *paths], cwd=ROOT)
            self.assertEqual(set(paths), set(actual.decode().rstrip("\0").split("\0")))
            self.assertTrue({"apps", "toolchain", "scripts", "licenses"}.issubset(paths))
            self.assertIn("tests/fixtures/probe.html" if sdk else "templates/2d", paths)
            self.assertTrue({"games", ".local", "reports", "userdata"}.isdisjoint(paths))

    def test_explicit_comparison_can_recognize_earlier_trees_without_local_history(self):
        earlier = "tools\0cmake\0LICENSES\0templates/2d\0templates/3d\0templates/basic2d\0"
        with (
            patch("tests.performance.sources.revision", return_value="a" * 40),
            patch("tests.performance.sources.git", return_value=earlier),
        ):
            for sdk in (False, True):
                _, paths = select_inputs(self.root, "comparison", sdk=sdk)
                self.assertTrue({"tools", "cmake", "LICENSES"}.issubset(paths))
                self.assertIn("tests/probe.html" if sdk else "templates/2d", paths)
                self.assertTrue({"apps", "toolchain", "scripts", "licenses"}.isdisjoint(paths))

    def test_daily_build_includes_shared_objects_in_both_layouts(self):
        for path in ("build", ".local/build"):
            with self.subTest(path=path):
                build = self.root / path / "sample/windows"
                self.write(build / ".ninja_log", "1\t2\t3\tgame.obj\thash\n")
                self.write(self.root / path / ".engine/windows/.ninja_log", "1\t2\t4\tcore.obj\thash\n")
                self.assertEqual(iteration.build_outputs(build, False), {"game.obj": "3"})
                self.assertEqual(iteration.build_outputs(build, True), {"game.obj": "3", "sdk/core.obj": "4"})

    def test_measurement_rejects_missing_and_incomplete_logs(self):
        build = self.root / "build/sample/windows"
        with self.assertRaisesRegex(AssertionError, "ninja_log"):
            iteration.build_outputs(build, False)
        self.write(build / ".ninja_log", "1\t2\t3\tgame.o\thash\n")
        with self.assertRaisesRegex(AssertionError, "engine.*ninja_log"):
            iteration.build_outputs(build, True)
        for data in ("", "# ninja log v5\n", "1\t2\t3\tgame.js\thash\n", "1\t2\t3\tgame.o\thash\npartial"):
            with self.subTest(data=data):
                self.write(build / ".ninja_log", data)
                with self.assertRaisesRegex(AssertionError, "ninja_log"):
                    iteration.build_outputs(build, False)

    def test_sdk_requires_both_templates_before_copying_dependencies(self):
        earlier = "tools\0cmake\0LICENSES\0templates/3d\0"
        with (
            patch("tests.performance.sources.revision", return_value="a" * 40),
            patch("tests.performance.sources.git", return_value=earlier),
        ):
            with self.assertRaisesRegex(ValueError, "templates/basic2d"):
                select_inputs(self.root, "earlier", sdk=True)

    def test_bundled_control_uses_the_extracted_cli_tools_directory(self):
        for name, tools in (("tools", ".tools"), ("toolchain", ".local/tools")):
            base = self.root / name / "C"
            (base / name).mkdir(parents=True)
            sdk, cache = sdk_shared.layout(base)
            self.assertEqual(sdk.parent, base / tools)
            self.assertTrue(cache.is_relative_to(sdk))
