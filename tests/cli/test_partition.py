"""Diagnostics for additive scenes and per-instance name ownership."""

import argparse
from pathlib import Path
import tempfile
import unittest

from tests.regression.partition import fixture
from toolchain.assets import partition
from toolchain.build.package import sha256
from toolchain.inspection.study import _declarations
from toolchain.projects.project import Problem, read_object, scratch_dir, write_json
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

    def action(self, *args):
        p = argparse.ArgumentParser()
        partition.register(p.add_subparsers())
        return partition.dispatch(p.parse_args(["partition", str(self.path), *args]))

    def plain(self):
        self.doc.pop("partition")
        self.doc["prefabs"] = {"bridge": {"source": "assets/arch.prefab.json"}}
        self.doc["entities"].extend(
            [
                {"id": "child", "parent": "tower/lantern", "position": [1, 0, 0]},
                {"id": "tower", "position": [-0.5, 1, 4], "prefab": "bridge"},
                {"id": "east", "position": [20, 2, 4], "mesh": {"model": "@cube"}},
                {"id": "actor", "position": [60, 1, 4], "mesh": {"model": "@cube"}, "body3d": {"type": "dynamic"}},
            ]
        )
        write_json(self.file, self.doc)

    def test_query(self):
        report = self.action("--at", "10", "0", "0", "--at", "48", "0", "0")
        self.assertEqual(report["bands"], dict(load=1, keep=1, prepare=1, outside=0))
        self.assertEqual([row["slot"] for row in report["cells"]], [2, 0, 1])
        self.assertEqual(self.action("--cell", "wharf.1")["cells"][0]["min"], [19, -1, -5])
        with self.assertRaises(Problem):
            self.action("--cell", "unknown")

    def test_grid_roundtrip(self):
        self.plain()
        main = self.file.read_bytes()
        desc = (self.path / "game.json").read_bytes()
        args = (
            "--grid",
            "16",
            "--root",
            "tower/lantern",
            "--root",
            "east",
            "--follow",
            "anchor",
            "--padding",
            "3",
            "--full",
        )
        preview = self.action(*args)
        self.assertEqual(preview["count"], 2)
        self.assertEqual(self.action("--grid", "16")["movedNodes"], 1)
        self.assertEqual(preview["idMap"]["child"], "cell_-1_0/child")
        self.assertEqual(preview["idMap"]["tower/lantern"], "cell_-1_0/tower/lantern")
        out = "scenes/码头"
        self.assertFalse((self.path / out).exists())
        written = self.action(*args, "--out", out)
        self.assertEqual(self.file.read_bytes(), main)
        self.assertEqual((self.path / "game.json").read_bytes(), desc)
        self.assertEqual(written["files"], 3)
        grid = read_object(self.path / written["entry"])
        self.assertEqual([r["id"] for r in grid["entities"]], ["train", "anchor", "actor"])
        west = read_object(self.path / out / "cell_-1_0.json")
        self.assertEqual(west["entities"][1]["position"], [-0.5, 1, 4])
        local = self.action(*args, "--rebase", "--out", "scenes/local")
        self.assertEqual(
            read_object(self.path / "scenes/local/cell_-1_0.json")["entities"][1]["position"], [7.5, 1, -4]
        )
        self.assertEqual(written["cells"][0]["min"], local["cells"][0]["min"])
        self.assertEqual(west["entities"][0]["position"], [1, 0, 0])
        self.assertEqual(west["entities"][0]["parent"], "tower/lantern")
        self.assertEqual(west["prefabs"], self.doc["prefabs"])
        self.assertEqual(validate(self.project)["issues"], [])
        with self.assertRaises(Problem):
            self.action(*args, "--out", out)
        self.assertEqual(read_object(self.path / written["entry"]), grid)

    def test_new_directory_only(self):
        self.plain()
        for dest in ("assets/out", "scenes/../copy", "scenes/..", "scenes/CON", "scenes/.temp", "scenes/feedback"):
            with self.subTest(dest=dest), self.assertRaises(Problem):
                self.action("--grid", "12", "--out", dest)
        with self.assertRaises(Problem):
            self.action("--grid", "16", "--root", "actor")
        with self.assertRaises(Problem):
            self.action("--grid", "16", "--root", "east", "--follow", "east")
        with self.assertRaises(Problem):
            self.action("--grid", "nan")
        with self.assertRaises(Problem):
            self.action("--at", "0", "-1", "inf")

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

    def test_prefetch_budget(self):
        for value in (0, 16, 512):
            self.spec["prefetchMiB"] = value
            self.assertFalse(self.problems())
            self.assertEqual(self.action()["prefetchMiB"], value)
        for value in (False, 1.2, -1, 513, None):
            self.spec["prefetchMiB"] = value
            self.assertIn("/partition/prefetchMiB", self.problems())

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

    def test_study_checks_each_link(self):
        keys = ["scenes/main.json", "scenes/arch.json", "assets/arch.prefab.json"]
        versions = {"resources": {k: sha256(self.path / k) for k in keys}}
        target = "wharf.0/arch/lantern"

        def resolve():
            return _declarations(self.project, keys[0], versions, [target], lambda p: p)

        source = resolve()[target]
        self.assertEqual(source["cellSource"], "scenes/main.json#/partition/cells/0")
        self.assertEqual(source["instance"], "scenes/arch.json#/entities/0")
        self.assertEqual(source["source"], "assets/arch.prefab.json#/children/lantern")
        for key in keys:
            old = versions["resources"][key]
            versions["resources"][key] = "different"
            self.assertNotIn(target, resolve())
            versions["resources"][key] = old
