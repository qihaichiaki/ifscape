"""External hierarchies remain sparse through edits, copies, reloads and recovery."""

import shutil
import unittest

from apps.studio.session import Session
from apps.studio.tests.environment import studio_home
from toolchain.projects.project import ROOT, Problem, Project, read_object, write_json


GATE = "assets/kits/gate.prefab.json"
LAMP = "assets/kits/lamp.prefab.json"
ROOT_ID = "east/01"
CHILD = ROOT_ID + "/beam/lamp~1"
INTENSITY = "/entities/east~101~1beam~1lamp~01/light/intensity"


def make_gate(game):
    path = game.path
    write_json(
        path / LAMP,
        {
            "light": {"color": "#ffc16f", "intensity": 12, "range": 6},
            "mesh": {"model": "@sphere", "materials": {"*": {"color": "#ff9500", "roughness": 0.45}}},
            "position": [0, 1, 0],
        },
    )
    write_json(
        path / GATE,
        {
            "body3d": {"shape": "box", "type": "static", "size": [4, 2, 1]},
            "children": {
                "beam": {
                    "position": [0, 2, 0],
                    "mesh": {"model": "@cube"},
                    "children": {"lamp~1": {"source": LAMP}},
                },
                "panel": {"mesh": {"model": "@cube"}, "position": [0, 0, 1]},
            },
        },
    )
    scene = path / game.game["scene"]
    write_json(
        scene,
        {
            "name": "灯廊",
            "camera3d": {"eye": [6, 5, 10], "target": [0, 1, 0]},
            "prefabs": {"Gate": {"source": GATE}},
            "entities": [
                {"id": ROOT_ID, "prefab": "Gate", "position": [1, 0, 0], "children": {"panel": None}},
                {"id": "west", "prefab": "Gate", "position": [-2, 0, 0]},
            ],
        },
    )
    return scene


