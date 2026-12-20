"""Project-level contracts for source prefabs, sparse changes and extraction."""

from pathlib import Path
import tempfile
import unittest

from tests.support.cli import cli
from toolchain.build.identity import digest
from toolchain.inspection.study import _declarations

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

    def test_material_sources_and_local_slots(self):
        from toolchain.assets.materials import resolve

        path = "assets/漆/铜绿.material.json"
        base = dict(color="#00aa75", roughness=0.3, clearcoat=0.95, ior=1.6)
        local = dict(source=path, roughness=0.49, anisotropy=0.4)
        self.assertEqual(resolve(local, lambda _: base), dict(base, roughness=0.49, anisotropy=0.4))
        self.assertEqual(base["roughness"], 0.3)
        for invalid in (
            "assets/a.json",
            "assets/../blue.material.json",
            "D:/box.material.json",
            "assets/.old.material.json",
        ):
            with self.assertRaises(ValueError):
                resolve(dict(source=invalid), lambda _: self.fail("opened unsafe source"))
        self.doc["entities"][0]["mesh"] = {"materials": {"paint": local}}
        write_json(self.scene, self.doc)
        self.assertFalse(validate(self.project)["ok"])
        write_json(self.path / path, base)
        self.assertEqual(validate(self.project)["issues"], [])
        for value in (dict(source=path), dict(roughness=1.5), dict(ior=0.88), dict(clearcoatMap="assets/missing.png")):
            write_json(self.path / path, value)
            issues = validate(self.project)["issues"]
            self.assertIn(path, [x["file"] for x in issues], issues)
            self.assertIn("scenes/pier.json", [x["file"] for x in issues], issues)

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

    def test_inventory_extract_and_reference(self):
        inventory = cli("asset", "prefab", self.path)
        self.assertEqual(
            inventory["prefabs"], [dict(name="wharf", nodes=3, instances=2, source="assets/pier.prefab.json")]
        )
        detail = cli("asset", "prefab", self.path, "--entity", "west/lamp")
        self.assertEqual(detail["idMap"]["marker"], "west/lamp/marker")
        self.assertEqual(
            detail["origins"],
            [
                "assets/灯.prefab.json#",
                "assets/pier.prefab.json#/children/lamp",
                "scenes/pier.json#/prefabs/wharf/children/lamp",
            ],
        )
        self.assertEqual(detail["effective"]["light"], {"intensity": 8, "range": 8})
        self.assertNotIn("position", detail["template"])
        original = self.scene.read_bytes()
        name = "assets/kits/export.prefab.json"
        out = cli("asset", "prefab", self.path, "--entity", "west/lamp", "--out", name)
        self.assertEqual(out["nodes"], 3)
        self.assertEqual(read_object(self.path / name), detail["template"])
        cli("asset", "prefab", self.path, "--entity", "east", "--out", name, expected=1)
        self.assertEqual(read_object(self.path / name), detail["template"])
        cli("asset", "prefab", self.path, "--entity", "east", "--out", "assets/../bad.prefab.json", expected=1)
        self.assertEqual(self.scene.read_bytes(), original)
        self.assertFalse((self.path / "bad.prefab.json").exists())
        self.doc["prefabs"]["hanging"] = out["declaration"]
        self.doc["entities"].append({"id": "copied", "prefab": "hanging"})
        write_json(self.scene, self.doc)
        self.assertTrue(validate(self.project)["ok"])

    def test_study_only_traces_unchanged_sources(self):
        versions = {
            "resources": {
                item.relative_to(self.path).as_posix(): digest(item.read_bytes()) for item in self.path.rglob("*.json")
            }
        }

        def sources():
            return _declarations(self.project, "scenes/pier.json", versions, {"west/lamp/cap", "west"}, lambda x: x)

        self.assertEqual(sources()["west/lamp/cap"]["source"], "assets/灯.prefab.json#/children/cap")
        write_json(self.path / "assets/灯.prefab.json", {"light": {"range": 18}})
        self.assertNotIn("west/lamp/cap", sources())
        self.assertEqual(sources()["west"]["source"], "scenes/pier.json#/entities/1")


if __name__ == "__main__":
    unittest.main()
