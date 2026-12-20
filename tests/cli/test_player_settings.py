"""Presentation edits act only on the selected, reviewed copy of a game."""

import base64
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
from toolchain.build.windows_resources import icons
from toolchain.projects import player_store
from toolchain.projects.project import ROOT, Problem, new_project, read_object, scratch_dir, write_json
from toolchain.workspace import inventory, locations, recent


class PlayerSettingsTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory(dir=scratch_dir(), prefix="player-options-")
        self.addCleanup(work.cleanup)
        self.home = Path(work.name) / "工作包"
        isolated_home(self.home)
        env = patch.dict(os.environ, IFSCAPE_HOME=str(self.home), TMPDIR=work.name)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("IFSCAPE_HUB_CONFIG", None)
        self.policy = self.home / "userdata/hub/workspace.json"
        self.root = self.home / "games/雾港"
        new_project(str(self.root), "basic3d", "fog", "雾港")
        self.game = self.root / "game.json"
        self.header = (
            b'{\r\n  "id":"fog", "title":"Harbor", "width":640, "height":480,\r\n'
            b'  "scene":"scenes/main.json", "script":"assets/scripts/main.lua",\r\n'
            b'  "config":{"title":"Harbor", "gain" : 1.00e-2}, "player":{"custom":true}\r\n}\r\n'
        )
        self.game.write_bytes(self.header)
        self.parse = parser("hub").parse_args
        self.icon = self.root / player_store.ICON
        self.cover = self.root / player_store.COVER
        self.art = self.home / "原图.png"
        self.art.write_bytes((ROOT / "templates/locomotion/cover.png").read_bytes())

    def options(self, *args, project=None):
        return hub.dispatch(self.parse(["hub", "player", str(project or self.root), *map(str, args), "--json"]))

    def reject(self, code, *args, **kwargs):
        with self.assertRaises(Problem) as exc:
            self.options(*args, **kwargs)
        self.assertEqual(exc.exception.code, code, str(exc.exception))

    def save(self, *args):
        preview = self.options(*args)
        return self.options(*args, "--apply", preview["token"], "--expect", preview["revision"])

    def test_explicit_path_no_library_or_history_writes_on_read_or_preview(self):
        write_json(self.policy, {"root": str(self.home), "exclude": []})
        with (
            patch.object(inventory.Inventory, "collect", side_effect=AssertionError("enumerated workspace")),
            patch("toolchain.projects.project._descriptors", side_effect=AssertionError("enumerated siblings")),
        ):
            current = self.options(project=self.game)
            choices = {row["id"]: row for row in current["renderers"]}
            self.assertEqual(set(choices), {"auto", "d3d12", "gl43"})
            self.assertIn("DXR 1.1", choices["auto"]["note"])
            self.assertIn("OpenGL 4.3", choices["auto"]["note"])
            self.assertEqual(choices["d3d12"]["label"], "Direct3D 12")
            self.assertIsNone(self.options("--textures", "source", "--renderer", "auto")["token"])
            preview = self.options("--title", "星光", "--width", 1440)
            self.assertTrue(preview["preview"])
            self.assertEqual(preview["files"], ["game.json"])
            self.assertEqual(current["revision"], preview["revision"])
            self.assertFalse(locations.location("studio").exists())
            self.assertFalse(recent.history_file().exists())
            self.assertEqual(self.game.read_bytes(), self.header)
            self.options("--title", "星光", "--width", 1440, "--apply", preview["token"])
            self.assertFalse(recent.history_file().exists())
        self.assertEqual(cli("hub", "player", "fog", cwd=self.home, expected=1)["error"]["code"], "no_project")

    def test_minimal_json_preserves_identity_user_settings_and_number_spelling(self):
        save = locations.location("saves") / "fog/slot.json"
        save.parent.mkdir(parents=True)
        save.write_bytes(b"player data")
        args = (
            '--title=--灯塔 "入口"',
            "--width",
            1920,
            "--height",
            1080,
            "--fullscreen",
            "on",
            "--screenshots",
            "on",
            "--pixel-art",
            "on",
            "--renderer",
            "gl43",
            "--textures",
            "bc7",
        )
        result = self.save(*args)
        self.assertEqual(len(result["changes"]), 8)
        self.assertEqual(self.options()["revision"], result["revision"])
        self.assertEqual(self.options()["lastReceipt"], result["receipt"])
        self.assertIn(b'"config":{"title":"Harbor", "gain" : 1.00e-2}', self.game.read_bytes())
        self.assertEqual((Path(result["backup"]) / "game.json").read_bytes(), self.header)
        current = read_object(self.game)
        self.assertEqual(current["id"], "fog")
        self.assertEqual(current["title"], '--灯塔 "入口"')
        self.assertTrue(current["player"]["custom"])
        self.assertEqual(current["player"]["windowsRenderer"], "gl43")
        self.assertEqual(current["player"]["windowsTextures"], "bc7")
        self.save("--undo", result["receipt"])
        self.assertEqual(self.game.read_bytes(), self.header)
        self.assertEqual(save.read_bytes(), b"player data")

    def test_derived_art_and_originals_roundtrip(self):
        old_cover = (ROOT / "examples/minnow/cover.png").read_bytes()
        self.cover.write_bytes(old_cover)
        original = sha256(self.art)
        args = ("--icon", self.art, "--cover", self.art, "--images", "--title", "霜海")
        preview = self.options(*args)
        self.assertTrue(base64.b64decode(preview["icon"]["png"]).startswith(b"\x89PNG"))
        self.assertFalse(self.icon.exists())
        self.assertEqual(self.cover.read_bytes(), old_cover)
        result = self.options(*args, "--apply", preview["token"])
        _, images = icons(self.icon.read_bytes())
        self.assertEqual(len(images), 10)
        self.assertEqual(sha256(self.icon), result["icon"]["sha256"])
        self.assertEqual(sha256(self.cover), preview["cover"]["sha256"])
        self.assertEqual(self.cover.read_bytes()[16:24], (960).to_bytes(4, "big") + (540).to_bytes(4, "big"))
        self.assertEqual(sha256(self.art), original)
        other = self.save("--icon", ROOT / "apps/hub/branding/ifscape.ico")
        self.assertNotEqual(other["icon"]["sha256"], result["icon"]["sha256"])
        self.reject("source_conflict", "--undo", result["receipt"])
        self.save("--undo", other["receipt"])
        self.assertEqual(sha256(self.icon), result["icon"]["sha256"])
        self.save("--undo", result["receipt"])
        self.assertFalse(self.icon.exists())
        self.assertEqual(self.cover.read_bytes(), old_cover)
        self.assertEqual(self.game.read_bytes(), self.header)

    def test_reject_alias_readonly_stale_source_or_image_and_unrelated_token(self):
        preview = self.options("--title", "晚风")
        self.reject("source_conflict", "--title", "海风", "--apply", preview["token"])
        self.reject("source_conflict", "--title", "晚风", "--expect", "0" * 64)
        unrelated = self.home / "games/另一份"
        unrelated.mkdir()
        (unrelated / "game.json").write_bytes(self.header)
        self.reject("source_conflict", "--title", "晚风", "--apply", preview["token"], project=unrelated)
        self.cover.write_bytes(b"concurrent cover change")
        self.reject("source_conflict", "--title", "晚风", "--apply", preview["token"])
        icon = self.options("--icon", self.art)
        self.art.write_bytes((ROOT / "templates/thirdperson/cover.png").read_bytes())
        self.reject("source_conflict", "--icon", self.art, "--apply", icon["token"])
        self.assertFalse(self.icon.exists())
        self.game.chmod(0o444)
        try:
            args = ("--title", "晚风")
            self.reject("read_only", *args, "--apply", self.options(*args)["token"])
        finally:
            self.game.chmod(0o644)
        self.assertEqual(self.game.read_bytes(), self.header)
        alias = self.home / "linked"
        os.link(self.game, alias)
        self.reject("linked_path")

    def test_protect_bundled_excluded_and_personal_paths(self):
        self.reject("bundled_project", "--title", "不改模板", project=ROOT / "templates/basic3d")
        self.reject("invalid_player", "--width", 0)
        self.reject("invalid_player", "--height", 16385)
        self.reject("invalid_title", "--title", "  ")
        self.reject("invalid_image", "--icon", self.game)
        self.reject("usage", "--undo", "1" * 64, "--title", "更名")
        self.reject("bad_receipt", "--undo", "../another")
        write_json(self.policy, {"root": str(self.home), "exclude": [str(self.art)]})
        self.reject("excluded", "--cover", self.art)
        write_json(locations.settings(), path_settings(self.home, protected=[self.root]))
        self.reject("protected_path")

    def test_rollback_failed_second_write_and_detect_late_external_edit(self):
        args = ("--cover", self.art, "--title", "浮岛")
        preview = self.options(*args)
        with patch.object(player_store, "substitute", side_effect=OSError("locked")), self.assertRaises(OSError):
            self.options(*args, "--apply", preview["token"])
        self.assertFalse(self.cover.exists())
        self.assertEqual(self.game.read_bytes(), self.header)

        def concurrent_edit(*args):
            self.cover.write_bytes(b"changed elsewhere")
            raise OSError("second file locked")

        with patch.object(player_store, "substitute", concurrent_edit), self.assertRaises(Problem) as error:
            self.options(*args, "--apply", preview["token"])
        self.assertEqual(error.exception.code, "rollback_conflict")
        self.assertEqual(self.cover.read_bytes(), b"changed elsewhere")
        self.assertEqual((Path(error.exception.details["path"]) / "game.json").read_bytes(), self.header)

    def test_invalid_backup_and_shared_write_lock(self):
        saved = self.save("--title", "新名字")
        backup = Path(saved["backup"]) / "game.json"
        backup.write_text(json.dumps({"injected": True}))
        self.reject("bad_receipt", "--undo", saved["receipt"])
        args = ("--title", "挽歌")
        with locations.lock(backup.parents[2] / "write.lock"):
            self.reject("busy", *args, "--apply", self.options(*args)["token"])
        self.assertEqual(read_object(self.game)["title"], "新名字")
