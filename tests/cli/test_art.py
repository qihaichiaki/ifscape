"""Round trips on project assets; all output stays in per-test directories."""
from pathlib import Path
from io import BytesIO
import json
import sys
import tempfile
import unittest

from toolchain.paths import TOOLS
from toolchain.assets import art
from toolchain.projects.project import ROOT, Problem, Project, build, read_object, scratch_dir, write_json
sys.path.insert(0, str(TOOLS / "python"))
from PIL import Image
import numpy as np
from toolchain.assets import Mesh, Rig, BinaryScene, SurfaceMesh, catmull_rom, curve_frames, Route, Tile
from toolchain.assets.texture import blend, smooth


class TextureTests(unittest.TestCase):
    def test_box_uv(self):
        m = SurfaceMesh("block")
        m.joint = 3
        m.indexed([(0,0,0), (2,0,0), (0,2,0), (0,0,2)], [(0,1,2),(0,3,1)], "ffffff")
        m.box_uv("clay", 2, offset=(.25,.5))
        part = m.parts["clay"]
        self.assertEqual(len(part.position), 6)
        self.assertEqual(part.joints, [3]*6)
        uv = np.asarray(part.uvs)[part.indices]
        np.testing.assert_allclose(uv, [[.25,.5],[1.25,.5],[.25,-.5],[.25,.5],[.25,1.5],[1.25,.5]])
        with self.assertRaises(ValueError):
            m.box_uv("clay", 0)

    def test_seam_and_seed(self):
        tile = Tile((64, 48), span=(1., 2.), seed=17)
        a = tile.noise((5, 9), 15, octaves=4)
        b = tile.noise((5, 9), 15, octaves=4, offset=(1., -1.))
        np.testing.assert_allclose(a, b, atol=3.e-6)
        self.assertGreater(np.abs(a - tile.noise((5, 9), 16, octaves=4)).mean(), .1)
        first, edge, tone = tile.cells((3, 7), 13)
        self.assertTrue((edge >= 0).all() and (first >= 0).all() and tone.std() > .15)
        for left, right in zip((first, edge, tone), tile.cells((3, 7), 13, offset=(-2., 3.))):
            np.testing.assert_allclose(left, right, atol=4.e-6)

    def test_physical_slopes(self):
        tile = Tile((128, 256), span=(1., 4.))
        n = 2 * tile.normal(.1 * tile.u - .2 * tile.v) - 1
        direction = np.array([-.1, .05, 1.])
        np.testing.assert_allclose(n[30, 80], direction / np.linalg.norm(direction), atol=2.e-6)
        np.testing.assert_allclose(np.linalg.norm(n, axis=-1), 1., atol=2.e-6)
        self.assertGreater(n[40, 0, 0], 0)

    def test_layers(self):
        tile = Tile(64)
        bump = tile.noise(6, 2)
        colors = blend("ff7020", "40cdfe", smooth(-.3, .4, bump))
        maps = tile.material(colors, height=bump * .01, roughness=.6, metallic=.3, occlusion=.9)
        data = np.asarray(Image.open(BytesIO(maps["orm"])))
        np.testing.assert_allclose(data[0, 0], [230, 153, 76], atol=1)
        m = SurfaceMesh("sign")
        m.mat = "blue"
        m.face([(0, 0, 0), (1, 0, 0), (1, 1, 0)], "ffffff", uv=[(0, 0), (1, 0), (1, 1)])
        doc = BinaryScene(m, materials={"blue": maps}).doc
        self.assertEqual(len(doc["images"]), 3)
        self.assertEqual(doc["materials"][0]["pbrMetallicRoughness"]["metallicFactor"], 1.)
        for invalid in (0, 4097, (4, 0), -1):
            with self.assertRaises(ValueError):
                Tile(invalid)
        with self.assertRaises(ValueError):
            tile.noise(33, octaves=12)
        with self.assertRaises(ValueError):
            tile.material("ffee99", height=float("nan"))


