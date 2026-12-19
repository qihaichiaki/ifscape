"""Offline staging, inherited defaults, recovery and lossless writeback."""

from pathlib import Path
import shutil
import sys
from types import SimpleNamespace
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from apps.studio.session import Session
from apps.studio.tests.environment import studio_home, template
from toolchain.build.identity import identify
from toolchain.projects.project import Problem, Project, read_object, write_json


class Staging(unittest.TestCase):
    def setUp(self):
        self.home = studio_home(self)
        self.root = self.home / "三维 布景"
        shutil.copytree(ROOT / "templates/basic3d", self.root)
        self.project = Project.load(str(self.root))
        self.file = self.root / self.project.game["scene"]
        scene = read_object(self.file)
        scene.pop("environment", None)
        scene["ocean"] = {"height": -1}
        scene["prefabs"] = {"lamp": {"light": {"color": "#ffce99", "intensity": 6}}}
        scene["entities"].extend(
            [
                {"id": "a/b~c", "prefab": "lamp"},
                {"id": "other", "prefab": "lamp", "light": {"range": 4}},
            ]
        )
        write_json(self.file, scene)
        self.source = self.file.read_bytes()

    def test_sparse_light_save_undo_and_resave(self):
        session = Session(self.project)
        doc = session.doc
        self.assertEqual(doc.current["environment"]["exposure"], 0)
        self.assertEqual(doc.current["environment"]["shadowSoftness"], 0)
        self.assertEqual(doc.current["entities"]["a/b~c"]["light"]["range"], 8)
        self.assertEqual(doc.current["entities"]["other"]["light"]["range"], 4)
        self.assertEqual(doc.current["ocean"]["reflection"], 1)
        paths = {
            "/environment/exposure": -0.5,
            "/environment/shadowCascades": 2,
            "/entities/a~1b~0c/light/intensity": 0,
            "/entities/other/light/range": 5,
            "/ocean/clarity": 8,
            "/camera3d/fov": 51,
        }
        doc.edit({"changes": [{"path": p, "value": v} for p, v in paths.items()]}, "cli")
        self.assertEqual(len(doc.undo), 1)
        self.assertEqual(len(doc.diff()), len(paths))
        self.assertEqual(doc.current["entities"]["other"]["light"]["intensity"], 6)
        self.assertEqual(doc.current["entities"]["a/b~c"]["light"]["color"], "#ffce99")
        self.assertNotIn("environment", doc.first[doc.scene])
        self.assertEqual(self.source, self.file.read_bytes())
        session.save({"stamp": session.stamp, "content": doc.content}, "cli")
        saved = read_object(self.file)
        self.assertEqual(saved["environment"], {"exposure": -0.5, "shadowCascades": 2})
        self.assertEqual(saved["ocean"], {"height": -1, "clarity": 8})
        self.assertEqual(saved["entities"][-2]["light"], {"intensity": 0})
        self.assertEqual(saved["entities"][-1]["light"], {"range": 5})
        self.assertEqual(saved["prefabs"], doc.first[doc.scene]["prefabs"])
        self.assertFalse(doc.diff())
        doc.travel(True)
        session.save({"stamp": session.stamp, "content": doc.content}, "cli")
        self.assertEqual(self.file.read_bytes(), self.source)
        doc.travel(False)
        self.assertEqual(doc.docs[doc.scene], saved)

    def test_invalid_trial_is_atomic(self):
        doc = Session(self.project).doc
        original = doc.content
        for path, value in (
            ("/environment/shadowCascades", 1.5),
            ("/environment/exposure", 13),
            ("/environment/fogEnd", 4),
            ("/environment/direction", [0, 0, 0]),
            ("/entities/cube/light/range", 2),
            ("/entities/other/light/cone", 90),
            ("/entities/other/light/softness", -1),
            ("/ocean/clarity", 0),
            ("/ocean/reflection", 1.1),
        ):
            with self.subTest(path=path), self.assertRaises(Problem):
                doc.edit(
                    {"changes": [{"path": "/environment/saturation", "value": 0.4}, {"path": path, "value": value}]},
                    "ui",
                )
            self.assertEqual(doc.content, original)
            self.assertFalse(doc.undo or doc.overrides)
        self.assertEqual(doc.preview()[doc.scene], self.source)
        with self.assertRaises(Problem):
            Session(template("basic3d")).doc.edit({"path": "/ocean/height", "value": 0}, "cli")

    def test_selection_primary_and_validation(self):
        session = Session(self.project)
        session.select({"ids": ["cube", "other", "a/b~c"]})
        self.assertEqual(session.state()["selection"], "a/b~c")
        session.runtime = {"entities": {"temporary": {}}}
        for args in (
            {"ids": ["cube", "cube"]},
            {"id": "cube", "ids": ["cube"]},
            {"ids": ["temporary", "cube"]},
            {"ids": ["other", "missing"]},
            {"ids": [None]},
            {"ids": [""]},
            {"ids": {}},
        ):
            with self.subTest(args=args), self.assertRaises(Problem):
                session.select(args)
        self.assertEqual(session.state()["selectedIds"], ["cube", "other", "a/b~c"])
        session.select({"id": "temporary"})
        self.assertEqual(session.state()["selectedIds"], ["temporary"])
        session.select({"ids": []})
        self.assertEqual(session.selection, "")
        with self.assertRaises(Problem):
            Session(template("2d")).select({"ids": ["one", "two"]})

    def test_many_groups_recover_then_discard_as_one_undo(self):
        data = read_object(self.file)
        ids = [f"actor{i}" for i in range(65)]
        data["entities"] += [{"id": key} for key in ids]
        write_json(self.file, data)
        args = SimpleNamespace(collaborate=True)
        with mock.patch("apps.studio.session.project_host", return_value=(None, identify(self.project))):
            session = Session(self.project, args)
            session.select({"ids": ids[:64]})
            with self.assertRaises(Problem):
                session.select({"ids": ids})
            rows = [
                {"path": f"/entities/{name}/{field}", "value": [1, 2, 3]}
                for name in ids
                for field in ("position", "rotation")
            ]
            with self.assertRaises(Problem):
                session.doc.edit({"changes": rows}, "cli")
            session.doc.edit({"changes": rows[:128]}, "ui")
            session.doc.edit({"changes": rows[128:]}, "ui")
            session.persist()
            restored = Session(self.project, args)
        self.assertEqual(restored.selected_ids, ids[:64])
        self.assertEqual(restored.doc.content, session.doc.content)
        self.assertEqual(len(restored.doc.overrides), 130)
        restored.modify("discard", {}, "ui")
        self.assertFalse(restored.doc.overrides)
        restored.modify("undo", {}, "ui")
        self.assertEqual(restored.doc.content, session.doc.content)


if __name__ == "__main__":
    unittest.main()
