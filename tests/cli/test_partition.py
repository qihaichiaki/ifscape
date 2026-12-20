"""Diagnostics for additive scenes and per-instance name ownership."""

from pathlib import Path
import tempfile
import unittest

from tests.regression.partition import fixture
from toolchain.projects.project import read_object, scratch_dir, write_json
from toolchain.projects.validate import Check, validate


class Partition(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=scratch_dir())
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)
        self.project = fixture(self.path, 3)
        self.file = self.path / "scenes/main.json"
        self.doc = read_object(self.file)
        self.spec = self.doc["partition"]
        self.rows = self.spec["cells"]

    def problems(self):
        write_json(self.file, self.doc)
        return {item["path"]: item["message"] for item in validate(self.project)["issues"]}

    def test_regular(self):
        self.assertEqual(self.problems(), {})
        self.spec.update(follow="", cells=[])
        self.assertEqual(self.problems(), {})

    def test_uncommitted_self_link(self):
        write_json(self.file, {"name": "solo", "entities": []})
        self.rows[0]["scene"] = "scenes/main.json"
        check = Check(self.project)
        check.file = "scenes/main.json"
        check.scene(self.doc)
        self.assertEqual([i["path"] for i in check.issues], ["/partition/cells/0/scene"])

    def test_registry(self):
        self.rows.extend([self.rows[0], {"id": "wharf/bad", "scene": "scenes/main.json"}])
        self.doc["entities"].append(dict(id="wharf.0/arch"))
        paths = self.problems()
        self.assertIn("/partition/cells/3/id", paths)
        self.assertIn("/partition/cells/4/id", paths)
        self.assertIn("nested", paths["/partition/cells/4/scene"])
        self.assertIn("prefix", paths["/entities/2/id"])

    def test_ranges(self):
        self.spec.update(follow="gone", loadDistance=-1, keepDistance=True, prepareDistance=-1, scope=[])
        self.rows[0].update(origin=[0, 1], size=[1, -1, 1], center=[True, 0, 1], extra={"wrong": True})
        paths = self.problems()
        for key in ("follow", "loadDistance", "keepDistance", "prepareDistance", "scope"):
            self.assertIn("/partition/" + key, paths)
        for key in ("origin", "size", "center", "extra"):
            self.assertIn("/partition/cells/0/" + key, paths)
        self.spec.update(loadDistance=8, keepDistance=5, prepareDistance=4)
        self.assertIn("/partition/keepDistance", self.problems())

    def test_sources(self):
        for name in (
            "scenes/../escape.json",
            "scenes/none.json",
            "scenes//arch.json",
            "assets/arch.prefab.json",
            "scenes/.hidden.json",
        ):
            with self.subTest(name=name):
                self.rows[0]["scene"] = name
                self.assertIn("/partition/cells/0/scene", self.problems())

    def test_prefab_namespaces(self):
        self.doc["prefabs"] = {"bridge": dict(source="assets/arch.prefab.json")}
        self.doc["entities"].append(dict(id="bridge", prefab="bridge"))
        self.spec["follow"] = "bridge/lantern"
        self.assertFalse(self.problems())
        self.rows[0]["id"] = "bridge"
        self.assertTrue(any("prefix" in problem for problem in self.problems().values()))
