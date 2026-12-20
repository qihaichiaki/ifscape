"""Scene-qualified authoring, recovery and stale runtime protection."""

import shutil
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from apps.studio.document import Document
from apps.studio.session import Session
from apps.studio.tests.environment import ROOT, studio_home
from toolchain.build.identity import identify
from toolchain.projects.project import Problem, Project, read_object, write_json

ENTRY = "scenes/main.json"
OTHER = "scenes/楼上/钟室.json"
POSITION = "/entities/cube/position"


class SceneFiles(unittest.TestCase):
    def setUp(self):
        self.root = studio_home(self) / "house"
        shutil.copytree(ROOT / "templates/basic3d", self.root)
        self.room = self.root / OTHER
        self.room.parent.mkdir()
        scene = read_object(self.root / ENTRY)
        scene.update(name="钟室", prefabs={"brass": {"mesh": {"model": "@sphere"}}})
        scene["entities"] = [{"id": "cube", "position": [4, 0, 0], "prefab": "brass"}, {"id": "bell"}]
        write_json(self.room, scene)
        self.original = self.room.read_bytes()
        self.project = Project.load(str(self.root))
        self.session = Session(self.project)

    def op(self, op, **args):
        s = self.session
        return s.request(
            {"v": 1, "session": s.id, "copy": s.project.copy_id, "base": s.revision, "op": op, "args": args}
        )

    def error(self, code, op, **args):
        with self.assertRaises(Problem) as exc:
            self.op(op, **args)
        self.assertEqual(exc.exception.code, code)

    def test_lookup_explicit_file_and_guarded_switch(self):
        s = self.session
        self.assertEqual(self.op("scenes")["scenes"], sorted((OTHER, ENTRY)))
        first = self.op("source", id="cube")
        second = self.op("source", id="cube", scene=OTHER)
        self.assertEqual(first["fields"]["mesh"]["model"], "@cube")
        self.assertEqual(second["prefab"]["mesh"]["model"], "@sphere")
        self.assertEqual(second["index"], 0)
        self.assertEqual(s.doc.scene, ENTRY)
        self.error("unknown_entity", "scene.open", scene=OTHER, id="ground")
        self.assertEqual(s.doc.scene, ENTRY)
        self.op("view", hidden=["cube"])
        self.op("bookmark", name="门厅")
        self.op("scene.open", scene=OTHER, id="cube")
        self.assertFalse(s.view["hidden"])
        self.assertFalse(s.bookmarks)
        self.error("wrong_scene", "edit", path=POSITION, value=[6, 0, 0], file=ENTRY)
        self.op("edit", path=POSITION, value=[6, 0, 0])
        self.error("unsaved", "scene.open", scene=ENTRY)
        self.assertEqual(s.doc.diff()[0]["file"], OTHER)
        self.op("save", stamp=s.stamp, content=s.doc.content)
        self.op("scene.open", scene=ENTRY)
        self.assertEqual(s.view["hidden"], ["cube"])
        self.assertEqual(s.bookmarks[0]["name"], "门厅")
        self.assertEqual(s.library.bootstrap()[OTHER]["entities"][0]["position"], [6, 0, 0])
        self.op("scene.open", scene=OTHER)
        self.op("undo")
        self.op("save", stamp=s.stamp, content=s.doc.content)
        self.assertEqual(self.room.read_bytes(), self.original)

    def test_transaction_preview_and_targeted_write(self):
        before = (self.root / ENTRY).read_bytes()
        s = self.session
        stamp = s.stamp
        plan = self.op("plan", scene=OTHER, add=[{"source": "prefab:brass"}])
        self.assertEqual(plan["scene"], OTHER)
        self.assertEqual(plan["additions"][0]["prefab"], "brass")
        args = {"scene": OTHER, "changes": [{"path": POSITION, "value": [-2, 0, 0]}], "stamp": stamp}
        self.session = Session(self.project)
        preview = self.op("transaction", **args)
        self.assertEqual(self.room.read_bytes(), self.original)
        self.assertEqual(preview["changes"][0]["file"], OTHER)
        self.session = Session(self.project)
        self.op("transaction", **args, content=preview["content"], save=True)
        self.assertEqual(read_object(self.room)["entities"][0]["position"], [-2, 0, 0])
        self.assertEqual(before, (self.root / ENTRY).read_bytes())
        self.assertEqual(read_object(self.root / "game.json")["scene"], ENTRY)

    def test_arrival_is_transient_and_validated_before_switching(self):
        entry = {"gate": "west", "position": [1, 2, 3]}
        self.op("scene.open", scene=OTHER, arrival=entry)
        entry["gate"] = "changed"
        revision = self.session.revision
        for bad in ([], None, {"x": float("inf")}, {"xs": [0] * 16384}):
            self.error("invalid_script", "scene.open", scene=ENTRY, arrival=bad)
        current = self.session.state()
        self.assertEqual(current["revision"], revision)
        self.assertEqual(current["editorScene"], OTHER)
        self.assertEqual(current["editorArrival"]["gate"], "west")
        self.assertNotIn("editorArrival", Session(self.project).state())
        self.op("scene.open", scene=ENTRY)
        self.assertNotIn("editorArrival", self.session.state())
        self.assertEqual(self.room.read_bytes(), self.original)

    def test_late_samples_cannot_change_edit_target(self):
        s = self.session
        s.client = "browser"

        def sync(scene, sample):
            return s.sync(
                {
                    "clientId": s.client,
                    "copy": self.project.copy_id,
                    "revision": s.revision,
                    "sample": sample,
                    "route": ENTRY,
                    "runtime": {"content": s.doc.content, "scene": scene, "entities": {"cube": {}, "flash": {}}},
                }
            )

        self.op("select", id="cube")
        self.assertEqual(sync(OTHER, 3)["navigation"]["scene"], OTHER)
        self.assertFalse(s.selection)
        sync(ENTRY, 2)
        self.assertEqual(s.route, OTHER)
        self.assertEqual(self.op("source", id="cube")["scene"], OTHER)
        self.assertEqual(self.op("source", id="flash")["origin"], "runtime")
        self.error("wrong_scene", "edit", path=POSITION, value=[6, 0, 0])
        self.error("wrong_scene", "compose", remove={"ids": ["cube"]})
        self.error("wrong_scene", "applyCamera")
        self.assertFalse(s.doc.diff())
        # An empty heartbeat may overtake a preview publication before
        # saving. It has no frame with which to replace the latter.
        s.sync({"clientId": s.client, "copy": self.project.copy_id, "revision": s.revision, "sample": 5})
        sync(ENTRY, 4)
        self.assertEqual(s.selection, "cube")
        self.assertEqual(s.route, s.doc.scene)

    def test_recovery_never_applies_to_duplicate_id_in_entry(self):
        args = SimpleNamespace(collaborate=True)
        with patch("apps.studio.session.project_host", return_value=(None, identify(self.project))):
            self.session = Session(self.project, args)
            self.op("view", solo=["cube"])
            self.op("scene.open", scene=OTHER, id="cube")
            self.op("edit", path=POSITION, value=[6, 0, 0])
            self.session = Session(self.project, args)
            s = self.session
            self.assertEqual(s.doc.scene, OTHER)
            self.assertEqual(s.doc.current["entities"]["cube"]["position"], [6, 0, 0])
            self.assertEqual(s.doc.diff()[0]["file"], OTHER)
            self.assertEqual(s.selection, "cube")
            self.op("discard")
            self.op("scene.open", scene=ENTRY)
            self.assertEqual(s.view["solo"], ["cube"])
            self.assertEqual(s.doc.current["entities"]["cube"]["position"], [0, 0.9, 0])
            self.assertEqual(self.room.read_bytes(), self.original)

    def test_unknown_and_changed_files(self):
        for path in (
            "scenes/../game.json",
            "scenes//main.json",
            "assets/config.json",
            "scenes/../scenes/main.json",
            "scenes/x\\..\\main.json",
            "scenes/x:y.json",
            "scenes/a\0.json",
        ):
            self.error("unknown_scene", "scene.open", scene=path)
            with self.assertRaises(Problem):
                Document(self.project, path)
        self.op("source", scene=OTHER)
        self.room.write_bytes(self.original + b"\n")
        self.error("source_conflict", "scene.open", scene=OTHER)
        self.assertEqual(self.session.doc.scene, ENTRY)
        self.assertEqual(self.room.read_bytes(), self.original + b"\n")


if __name__ == "__main__":
    unittest.main()
