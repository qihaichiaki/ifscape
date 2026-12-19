"""Guard discovery, suggested checks, child isolation and failure reporting."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tests import style
from tests.__main__ import evaluate, execute
from tests.catalog import AREAS, STUDIO, Check, bundled_tests, checks, find, plan, select
from tests.style import owned, spans
from tests.support.git import changed, changes, git
from toolchain.projects.project import ROOT, read_object, scratch_dir


class DeveloperChecks(unittest.TestCase):
    def setUp(self):
        self.entries = list(checks(Path("work"), Path("reports"), 2))
        self.catalog = {check.name: check for check in self.entries}
        self.units = {name for name, check in self.catalog.items() if check.unit}

    def test_unique_names_and_runnable_sources(self):
        self.assertEqual(len(self.catalog), len(self.entries))
        for check in self.entries:
            with self.subTest(check=check.name):
                self.assertTrue((ROOT / check.source).is_file())
                self.assertEqual(select(self.catalog, [check.name])[0], {check.name})
        selected, suggested, unmatched = select(self.catalog, files=list(AREAS))
        self.assertFalse(unmatched)
        self.assertLessEqual(selected, self.units)
        self.assertTrue(suggested.isdisjoint(self.units))

    def test_scope_never_silently_runs_builds_and_unmapped_files_expand_coverage(self):
        self.assertEqual(select(self.catalog), (self.units, set(), []))
        paths = ["engine/src/audio/audio.cpp", "toolchain/workspace/locations.py", "templates/platformer/game.json"]
        selected, suggested, unmatched = select(self.catalog, files=paths)
        self.assertFalse(unmatched)
        self.assertLessEqual({"cli.mix_audio", "cli.locations", "cli.projects"}, selected)
        self.assertLessEqual({"core", "replay.platformer"}, suggested)
        if STUDIO:
            self.assertIn("studio.active_paths", selected)
            self.assertLessEqual({"audio_balance", "locations"}, suggested)
            _, layout, _ = select(self.catalog, files=["apps/studio/frontend/docks.js"])
            self.assertLessEqual({"navigation", "locations", "audio_changes"}, layout)
        self.assertLessEqual(selected, self.units)
        selected, suggested, unmatched = select(self.catalog, ["core"], [*paths, "future/source.cpp"])
        self.assertEqual(selected, self.units | {"core"})
        self.assertNotIn("core", suggested)
        self.assertEqual(unmatched, ["future/source.cpp"])

    def test_source_without_studio_keeps_cli_checks_and_omits_studio_suggestions(self):
        with patch("tests.catalog.STUDIO", False):
            catalog = {check.name: check for check in checks(Path("work"), Path("reports"), 2)}
            self.assertFalse(any(check.source.startswith("apps/studio/") for check in catalog.values()))
            for name in ("locations", "studio.active_paths", "audio_balance", "tooling"):
                self.assertNotIn(name, catalog)
                with self.assertRaisesRegex(ValueError, "Studio"):
                    select(catalog, [name])
            selected, suggested, unmatched = select(catalog, files=list(AREAS))
            self.assertFalse(unmatched)
            self.assertIn("cli.locations", selected)
            self.assertIn("core", suggested)
            self.assertNotIn("music_fades", suggested)

    def test_tooling_runs_cli_once_in_joint_plans_and_in_full_when_alone(self):
        catalog = {**self.catalog, "tooling": Check("tooling", "tests/integration/tooling.py", "python+art")}
        cli = {name for name in self.units if name.startswith("cli.")}
        for selected in (set(catalog), {"cli.locations", "tooling"}):
            tasks = list(plan(catalog, selected))
            names = [task.name for task in tasks]
            self.assertEqual(len(names), len(set(names)))
            self.assertEqual(set(names), selected | cli)
            for task in tasks:
                if task.name in cli:
                    self.assertIn("--require-all", task.args)
                elif task.name == "tooling":
                    self.assertIn("--art-only", task.args)
        self.assertEqual(list(plan(catalog, {"tooling"})), [catalog["tooling"]])
        self.assertEqual(list(plan(catalog, {"cli.locations"})), [catalog["cli.locations"]])

    def test_tooling_rejects_a_skipped_cli_case_even_in_a_passing_module(self):
        with tempfile.TemporaryDirectory(dir=scratch_dir()) as temp:
            root = Path(temp)
            (root / "sample.py").write_text(
                "import unittest\n"
                "class Sample(unittest.TestCase):\n"
                "    def test_ran(self): pass\n"
                "    @unittest.skip('fixture')\n"
                "    def test_skipped(self): pass\n",
                encoding="utf-8",
            )
            for strict in (False, True):
                command = [sys.executable, "-B", "-S", "-m", "tests.support.unit", "sample", "receipt.json"]
                if strict:
                    command.append("--require-all")
                result = subprocess.run(
                    command, cwd=root, env=dict(os.environ, PYTHONPATH=str(ROOT)), capture_output=True, timeout=30
                )
                self.assertEqual(result.returncode, int(strict), result.stderr)
                receipt = read_object(root / "receipt.json")
                self.assertEqual(receipt["tests"], 2)
                self.assertEqual(receipt["skipped"][0]["reason"], "fixture")
                if strict:
                    self.assertIn(b"Tooling requires", result.stderr)

    def command(self, *args, status=0):
        result = subprocess.run(
            [sys.executable, "-B", "-S", "-m", "tests", "--json", *args],
            cwd=ROOT,
            capture_output=True,
            encoding="utf-8",
            timeout=30,
        )
        self.assertEqual(result.returncode, status, result.stderr or result.stdout)
        self.assertEqual(len(result.stdout.splitlines()), 1)
        return json.loads(result.stdout)

    def test_list_and_find_need_no_site_packages_or_build(self):
        plan = self.command("--list", "--for", "engine/src/audio/audio.cpp")
        self.assertIn("core", plan["suggested"])
        self.assertEqual("music_fades" in plan["suggested"], STUDIO)
        self.assertTrue(all(check["needs"] == "python" for check in plan["checks"]))
        self.assertNotIn("report", plan)
        hits = self.command("--find", "SWITCHING_LIBRARIES")["matches"]
        self.assertTrue(any("cli.locations" in hit["checks"] and hit["cases"] for hit in hits))
        hits = {hit["source"]: hit["checks"] for hit in self.command("--find", "motion/tests/")["matches"]}
        self.assertEqual(hits["tests/fixtures/motion/tests/move.json"], ["replay.motion"])
        self.assertFalse(self.command("no-such-task", status=2)["ok"])
        self.assertFalse(self.command("--jobs", "0", status=2)["ok"])

    def test_find_locates_assertions_in_native_python_and_replay_sources(self):
        hits = {hit["source"]: hit for hit in self.command("--find", "jump")["matches"]}
        self.assertIn("platformTests", hits["engine/tests/core_tests.cpp"]["cases"])
        self.assertIn("ClipTests.test_fail_before_render", hits["tests/cli/test_replay_preview.py"]["cases"])
        self.assertEqual(hits["templates/platformer/tests/last.json"]["checks"], ["replay.platformer"])
        for source, row in hits.items():
            if row["line"]:
                content = (ROOT / source).read_text(encoding="utf-8-sig").splitlines()
                self.assertIn("jump", content[row["line"] - 1].casefold())

    def test_replay_checks_cover_bundled_suites_without_scanning_personal_games(self):
        names = {name for name in self.catalog if name.startswith("replay.")}
        self.assertLessEqual({"replay.motion", "replay.lua", "replay.basic3d", "replay.runtime"}, names)
        for name in names:
            project = Path(self.catalog[name].args[0])
            self.assertIn(project.parent.as_posix(), {"examples", "templates", "tests/fixtures"})
            self.assertEqual(name, "replay." + project.name)
        plan = self.command("--list", "--for", "templates/basic3d/tests/initial.json")
        self.assertIn("replay.basic3d", plan["suggested"])

    def test_replay_lookup_distinguishes_manual_files_from_automatic_cases(self):
        with tempfile.TemporaryDirectory(dir=scratch_dir()) as tmp:
            root = Path(tmp)
            for name in ("tests/play.json", "tests/visual/album.json", "tests/stress.py"):
                path = root / "templates/2d" / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b"{}")
            with patch("tests.catalog.ROOT", root):
                hits = {hit["source"]: hit["checks"] for hit in find({}, "2d/tests/")}
            self.assertEqual(hits["templates/2d/tests/play.json"], ["replay.2d"])
            self.assertEqual(hits["templates/2d/tests/visual/album.json"], [])
            self.assertEqual(hits["templates/2d/tests/stress.py"], [])

    def test_duplicate_replay_id_names_both_projects_before_selection(self):
        aliases = {"examples/probe": "replay.probe", "templates/probe": "replay.probe"}
        with patch.dict("tests.catalog.REPLAYS", aliases):
            with self.assertRaisesRegex(ValueError, "replay.probe.*examples/probe.*templates/probe"):
                list(checks(Path("work"), Path("reports"), 2))

    @unittest.skipUnless(os.name == "nt", "Windows path spelling")
    def test_path_selection_retains_case_but_matches_windows_files(self):
        for path in (
            "apps/studio/frontend/shortcuts.js",
            "templates/platformer/tests/last.json",
            "tests/cli/test_hub.py",
        ):
            with self.subTest(path=path):
                self.assertEqual(select(self.catalog, files=[path.upper()]), select(self.catalog, files=[path]))

    @unittest.skipUnless(os.name == "nt", "Windows directory junctions")
    def test_discovery_ignores_linked_games_and_tests(self):
        import _winapi

        with tempfile.TemporaryDirectory(dir=scratch_dir()) as temp:
            root = Path(temp)
            game = root / "games/private"
            (game / "tests").mkdir(parents=True)
            (game / "game.json").write_bytes(b"{}")
            (game / "tests/private.json").write_bytes(b"{}")
            (game / "tests/test_private.py").write_bytes(b'"""Private specimen"""')
            sample = root / "examples/sample/tests"
            sample.mkdir(parents=True)
            scan = os.scandir

            def checked_scan(path):
                self.assertFalse(Path(path).resolve().is_relative_to(game), path)
                return scan(path)

            with patch("tests.catalog.ROOT", root):
                for link in ("examples/alias", "templates/copy/tests", "tests/linked", "examples/sample/tests/nested"):
                    path = root / link
                    path.parent.mkdir(parents=True, exist_ok=True)
                    _winapi.CreateJunction(str(game if link == "examples/alias" else game / "tests"), str(path))
                with patch("os.scandir", checked_scan):
                    self.assertEqual(list(bundled_tests()), [sample])
                    self.assertFalse(list(find({}, "private")))
                    self.assertFalse(any(item.unit for item in checks(root, root, 1)))

    def test_child_ignores_personal_settings_and_reports_empty_or_broken_tests(self):
        with tempfile.TemporaryDirectory(dir=scratch_dir()) as folder:
            work, reports = Path(folder) / "run", Path(folder) / "report"
            tasks = [
                Check("empty", "tests/__init__.py"),
                Check("absent", "tests/absent.py"),
                Check("paths", "ifscape.py", "cli", ("paths", "get", "games", "--json")),
            ]
            with patch.dict(os.environ, IFSCAPE_HUB_CONFIG=str(work / "missing.json"), IFSCAPE_HOME="invalid"):
                empty, broken, success = execute(tasks, work, reports, quiet=True)
            self.assertFalse(empty["ok"])
            self.assertEqual(empty["tests"], 0)
            self.assertFalse(broken["ok"])
            self.assertTrue(broken["failed"] and broken["error"])
            self.assertTrue(success["ok"], success)
            self.assertEqual(Path(read_object(Path(success["log"]))["paths"]["games"]["path"]), work / "home/games")
            with self.assertRaises(FileExistsError):
                execute(tasks, work, reports, quiet=True)

    def test_cleanup_problem_retains_a_readable_report(self):
        with tempfile.TemporaryDirectory(dir=scratch_dir()) as temp:
            args = SimpleNamespace(
                changed=None, find=None, checks=["cli.timing"], files=[], list=False, json=True, jobs=1, keep=False
            )
            with patch("tests.__main__.LOCAL", Path(temp)), patch("shutil.rmtree", side_effect=PermissionError("busy")):
                result = evaluate(args)
            self.assertTrue(result["ok"], result)
            self.assertTrue(Path(result["work"]).is_dir())
            self.assertIn("busy", result["cleanupError"])
            self.assertEqual(read_object(Path(result["report"])), result)

    def test_style_scope_and_ranges_exclude_generated_and_deleted_lines(self):
        for path in ("toolchain/build/build.py", "engine/src/core/time.cpp", "CMakeLists.txt", "ifscape.py"):
            self.assertTrue(owned(Path(path)))
        for path in ("games/a.py", "dist/a.py", "third_party/a.cpp", "apps/.local/a.py", "tests/feedback/a.py"):
            self.assertFalse(owned(Path(path)))
        patch_text = "@@ -2 +2 @@\n-old\n+new\n@@ -5,3 +5,0 @@\n@@ -10 +7,2 @@ method"
        self.assertEqual(spans(patch_text), [(2, 2), (7, 8)])
        self.assertEqual(spans("@@ -1 +0,0 @@\n-gone"), [])
        self.assertEqual(spans("diff --git a/a b/a\nnew file mode 100644\n"), [None])
        self.assertEqual(spans(""), [None])


@unittest.skipUnless(shutil.which("git"), "Git is optional in a source archive")
class GitChanges(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=scratch_dir())
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
        isolated = patch.dict(os.environ, env, clear=True)
        isolated.start()
        self.addCleanup(isolated.stop)
        self.repo("init", "-q")
        self.repo("config", "core.hooksPath", ".git/no-hooks")
        self.name = "toolchain/workspace/scope_case.py"
        self.file = self.root / self.name
        self.file.parent.mkdir(parents=True)
        self.file.write_bytes(b"value = 0\n")
        for name in ("old", "modified", "staged", "unchanged"):
            (self.root / name).write_bytes(b"original")
        self.repo("add", ".")
        self.repo("-c", "user.name=Test", "-c", "user.email=test@example.invalid", "commit", "-qm", "fixture")

    def repo(self, *args):
        return git(*args, root=self.root)

    def test_git_diff_includes_both_sides_of_moves_and_new_files(self):
        root = self.root
        (root / "old").rename(root / "new")
        (root / "staged").write_bytes(b"second")
        self.repo("add", "-A")
        (root / "modified").write_bytes(b"third")
        (root / "新 文件").write_bytes(b"added")
        self.assertEqual(changed("HEAD", root=root), ["modified", "new", "old", "staged", "新 文件"])

    def test_partially_staged_file_selects_checks_but_worktree_success_is_incomplete(self):
        self.file.write_bytes(b"value=  1\n")
        self.repo("add", "--", self.name)
        self.file.write_bytes(b"value = 0\n")
        (self.root / "README.md").write_bytes(b"edited")
        scope = changes("HEAD", root=self.root)
        self.assertEqual(scope.files, ["README.md", self.name])
        self.assertEqual(scope.split, [self.name])
        args = SimpleNamespace(
            changed="HEAD", find=None, checks=[], files=None, list=True, json=True, jobs=1, keep=True
        )
        with (
            patch("tests.__main__.changes", return_value=scope),
            patch("tests.__main__.revision", return_value=self.repo("rev-parse", "HEAD").strip()),
            patch("tests.__main__.LOCAL", self.root),
        ):
            plan = evaluate(args)
            self.assertIn("cli.locations", {c["id"] for c in plan["checks"]})
            self.assertEqual(plan["unverifiedStaged"], [self.name])
            args.list = False
            with patch("tests.__main__.execute", return_value=[dict(ok=True, tests=1, seconds=0)]):
                result = evaluate(args)
        self.assertTrue(result["checksPassed"])
        self.assertEqual(result["testTarget"], "worktree")
        self.assertFalse(result["ok"])
        self.assertEqual(read_object(Path(result["report"]))["unverifiedStaged"], [self.name])

    def test_style_reads_staged_bytes_without_touching_index_or_restored_file(self):
        staged = b"value=  1\n"
        self.file.write_bytes(staged)
        self.repo("add", "--", self.name)
        self.file.write_bytes(b"value = 0\n")
        index = self.root / ".git/index"
        original = index.read_bytes()
        with (
            patch.object(style, "ROOT", self.root),
            patch.object(style, "formatter", return_value="ruff"),
            patch.object(style, "subprocess") as runner,
            patch.object(sys, "argv", ["style"]),
        ):
            runner.run.return_value.returncode = 0
            self.assertEqual(style.main(), 0)
            calls = [c for c in runner.run.call_args_list if c.args[0][0] == "ruff"]
            self.assertEqual([c.args[0][1] for c in calls], ["format", "check"])
            self.assertTrue(all(c.kwargs["input"] == staged for c in calls))
            sys.argv.append("--fix")
            with self.assertRaisesRegex(ValueError, "Staged"):
                style.main()
        self.assertEqual(index.read_bytes(), original)
        self.assertEqual(self.file.read_bytes(), b"value = 0\n")

    def test_staged_deletion_recreated_on_disk_and_staged_addition_removed_on_disk(self):
        self.repo("rm", "--cached", "--", self.name)
        new = self.file.with_name("新 文件.py")
        new.write_bytes(b"value=  1\n")
        self.repo("add", "--", str(new))
        new.unlink()
        scope = changes("HEAD", root=self.root)
        self.assertEqual(scope.split, sorted([self.name, new.relative_to(self.root).as_posix()]))
        self.assertEqual(scope.files, scope.split)

    def test_older_base_keeps_current_staging_without_mislabeling_unstaged_changes(self):
        self.file.write_bytes(b"value = 1\n")
        self.repo("add", "--", self.name)
        self.repo("-c", "user.name=Test", "-c", "user.email=test@example.invalid", "commit", "-qm", "next")
        self.file.write_bytes(b"value = 0\n")
        edits = changes("HEAD~1", root=self.root)
        self.assertEqual(edits.files, [self.name])
        self.assertFalse(edits.staged or edits.split)
        self.repo("add", "--", self.name)
        staged = changes("HEAD~1", root=self.root)
        self.assertEqual(staged.files, [self.name])
        self.assertEqual(staged.staged, {self.name})
        self.assertFalse(staged.split)
