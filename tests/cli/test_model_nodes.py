"""GLTF inventory, nested node selection, LOD and independent collider diagnostics."""

from argparse import ArgumentParser
from pathlib import Path
import tempfile
import unittest

from tests.regression.model_nodes import fixture
from toolchain.assets import art
from toolchain.assets.model_nodes import Layout
from toolchain.projects.project import Problem, read_object, scratch_dir, write_json
from toolchain.projects.validate import validate


class ModelNodes(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=scratch_dir())
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)
        self.project = fixture(self.path)
        self.file = self.path / "assets/road.gltf"
        self.model = read_object(self.file)
        self.scene = self.path / "scenes/main.json"
        self.document = read_object(self.scene)
        self.entity = self.document["entities"][0]

    def check(self):
        write_json(self.scene, self.document)
        write_json(self.file, self.model)
        return validate(self.project)["issues"]

    def test_asset_inventory_default_scene_and_nested_overrides(self):
        parser = ArgumentParser()
        art.register(lambda _, help_text: parser)
        brief = art.dispatch(parser.parse_args(["model", str(self.file)]))
        self.assertNotIn("nodes", brief)
        result = art.dispatch(parser.parse_args(["model", str(self.file), "--nodes", "--json"]))
        nodes = {entry["name"]: entry for entry in result["nodes"]}
        self.assertEqual(set(nodes), {"Root", "Rack", "Floor", "Amber", "Grass"})
        self.assertEqual(2, nodes["Rack"]["subtreeMeshes"])
        self.assertEqual(3, nodes["Root"]["subtreeMeshes"])
        self.assertEqual(nodes["Rack"]["index"], nodes["Amber"]["parent"])
        layout = Layout(self.model)
        self.assertEqual({1, 2, 4}, layout.select({"Rack": False, "Amber": True}))
        self.assertEqual({3, 4}, layout.select({"*": False, "Rack": True, "#5": False}))
        self.assertFalse(self.check())

    def test_duplicate_names_require_indices_and_alias_conflicts_fail(self):
        self.model["nodes"][4]["name"] = "Grass"
        layout = Layout(self.model)
        aliases = [row["selector"] for row in layout.describe() if row["name"] == "Grass"]
        self.assertEqual(["#4", "#5"], aliases)
        self.assertEqual({4}, layout.select({"*": False, "#4": True}))
        for rules in ({"Grass": True}, {"OffScene": False}, {"#111": True}, {"#3": True, "Rack": False}):
            with self.subTest(rules=rules), self.assertRaises(Problem):
                layout.select(rules)
        self.assertTrue(any("Ambiguous" in item["message"] for item in self.check()))

    def test_missing_lod_node_and_malformed_values(self):
        far = self.path / "assets/far.gltf"
        doc = read_object(far)
        doc["nodes"][5]["name"] = "NoSuchPart"
        write_json(far, doc)
        problems = self.check()
        self.assertTrue(any(p["file"] == "assets/far.gltf" and "Amber" in p["message"] for p in problems))
        for bad in ({"#0": True}, {"Rack": 1}, ["Amber"], None, {"": False}):
            self.entity["mesh"]["nodes"] = bad
            self.assertTrue(any(p["path"].endswith("/mesh/nodes") for p in self.check()), bad)

    def test_cutaway_is_opt_in_per_mesh(self):
        mesh = self.entity["mesh"]
        mesh["cutaway"] = True
        self.assertFalse(self.check())
        for bad in (1, "true", [], None):
            mesh["cutaway"] = bad
            self.assertIn("/cutaway", str(self.check()), bad)

    def test_near_fade_follows_a_shared_node_and_needs_an_axis(self):
        mesh = self.entity["mesh"]
        mesh.update(nearFade=1, nearFadeNode="Rack")
        self.assertIn("/nearFadeNode", str(self.check()))
        mesh.update(nearFadeHeight=1.5)
        self.assertFalse(self.check())
        for key in ("#5", "Missing", "OffScene", "*", 7):
            mesh["nearFadeNode"] = key
            self.assertIn("/nearFadeNode", str(self.check()), key)
        mesh.pop("lodModel")
        mesh.pop("lodDistance")
        mesh["nearFadeNode"] = "#5"
        self.assertFalse(self.check())

    def test_capsules_bind_only_to_active_primary_nodes(self):
        mesh = self.entity["mesh"]
        capsule = {"nodeA": "#5", "nodeB": "Rack", "radius": 0.1}
        mesh["occluders"] = [capsule]
        self.assertFalse(self.check())
        for key in ("#0", "#99", "Missing", "*", 4):
            capsule["nodeA"] = key
            self.assertIn("/occluders/0/nodeA", str(self.check()), key)
        capsule["nodeA"] = ""
        self.assertFalse(self.check())

    def test_static_collision_inheritance_proxy_and_empty_geometry(self):
        self.entity["mesh"]["nodes"] = {"*": False}
        self.assertTrue(any("no collision triangles" in p["message"] for p in self.check()))
        self.entity["body3d"]["nodes"] = {"*": False, "Amber": True}
        self.assertFalse(self.check())
        self.entity["body3d"] = {"shape": "mesh", "model": "assets/proxy.glb"}
        self.assertFalse(self.check())
        self.entity["body3d"] = {"shape": "box", "nodes": {"Amber": True}}
        self.assertTrue(any(p["path"].endswith("/body3d/nodes") for p in self.check()))

    def test_excluded_skinned_nodes_do_not_contaminate_static_proxy(self):
        self.model["nodes"][4]["skin"] = 0
        self.model["skins"] = [{"joints": [2]}]
        self.assertTrue(any("without skin" in p["message"] for p in self.check()))
        self.entity["body3d"]["nodes"] = {"Rack": False}
        self.assertFalse(self.check())

    def test_ill_formed_default_scene_is_not_traversed(self):
        for bad in (
            {"scene": 9},
            {"nodes": [{"children": [0]}]},
            {"nodes": [{"children": [1, 1]}, {}]},
            {"nodes": [{"name": False}]},
            {"nodes": [{"children": "a"}]},
        ):
            with self.subTest(data=bad), self.assertRaises(Problem):
                Layout({**self.model, **bad})


if __name__ == "__main__":
    unittest.main()
