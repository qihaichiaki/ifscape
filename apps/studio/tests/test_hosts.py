"""An adapter chooses programs locally. Optional commands require player support."""

from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from apps.studio.hosts import for_target
from apps.studio.native import NativeHost
from apps.studio.tests.environment import studio_home
from toolchain.projects.project import Problem
from toolchain.sessions.player import WindowsPlayer


SESSION = {
    "protocol": "ifscape.session",
    "version": 1,
    "capture": "png",
    "actions": ["describe", "status", "hold", "seek", "resume", "observe"],
    "observe": ["gameOnly", "point"],
    "ownerPreview": [],
}


class ProcessAdapter(unittest.TestCase):
    def setUp(self):
        home = studio_home(self)
        self.project = SimpleNamespace(id="bridge")
        self.player = WindowsPlayer(home / "mail", 1, Mock())
        self.player.ready = Mock()
        self.player.close = Mock()
        self.player.request = Mock(return_value={"ok": True, "host": SESSION})
        self.driver = Mock()
        self.driver.launch.return_value = self.player
        self.host = NativeHost(SimpleNamespace(project=self.project), self.driver)
        self.host.binary = home / "bin"
        self.host.binary.mkdir()

    def test_local_program_selection(self):
        win = for_target("windows")
        web = for_target("web")
        self.assertEqual(win.programs(self.project), ("bridge.exe",))
        self.assertEqual(web.programs(self.project), ("game.js", "game.wasm"))
        self.assertNotIn("compare", win.describe()["features"])
        self.assertIn("compare", web.describe()["features"])
        with self.assertRaises(Problem):
            for_target("../player.exe")

    def test_png_only_host_avoids_unsupported_calls(self):
        player = self.host.launch()
        self.assertIs(player, self.player)
        self.assertEqual(self.driver.launch.call_args.args[:2], (self.host.binary, self.project))
        player.request.assert_called_once_with({"op": "session", "action": "describe", "versions": [1]})
        self.assertFalse(player.supports_preview("remount"))
        self.host.player = player
        self.host.held = True
        self.host.content = "draft"
        player.running = Mock(return_value=True)
        self.assertFalse(self.host.can_remount(self.host.s, None))
        player.request = Mock(return_value={"ok": True, "image": "png"})
        with patch("toolchain.sessions.player.mmap.mmap", side_effect=AssertionError("unexpected mapping")):
            self.assertEqual(player.preview("observe", (1280, 720), query={})["image"], "png")
        player.request.assert_called_once_with({"op": "session", "action": "observe", "query": {}})
        self.host.validate = Mock(return_value={"steps": []})
        self.driver.replay.return_value = {"ok": True, "final": {"frame": 0}}
        self.assertEqual(self.host.rebuild({})["final"], {"frame": 0})
        self.driver.replay.assert_called_once()

    def test_legacy_discovery_falls_back_without_claiming_new_features(self):
        self.player.request.return_value = {"ok": False, "errors": ["unknown session action"]}
        player = self.host.launch()
        self.assertTrue(player.descriptor["legacy"])
        self.assertFalse(player.supports_preview("rgba8"))

    def test_resource_replay_uses_candidate_canvas_and_retains_the_game_ui(self):
        host = self.host
        host.player = self.player
        host.s.doc = SimpleNamespace(docs={"game.json": {"width": 1280, "height": 720}})
        candidate = SimpleNamespace(docs={"game.json": {"width": 640, "height": 360}})
        frame = {"format": "rgba8", "origin": "top-left", "width": 640, "height": 360}
        state = {"paused": True, "opened": False, "ticks": 7}
        self.player.preview = Mock(return_value={"ok": True, "session": state, "previewFrame": frame, "image": b"raw"})
        host.validate = Mock(return_value={"steps": []})
        self.player.request.return_value = {"ok": True, "session": state}
        picture = host.seek({"steps": []}, preview=candidate)
        self.assertEqual((picture["image"], picture["previewFrame"]), (b"raw", frame))
        self.player.preview.assert_called_once_with("observe", (640, 360), gameOnly=True, query={})

        # Once shown to the player, visible holds and explicit screenshots
        # must use the ordinary PNG channel, even with a preview hint.
        self.player.preview.reset_mock()
        host.shown = True
        self.player.request.side_effect = [
            {"ok": True, "session": state},
            {"ok": True, "session": state, "image": "png"},
        ]
        picture = host.hold(preview=candidate)
        self.assertEqual(picture["image"], "png")
        self.assertNotIn("previewFrame", picture)
        self.player.preview.assert_not_called()
        self.player.request.assert_called_with({"op": "session", "action": "observe", "gameOnly": True, "query": {}})

    def test_incompatible_players_are_closed_before_first_mount(self):
        for overrides in (
            {"version": True},
            {"version": 2},
            {"protocol": "other"},
            {"actions": ["seek"]},
            {"observe": []},
            {"ownerPreview": True},
        ):
            with self.subTest(overrides=overrides):
                self.player.request.return_value = {"ok": True, "host": {**SESSION, **overrides}}
                self.player.close.reset_mock()
                with self.assertRaises(Problem) as caught:
                    self.host.launch()
                self.assertEqual(caught.exception.code, "unsupported_host")
                self.player.close.assert_called_once()

    def test_revealing_player_revokes_owner_preview(self):
        self.player.request.return_value = {
            "ok": True,
            "host": {**SESSION, "ownerPreview": ["rgba8", "remount", "release"]},
        }
        self.assertTrue(self.player.supports_preview("remount"))
        self.player.request.return_value = {"ok": True}
        self.player.session("resume", show=True)
        self.assertFalse(self.player.supports_preview("remount"))
        self.assertFalse(self.player.supports_preview("release"))

    def test_owned_preview_close_keeps_the_release_receipt_and_normal_quit_fallback(self):
        for supported, accepted, operations in (
            (True, True, ["release"]),
            (True, False, ["release", "quit"]),
            (False, True, ["quit"]),
        ):
            player = WindowsPlayer(self.player.folder, 2, Mock())
            player.descriptor = {"ownerPreview": ["release"] if supported else []}
            player.running = Mock(side_effect=[True, True, False])
            player.request = Mock(return_value={"ok": accepted})
            player.released = Mock(return_value={"gpuObjects": 0})
            self.assertEqual(player.close(), {"gpuObjects": 0})
            self.assertEqual(
                [c.args[0].get("action", c.args[0]["op"]) for c in player.request.call_args_list], operations
            )
            player.released.assert_called_once()
            player._process.terminate.assert_not_called()
