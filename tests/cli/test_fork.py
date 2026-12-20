"""A new game may reuse selected authoring inputs but never player history."""

import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from apps.cli import hub
from apps.cli.app import parser
from tests.support.cli import cli
from tests.support.workspace import isolated_home, path_settings
from toolchain.build.content import sha256
from toolchain.projects import fork
from toolchain.projects.project import Problem, Project, new_project, read_object, scratch_dir, write_json
from toolchain.projects.validate import validate
from toolchain.workspace import inventory, locations, recent


class ForkTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory(dir=scratch_dir(), prefix="fork-")
        self.addCleanup(work.cleanup)
        self.home = Path(work.name) / "引擎"
        isolated_home(self.home)
        env = patch.dict(os.environ, IFSCAPE_HOME=str(self.home), TMPDIR=work.name)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("IFSCAPE_HUB_CONFIG", None)
        self.policy = self.home / "userdata/hub/workspace.json"
        self.source = self.home / "games/起点"
        self.dest = self.home / "games/衍生 版本"
        new_project(str(self.source), "basic3d", "origin", "起点")
        self.raw = (self.source / "game.json").read_bytes()
        self.input = self.source / "assets/scripts/main.lua"

    def issue(self, code, **kwargs):
        with self.assertRaises(Problem) as error:
            fork.fork_project(str(self.source), str(self.dest), **kwargs)
        self.assertEqual(code, error.exception.code, str(error.exception))
        self.assertFalse(list(self.dest.parent.glob(".ifscape-new-*")))

    def add(self, rel, text="test"):
        path = self.source / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def test_cli_exact_saved_sources_unicode_credits_and_isolated_identity(self):
        for name in (
            "art/角色/SOURCE.md",
            "art/作者.blend",
            "README.md",
            "LICENSES/CC0.txt",
            "NOTICE.txt",
            "docs/手册.md",
            "ATTRIBUTION.md",
            "src/extra.h",
            "PLAY.md",
        ):
            self.add(name)
        for name in (
            "plugins/extra.py",
            "AUTHORS.rtf",
            ".git/config",
            "userdata/notes",
            "build/Player.exe",
            "assets/.git/config",
            "art/.env",
            "tests/save-7.json",
            "tests/report.iffeedback",
            "src/__pycache__/x",
        ):
            self.add(name, "not to be copied")
        # The identity change must not reformat the rest of an authored game.json.
        custom = self.raw.replace(b"{", b'{\r\n  "precise": 1.00000000,', 1)
        (self.source / "game.json").write_bytes(custom)
        before = {f.relative_to(self.source): sha256(f) for f in self.source.rglob("*") if f.is_file()}
        args = ["new", self.dest, "--from", self.source / "game.json"]
        preview = cli(*args, "--preview")
        self.assertFalse(self.dest.parent.joinpath(self.dest.name).exists())
        self.assertFalse(Path(preview["savePath"]).exists())
        self.assertFalse(recent.history_file().exists())
        self.assertEqual({"plugins", "build", "AUTHORS.rtf"}, {r["path"] for r in preview["omitted"]})
        self.assertNotIn("save-7", json.dumps(preview))
        self.assertGreaterEqual(preview["ignored"], 7)
        created = cli(*args, "--expect", preview["token"])
        self.assertEqual(created, dict(preview, preview=False))
        game = Project.load(str(self.dest))
        self.assertNotEqual(game.id, "origin")
        self.assertNotEqual(game.copy_id, created["source"]["copy"])
        self.assertEqual((game.id, game.game["title"]), (created["id"], self.dest.name))
        self.assertTrue(validate(game)["ok"])
        files = [p for p in self.dest.rglob("*") if p.is_file()]
        self.assertEqual((len(files), sum(p.stat().st_size for p in files)), (created["files"], created["bytes"]))
        self.assertIn(b'"precise": 1.00000000,', (self.dest / "game.json").read_bytes())
        for file in files:
            self.assertNotIn(b"not to be copied", file.read_bytes())
            if file != self.dest / "game.json":
                self.assertEqual(sha256(file), before[file.relative_to(self.dest)])
        self.assertEqual(sha256(self.dest / "art/作者.blend"), sha256(self.source / "art/作者.blend"))
        self.assertEqual(before, {f.relative_to(self.source): sha256(f) for f in self.source.rglob("*") if f.is_file()})
        self.issue("exists")

    def test_hub_preview_does_not_scan_siblings_or_write_history(self):
        self.add("art/SOURCE.md")
        self.add("assets/fixture.bin")
        write_json(self.policy, {"root": str(self.home), "exclude": [str(self.home / "games/skip")]})
        args = ["hub", "create", self.dest.name, "--from", str(self.source), "--without-art"]
        parse = parser("hub").parse_args
        with (
            patch.object(inventory.Inventory, "collect", side_effect=AssertionError("enumerated workspace")),
            patch("toolchain.projects.project._descriptors", side_effect=AssertionError("enumerated siblings")),
            patch.object(recent, "known_ids", side_effect=AssertionError("traversed project history")),
        ):
            preview = hub.dispatch(parse([*args, "--preview"]))
            self.assertFalse(recent.history_file().exists())
            self.assertEqual([{"path": "art", "reason": "without_art"}], preview["omitted"])
            created = hub.dispatch(parse([*args, "--expect", preview["token"]]))
            self.assertFalse((self.dest / "art").exists())
            self.assertEqual(created["id"], preview["id"])
            self.assertEqual(read_object(recent.history_file())["paths"], [str(self.dest)])

    def test_reject_ambiguous_choices_and_missing_source(self):
        for options in (
            ["--preview"],
            ["--without-art"],
            ["--expect", "bad"],
            ["--from", self.source, "--template", "lua"],
            ["--from", self.source, "--expect", "bad"],
        ):
            self.assertEqual(cli("new", self.dest, *options, expected=2)["error"]["code"], "usage")
        self.assertEqual(
            cli("new", self.dest, "--from", "origin", cwd=self.home, expected=1)["error"]["code"], "no_project"
        )
        self.assertFalse(self.dest.exists())

    def test_protected_sources_destinations_and_aliases(self):
        self.issue("id_conflict", name="origin")
        saved = self.home / "userdata/saves/demo/save-a.json"
        saved.parent.mkdir(parents=True)
        saved.write_bytes(b"user")
        self.issue("id_conflict", name="demo", preview=True)
        self.assertEqual(saved.read_bytes(), b"user")
        self.issue("invalid_id", name="nul")
        with patch.object(fork.secrets, "token_hex", side_effect=["a" * 16, "b" * 16]):
            taken = self.home / "userdata/saves/branch_aaaaaaaaaaaaaaaa"
            taken.mkdir()
            preview = fork.fork_project(str(self.source), str(self.dest), "branch", preview=True)
            self.assertEqual(preview["id"], "branch_bbbbbbbbbbbbbbbb")
        Path(preview["savePath"]).mkdir()
        self.issue("id_conflict", title="branch", expect=preview["token"])
        file = self.add("art/original.blend")
        write_json(locations.settings(), path_settings(self.home, protected=[file]))
        self.issue("protected_path")
        write_json(locations.settings(), path_settings(self.home))
        for blocked in (file, self.input, self.dest / "hidden"):
            write_json(self.policy, {"root": str(self.home), "exclude": [str(blocked)]})
            self.issue("excluded")
        self.policy.unlink()
        self.assertFalse(self.dest.exists())
        for self.dest in (self.source / "child", self.source.parent):
            self.issue("overlap")
        self.dest = self.home / "userdata/derived"
        self.issue("protected_path")

    def test_preview_pins_source_target_title_and_full_saved_contents(self):
        preview = fork.fork_project(str(self.source), str(self.dest), preview=True)
        self.issue("source_changed", expect=preview["token"], title="换名")
        self.issue("source_changed", expect=preview["token"], without_art=True)
        self.issue("source_changed", expect=preview["token"], name="other_id")
        stamp = self.input.stat()
        raw = self.input.read_bytes()
        self.input.write_bytes(b"!" + raw[1:])
        os.utime(self.input, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
        self.issue("source_changed", expect=preview["token"])
        self.assertFalse(self.dest.exists())

    def test_linked_files_and_embedded_projects_are_rejected(self):
        file = self.add("art/asset.txt")
        os.link(file, self.source / "assets/alias.txt")
        self.issue("linked_path")
        (self.source / "assets/alias.txt").unlink()
        self.add("art/sub/game.json", "{}")
        self.add("art/sub/scenes/main.json", "{}")
        self.issue("nested_project")
        self.assertFalse(self.dest.exists())

    def test_recheck_after_copy_catches_changed_content_and_additions(self):
        original = fork._copy

        def changed(*args):
            result = original(*args)
            self.add("assets/another.bin")
            return result

        with patch.object(fork, "_copy", side_effect=changed):
            self.issue("source_changed")
        self.assertFalse(self.dest.exists())

    def test_late_competitor_keeps_their_empty_folder(self):
        original = fork._install

        def compete(*args):
            self.dest.mkdir()
            return original(*args)

        with patch.object(fork, "_install", side_effect=compete):
            self.issue("exists")
        self.assertEqual(list(self.dest.iterdir()), [])

    def test_malformed_inputs_do_not_publish_partial_projects(self):
        bad = read_object(self.source / "game.json")
        bad["preload"] = ["assets/missing.png"]
        write_json(self.source / "game.json", bad)
        self.issue("invalid_manifest")
        self.assertFalse(self.dest.exists())

    def test_cpp_starter_no_compiler_needed_for_copy(self):
        self.source = self.home / "games/模板"
        new_project(str(self.source), "2d", "lights_cpp", "C++")
        row = fork.fork_project(str(self.source), str(self.dest), name="test_cpp")
        self.assertTrue(validate(Project.load(row["path"]))["ok"])
        self.assertIn("src", {r["path"] for r in row["included"]})
