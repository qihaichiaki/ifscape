"""File-scoped light and probe overrides without optional baker dependencies."""

import shutil
import unittest

from apps.studio.session import Session
from apps.studio.tests.environment import ROOT, studio_home
from toolchain.assets.iblfile import HEADER, LUT, MAGIC
from toolchain.projects.project import Problem, Project, read_object, write_json


def dark_room():
    edge, levels = 16, 5
    header = HEADER.pack(MAGIC, edge, levels, LUT, *([0] * 27))
    return header + bytes(LUT * LUT * 4 + 48 * sum((edge >> i) ** 2 for i in range(levels)))


class Lighting(unittest.TestCase):
    def setUp(self):
        self.root = studio_home(self) / "house"
        shutil.copytree(ROOT / "templates/basic3d", self.root)
        self.project = Project.load(str(self.root))
        self.source = self.root / self.project.game["scene"]
        self.map = "assets/窗.ibl"
        (self.root / self.map).write_bytes(dark_room())
        shutil.copyfile(ROOT / "templates/2d/assets/pilot.png", self.root / "assets/cookie.png")
        self.scene = {
            "name": "room",
            "prefabs": {"entry": {"light": {"cone": 28}, "probe": {"map": self.map}}},
            "entities": [{"id": "a/~", "prefab": "entry"}, {"id": "b", "prefab": "entry"}],
        }
        write_json(self.source, self.scene)
        self.raw = self.source.read_bytes()
        self.session = Session(self.project)

    def op(self, op, **args):
        s = self.session
        return s.request(
            {"v": 1, "session": s.id, "copy": s.project.copy_id, "base": s.revision, "op": op, "args": args}
        )

    def save(self):
        self.op("save", stamp=self.session.stamp, content=self.session.doc.content)

    def test_physical_sky_alone_is_3d_and_preserves_sparse_coefficients(self):
        write_json(self.source, {"name": "sky", "entities": [], "environment": {"atmosphere": {}}})
        self.session = Session(self.project)
        self.assertEqual(self.session.dimension, "3d")
        self.assertEqual(self.op("lighting")["environment"]["atmosphere"], {})
        path = "/environment/atmosphere"
        initial = self.session.doc.content
        for bad in (True, 0, [], {"mie": False}, {"scale": 0}, {"sun": 9}, {"anisotropy": 0.96}, {"skyLight": 17}):
            with self.subTest(bad=bad), self.assertRaises(Problem):
                self.op("edit", path=path, value=bad)
            self.assertEqual(initial, self.session.doc.content)
        value = {"scale": 28, "seaLevel": -50, "skyLight": 2, "mie": 0}
        self.op("edit", path=path, value=value)
        self.save()
        self.assertEqual(read_object(self.source)["environment"], {"atmosphere": value})
        self.op("edit", path=path, value=False)
        self.assertIs(self.op("lighting")["environment"]["atmosphere"], False)
        self.op("undo")
        self.assertEqual(self.op("lighting")["environment"]["atmosphere"], value)

    def test_inherited_probe_and_lamp_share_one_undo(self):
        listing = self.op("lighting", query="probe 窗", limit=1)
        self.assertEqual((listing["total"], len(listing["items"])), (2, 1))
        self.assertNotIn("runtime", listing)
        item = listing["items"][0]
        self.assertEqual(item["probe"]["size"], [10, 10, 10])
        self.assertTrue(item["probe"]["projected"])
        self.assertFalse(item["light"]["shadows"])
        self.assertEqual(item["path"], "/entities/a~1~0/")
        self.assertEqual(listing["environment"]["ibl"], "")
        prefix = item["path"]
        self.op(
            "edit",
            changes=[
                {"path": prefix + "probe/size", "value": [5, 4, 8]},
                {"path": prefix + "probe/projected", "value": False},
                {"path": prefix + "light/shadows", "value": True},
                {"path": prefix + "light/scatter", "value": 0.015},
                {"path": prefix + "light/sourceRadius", "value": 0.08},
                {"path": "/environment/ibl", "value": self.map},
                {"path": "/environment/iblBackground", "value": 0.65},
            ],
        )
        self.save()
        saved = read_object(self.source)
        self.assertEqual(saved["environment"], {"ibl": self.map, "iblBackground": 0.65})
        self.assertEqual(saved["prefabs"], self.scene["prefabs"])
        self.assertEqual(saved["entities"][0]["probe"], {"size": [5, 4, 8], "projected": False})
        self.assertEqual(saved["entities"][0]["light"], {"shadows": True, "scatter": 0.015, "sourceRadius": 0.08})
        self.assertEqual(saved["entities"][1], self.scene["entities"][1])
        self.op("undo")
        self.save()
        self.assertEqual(self.source.read_bytes(), self.raw)

    def test_probe_catalog_and_create(self):
        self.assertIn("prefab:entry", self.session.catalog)
        self.assertEqual(self.op("catalog", query="probe")["items"][0]["source"], self.map)
        require_path = {"source": self.map, "id": "west", "position": [0, 2, -1]}
        self.op("compose", add=[require_path])
        self.op("edit", path="/entities/west/probe/priority", value=2)
        self.assertEqual(self.op("lighting", offset=2)["items"][0]["probe"]["priority"], 2)
        self.save()
        self.assertEqual(
            read_object(self.source)["entities"][-1],
            {"id": "west", "position": [0, 2, -1], "probe": {"map": self.map, "size": [8, 4, 8], "priority": 2}},
        )
        self.op("undo")
        self.op("undo")
        self.save()
        self.assertEqual(self.source.read_bytes(), self.raw)

    def test_height_fog(self):
        values = {"mistDensity": 0.05, "mistColor": "#879aac", "mistHeight": -3, "mistHalfHeight": 0.2, "mistSun": 0}
        initial = self.op("lighting")["environment"]
        self.assertEqual(initial["mistDensity"], 0)
        self.assertEqual(initial["mistHalfHeight"], 6)
        self.op("edit", changes=[{"path": "/environment/" + k, "value": v} for k, v in values.items()])
        self.save()
        self.assertEqual(read_object(self.source)["environment"], values)
        for key, value in (("mistDensity", -1), ("mistHalfHeight", 0), ("mistSun", 1.1), ("mistColor", "invalid")):
            with self.assertRaises(Problem):
                self.op("edit", path="/environment/" + key, value=value)
        self.op("undo")
        self.save()
        self.assertEqual(self.source.read_bytes(), self.raw)

    def test_sunlight_can_cross_hex_and_rgba_without_touching_other_colours(self):
        self.op("edit", path="/environment/sun", value=[1, 0.7, 0.3, 1])
        self.save()
        self.session = Session(self.project)
        self.op("edit", path="/environment/sun", value="#ffffff")
        self.assertEqual(self.op("lighting")["environment"]["sun"], "#ffffff")
        self.op("undo")
        self.assertEqual(self.op("lighting")["environment"]["sun"], [1, 0.7, 0.3, 1])
        with self.assertRaises(Problem):
            self.op("edit", path="/environment/sun", value=[1, 0.9, 0.5])

    def test_reflections_sparse_defaults_framed_stats_and_one_undo(self):
        defaults = dict(reflections=0, reflectionDistance=35, reflectionThickness=0.15, reflectionRoughness=0.56)
        authored = dict(reflections=0.8, reflectionDistance=25, reflectionThickness=0.18, reflectionRoughness=0.7)
        initial = self.op("lighting")["environment"]
        self.assertEqual({k: initial[k] for k in defaults}, defaults)
        self.op("edit", changes=[dict(path="/environment/" + k, value=v) for k, v in authored.items()])
        self.save()
        self.assertEqual(read_object(self.source)["environment"], authored)
        for key, value in (
            ("reflections", 1.1),
            ("reflections", True),
            ("reflections", -0.1),
            ("reflectionDistance", 0),
            ("reflectionThickness", -0.01),
            ("reflectionRoughness", 0.09),
            ("reflectionRoughness", 1.01),
        ):
            with self.subTest(key=key), self.assertRaises(Problem):
                self.op("edit", path="/environment/" + key, value=value)
        doc = self.session.doc
        for stats in (
            dict(method="screen", requested=True, supported=False, enabled=False, targetBytes=0),
            dict(method="dxr", requested=True, supported=True, enabled=True, targetBytes=1024, materialMirrors=2),
        ):
            self.session.runtime = dict(
                scene=doc.scene, frame=6, content=doc.content, resources={"gpu": {"stage": {"reflections": stats}}}
            )
            self.assertEqual(self.op("lighting")["runtime"], {"frame": 6, "reflections": stats})
        self.op("undo")
        self.assertNotIn("runtime", self.op("lighting"))
        self.save()
        self.assertEqual(self.source.read_bytes(), self.raw)

    def test_sun_glass_fit_and_sparse_save(self):
        from math import dist

        query = self.op("lighting", only="caustics")
        self.assertIs(query["environment"]["caustics"], False)
        self.assertEqual(query["changes"], [])
        fit = self.op("lighting", only="caustics", glass=[0, 2, 0], receiver=[0, 0, 0], resolution=512)
        self.assertEqual(fit["caustics"], dict(at=[0, 1, 0], radius=1.25, resolution=512, blend=1))
        self.assertEqual(fit["sunDirection"], [0, 1, 0])
        self.assertEqual(fit["spacing"], 5 / 512)
        self.assertEqual(fit["rays"], 512**2)
        self.assertFalse(self.session.doc.diff())
        self.op("edit", changes=fit["changes"])
        self.save()
        self.assertEqual(read_object(self.source)["environment"], dict(caustics=fit["caustics"]))
        self.op("undo")
        self.save()
        self.assertEqual(self.source.read_bytes(), self.raw)
        self.op("compose", add=[dict(source="@cube", id="glass", position=[0, 1, 0])])
        fit = self.op("lighting", only="caustics", id="glass", receiver=[0, -4, 0])
        zone = fit["caustics"]
        for p in ([0.5, 1.5, 0.5], [-0.5, 0.5, -0.5], [0, -4, 0]):
            self.assertLess(dist(zone["at"], p), fit["fullRadius"])
        with self.assertRaises(Problem):
            self.op("lighting", only="caustics", id="glass", glass=[15, 9, 0], receiver=[0, 1, 0])

    def test_sun_glass_rejects_bad_shapes(self):
        original = dict(at=[0, 0, 1], radius=2)
        for value in [
            True,
            0,
            [],
            {},
            dict(original, at=[0, 2]),
            dict(original, radius=False),
            dict(original, resolution=120),
            dict(original, blend=1.1),
            dict(original, extra=2),
            dict(original, at=[0, 0, 100001]),
        ]:
            with self.subTest(value=value), self.assertRaises(Problem):
                self.op("edit", path="/environment/caustics", value=value)
        for args in [
            dict(glass=[1, 1, 1]),
            dict(glass=[0, 1, 0], receiver=[0, 1, 0]),
            dict(id="unknown"),
            dict(glass=[0, 10000, 0], receiver=[0, 0, 0]),
            dict(resolution=512),
        ]:
            with self.subTest(args=args), self.assertRaises(Problem):
                self.op("lighting", only="caustics", **args)
        self.assertFalse(self.session.doc.diff())
        self.op("edit", path="/environment/caustics", value=original)
        self.assertEqual(self.op("lighting", only="caustics")["rays"], 256**2)
        self.op("edit", path="/environment/caustics", value=False)
        self.assertFalse(self.session.doc.diff())

    def test_shared_mirror_and_material_are_one_edit(self):
        self.op("compose", add=[{"source": "@cube", "id": "wall", "position": [0, 1, 0]}])
        prefix = "/entities/wall/mesh/materials/*"
        settings = {"mirrorNormal": [0, 0, 1], "mirrorPoint": [0, 1, 0.5], "mirrorScale": 0.75}
        changes = [{"path": "/environment/" + key, "value": value} for key, value in settings.items()]
        self.op("edit", changes=[*changes, {"path": prefix, "value": {"mirror": 0.9}}])
        self.assertEqual(self.op("lighting")["environment"]["mirrorScale"], 0.75)
        self.save()
        saved = read_object(self.source)
        self.assertEqual(saved["environment"], settings)
        self.assertEqual(saved["entities"][-1]["mesh"]["materials"], {"*": {"mirror": 0.9}})
        for path, value in [
            ("/environment/mirrorNormal", [0, 0, 0]),
            ("/environment/mirrorPoint", [0, 1]),
            ("/environment/mirrorScale", 1.01),
            (prefix, {"mirror": -0.1}),
        ]:
            with self.subTest(path=path), self.assertRaises(Problem):
                self.op("edit", path=path, value=value)
        self.assertFalse(self.session.doc.diff())
        self.op("undo")
        self.assertEqual(self.op("lighting")["environment"]["mirrorNormal"], [0, 1, 0])
        self.op("undo")
        self.save()
        self.assertEqual(self.source.read_bytes(), self.raw)

    def test_point_shadow_and_scene_budget_share_one_undo(self):
        self.assertEqual(self.op("lighting")["environment"]["pointShadowLimit"], 4)
        self.op(
            "edit",
            changes=[
                {"path": "/entities/b/light/shadows", "value": True},
                {"path": "/entities/b/light/cone", "value": 0},
                {"path": "/environment/pointShadowLimit", "value": 8},
            ],
        )
        self.save()
        doc = read_object(self.source)
        self.assertEqual(doc["entities"][1]["light"], {"shadows": True, "cone": 0})
        self.assertEqual(doc["environment"], {"pointShadowLimit": 8})
        self.assertEqual(self.op("lighting")["environment"]["pointShadowLimit"], 8)
        for value in (-1, 2.5, 9, True):
            with self.subTest(limit=value), self.assertRaises(Problem):
                self.op("edit", path="/environment/pointShadowLimit", value=value)
        for key, value in (("range", 0.009), ("cone", 0.05)):
            with self.subTest(key=key), self.assertRaises(Problem):
                self.op("edit", path="/entities/b/light/" + key, value=value)
        with self.assertRaises(Problem):
            self.op("edit", path="/entities/b/light/cookie", value="assets/cookie.png")
        self.op("undo")
        self.save()
        self.assertEqual(self.source.read_bytes(), self.raw)
        self.op("edit", path="/entities/b/light/cookie", value="assets/cookie.png")
        self.assertEqual(self.op("lighting", query="cookie")["total"], 1)

    def test_reject_invalid_and_unmounted_lighting(self):
        for key, value in [
            ("probe/map", "../house/assets/窗.ibl"),
            ("probe/map", "assets/missing.ibl"),
            ("probe/size", [1, 2, 0]),
            ("probe/priority", 2.1),
            ("probe/priority", 32768),
            ("probe/fade", -0.1),
            ("probe/projected", 1),
            ("light/cookie", self.map),
            ("light/scatter", -0.01),
            ("light/sourceRadius", -0.01),
            ("light/priority", True),
            ("light/cookie", "assets/missing.png"),
        ]:
            with self.subTest(key=key, value=value), self.assertRaises(Problem):
                self.op("edit", path="/entities/b/" + key, value=value)
        with self.assertRaises(Problem):
            self.op("lighting", limit=1000)
        (self.root / "assets/bad.ibl").write_bytes(b"broken")
        session = Session(self.project)
        self.assertNotIn("assets/bad.ibl", session.catalog)
        self.assertFalse(self.session.doc.diff())
        self.assertEqual(self.source.read_bytes(), self.raw)
