"""Offline animation edits share validation, recovery and writeback with Studio."""

import shutil
import unittest

from apps.studio.tests.environment import ROOT, studio_home
from apps.studio.session import Session
from toolchain.projects.project import Problem, Project, read_object, write_json


class Animation(unittest.TestCase):
    def setUp(self):
        root = studio_home(self) / "动作"
        shutil.copytree(ROOT / "templates/basic3d", root)
        self.project = Project.load(str(root))
        self.path = root / self.project.game["scene"]
        scene = read_object(self.path)
        scene["prefabs"] = {
            "marionette": {
                "mesh": {
                    "model": "assets/close.gltf",
                    "lodModel": "assets/far.gltf",
                    "lodDistance": 30,
                    "animation": "idle",
                    "loop": False,
                }
            }
        }
        scene["entities"] += [
            {"id": "a/1", "prefab": "marionette"},
            {"id": "b", "prefab": "marionette"},
        ]
        # Sufficient to inspect the clip names, including the fallback for
        # an unnamed track. Rendering actual rigs is covered by motion.py.
        for name, extra in (("close", [{"name": "hero"}]), ("far", [])):
            animations = [{"name": "idle"}, {"name": "挥手"}, {}, *extra]
            write_json(root / f"assets/{name}.gltf", {"asset": {"version": "2.0"}, "animations": animations})
        write_json(self.path, scene)
        self.s = Session(self.project)
        self.doc = self.s.doc
        self.mesh = "/entities/a~11/mesh/"

    def test_instance_blend_round_trip(self):
        before = self.path.read_bytes()
        keys = {
            "time": -0.085,
            "speed": -1.2,
            "loop": True,
            "animation": "挥手",
            "blendAnimation": "2",
            "blendTime": 0.25,
            "blendLoop": False,
            "blendWeight": 0.38,
            "fadeSeconds": 0.12,
            "blendSpeed": 0.5,
        }
        self.doc.edit({"changes": [{"path": self.mesh + k, "value": v} for k, v in keys.items()]}, "cli")
        self.assertEqual(len(self.doc.undo), 1)
        self.s.save({"stamp": self.s.stamp, "content": self.doc.content}, "ui")
        scene = read_object(self.path)
        self.assertEqual(scene["entities"][-2]["mesh"], keys)
        self.assertNotIn("mesh", scene["entities"][-1])
        self.assertEqual(scene["prefabs"]["marionette"]["mesh"]["animation"], "idle")
        self.doc.travel(True)
        self.s.save({"stamp": self.s.stamp, "content": self.doc.content}, "ui")
        self.assertEqual(self.path.read_bytes(), before)

    def test_reject_entire_edit(self):
        initial = self.doc.content
        for field, value in (
            ("animation", "hero"),
            ("blendAnimation", "missing"),
            ("loop", 1),
            ("speed", False),
            ("blendWeight", 0.38),
            ("fadeSeconds", -1),
            ("model", "assets/far.gltf"),
            ("time", float("nan")),
        ):
            bad = {"changes": [{"path": self.mesh + "time", "value": 0.3}, {"path": self.mesh + field, "value": value}]}
            with self.subTest(field=field), self.assertRaises(Problem):
                self.doc.edit(bad, "cli")
        with self.assertRaises(Problem):
            self.doc.edit({"path": "/entities/cube/mesh/animation", "value": "hero"}, "ui")
        self.assertEqual(self.doc.content, initial)
        self.assertFalse(self.doc.undo)
