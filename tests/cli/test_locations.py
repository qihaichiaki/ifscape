"""Exercise isolated machine settings, immutable history and output ownership."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from toolchain.workspace import locations as paths
from toolchain.inspection import feedback
from toolchain.build.identity import identify
from toolchain.paths import DEPENDENCIES, TOOLS
from toolchain.projects.project import ROOT, Project, Problem, scratch_dir, write_json
from test_feedback import example


class Locations(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="paths-", dir=scratch_dir())
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.home = self.root / "若境 home"
        self.home.mkdir()
        env = patch.dict(os.environ, IFSCAPE_HOME=str(self.home), TMPDIR=str(self.root / "tmp"))
        env.start()
        self.addCleanup(env.stop)
        self.folder = self.root / "工作 副本"
        self.folder.mkdir()

    def cli(self, *args, ok=True):
        proc = subprocess.run([sys.executable, "-B", str(ROOT / "ifscape.py"), *map(str, args), "--json"],
                              cwd=self.folder, capture_output=True, encoding="utf-8", timeout=20)
        self.assertEqual(proc.returncode == 0, ok, proc.stdout[-500:] + proc.stderr[-500:])
        result = json.loads(proc.stdout)
        self.assertEqual(result["ok"], ok)
        return result

    def test_launch_defaults_effects_and_restart(self):
        first = self.cli("paths")
        self.assertFalse(paths.settings().exists())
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
        self.assertFalse(paths.settings().exists())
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
        with patch("tempfile.TemporaryFile", side_effect=PermissionError("read only")):
            with self.assertRaises(Problem):
                paths.change("feedback", self.root / "denied")
        self.assertFalse(paths.settings().exists())
        paths.change("reports", self.root / "report")
        saved = paths.settings().read_bytes()
        with patch.object(Path, "replace", side_effect=OSError("offline")):
            with self.assertRaises(OSError):
                paths.change("feedback", self.root / "broken")
        self.assertEqual(saved, paths.settings().read_bytes())
        with paths.lock(paths.home() / (paths.SETTINGS + ".lock")):
            with self.assertRaisesRegex(Problem, "Another process"):
                paths.change("studio", self.root / "parallel")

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
