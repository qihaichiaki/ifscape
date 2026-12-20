"""Project-level contracts for source prefabs, sparse changes and extraction."""

from pathlib import Path
import tempfile
import unittest

from toolchain.projects.prefabs import PrefabLibrary, instance, flatten
from toolchain.projects.project import Project, Problem, read_object, scratch_dir, write_json
from toolchain.projects.validate import validate


def pier(folder):
    write_json(
        folder / "game.json",
        dict(
            id="ferry", title="Ferry", width=640, height=360, scene="scenes/pier.json", script="assets/scripts/main.lua"
        ),
    )
    script = folder / "assets/scripts/main.lua"
    script.parent.mkdir(parents=True, exist_ok=True)
    script.write_text("return {update=function() end}\n", encoding="utf8")
    write_json(
        folder / "assets/灯.prefab.json",
        dict(
            light=dict(intensity=5, range=8),
            children={"cap": dict(position=[0, 0.5, 0], mesh=dict(model="@sphere", roughness=0.5))},
        ),
    )
    write_json(
        folder / "assets/pier.prefab.json",
        dict(mesh=dict(model="@cube"), children={"lamp": dict(source="assets/灯.prefab.json", position=[0, 2, 0])}),
    )
    scene = dict(
        name="pier",
        camera3d=dict(eye=[0, 3, 8], target=[0, 1, 0]),
        prefabs={"wharf": dict(source="assets/pier.prefab.json", children={"lamp": dict(light=dict(intensity=8))})},
        entities=[
            dict(id="east", prefab="wharf", position=[2, 0, 0], children={"lamp": dict(children={"cap": None})}),
            dict(id="west", prefab="wharf", position=[-2, 0, 0]),
            dict(id="marker", parent="west/lamp", properties=dict(local=True)),
        ],
    )
    write_json(folder / "scenes/pier.json", scene)
    return Project.load(str(folder))


class Prefabs(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="prefabs-", dir=scratch_dir())
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "港口"
        self.project = pier(self.path)
        self.scene = self.path / "scenes/pier.json"
        self.doc = read_object(self.scene)

    def test_inheritance_and_ids(self):
        report = validate(self.project)
        self.assertTrue(report["ok"], report)
        library = PrefabLibrary(self.project)
        templates = library.resolve(self.doc["prefabs"])
        self.assertEqual(sorted(library.files), ["assets/pier.prefab.json", "assets/灯.prefab.json"])
        east, west, _ = (instance(templates, row) for row in self.doc["entities"])
        self.assertEqual(len(list(flatten(east))), 2)
        rows = dict(flatten(west))
        self.assertEqual(rows["/children/lamp"]["light"], dict(intensity=8, range=8))
        cap = rows["/children/lamp/children/cap"]
        self.assertEqual((cap["id"], cap["parent"]), ("west/lamp/cap", "west/lamp"))
        self.assertNotIn("id", templates["wharf"]["children"]["lamp"])

    def test_invalid_overrides(self):
        for changes in (
            {"missing": {}},
            {"lamp": {"source": "assets/灯.prefab.json"}},
            {"lamp": {"body3d": {}}},
            {"lamp": {"parent": "east"}},
            {"lamp": {"id": "renamed"}},
        ):
            with self.subTest(changes=changes):
                self.doc["entities"][0]["children"] = changes
                write_json(self.scene, self.doc)
                issues = validate(self.project)["issues"]
                self.assertIn("/entities/0/prefab", [row["path"] for row in issues], issues)

    def test_bad_sources(self):
        library = PrefabLibrary(self.project)
        for path in (
            "",
            [],
            1,
            None,
            "assets/../external.prefab.json",
            "assets//pier.prefab.json",
            "assets/.hidden.prefab.json",
            "assets/pier.json",
            "scenes/pier.json",
        ):
            with self.subTest(path=path), self.assertRaises(Problem):
                library.resolve({"x": {"source": path}})
        write_json(self.path / "assets/灯.prefab.json", {"source": "assets/pier.prefab.json"})
        report = validate(self.project)
        self.assertTrue(any("cyclic" in row["message"] for row in report["issues"]))

    def test_duplicate_generated_id(self):
        self.doc["entities"].append({"id": "west/lamp/cap"})
        write_json(self.scene, self.doc)
        report = validate(self.project)
        self.assertTrue(any("unique" in row["message"] for row in report["issues"]))

    def test_unreferenced_bad_asset(self):
        write_json(self.path / "assets/loose.prefab.json", dict(children={"a/b": {}}))
        issues = validate(self.project)["issues"]
        self.assertIn("assets/loose.prefab.json", [row["file"] for row in issues])


if __name__ == "__main__":
    unittest.main()
