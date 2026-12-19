"""Material slots, prefab merging and minimal JSON edits across save/undo."""

from itertools import combinations
import json
from pathlib import Path
import shutil
import sys
import unittest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from apps.studio.session import Session
from apps.studio.tests.environment import studio_home
from apps.studio.writeback import patched
from toolchain.projects.project import Problem, Project, read_object, write_json


class Materials(unittest.TestCase):
    def setUp(self):
        home = studio_home(self)
        root = home / "材质"
        shutil.copytree(ROOT / "templates/basic3d", root)
        self.project = Project.load(str(root))
        self.source = root / self.project.game["scene"]
        data = read_object(self.source)
        data["prefabs"] = {
            "lantern": {
                "mesh": {
                    "model": "@sphere",
                    "materials": {"*": {"sway": 0.5}, "silk": {"color": "#ffffff", "pin": True}},
                }
            },
        }
        data["entities"] += [
            {"id": "A/0", "prefab": "lantern", "mesh": {"materials": {"silk": {"roughness": 0.4}}}},
            {"id": "B", "prefab": "lantern"},
            {"id": "empty"},
        ]
        data["entities"][1]["mesh"]["materials"] = {
            "a/b~c": {"color": [0.2, 0.4, 0.6, 1], "metallic": 0.3},
            "*": {"emission": [1, 2, 3]},
        }
        write_json(self.source, data)
        self.original = self.source.read_bytes()
        self.session = Session(self.project)
        self.doc = self.session.doc

    def save(self):
        self.session.save({"stamp": self.session.stamp, "content": self.doc.content}, "cli")
        return read_object(self.source)

    def test_sparse_group_undo(self):
        self.assertEqual(self.doc.current["environment"]["wind"], [1, 0])
        self.assertEqual(self.doc.current["environment"]["samples"], 1)
        rows = [
            {"path": "/entities/A~10/mesh/materials/silk", "value": {"pin": True, "emission": [1.1, 2, 3]}},
            {"path": "/entities/B/mesh/materials/*", "value": None},
            {"path": "/entities/cube/mesh/materials/a~1b~0c", "value": {"color": "#eeaa22"}},
            {"path": "/entities/cube/mesh/materials/*", "value": None},
            {"path": "/entities/ground/mesh/materials/*", "value": {"scroll": [0.25, -0.1]}},
            {"path": "/environment/wind", "value": [-0.4, 1.2]},
            {"path": "/environment/samples", "value": 4},
        ]
        self.doc.edit({"changes": rows}, "ui")
        self.assertEqual(self.original, self.source.read_bytes())
        self.assertEqual(len(self.doc.diff()), len(rows))
        saved = self.save()
        entities = saved["entities"]
        self.assertEqual(saved["prefabs"], json.loads(self.original)["prefabs"])
        self.assertEqual(entities[0]["mesh"]["materials"], {"*": {"scroll": [0.25, -0.1]}})
        self.assertEqual(entities[1]["mesh"]["materials"], {"a/b~c": {"color": "#eeaa22"}})
        self.assertEqual(entities[2]["mesh"]["materials"], {"silk": {"color": None, "emission": [1.1, 2, 3]}})
        self.assertEqual(entities[3]["mesh"]["materials"], {"*": None})
        reopened = Session(Project.load(str(self.project.path)))
        for doc in (reopened.doc, self.doc):
            self.assertNotIn("*", doc.current["entities"]["B"]["mesh"]["materials"])
            self.assertEqual(doc.current["entities"]["A/0"]["mesh"]["materials"]["silk"], rows[0]["value"])
        self.doc.travel(True)
        self.save()
        self.assertEqual(self.original, self.source.read_bytes())
        self.doc.travel(False)
        self.assertEqual(self.save(), saved)

    def test_atomic_validation(self):
        initial = self.doc.content
        slot = "/entities/cube/mesh/materials/*"
        for path, value in (
            (slot, 2),
            (slot, []),
            (slot, {"sway": -1}),
            (slot, {"albedo": "..\\outside.png"}),
            (slot, {"orm": "assets/not-a-texture.png"}),
            (slot, {"surface": 0}),
            (slot, {"scroll": [1, 2, 3]}),
            (slot, {"color": "x"}),
            (slot, {"emission": [-1, 0, 0]}),
            (slot[:-1], {}),
            (slot + "/color", "#380000"),
            ("/entities/empty/mesh/materials/*", {}),
            ("/environment/samples", 3),
            ("/environment/wind", [1, 2, 3]),
        ):
            with self.subTest(path=path, value=value), self.assertRaises(Problem):
                self.doc.edit(
                    {"changes": [{"path": "/environment/samples", "value": 2}, {"path": path, "value": value}]}, "cli"
                )
            self.assertEqual(self.doc.content, initial)
        self.assertFalse(self.doc.diff())

    def test_masked_prefab_does_not_resurrect_sibling_slots(self):
        scene = read_object(self.source)
        scene["entities"][3]["mesh"] = {"materials": None}
        write_json(self.source, scene)
        self.session = Session(self.project)
        self.doc = self.session.doc
        self.doc.edit({"path": "/entities/B/mesh/materials/silk", "value": {"roughness": 0.5}}, "cli")
        self.save()
        self.assertEqual(self.doc.current["entities"]["B"]["mesh"]["materials"], {"silk": {"roughness": 0.5}})
        self.doc.travel(True)
        self.assertEqual(self.save(), scene)

    def test_describe_materials(self):
        def describe(key):
            return self.session.request(
                {
                    "v": 1,
                    "session": self.session.id,
                    "copy": self.project.copy_id,
                    "op": "materials",
                    "args": {"id": key},
                }
            )

        result = describe("A/0")
        self.assertEqual(result["path"], "/entities/A~10/mesh/materials/")
        self.assertEqual(result["overrides"]["silk"], {"color": "#ffffff", "pin": True, "roughness": 0.4})
        self.assertEqual(result["surfaces"], {"@sphere": []})
        with self.assertRaises(Problem):
            describe("empty")
        self.assertEqual(self.session.revision, 0)

    def test_json_deletions_keep_surviving_siblings(self):
        before = b'{\r\n  "a": [1,2],  "b": {"slot":1},\r\n\t"c": 0.06250,\n "d":null  }'
        old = json.loads(before)
        for n in range(len(old) + 1):
            for kept in combinations(old, n):
                new = {k: old[k] for k in kept}
                for append in ({}, {"extra": 3}):
                    expected = {**new, **append}
                    actual = patched(before, old, expected)
                    self.assertEqual(json.loads(actual), expected)
                    if "c" in new:
                        self.assertIn(b'"c": 0.06250', actual)


if __name__ == "__main__":
    unittest.main()
