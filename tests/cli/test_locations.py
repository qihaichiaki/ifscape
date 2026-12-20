"""Exercise isolated machine settings, immutable history and output ownership."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from toolchain.workspace import locations as paths
from toolchain.inspection import feedback
from toolchain.build.identity import identify
from toolchain.paths import DEPENDENCIES, TOOLS
from toolchain.projects.project import ROOT, Project, Problem, scratch_dir, write_json
from tests.support.cli import cli
from tests.support.feedback import example
from tests.support.workspace import block_reads, isolated_home, path_settings


class Locations(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="paths-", dir=scratch_dir())
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.home = self.root / "若境 home"
        self.initial = isolated_home(self.home)
        env = patch.dict(os.environ, IFSCAPE_HOME=str(self.home), TMPDIR=str(self.root / "tmp"))
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("IFSCAPE_HUB_CONFIG", None)
        self.folder = self.root / "工作 副本"
        self.folder.mkdir()

    @unittest.skipUnless(os.name == "nt", "Windows temporary file retry behaviour")
    def test_denied_scratch_directory_reports_once(self):
        folder = scratch_dir()
        with patch.object(os, "open", side_effect=PermissionError("blocked by file permissions")) as attempt:
            self.assertEqual(paths._probe(folder)[2], "write_error")
            self.assertEqual(attempt.call_count, 1)
            with self.assertRaises(Problem) as denied:
                scratch_dir()
            self.assertEqual(denied.exception.code, "scratch_directory")
            self.assertEqual(denied.exception.details["path"], str(folder))
            self.assertEqual(attempt.call_count, 2)
        self.assertFalse(list(folder.glob(".ifscape-probe-*")))

    def cli(self, *args, ok=True):
        return cli(*args, cwd=self.folder, expected=0 if ok else 1, timeout=20)

    def test_isolated_home_never_replaces_existing_settings(self):
        self.assertEqual(paths.location("games"), self.home / "games")
        self.assertEqual(list(paths.location("games").iterdir()), [])
        with self.assertRaises(FileExistsError):
            isolated_home(self.home)
        self.assertEqual(paths.settings().read_bytes(), self.initial)

    def test_launch_defaults_effects_and_restart(self):
        first = self.cli("paths")
        self.assertEqual(paths.settings().read_bytes(), self.initial)
        self.assertEqual(set(first["paths"]), set(paths.NAMES))
        self.assertEqual(TOOLS, ROOT / ".local/tools")
        self.assertEqual(DEPENDENCIES, ROOT / ".local/dependencies")
        for key in ("build", "cache", "reports", "reviews"):
            self.assertEqual(Path(first["paths"][key]["path"]), self.home / ".local" / key)
        self.assertEqual(Path(first["paths"]["temp"]["path"]), self.root / "tmp")
        self.assertEqual(Path(first["paths"]["dist"]["path"]), self.home / "dist")
        for key in paths.PERSISTENT:
            self.assertEqual(Path(first["paths"][key]["path"]), self.home / "userdata" / key)
        folder = self.root / "我的 意见"
        preview = self.cli("paths", "set", "feedback", folder, "--preview")
        self.assertEqual(paths.settings().read_bytes(), self.initial)
        self.assertEqual(list(preview["changes"]), ["feedback"])
        self.cli("paths", "set", "feedback", folder, "--revision", 0)
        self.assertEqual(self.cli("paths", "reset", "feedback", "--revision", 0, ok=False)["error"]["code"],
                         "stale_settings")
        fixture = example()
        doc = self.root / "web.iffeedback.json"
        write_json(doc, fixture)
        imported = self.cli("feedback", "import", doc)
        self.assertEqual(Path(imported["importedFile"]).parent, folder)
        result = self.cli("paths", "set", "data", self.root / "disk")
        self.assertFalse(result["moved"])
        self.assertNotIn("feedback", result["changes"])
        self.assertEqual(self.cli("feedback", "show", fixture["id"])["note"], fixture["note"])
        self.assertEqual(self.cli("feedback", "list", "--store", self.folder)["count"], 0)
        self.cli("paths", "reset", "feedback")
        self.assertEqual(self.cli("feedback", "list")["count"], 0)
        self.assertEqual(self.cli("feedback", "list", "--store", folder)["count"], 1)
        restored = self.cli("paths", "reset", "data")["paths"]
        for key, row in first["paths"].items():
            self.assertEqual(restored[key]["path"], row["path"])
            self.assertEqual(restored[key]["source"], row["source"])
        self.assertEqual(doc.read_bytes(), Path(imported["importedFile"]).read_bytes())

    def test_missing_media_read_only_and_failed_install(self):
        wrong = self.folder / "file"
        wrong.write_bytes(b"x")
        self.assertFalse(paths.describe(key="data", override=wrong / "missing")["paths"]["data"]["writable"])
        with self.assertRaises(Problem):
            paths.change("data", wrong)
        with patch.object(paths, "_probe", return_value=(False, "read only", "write_error")):
            with self.assertRaises(Problem) as denied:
                paths.change("feedback", self.root / "denied")
            self.assertEqual(denied.exception.code, "not_writable")
            self.assertEqual(denied.exception.details["reason"], "read only")
        self.assertEqual(paths.settings().read_bytes(), self.initial)
        paths.change("reports", self.root / "report")
        saved = paths.settings().read_bytes()
        with patch.object(Path, "replace", side_effect=OSError("offline")):
            with self.assertRaises(OSError):
                paths.change("feedback", self.root / "broken")
        self.assertEqual(saved, paths.settings().read_bytes())
        with paths.lock(paths.home() / (paths.SETTINGS + ".lock")):
            with self.assertRaisesRegex(Problem, "Another process"):
                paths.change("studio", self.root / "parallel")

    @unittest.skipUnless(os.name == "nt", "Windows file sharing")
    def test_settings_retry_replaces_once_after_reader_closes(self):
        target = self.root / "saves"
        with paths.settings().open("rb") as reader, patch("time.sleep", side_effect=lambda _: reader.close()) as wait:
            result = paths.change("saves", target, revision=0)
        self.assertTrue(wait.called)
        self.assertEqual(result["revision"], 1)
        self.assertEqual(paths.location("saves"), target)
        self.assertFalse(list(self.home.glob("tmp*")))

    @unittest.skipUnless(os.name == "nt", "Windows file sharing")
    def test_settings_retry_stops_if_destination_becomes_a_project(self):
        target = self.folder / "scenes/slots"

        def create_project(_):
            reader.close()
            write_json(self.folder / "game.json", {"id": "late"})

        with paths.settings().open("rb") as reader, patch("time.sleep", side_effect=create_project):
            with self.assertRaises(Problem) as error:
                paths.change("saves", target, revision=0)
        self.assertEqual(error.exception.code, "overlap")
        self.assertFalse(target.exists())
        self.assertEqual(paths.settings().read_bytes(), self.initial)
        self.assertFalse(list(self.home.glob("tmp*")))

    @unittest.skipUnless(os.name == "nt", "Windows file sharing")
    def test_settings_retry_is_bounded_and_retains_original_on_failure(self):
        with paths.settings().open("rb"), patch("time.sleep") as wait, self.assertRaises(PermissionError):
            paths.change("saves", self.root / "locked", revision=0)
        self.assertEqual(wait.call_count, 3)
        self.assertEqual(paths.settings().read_bytes(), self.initial)
        self.assertFalse(list(self.home.glob("tmp*")))

    @unittest.skipUnless(os.name == "nt", "Windows file sharing")
    def test_settings_read_retries_sharing_without_falling_back_to_defaults(self):
        with block_reads(paths.settings()) as unlock, patch("time.sleep", side_effect=lambda _: unlock()) as wait:
            self.assertEqual(paths.location("games"), self.home / "games")
        self.assertTrue(wait.called)
        with block_reads(paths.settings()), patch("time.sleep") as wait, self.assertRaises(Problem) as error:
            paths.change("saves", self.root / "blocked")
        self.assertEqual((error.exception.code, wait.call_count), ("invalid_settings", 3))
        self.assertEqual(paths.settings().read_bytes(), self.initial)

    def test_corrupt_settings_are_reported_without_retry(self):
        paths.settings().write_bytes(b"{")
        with patch("time.sleep", side_effect=AssertionError), self.assertRaises(Problem) as error:
            paths.location("games")
        self.assertEqual(error.exception.code, "invalid_json")
        self.assertEqual(paths.settings().read_bytes(), b"{")

    def test_data_root_checks_all_followers_and_rechecks_on_apply(self):
        previous = self.root / "原 数据"
        self.cli("paths", "set", "data", previous)
        before = paths.settings().read_bytes()
        for key in paths.PERSISTENT:
            with self.subTest(key=key):
                target = self.root / ("新根 " + key)
                target.mkdir()
                op = ("paths", "set", "data", target, "--revision", "1")
                ready = self.cli(*op, "--preview")
                marker = target / key
                marker.write_bytes(b"do not replace")
                failure = self.cli(*op, ok=False)["error"]
                preview = self.cli(*op, "--preview")
                self.assertTrue(ready["canApply"])
                self.assertFalse(preview["canApply"])
                self.assertEqual(failure["code"], "not_writable")
                self.assertEqual(failure["conflicts"], preview["conflicts"])
                issue, = preview["conflicts"]
                self.assertEqual((issue["key"], Path(issue["path"])), (key, marker))
                self.assertEqual(issue["issue"], "file")
                self.assertTrue(issue["reason"] and issue["remedy"])
                self.assertEqual(paths.settings().read_bytes(), before)
                self.assertEqual(paths.location("data"), previous)
                self.assertEqual(list(target.iterdir()), [marker])
                self.assertEqual(marker.read_bytes(), b"do not replace")
        alternate = self.root / "新根 可用"
        self.assertEqual(self.cli("paths", "set", "data", alternate, "--revision", "1")["revision"], 2)
        self.assertFalse(alternate.exists(), "Validation created the destination")

    def test_reset_checks_new_targets_only_and_keeps_old_protection(self):
        home = self.home / "userdata"
        home.mkdir()
        paths.change("data", self.root / "其他 数据")
        pinned = self.root / "既有反馈"
        paths.change("feedback", pinned)
        pinned.write_bytes(b"offline")
        for name in ("studio", "saves"):
            (home / name).write_bytes(b"occupied")
        before = paths.settings().read_bytes()
        result = paths.change("data", preview=True)
        self.assertEqual({issue["key"] for issue in result["conflicts"]}, {"studio", "saves"})
        with self.assertRaises(Problem) as error:
            paths.change("data")
        self.assertEqual(error.exception.code, "not_writable")
        self.assertEqual(paths.settings().read_bytes(), before)
        for name in ("studio", "saves"):
            self.assertEqual((home / name).read_bytes(), b"occupied")
            (home / name).unlink()
        result = paths.change("data", revision=2)
        self.assertTrue(result["canApply"])
        self.assertNotIn("feedback", result["changes"])
        self.assertFalse(result["paths"]["feedback"]["writable"])
        self.assertEqual(paths.location("feedback"), pinned)
        self.assertEqual(pinned.read_bytes(), b"offline")
        (home / "feedback").write_bytes(b"occupied")
        with self.assertRaises(Problem) as error:
            paths.change("feedback")
        self.assertEqual(error.exception.code, "not_writable")
        self.assertEqual(paths.location("feedback"), pinned)
        with self.assertRaises(Problem) as error:
            paths.protect_generated(self.root / "其他 数据")
        self.assertEqual(error.exception.code, "protected_path")

    def test_overlap_and_previous_location(self):
        for key, path in (("data", paths.location("build") / "build"),
                          ("cache", paths.location("feedback")), ("saves", paths.location("studio")),
                          ("studio", paths.session_registry()), ("cache", paths.session_registry() / "work"),
                          ("feedback", ROOT / "examples/tide/assets/private")):
            with self.assertRaises(Problem):
                paths.change(key, path)
        custom = self.root / "feedback"
        paths.change("feedback", custom)
        paths.change("feedback")
        for output in (custom, self.root, custom / "compiled"):
            with self.assertRaises(Problem):
                paths.protect_generated(output)
        self.assertEqual(paths.location("feedback", self.folder), self.folder)
        paths.change("games", self.folder)
        self.cli("new", "aquarium")
        self.assertEqual(Project.load("aquarium").path, self.folder / "aquarium")

    def test_switching_libraries_keeps_the_previous_project_openable(self):
        self.cli("hub", "set-library", self.folder, "--revision", 0)
        game = self.cli("hub", "create", "旧工程")
        root = Path(game["path"])
        self.cli("hub", "set-library", self.root / "新库", "--revision", 1)
        before = paths.settings().read_bytes()
        dest = root / "scenes/slots"
        for options in (("--preview",), ()):
            error = self.cli("paths", "set", "saves", dest, "--revision", 2, *options, ok=False)["error"]
            self.assertEqual((error["code"], error["key"]), ("overlap", "saves"))
            self.assertEqual(paths.settings().read_bytes(), before)
            self.assertFalse(dest.exists())
        self.assertEqual(self.cli("hub", "remember", root)["copy"], game["copy"])
        self.cli("validate", root)
        self.cli("paths", "set", "saves", root.with_name("旧工程存档"), "--revision", 2)
        self.assertEqual(Project.load(str(root)).copy_id, game["copy"])

    def test_unlisted_projects_are_checked_before_probing_data_destinations(self):
        game = self.root / "独立工程"
        write_json(game / "game.json", {"id": "outside"})
        (game / "assets").mkdir()
        for key, target in (
            ("data", game),
            ("saves", game / "assets"),
            ("feedback", game / "notes/new"),
            ("studio", game / "src/other"),
        ):
            with self.subTest(key=key), patch.object(paths, "_probe", side_effect=AssertionError):
                with self.assertRaises(Problem) as error:
                    paths.change(key, target)
                self.assertEqual(error.exception.code, "overlap")
        self.assertEqual(paths.settings().read_bytes(), self.initial)

    def test_data_switch_rechecks_followers_for_new_projects(self):
        target = self.root / "new"
        self.assertTrue(paths.change("data", target, preview=True)["canApply"])
        game = target / "studio"
        write_json(game / "game.json", {"id": "new_game"})
        with self.assertRaises(Problem) as error:
            paths.change("data", target)
        self.assertEqual((error.exception.code, error.exception.details["key"]), ("overlap", "studio"))
        self.assertEqual(paths.settings().read_bytes(), self.initial)
        self.assertEqual(Project.load(str(game)).id, "new_game")

    @unittest.skipUnless(os.name == "nt", "Windows directory junctions and extended paths")
    def test_aliases_do_not_bypass_project_data_checks(self):
        import _winapi

        game = self.root / "game"
        write_json(game / "game.json", {"id": "sample"})
        (game / "scenes").mkdir()
        alias = self.root / "shortcut"
        _winapi.CreateJunction(str(game / "scenes"), str(alias))
        self.addCleanup(os.rmdir, alias)
        for path in (alias / "slots", "\\\\?\\" + str(game / "scenes/slots")):
            with self.subTest(path=path):
                with self.assertRaises(Problem) as error:
                    paths.change("saves", path)
                self.assertEqual(error.exception.code, "overlap")
        self.assertEqual(paths.settings().read_bytes(), self.initial)

    def test_reset_out_of_a_legacy_project_keeps_the_history_protected(self):
        game = self.root / "legacy"
        write_json(game / "game.json", {"id": "old"})
        old = game / "assets/private"
        write_json(paths.settings(), path_settings(self.home, 3, saves=old))
        self.assertEqual(paths.change("saves", revision=3)["revision"], 4)
        with self.assertRaises(Problem) as error:
            Project.load(str(game))
        self.assertEqual(error.exception.code, "protected_path")

    def test_simulated_legacy_copy_conflicts_and_retry(self):
        old, new = self.root / "旧", self.root / "新"
        doc = example()
        source = old / feedback._filename(doc)
        write_json(source, doc)
        raw = source.read_bytes()
        self.assertEqual(paths.migrate("feedback", old, new)["files"][0]["status"], "missing")
        self.assertFalse(new.exists())
        with patch.object(paths, "install_bytes", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                paths.migrate("feedback", old, new, "copy")
        self.assertEqual(paths.migrate("feedback", old, new, "copy")["copied"], 1)
        self.assertEqual(paths.migrate("feedback", old, new, "copy")["copied"], 0)
        self.assertTrue(paths.migrate("feedback", old, new, "verify")["ok"])
        target = new / source.name
        self.assertEqual(raw, target.read_bytes())
        write_json(target, dict(doc, note="新意见"))
        changed = target.read_bytes()
        self.assertFalse(paths.migrate("feedback", old, new, "copy")["ok"])
        self.assertEqual(changed, target.read_bytes())
        self.assertEqual(raw, source.read_bytes())
        write_json(old / "skyway/save-slot.json", {"score": 4})
        self.assertEqual(paths.migrate("saves", old, new, "copy")["copied"], 1)
        self.assertEqual(paths.migrate("saves", old, new, "verify")["count"], 1)
        with self.assertRaises(Problem):
            paths.migrate("saves", old, old / "inside", "copy")

    def test_same_id_variants_and_identity(self):
        a, b = self.root / "A", self.root / "B"
        for dest in (a, b):
            write_json(dest / "game.json", {"id": "same"})
        one, two = (Project.load(str(dest)) for dest in (a, b))
        self.assertEqual(len({p.build_dir(platform, None, dev) for p in (one, two) for dev in (True, False)
                              for platform in ("windows", "web")}), 8)
        version = identify(one)
        paths.change("data", self.root / "改根")
        paths.change("build", self.root / "重建")
        self.assertEqual(identify(two), version)
        self.assertTrue(one.build_dir("web", None).is_relative_to(self.root / "重建"))
        self.assertEqual(one.build_dir("web", str(self.folder)), self.folder)