class ImportTests(unittest.TestCase):
    def test_closed_revolution(self):
        from collections import Counter

        profile = [(0, 0), (0, 1), (1, 1), (1, 0.9), (0.2, 0.9), (0.2, 0)]
        m = SurfaceMesh("vessel")
        m.mat = "shell"
        m.revolve((1, 0.2, 0.3), profile, "ffffff", sides=29, direction=(1, 2, 3), stretch=(0.6, 1.5))
        part = m.parts["shell"]
        points = np.asarray(part.position)
        faces = np.asarray(part.indices).reshape((-1, 3))
        a, b, c = points[faces.T]
        n = np.cross(b - a, c - a)
        self.assertTrue((np.einsum("ik,ijk->ij", n, np.asarray(part.normal)[faces]) > 0).all())
        self.assertEqual(len(faces), 8 * 29)
        # Weld only for inspection. Every oriented edge must have one
        # opposite mate, including across UV seams and sharp shoulders.
        _, indices = np.unique(points.astype("f4"), axis=0, return_inverse=True)
        triangles = indices.reshape(-1)[faces]
        edges = Counter((a, b) for tri in triangles for a, b in zip(tri, np.roll(tri, -1)))
        self.assertTrue(all(count == 1 and edges[b, a] == 1 for (a, b), count in edges.items()))
        self.assertLessEqual(np.ptp(np.asarray(part.uvs)[faces, 0], axis=1).max(), 1 / 29 + 1e-10)
        self.assertTrue(
            BinaryScene(m, materials={"shell": dict(thickness=0.1, refraction=0.9, anisotropy=0.4)}).bytes()
        )
        ring = SurfaceMesh("loop")
        ring.mat = "trim"
        loop = [(0, 1), (0.15, 0.88), (0.22, 0.54), (-0.15, 0.36), (0, 1)]
        ring.revolve((0, 0, 0), loop, "fac493", sides=8, crease=180)
        normals = np.asarray(ring.parts["trim"].normal)
        self.assertEqual(len(normals), len(loop) * 9)
        np.testing.assert_allclose(normals[:9], normals[-9:])
        for invalid in (
            [(0, 0), (0, 1), (0, 0)],
            [(0, 1), (0, 1)],
            [(0, 1), (1, 0), (2, 1)],
            [(0, -1), (2, 1)],
            [(0, 0), (1, 0)],
        ):
            with self.assertRaises(ValueError):
                ring.revolve((0, 0, 0), invalid, "ffffff")

    def test_sheen(self):
        from toolchain.assets.materials import extension_problems, problems

        mesh = SurfaceMesh("velvet")
        mesh.box((0, 0, 0), (1, 2, 0.04), "ffffff")
        mesh.box_uv("clay", 1)
        image = BytesIO()
        Image.new("RGBA", (8, 8), (214, 53, 98, 180)).save(image, "PNG")
        slot = dict(sheenColor=[0.8, 0.12, 0.21], sheenRoughness=0.45)
        both = dict(slot, sheenColorMap=image.getvalue(), sheenRoughnessMap=image.getvalue())
        doc = BinaryScene(mesh, materials={"clay": both}).doc
        self.assertEqual(len(doc["images"]), 1)
        mat = doc["materials"][0]
        layer = mat["extensions"]["KHR_materials_sheen"]
        self.assertEqual(layer["sheenColorTexture"], layer["sheenRoughnessTexture"])
        self.assertEqual(layer["sheenColorFactor"], slot["sheenColor"])
        self.assertFalse(list(extension_problems(mat, 1)))
        self.assertFalse(list(problems(dict(slot, sheenColorMap="assets/cloth.png"), library=True)))
        for bad in (dict(sheenColor=[1, 0]), dict(sheenColor=[0.2, -0.02, 0.3]), dict(sheenRoughness=1.2)):
            with self.assertRaises(ValueError):
                BinaryScene(mesh, materials={"clay": dict(both, **bad)})
            self.assertTrue(list(problems(bad, library=True)))
        layer["sheenRoughnessTexture"]["texCoord"] = 1
        self.assertTrue(list(extension_problems(mat, 1)))

    def test_glass(self):
        from toolchain.assets.materials import extension_problems, problems

        mesh = SurfaceMesh("panel")
        mesh.mat = "glass"
        mesh.box((0, 0, 0), (1, 2, 0.04), "ffffff")
        mesh.box_uv("glass", 1)
        image = BytesIO()
        Image.new("RGB", (8, 8), (255, 127, 0)).save(image, "PNG")
        slot = dict(ior=1.52, refraction=0.75, thickness=0.04, attenuationColor=[0.96, 1, 0.8], attenuationDistance=2)
        doc = BinaryScene(mesh, materials={"glass": dict(slot, refractionMap=image.getvalue())}).doc
        material = doc["materials"][0]
        extensions = material["extensions"]
        self.assertEqual(
            extensions["KHR_materials_volume"],
            dict(thicknessFactor=0.04, attenuationColor=[0.96, 1, 0.8], attenuationDistance=2),
        )
        self.assertEqual(
            extensions["KHR_materials_transmission"], dict(transmissionFactor=0.75, transmissionTexture=dict(index=0))
        )
        self.assertFalse(list(extension_problems(material, 1)))
        self.assertFalse(list(problems(slot)))
        self.assertEqual(len(list(extension_problems(material, 0))), 1)
        for bad in (
            dict(refraction=1.01),
            dict(thickness=-0.1),
            dict(attenuationDistance=True),
            dict(attenuationColor=[1, 0.1]),
            dict(attenuationColor=[1, -0.1, 1]),
        ):
            self.assertTrue(list(problems(bad)))
            with self.assertRaises(ValueError):
                BinaryScene(mesh, materials={"glass": dict(slot, **bad)})
        extensions["KHR_materials_volume"]["attenuationDistance"] = 0
        self.assertEqual(len(list(extension_problems(material, 1))), 1)
        with self.assertRaises(ValueError):
            BinaryScene(mesh, materials={"glass": dict(slot, unlit=True)})

    def test_surface_metadata(self):
        m = Mesh("sail")
        m.mat = "linen"
        m.box((0, 0, 0), (1, 2, .05), "f7dda9")
        settings = dict(sway=.3, transmission=.6, pin=True, scroll=[0, -.15], mirror=.48)
        scene = BinaryScene(m, materials={"linen": {"roughness": .88, "ifscape": settings}})
        self.assertEqual(scene.doc["materials"][0]["extras"]["ifscape"], settings)
        for bad in ({"normal": "assets/map.png"}, {"transmission": 1.5}, {"pin": 1},
                    {"uvScale": [1]}, {"sway": -1}, {"nonsense": 1}, {"color": "hello"}, {"mirror": -1}, {"mirror": 1.01}):
            with self.subTest(settings=bad), self.assertRaisesRegex(ValueError, "linen.ifscape"):
                BinaryScene(m, materials={"linen": {"roughness": .8, "ifscape": bad}})

    def test_minimal_emitter(self):
        m = SurfaceMesh("votive")
        m.mat = "flame"
        m.box((0, 1, 0), (.1, .3, .1), "ffffff")
        scene = BinaryScene(m, materials={"flame": {"emissive": np.array([5, 3, .5], dtype="f")}})
        material = scene.doc["materials"][0]
        self.assertEqual(material["pbrMetallicRoughness"], {"roughnessFactor": 1, "metallicFactor": 0})
        self.assertEqual(material["emissiveFactor"], [1, .6, .1])
        self.assertEqual(material["extensions"]["KHR_materials_emissive_strength"]["emissiveStrength"], 5)
        self.assertIn(b"flame", scene.bytes())
        for key, invalid in (("metallic", -1), ("roughness", float("inf")), ("emissive", [0, 1, float("nan")]),
                             ("emissive", -1), ("factor", [0, 0, 1]), ("factor", [0, 1.1, 1, 1]), ("metallic", True)):
            with self.subTest(key=key, invalid=invalid), self.assertRaisesRegex(ValueError, "flame." + key):
                BinaryScene(m, materials={"flame": {key: invalid}})

    def test_route(self):
        line = Route([[0,1,1],[0,1,-2],[0,1,-3],[0,1,-80]])
        np.testing.assert_allclose(line.knots, [0,3,4,81])
        np.testing.assert_allclose(line.offset(34, 2, 3), [2,4,-33])
        p, forward = line.at([0,2,100])
        np.testing.assert_allclose(p[:,2], [1,-1,-80])
        np.testing.assert_allclose(forward[:,2], [-1]*3)
        points = [[0,0,0],[4,2,1],[6,1,-6],[0,0,-5]]
        loop = Route(dict(points=points,closed=True))
        np.testing.assert_allclose(loop.at(loop.knots)[0][:-1], points, atol=1.e-7)
        np.testing.assert_allclose(loop.at(-1)[0], loop.at(loop.length-1)[0])
        d, p, f = loop.samples(.1)
        self.assertLessEqual(np.max(np.diff(d)), .1)
        self.assertLessEqual(np.max(np.linalg.norm(np.diff(p,axis=0),axis=1)), .1)
        np.testing.assert_allclose(np.linalg.norm(f,axis=1), np.ones(len(p)))
        for invalid in ([[0,0,0]], [[0,0,0],[0,0,0]], [[0,0,0],[1,2,3],[0,0,0]]):
            with self.assertRaises(ValueError):
                Route(invalid)

    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="art-", dir=scratch_dir())
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)
        self.assets = self.directory / "assets"
        self.assets.mkdir()
        self.icons = ROOT / "tests/fixtures/media/ui"
        self.models = ROOT / "tests/fixtures/media/models"

    def test_rig_info(self):
        courier = art.describe(self.models / "courier.glb")
        self.assertIn("glide", courier["animations"])
        self.assertGreater(courier["joints"][0], 2)
        self.assertGreater(courier["triangles"], 1000)

    def test_model_round_trip(self):
        source = self.models / "tower_maple.glb"
        before = art.describe(source)
        for embedded in (True, False):
            folder = self.assets / ("图集 " + str(embedded))
            info = art.unpack(source, folder, embedded)
            for key in ("triangles", "images", "materials", "animations", "primitives"):
                self.assertEqual(before[key], info[key])
            data = read_object(Path(info["file"]))
            self.assertEqual(data["images"][0]["uri"].startswith("data:"), embedded)
            if not embedded:
                self.assertTrue((folder / data["images"][0]["uri"]).exists())
                with self.assertRaises(Problem):
                    art.unpack(source, folder, False)

    def test_invalid_model(self):
        path = self.assets / "broken.gltf"
        for fields in ({"materials": None}, {"accessors": [{"count": -1}]},
                       {"meshes": [{"primitives": [{"attributes": {"POSITION": 23}}]}]}):
            write_json(path, {"asset": {"version": "2.0"}, **fields})
            with self.assertRaises(Problem):
                art.describe(path)

    def test_reusable_geometry_and_clip(self):
        rig = Rig()
        root = rig.bone("pivot", (0, 0, 0))
        lid = rig.bone("lid", (1, 2, 0), root)
        rig.channel("open", lid, "rotation", [0, .5, 1], [(0, 0, 0), (0, 0, 30), (0, 0, 80)])
        mesh = Mesh("box")
        mesh.box((0, 1, 0), (2, 2, 1), "ee7722")
        mesh.mat, mesh.joint = "wood", lid
        mesh.box((0, 2, 0), (2, .14, 1), "ffee88")
        asset = self.assets / "box.glb"
        scene = BinaryScene(mesh, materials={"wood": {"roughness": .82}}, rig=rig)
        asset.write_bytes(scene.bytes())
        description = art.describe(asset)
        self.assertEqual(description["joints"], [2])
        self.assertEqual(description["triangles"], 24)
        self.assertIn("open", description["animations"])
        self.assertEqual(description["materials"], 2)
        self.assertEqual(scene.bytes(), asset.read_bytes())

    def test_indexed_shapes_and_materials(self):
        mesh = SurfaceMesh("filigree")
        mesh.ellipsoid((0, 0, 0), (3, 1, 2), "ddbb77")
        part = mesh.parts["clay"]
        p = np.asarray(part.position)
        a, b, c = p[np.asarray(part.indices).reshape(-1, 3).T]
        self.assertTrue((np.sum(a * np.cross(b - a, c - a), axis=1) > 0).all())
        path = catmull_rom([(0, 0, 0), (0, 1, 0), (1, 2, 1), (2, 3, 1)])
        u, v = curve_frames(path)
        self.assertTrue(np.allclose((u * v).sum(axis=1), 0))
        self.assertTrue(np.allclose(np.linalg.norm(u, axis=1), 1))
        mesh.sweep(path, .1, "7799cc", caps=True)
        mesh.grid([[(0, 0, 1), (1, 0, 1)], [(0, 1, 1), (1, 1, 1)]], "ffffff", uv_scale=(2, 2))
        png = (self.icons / "wave.png").read_bytes()
        scene = BinaryScene(mesh, materials={"clay": {"roughness": .7, "emissive": [5, 2, 0],
                                                     "normal": png, "orm": png, "doubleSided": True}})
        material = scene.doc["materials"][0]
        self.assertEqual(len(part.uvs), len(part.position))
        self.assertEqual(material["emissiveFactor"], [1, .4, 0])
        self.assertEqual(material["extensions"]["KHR_materials_emissive_strength"]["emissiveStrength"], 5)
        self.assertEqual(material["occlusionTexture"]["index"],
                         material["pbrMetallicRoughness"]["metallicRoughnessTexture"]["index"])
        target = self.assets / "filigree.glb"
        target.write_bytes(scene.bytes())
        self.assertEqual(art.describe(target)["triangles"], mesh.triangles)
        with self.assertRaises(ValueError):
            mesh.sweep([(0, 0, 0), (0, 0, 0)], 1, "ffffff")
        with self.assertRaises(ValueError):
            mesh.grid([[(0, 0, 0)] * 3] * 2, "ffffff")

    def test_invalid_bones_and_samples(self):
        rig = Rig()
        with self.assertRaises(ValueError):
            rig.bone("orphan", (0, 0, 0), 0)
        root = rig.bone("root", (0, 0, 0))
        for times in ([1, .1], [0, 0], [0, float("inf")], [-1, 1], [0]):
            with self.subTest(times=times), self.assertRaises(ValueError):
                rig.channel("run", root, "translation", times, [(0, 0, 0), (1, 2, 3)])
        rig.channel("run", root, "translation", [0, 1], [(0, 0, 0), (1, 2, 3)])
        with self.assertRaises(ValueError):
            rig.channel("run", root, "translation", [0], [(1, 0, 0)])
        for i in range(1, 256):
            rig.bone(str(i), (0, 1, 0), root)
        with self.assertRaises(ValueError):
            rig.bone("overflow", (1, 1, 0), root)

    def test_incomplete_mesh_and_invalid_material(self):
        mesh = Mesh("new")
        with self.assertRaises(ValueError):
            BinaryScene(mesh)
        mesh.mat = "jade"
        mesh.box((0, 1, 0), (2, 2, 1), "33aa9d")
        with self.assertRaisesRegex(ValueError, "jade"):
            BinaryScene(mesh)
        with self.assertRaisesRegex(ValueError, "joint"):
            BinaryScene(mesh, materials={"jade": {"roughness": .7}}, rig=Rig())

    def test_row_major_sprite_metadata(self):
        files = [self.icons / (name + ".png") for name in ("heart", "gem", "dash")]
        out = self.assets / "icons.png"
        info = art.atlas(files, out, 2, 8)
        self.assertEqual(json.loads(Path(info["metadata"]).read_bytes()), info["sprite"])
        self.assertEqual(info["sprite"]["texture"], "assets/icons.png")
        self.assertEqual(info["sprite"]["frames"], 3)
        with Image.open(out) as image, Image.open(files[2]) as source:
            w, h = source.size
            self.assertEqual(image.size, (2 * w, 2 * h))
            self.assertEqual(image.crop((0, h, w, 2 * h)).tobytes(), source.convert("RGBA").tobytes())
            self.assertIsNone(image.crop((w, h, w * 2, h * 2)).getbbox())
        with self.assertRaises(Problem):
            art.atlas(files, out, 2, 8)

    def test_unequal_frames(self):
        out = self.assets / "wrong.png"
        with self.assertRaises(Problem):
            art.atlas([self.icons / "heart.png", self.icons / "button.png"], out, 1, 0)
        self.assertFalse(out.exists())

    def test_in_progress_or_failed_build_cannot_be_reused(self):
        project = Project.load(str(ROOT / "templates/3d"))
        target = self.directory / "build"
        write_json(target / ".ifscape-source.json", {"project": str(project.path),
                                                     "platform": "web", "id": project.id})
        (target / ".ifscape-incomplete").touch()
        with self.assertRaises(Problem) as caught:
            build(project, "web", target, clean=False, no_build=True, quiet=True)
        self.assertEqual(caught.exception.code, "incomplete_build")


if __name__ == "__main__":
    unittest.main()
