"""Studio shortcut preferences belong to the user, outside any game or layout."""
from pathlib import Path
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from apps.studio.session import Session
from apps.studio.tests.environment import studio_home, template
from toolchain.workspace import locations
from toolchain.projects.project import Problem, read_object


def request(session, op, actor="ui", **args):
    return session.request({"v": 1, "session": session.id, "copy": session.project.copy_id,
                            "base": session.revision, "op": op, "args": args}, actor)


class Shortcuts(unittest.TestCase):
    def setUp(self):
        self.home = studio_home(self)
        self.session = Session(template("2d"))
        self.path = self.home / "userdata/studio/shortcuts.json"

    def test_level_tool_is_scene_specific(self):
        with self.assertRaises(Problem):
            request(self.session, "tool", name="moveXZ")
        self.assertEqual(self.session.tool, "move")
        scene = Session(template("3d"))
        self.assertEqual(request(scene, "tool", name="moveXZ")["tool"], "moveXZ")
        scene.remember()
        scene.visit(scene.route)
        self.assertEqual(scene.tool, "moveXZ")

    def test_persist_across_games_and_reset_without_editing(self):
        session = self.session
        self.assertEqual(session.state()["shortcuts"], {"v": 1, "bindings": {}, "revision": 0})
        self.assertFalse(self.path.exists())
        request(session, "edit", path="/config/speed", value=270)
        before = session.state(True)
        bindings = {"fly.forward": "KeyI", "fly.boost": "Shift", "tool:move": "Digit1",
                    "orbit": "Alt+Mouse0", "holdFly": ""}
        saved = request(session, "shortcuts.save", bindings=bindings, revision=0)
        for field in ("revision", "stamp", "dirty", "changes", "document", "layout"):
            self.assertEqual(before[field], saved[field], field)
        self.assertEqual(read_object(self.path), {"v": 1, "bindings": bindings, "revision": 1})
        self.assertFalse(session.preferences.exists())
        other = Session(template("3d"))
        self.assertEqual(other.state()["shortcuts"], saved["shortcuts"])
        request(other, "resetLayout")
        self.assertEqual(request(session, "shortcuts.get"), saved["shortcuts"])
        request(other, "shortcuts.save", bindings={}, revision=1)
        self.assertEqual(session.state(True)["shortcuts"], {"v": 1, "bindings": {}, "revision": 2})

    def test_concurrent_sessions_reject_overwrite(self):
        second = Session(template("2d"))
        current = request(second, "shortcuts.get")
        saved = request(self.session, "shortcuts.save", bindings={"focus": "KeyJ"}, revision=0)
        with self.assertRaises(Problem) as error:
            request(second, "shortcuts.save", bindings={}, revision=current["revision"])
        self.assertEqual(error.exception.code, "stale_shortcuts")
        self.assertEqual(request(second, "shortcuts.get"), saved["shortcuts"])
        with mock.patch.object(locations, "atomic_json", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                request(second, "shortcuts.save", bindings={}, revision=1)
        self.assertEqual(read_object(self.path), saved["shortcuts"])

    def test_corrupt_file_recovery(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        invalid = b'{"v": 1, "bindings": '
        self.path.write_bytes(invalid)
        session = Session(template("2d"))
        self.assertIn("快捷键", session.state(True)["notice"])
        self.assertEqual(request(session, "shortcuts.get")["bindings"], {})
        self.assertEqual(self.path.read_bytes(), invalid)
        saved = request(session, "shortcuts.save", bindings={"focus": "KeyK"}, revision=0)
        self.assertEqual(read_object(self.path), saved["shortcuts"])
        self.assertEqual([p.read_bytes() for p in self.path.parent.glob("shortcuts-*.bak")], [invalid])

    def test_ui_only_and_reject_malformed_values(self):
        with self.assertRaises(Problem) as error:
            request(self.session, "shortcuts.save", "cli", bindings={}, revision=0)
        self.assertEqual(error.exception.code, "local_only")
        for bindings in ([], {"fly": 2}, {"": "Shift"}, {"fly": "KeyA\n"}, {"fly": "x"*65},
                         {"键位": ""}, {f"a{i}": "KeyA" for i in range(129)}):
            with self.subTest(bindings=bindings):
                with self.assertRaises(Problem) as error:
                    request(self.session, "shortcuts.save", bindings=bindings, revision=0)
                self.assertEqual(error.exception.code, "invalid_shortcuts")
        with self.assertRaises(Problem):
            request(self.session, "shortcuts.save", bindings={}, revision=False)
        self.assertFalse(self.path.exists())

    def test_path_captured_at_startup(self):
        folder = self.home / "工作台 B"
        locations.change("studio", folder)
        request(self.session, "shortcuts.save", bindings={"focus": "KeyJ"}, revision=0)
        self.assertEqual(read_object(self.path)["revision"], 1)
        second = Session(template("2d"))
        self.assertFalse(second.state()["shortcuts"]["bindings"])
        request(second, "shortcuts.save", bindings={"focus": "KeyF"}, revision=0)
        self.assertEqual(read_object(folder / "shortcuts.json")["bindings"]["focus"], "KeyF")
        self.assertEqual(self.session.state()["shortcuts"]["bindings"]["focus"], "KeyJ")


if __name__ == "__main__":
    unittest.main()
