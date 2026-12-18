"""Local Studio contract tests. Every write goes into a disposable copy."""
import math
import os
from pathlib import Path
import shutil
import stat
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from apps.studio.document import Document
from apps.studio.session import Session
from apps.studio.transforms import world_fields
from apps.studio import writeback
from toolchain.projects.project import Project, Problem, read_object, scratch_dir, write_json


class Documents(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=scratch_dir())
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        env = mock.patch.dict(os.environ, IFSCAPE_HOME=str(self.home))
        env.start()
        self.addCleanup(env.stop)
        self.root = self.home / "云笺 工作副本"
        shutil.copytree(ROOT / "examples/skyway", self.root)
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

    def test_lossless_save_and_revert_across_save(self):
        before = self.config.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
        self.config.write_bytes(before)
        scene = self.scene.read_bytes()
        model = Session(self.project)
        doc = model.doc
        doc.edit({"changes": [{"path": "/config/speed", "value": 276},
                              {"path": "/entities/wind2/rotation", "value": [0, 0, 7]}]}, "ui")
        reply = model.save({"stamp": model.stamp, "content": doc.content}, "cli")
        self.assertEqual(self.config.read_bytes(), before.replace(b'"speed": 240', b'"speed": 276'))
        self.assertEqual(self.scene.read_bytes(), scene.replace(
            b'[752, 200, 0], "prefab": "gust"}', b'[752, 200, 0], "prefab": "gust", "rotation": [0, 0, 7]}'))
        self.assertFalse(doc.diff())
        reopened = Session(Project.load(str(self.root)))
        self.assertEqual(reopened.recent["id"], reply["saved"]["id"])
        self.assertEqual(reopened.doc.current["entities"]["wind2"]["rotation"], [0, 0, 7])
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
        self.assertEqual(read_object(self.config)["config"]["speed"], 240)

    def test_partial_replace_rolls_back(self):
        model = Session(self.project)
        old = [self.config.read_bytes(), self.scene.read_bytes()]
        model.doc.edit({"changes": [{"path": "/config/speed", "value": 276},
                                     {"path": "/entities/wind1/scale", "value": [2, 2, 1]}]}, "cli")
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
        self.assertEqual(read_object(self.config)["config"]["speed"], 240)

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
