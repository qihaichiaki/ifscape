"""Draft shared recipes without flattening prefab slots or changing disk before acceptance."""

from copy import deepcopy
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock

from apps.studio import material_library as library
from apps.studio import material_reader
from apps.studio.material_swatches import Swatches
from apps.studio.resources import Pending
from apps.studio.session import Session
from apps.studio.tests.asset_fixture import ART, KIT, SCENE, SET, fixture
from apps.studio.tests.environment import studio_home
from apps.studio.thumbnail_layout import picture
from toolchain.build.identity import digest
from toolchain.projects.project import Problem, Project, read_object, write_json

FILE = "assets/外观/釉料.material.json"
VALUE = {"albedo": ART, "roughness": 0.29}
SLOT = {"source": FILE}
BINDINGS = [
    {"path": "/entities/lamp/mesh/materials/*", "value": SLOT},
    {"path": "/entities/gate/mesh/materials/*", "value": {**SLOT, "roughness": 0.6}},
]


class Shared(TestCase):
    def setUp(self):
        self.project = fixture(studio_home(self))
        self.session = Session(self.project)
        self.addCleanup(self.session.release_resources)
        self.path = self.project.path / FILE

    def stage(self, candidate):
        s = self.session
        s.target = "windows"
        pending = Pending(s, {}, candidate)
        pending.build(s)
        self.addCleanup(pending.work.cleanup)
        self.assertEqual((pending.binary / "data" / FILE).read_bytes(), candidate.payload)
        return pending

    def draft(self, **args):
        request = dict(file=FILE, stamp=self.session.stamp, source=None, material=VALUE)
        request.update(args)
        return library.Draft(self.session, request, "cli")

    def test_atomic_scene_binding_then_save_undo_and_reload(self):
        s = self.session
        original = (self.project.path / SCENE).read_bytes()
        kit = (self.project.path / KIT).read_bytes()
        pending = self.stage(self.draft(changes=BINDINGS))
        self.assertFalse(self.path.exists())
        self.assertEqual(len(s.doc.undo), 0)
        self.assertEqual(len(pending.doc.undo), 1)
        self.assertEqual(len(s.doc.diff()), 0)
        with self.assertRaises(Problem):
            pending.accept(s, "expired")
        self.assertFalse(self.path.exists())
        pending.accept(s, pending.key)
        self.assertEqual(self.path.read_bytes(), pending.candidate.payload)
        self.assertEqual((self.project.path / SCENE).read_bytes(), original)
        self.assertEqual(library.read(s, {"query": "釉 外观"})["files"], [FILE])
        self.assertEqual(library.read(s, {"files": [FILE, FILE]})["items"][0]["material"], VALUE)
        self.assertEqual(
            library.read(s, {"file": FILE, "limit": 1, "offset": 1})["usage"],
            [{"id": "gate", "slot": "*", "path": BINDINGS[1]["path"], "overrides": ["roughness"]}],
        )
        detail = material_reader.inspect(s, dict(id="gate", slot="*"))["detail"]
        self.assertEqual(detail["settings"], BINDINGS[1]["value"])
        self.assertEqual(detail["resolved"], {**VALUE, "roughness": 0.6})
        self.assertEqual(detail["maps"]["albedo"]["via"], "shared")
        self.assertEqual(detail["factors"]["roughness"], {"via": "wildcard", "value": 0.6})
        detail = material_reader.inspect(s, dict(id="lamp", slot="*"))["detail"]
        self.assertEqual(detail["factors"]["roughness"], {"via": "shared", "value": 0.29})
        s.doc.travel(True)
        self.assertEqual(library.read(s, {"file": FILE})["total"], 0)
        self.assertTrue(self.path.is_file())
        s.doc.travel(False)
        s.save({"stamp": s.stamp, "content": s.doc.content}, "cli")
        reopened = Session(Project.load(str(self.project.path)))
        self.addCleanup(reopened.release_resources)
        self.assertEqual(library.read(reopened, {"file": FILE})["total"], 2)
        self.assertEqual((self.project.path / KIT).read_bytes(), kit)
        saved = read_object(self.project.path / SCENE)
        gate = saved["entities"][1]["mesh"]["materials"]["*"]
        self.assertEqual(gate, {"source": FILE, "roughness": 0.6, "albedo": None})

    def test_exact_restore_and_concurrent_change(self):
        self.path.parent.mkdir()
        original = b'{ "color":"#feddcc", "roughness":0.7 }\r\n'
        self.path.write_bytes(original)
        self.session = s = Session(self.project)
        self.addCleanup(s.release_resources)
        candidate = self.draft(source=digest(original))
        pending = self.stage(candidate)
        pending.accept(s, pending.key)
        info = library.read(s, dict(file=FILE))
        req = {"file": FILE, "source": info["source"], "restore": info["previous"]["receipt"], "stamp": s.stamp}
        with self.assertRaises(Problem):
            library.Draft(s, {**req, "restore": "../../outside"}, "cli")
        p = self.stage(library.Draft(s, req, "cli"))
        p.accept(s, p.key)
        self.assertEqual(self.path.read_bytes(), original)
        with self.assertRaises(Problem):
            library.Draft(s, req, "cli")
        other = self.draft(source=digest(original))
        p = self.stage(other)
        changed = b'{"roughness":0.819}'
        self.path.write_bytes(changed)
        for do in [lambda: p.accept(s, p.key), lambda: library.read(s, dict(file=FILE))]:
            with self.assertRaises(Problem) as error:
                do()
            self.assertEqual(error.exception.code, "source_conflict")
        self.assertEqual(self.path.read_bytes(), changed)

    def test_reject_invalid_alias_cascade_and_unrelated_edit(self):
        for args in [
            dict(file="assets/./foo.material.json"),
            dict(file="assets/../foo.material.json"),
            dict(file="assets/CON.material.json"),
            dict(file="assets/new.json"),
            dict(source="stale"),
            dict(stamp="stale"),
            dict(material={"source": "assets/b.material.json"}),
            dict(material={"color": None}),
            dict(material={"roughness": 2}),
            dict(material={"albedo": "assets/missing.png"}),
            dict(changes=[{"path": "/entities/gate/position", "value": [1, 2, 3]}]),
            dict(changes=[{"path": BINDINGS[0]["path"], "value": {"source": "assets/other.material.json"}}]),
        ]:
            with self.subTest(args=args), self.assertRaises(Problem):
                self.draft(**args)
        self.assertFalse(self.path.exists())
        self.assertEqual(len(self.session.doc.undo), 0)

    def test_dependency_keys_and_swatches(self):
        write_json(self.path, VALUE)
        s = Session(self.project)
        self.addCleanup(s.release_resources)
        s.adapter = SimpleNamespace(process=SimpleNamespace(isolated_media=True))
        s.native = Mock()
        choices = [{"file": FILE}, {"material": VALUE}, {"material": {**SLOT, "roughness": 0.75}}]
        page = Swatches(s, {"items": choices})
        self.assertEqual(len(page.unique), 2)
        self.assertEqual(page.rows[0]["key"], page.rows[1]["key"])
        self.assertEqual(len(page.query(list(page.unique.values()))["additions"]), 2)
        key = page.rows[0]["key"]
        self.assertNotEqual(Swatches(s, {"items": choices, "shape": "tile"}).rows[0]["key"], key)
        self.assertNotEqual(Swatches(s, {"items": choices, "angle": 45}).rows[0]["key"], key)
        s.versions["resources"][ART] = "new"
        self.assertNotEqual(Swatches(s, {"items": choices}).rows[0]["key"], key)
        reserved = next(iter(page.generated()))
        s.versions["resources"][reserved.upper()] = "user file"
        with self.assertRaises(Problem):
            Swatches(s, {"items": choices}).generated()
        for args in [
            dict(items=choices * 5),
            dict(items=[]),
            dict(items=choices, stamp="stale"),
            dict(items=choices, shape="assets/a.glb"),
            dict(items=choices, angle=True),
        ]:
            with self.subTest(args=args), self.assertRaises(Problem):
                Swatches(s, args)
        result = Swatches(s, {"items": [{"file": "../../other"}, {"material": {"roughness": 2}}]}).render()
        self.assertTrue(all("code" in item for item in result["items"]))
        self.assertIsNone(s.gallery.player)
        source = {"kind": "prefab", "visual": {"mesh": {"model": "@cube", "materials": {"*": SLOT}}}}
        original = deepcopy(source)
        draw = picture(source, {}, s.versions["resources"], "lighting", read_material=lambda path: VALUE)
        self.assertEqual(draw.media, {ART: "new"})
        self.assertEqual(source, original)
        override = {"*": {**SLOT, "albedo": SET}}
        source["visual"]["mesh"]["materials"] = override
        replacement = picture(source, {}, s.versions["resources"], "lighting", read_material=lambda path: VALUE)
        self.assertEqual(set(replacement.media), {SET})