class PrefabInstances(unittest.TestCase):
    def setUp(self):
        root = studio_home(self) / "灯廊"
        shutil.copytree(ROOT / "templates/basic3d", root)
        self.game = Project.load(str(root))
        self.scene = make_gate(self.game)
        self.files = {file: (root / file).read_bytes() for file in (GATE, LAMP)}
        self.raw = self.scene.read_bytes()
        self.s = Session(self.game)

    def op(self, op, **args):
        s = self.s
        return s.request(
            {"op": op, "args": args, "v": 1, "session": s.id, "copy": s.project.copy_id, "base": s.revision}
        )

    def save(self):
        return self.op("save", stamp=self.s.stamp, content=self.s.doc.content)

    def test_read_and_sparse_write(self):
        doc = self.op("document")
        self.assertEqual(doc["world"][CHILD]["position"], [1, 3, 0])
        self.assertNotIn(ROOT_ID + "/panel", doc["values"]["entities"])
        self.assertIn("west/panel", doc["values"]["entities"])
        source = self.op("source", id=CHILD)
        self.assertEqual(source["origin"], "scene")
        self.assertEqual(source["instance"]["root"], ROOT_ID)
        self.assertEqual(source["instance"]["path"], "/children/beam/children/lamp~01")
        self.assertEqual(source["instance"]["file"], GATE)
        self.assertEqual(source["fields"], {})
        self.assertEqual(source["sourcePath"], "/entities/0/children/beam/children/lamp~01")
        self.assertEqual(source["origins"], [LAMP + "#", GATE + "#/children/beam/children/lamp~01"])
        lamps = self.op("lighting", query="Gate")["items"]
        self.assertEqual([row["instance"]["root"] for row in lamps], [ROOT_ID, "west"])
        self.assertEqual(self.op("colliders", ids=[ROOT_ID])["items"][0]["inherited"]["size"], [4, 2, 1])
        self.op("select", id=CHILD)
        self.op("edit", path=INTENSITY, value=23)
        self.assertEqual(
            self.op("source", id=CHILD)["origins"][-1], self.game.game["scene"] + "#" + source["sourcePath"]
        )
        self.op("edit", path=INTENSITY.replace("light/intensity", "mesh/materials/*"), value={"roughness": 0.45})
        self.assertEqual(self.op("diff")["changes"][0]["before"], 12)
        self.assertEqual(self.s.doc.current["entities"]["west/beam/lamp~1"]["light"]["intensity"], 12)
        self.save()
        data = read_object(self.scene)
        self.assertEqual(data["prefabs"], {"Gate": {"source": GATE}})
        self.assertEqual(
            data["entities"][0]["children"],
            {
                "panel": None,
                "beam": {
                    "children": {"lamp~1": {"light": {"intensity": 23}, "mesh": {"materials": {"*": {"color": None}}}}}
                },
            },
        )
        self.assertTrue(all((self.game.path / name).read_bytes() == value for name, value in self.files.items()))
        self.op("undo")
        self.op("undo")
        self.save()
        self.assertEqual(self.scene.read_bytes(), self.raw)

    def test_place_copy_edit_remove(self):
        self.assertEqual(self.op("catalog", query="Gate")["items"][0]["source"], "prefab:Gate")
        self.op("compose", add=[{"id": "north", "source": "prefab:Gate", "position": [0, 1, -3]}])
        lamp = "north/beam/lamp~1"
        self.op("edit", path=INTENSITY.replace("east~101", "north"), value=17)
        self.assertEqual(len(self.op("diff")["changes"]), 1)
        self.assertEqual(self.op("document")["created"][lamp]["light"]["intensity"], 12)
        result = self.op("compose", copy={"ids": ["north"], "step": [3, 0, 0]})
        self.assertEqual(len(result["created"]), 1)
        clone = result["created"][0]
        self.assertEqual(self.s.doc.current["entities"][clone + "/beam/lamp~1"]["light"]["intensity"], 17)
        self.assertEqual(self.s.doc.rows[clone]["prefab"], "Gate")
        self.op("compose", remove={"ids": ["north"], "subtree": True})
        self.assertNotIn(lamp, self.s.doc.current["entities"])
        self.op("undo")
        self.assertEqual(self.s.doc.current["entities"][lamp]["light"]["intensity"], 17)
        self.op("select", id=CHILD)
        for request in ({"copy": {"ids": [CHILD]}}, {"remove": {"ids": [CHILD], "subtree": True}}):
            with self.assertRaises(Problem) as caught:
                self.op("compose", **request)
            self.assertEqual(caught.exception.code, "prefab_member")
        self.save()
        self.assertEqual(len(read_object(self.scene)["entities"]), 4)

    def test_historical_ids_and_parent_links(self):
        self.op("compose", add=[{"id": "garden/beam", "source": "@cube"}])
        self.op("compose", remove={"ids": ["garden/beam"]})
        with self.assertRaises(Problem) as caught:
            self.op("compose", add=[{"id": "garden", "source": "prefab:Gate"}])
        self.assertEqual(caught.exception.code, "duplicate_id")
        self.op("undo")
        self.assertEqual(self.s.doc.instances.owner("garden/beam"), "garden/beam")
        self.op("compose", add=[{"id": "ribbon", "source": "@cube", "parent": CHILD}])
        result = self.op("compose", copy={"ids": [ROOT_ID]})
        gate, ribbon = result["created"]
        self.assertEqual(self.s.doc.rows[ribbon]["parent"], gate + "/beam/lamp~1")
        self.op("edit", path=INTENSITY.replace("east~101", gate), value=9)
        restored = Session(self.game).doc
        restored.edit({"changes": self.s.doc.diff()}, "recovery", recovery=True)
        self.assertEqual(restored.docs, self.s.doc.docs)

    def test_changed_dependency_never_silently_rebases(self):
        self.op("edit", path=INTENSITY, value=18)
        node = self.game.path / LAMP
        altered = read_object(node)
        altered["light"]["intensity"] = 24
        write_json(node, altered)
        next_bytes = node.read_bytes()
        self.assertEqual(self.op("resources.scan")["blocked"]["code"], "source_conflict")
        self.op("edit", path="/entities/east~101/position", value=[2, 0, 0])
        self.assertEqual(self.s.doc.current["entities"]["west/beam/lamp~1"]["light"]["intensity"], 12)
        with self.assertRaises(Problem) as caught:
            self.save()
        self.assertEqual(caught.exception.code, "source_conflict")
        self.assertEqual(node.read_bytes(), next_bytes)
        self.assertEqual(self.scene.read_bytes(), self.raw)
        self.assertEqual(Session(self.game).doc.current["entities"][CHILD]["light"]["intensity"], 24)
