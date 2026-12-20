"""Local Studio contract tests. Every write goes into a disposable copy."""
import json
import math
from pathlib import Path
import shutil
import stat
import sys
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from apps.studio.document import Document
from apps.studio.session import Session
from apps.studio.service import browser_state
from apps.studio.transforms import world_fields
from apps.studio import writeback
from apps.studio.tests.environment import studio_home
from toolchain.projects.project import Project, Problem, read_object, write_json


class Documents(unittest.TestCase):
    def setUp(self):
        self.home = studio_home(self)
        self.root = self.home / "二维 工作副本"
        shutil.copytree(ROOT / "templates/2d", self.root)
        self.project = Project.load(str(self.root))
        self.config = self.root / "game.json"
        self.scene = self.root / self.project.game["scene"]

    def failure(self, code, function, *args):
        with self.assertRaises(Problem) as exc:
            function(*args)
        self.assertEqual(exc.exception.code, code, exc.exception.details)

    def test_parent_coordinates_and_grouping(self):
        scene = read_object(self.scene)
        scene["entities"].extend([
            {"id": "a", "position": [1, 2, 3], "scale": [2, 4, 3], "rotation": [0, 0, 90]},
            {"id": "b", "parent": "a", "rotation": [-13, -27, 40], "scale": [1, 2, 1]},
            {"id": "c", "parent": "b"}])
        write_json(self.scene, scene)
        doc = Document(self.project)
        values = {"position": [127, 401, 2], "rotation": [35, -12, 67], "scale": [-4, 3, 6]}
        doc.edit({"space": "world", "changes": [
            {"path": "/entities/c/" + k, "value": v} for k, v in values.items()]}, "cli")
        self.assertEqual(len(doc.undo), 1)
        for k, v in values.items():
            self.assertLess(math.dist(world_fields(doc.current["entities"])["c"][k], v), .0001)
        doc.travel(True)
        self.assertEqual(doc.diff(), [])
        doc.travel(False)
        self.assertEqual(len(doc.diff()), 3)

    def test_pristine_baseline_is_shared_only_until_an_edit(self):
        model = Session(self.project)
        doc = model.doc
        original = self.scene.read_bytes()
        with mock.patch("apps.studio.writeback.patched", side_effect=AssertionError("rewrote a pristine file")):
            copy = doc.preview()
            copy.clear()
            self.assertEqual(doc.preview()[doc.scene], original)
        full = model.state(True)
        compact = browser_state(full)["document"]
        self.assertTrue(compact["sharedBaseline"])
        self.assertNotIn("source", compact)
        self.assertNotIn("originalWorld", compact)
        initial = full["document"]
        self.assertEqual(initial["originalWorld"], compact["world"])
        self.assertEqual(initial["source"], compact["values"])
        self.assertNotIn("sharedBaseline", initial)
        doc.edit({"path": "/entities/two/position", "value": [8, 9, 10]}, "cli")
        changed = browser_state(model.state(True))["document"]
        self.assertNotIn("sharedBaseline", changed)
        self.assertEqual(changed["originalWorld"], initial["world"])
        self.assertNotEqual(changed["world"], initial["world"])
        self.assertEqual(changed["source"], initial["values"])
        self.assertNotEqual(changed["values"], initial["values"])
        self.assertEqual(self.scene.read_bytes(), original)
        model.save({"stamp": model.stamp, "content": doc.content}, "cli")
        self.assertTrue(browser_state(model.state(True))["document"]["sharedBaseline"])
        self.assertEqual(doc.preview()[doc.scene], self.scene.read_bytes())
        doc.travel(True)
        reverted = browser_state(model.state(True))["document"]
        self.assertNotIn("sharedBaseline", reverted)
        self.assertEqual(reverted["originalWorld"], changed["world"])
        self.assertEqual(doc.preview()[doc.scene], original)

    def test_large_scene_offsets_address_the_first_source_across_save_and_undo(self):
        data = read_object(self.scene)
        data["entities"].extend({"id": f"树{i}", "position": [i, 1, 0]} for i in range(300))
        raw = json.dumps(data, ensure_ascii=False, indent=3).replace("\n", "\r\n").encode()
        self.scene.write_bytes(raw)
        model = Session(self.project)
        doc = model.doc
        self.assertIsNone(doc.row_offsets.ends)
        doc.edit({"path": "/entities/树299/position", "value": [42, 1, 0]}, "ui")
        first = doc.preview()[doc.scene]
        self.assertIsNotNone(doc.row_offsets.ends)
        self.assertEqual(first, writeback.patched(raw, data, doc.docs[doc.scene]))
        model.save({"stamp": model.stamp, "content": doc.content}, "cli")
        self.assertEqual(self.scene.read_bytes(), first)
        doc.edit({"path": "/entities/树0/position", "value": [733, 1, 0]}, "ui")
        second = doc.preview()[doc.scene]
        self.assertEqual(second, writeback.patched(raw, data, doc.docs[doc.scene]))
        doc.travel(True)
        self.assertEqual(doc.preview()[doc.scene], first)
        doc.travel(True)
        self.assertEqual(doc.preview()[doc.scene], raw)
        doc.travel(False)
        doc.travel(False)
        self.assertEqual(doc.preview()[doc.scene], second)
        self.assertEqual(self.scene.read_bytes(), first)

    def test_lossless_save_and_revert_across_save(self):
        before = self.config.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
        self.config.write_bytes(before)
        scene = self.scene.read_bytes()
        model = Session(self.project)
        doc = model.doc
        doc.edit(
            {
                "changes": [
                    {"path": "/config/speed", "value": 276},
                    {"path": "/entities/two/rotation", "value": [0, 0, 7]},
                ]
            },
            "ui",
        )
        reply = model.save({"stamp": model.stamp, "content": doc.content}, "cli")
        self.assertEqual(self.config.read_bytes(), before.replace(b'"speed": 360', b'"speed": 276'))
        self.assertEqual(
            self.scene.read_bytes(),
            scene.replace(
                b'"prefab": "star", "position": [690, 360, 0]}',
                b'"prefab": "star", "position": [690, 360, 0], "rotation": [0, 0, 7]}',
            ),
        )
        self.assertFalse(doc.diff())
        reopened = Session(Project.load(str(self.root)))
        self.assertEqual(reopened.recent["id"], reply["saved"]["id"])
        self.assertEqual(reopened.doc.current["entities"]["two"]["rotation"], [0, 0, 7])
        doc.travel(True)
        self.assertEqual(len(doc.diff()), 2)
        model.save({"stamp": model.stamp, "content": doc.content}, "ui")
        self.assertEqual(self.scene.read_bytes(), scene)
        self.assertEqual(self.config.read_bytes(), before)
        doc.travel(False)
        self.assertEqual(len(doc.diff()), 2)

    def test_conflict_keeps_draft_and_external_edit(self):
        model = Session(self.project)
        model.doc.edit({"path": "/config/speed", "value": 260}, "ui")
        pending = {"stamp": model.stamp, "content": model.doc.content}
        self.scene.write_bytes(self.scene.read_bytes() + b"  \n")
        another = self.scene.read_bytes()
        self.failure("source_conflict", model.save, pending, "cli")
        self.assertEqual(self.scene.read_bytes(), another)
        self.assertEqual(model.doc.diff()[0]["value"], 260)
        self.assertEqual(read_object(self.config)["config"]["speed"], 360)

    def test_partial_replace_rolls_back(self):
        model = Session(self.project)
        old = [self.config.read_bytes(), self.scene.read_bytes()]
        model.doc.edit(
            {"changes": [{"path": "/config/speed", "value": 276}, {"path": "/entities/one/scale", "value": [2, 2, 1]}]},
            "cli",
        )
        replace = writeback.substitute
        calls = []

        def interrupt(file, *args):
            calls.append(file)
            if len(calls) == 2:
                raise OSError("synthetic disconnect")
            replace(file, *args)

        with mock.patch.object(writeback, "substitute", side_effect=interrupt), self.assertRaises(OSError):
            model.save({"stamp": model.stamp, "content": model.doc.content}, "cli")
        self.assertEqual(calls, [self.config, self.scene, self.config])
        self.assertEqual([self.config.read_bytes(), self.scene.read_bytes()], old)
        self.assertEqual(len(model.doc.diff()), 2)

    def test_read_only_is_not_overridden(self):
        model = Session(self.project)
        model.doc.edit({"path": "/config/speed", "value": 270}, "cli")
        self.config.chmod(stat.S_IREAD)
        try:
            self.failure("read_only", model.save, {"stamp": model.stamp, "content": model.doc.content}, "ui")
        finally:
            self.config.chmod(stat.S_IWRITE | stat.S_IREAD)
        self.assertEqual(read_object(self.config)["config"]["speed"], 360)

    def test_stale_and_invalid_stay_atomic(self):
        model = Session(self.project)
        def request(op, args, base=0, version=1):
            return model.request({"op": op, "args": args, "base": base, "v": version,
                                  "session": model.id, "copy": self.project.copy_id})
        self.failure("protocol_version", request, "state", {}, 0, 2)
        self.failure("invalid_edit", request, "edit", {"changes": [
            {"path": "/config/speed", "value": 300}, {"path": "/entities/sky/scale", "value": [0, 1, 1]}]})
        self.failure("invalid_edit", request, "view", {"camera": {"zoom": 0}})
        self.failure("generated_entity", request, "edit", {"path": "/entities/temp/position", "value": [0, 1, 2]})
        self.assertFalse(request("state", {})["dirty"])
        request("view", {"camera": {"zoom": 2}})
        self.failure("stale_revision", request, "applyCamera", {})
        self.assertFalse(request("state", {})["dirty"])
        request("applyCamera", {}, 1)
        self.assertEqual(request("diff", {})["changes"][0]["path"], "/camera2d/zoom")
        self.failure("source_conflict", request, "save", {}, 2)


if __name__ == "__main__":
    unittest.main()
