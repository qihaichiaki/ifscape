"""Texture provenance, GLB extraction, typed channels and resource isolation."""

import base64
from io import BytesIO
import shutil
import unittest

from PIL import Image
from apps.studio.session import Session
from apps.studio.tests.environment import ROOT, studio_home
from toolchain.assets import BinaryScene, SurfaceMesh
from toolchain.projects.project import Project, Problem, read_object, write_json

SLOT = "lacquer/~A"
MODEL = "assets/sword.glb"
MASK = "assets/磨损.png"


def png(pixel):
    raw = BytesIO()
    Image.new("RGBA", (96, 48), pixel).save(raw, "PNG")
    return raw.getvalue()


def swatch(row):
    with Image.open(BytesIO(base64.b64decode(row["preview"].split(",", 1)[1]))) as image:
        return image.size, image.getpixel((0, 0))


class Textures(unittest.TestCase):
    def setUp(self):
        self.root = root = studio_home(self) / "drawing"
        shutil.copytree(ROOT / "templates/basic3d", root)
        self.game = Project.load(str(root))
        folder = root / "assets"
        folder.mkdir(exist_ok=True)
        self.mask = png((170, 40, 36, 128))
        (root / MASK).write_bytes(self.mask)
        mesh = SurfaceMesh("sword")
        mesh.mat = SLOT
        mesh.box([0, 0, 0], [1, 2, 3], "ffffff")
        self.model = BinaryScene(
            mesh,
            materials={
                SLOT: {
                    "texture": png((12, 15, 33, 255)),
                    "orm": png((22, 47, 87, 0)),
                    "occlusionStrength": 0.33,
                    "emissive": [2, 0.25, 0],
                    "ifscape": {"mirror": 0.2},
                    "roughness": 0.65,
                }
            },
        )
        doc = self.model.doc
        doc["images"].append({"uri": "%E7%A3%A8%E6%8D%9F.png"})
        doc["textures"].append({"source": 2})
        doc["materials"][0]["occlusionTexture"]["index"] = 2
        self.data = self.model.bytes()
        (root / MODEL).write_bytes(self.data)
        scene = read_object(root / self.game.game["scene"])
        scene["entities"].append({"id": "A/0", "mesh": {"model": MODEL, "texture": MASK, "roughness": 0.14}})
        write_json(root / self.game.game["scene"], scene)
        self.session = Session(self.game)

    def op(self, op, **args):
        s = self.session
        return s.request(dict(v=1, session=s.id, copy=s.project.copy_id, op=op, args=args))

    def read(self, **kwargs):
        return self.op("materials", id="A/0", file=MODEL, slot=SLOT, **kwargs)["detail"]

    def test_source_precedence_and_packed_channels(self):
        record = self.read(nodeIndex=0)
        self.assertEqual(record["origin"], "extras")
        self.assertEqual(record["model"]["emission"], [2, 0.25, 0])
        self.assertEqual(record["settings"]["mirror"], 0.2)
        self.assertEqual(record["factors"]["roughness"], {"value": 0.14, "via": "mesh"})
        self.assertEqual(record["path"], "/entities/A~10/mesh/materials/lacquer~1~0A")
        albedo = record["maps"]["albedo"]
        self.assertEqual(albedo["via"], "mesh")
        self.assertEqual(albedo["current"], {"file": MASK})
        self.assertEqual(albedo["model"], {"file": MODEL, "image": 0})
        ao = record["maps"]["occlusion"]
        self.assertEqual(ao["current"], {"file": MASK})
        self.assertEqual(ao["channels"], "r")
        orm = record["maps"]["orm"]["current"]
        self.assertEqual(orm, {"file": MODEL, "image": 1})
        rows = self.op("textures", items=[albedo["model"], ao["current"]], size=48)["items"]
        self.assertEqual(swatch(rows[0]), ((48, 24), (12, 15, 33, 255)))
        self.assertEqual(rows[1]["width"], 96)
        for key, value in zip("rgba", [22, 47, 87, 0]):
            self.assertEqual(swatch(self.op("textures", items=[orm], channel=key)["items"][0])[1], value)
        self.assertEqual(self.session.revision, 0)
        self.assertEqual((self.root / MODEL).read_bytes(), self.data)
        self.session.doc.edit({"changes": [{"path": "/entities/A~10/mesh/materials/*", "value": {"orm": MASK}}]}, "cli")
        changed = self.read()
        self.assertEqual(changed["origin"], "wildcard")
        self.assertEqual(changed["maps"]["orm"]["current"], {"file": MASK})
        self.assertEqual(changed["maps"]["occlusion"]["via"], "wildcard")
        self.assertEqual(changed["factors"]["occlusion"]["value"], 1)
        self.session.doc.edit({"changes": [{"path": record["path"], "value": {"roughness": 0.22}}]}, "cli")
        changed = self.read()
        self.assertEqual(changed["origin"], "slot")
        self.assertEqual(changed["maps"]["orm"]["current"], orm)
        self.assertEqual(changed["factors"]["occlusion"]["value"], 0.33)
        self.assertEqual(changed["factors"]["roughness"]["value"], 0.22)
        self.session.doc.travel(True)
        self.assertEqual(self.read()["origin"], "wildcard")

    def test_illustration_textures(self):
        slot = {"shading": "face", "shadeMap": MASK, "matcapMap": MASK, "shadeRamp": MASK, "shadeThreshold": -0.14}
        self.session.doc.edit({"changes": [{"path": self.read()["path"], "value": slot}]}, "cli")
        maps = self.read()["maps"]
        self.assertEqual(maps["shadeMap"]["space"], "linear")
        self.assertEqual(maps["shadeMap"]["channels"], "rgba")
        self.assertEqual(maps["matcapMap"]["space"], "srgb")
        self.assertEqual(maps["shadeRamp"]["space"], "srgb")
        for key in ("shadeMap", "matcapMap", "shadeRamp"):
            self.assertEqual(maps[key]["current"], {"file": MASK})
            self.assertEqual(maps[key]["via"], "slot")
        self.session.doc.travel(True)
        self.assertIsNone(self.read()["maps"]["shadeMap"]["current"])

    def test_limits_conflict_and_snapshot_identity(self):
        for item in (
            {"file": "game.json"},
            {"file": "assets/../game.json"},
            {"file": MODEL},
            {"file": MODEL, "image": True},
            {"file": MASK, "image": 0},
        ):
            with self.assertRaises(Problem):
                self.op("textures", items=[item])
        for extra in ({"size": True}, {"channel": "y"}, {"size": 2000}, {"stamp": "stale"}):
            with self.assertRaises(Problem):
                self.op("textures", items=[{"file": MASK}], **extra)
        with self.assertRaises(Problem):
            self.op("textures", items=[{"file": MASK}] * 13)
        with self.assertRaises(Problem):
            self.op("materials", id="A/0", file="assets/other.glb", slot=SLOT)
        with self.assertRaises(Problem):
            self.read(nodeIndex=77)
        with self.assertRaises(Problem):
            self.read(materialIndex=4)
        rows = self.op("textures", items=[{"file": MODEL, "image": 23}, {"file": MASK}])["items"]
        self.assertIn("code", rows[0])
        self.assertIn("preview", rows[1])
        (self.root / MASK).write_bytes(png((8, 72, 13, 255)))
        self.assertEqual(self.op("textures", items=[{"file": MASK}], size=72)["items"][0]["code"], "source_conflict")
        retained = self.session.textures
        self.session = Session(self.game)
        self.session.textures = retained
        self.assertEqual(swatch(self.op("textures", items=[{"file": MASK}])["items"][0])[1], (8, 72, 13, 255))

    def test_glass_factors_volume_and_local_overrides(self):
        m = self.model.doc["materials"][0]
        m["alphaMode"] = "MASK"
        m.setdefault("extensions", {}).update(
            KHR_materials_transmission={"transmissionFactor": 0.7, "transmissionTexture": {"index": 1}},
            KHR_materials_volume={
                "thicknessFactor": 0.35,
                "thicknessTexture": {"index": 0},
                "attenuationColor": [0.11, 0.16, 0.78],
                "attenuationDistance": 1.7,
            },
        )
        (self.root / MODEL).write_bytes(self.model.bytes())
        shared = "assets/window.material.json"
        write_json(self.root / shared, dict(refraction=0.25, attenuationColor=[0.65, 0.83, 1], refractionMap=MASK))
        self.session = Session(self.game)
        record = self.read()
        self.assertEqual(record["model"]["alphaMode"], "MASK")
        self.assertEqual(record["factors"]["refraction"], dict(value=0.7, via="model"))
        self.assertEqual(record["factors"]["thickness"]["value"], 0.35)
        self.assertEqual(record["factors"]["attenuationColor"]["value"], [0.11, 0.16, 0.78])
        self.assertEqual(record["maps"]["refractionMap"]["channels"], "r")
        self.assertEqual(record["maps"]["refractionMap"]["model"], {"file": MODEL, "image": 1})
        self.assertNotIn("thicknessMap", record["maps"])
        fields = dict(source=shared, refraction=-1, thickness=0, attenuationDistance=0)

        def apply():
            self.session.doc.edit({"changes": [{"path": record["path"], "value": dict(fields)}]}, "ui")
            return self.read()

        changed = apply()
        self.assertEqual(changed["factors"]["refraction"], dict(value=0.7, via="model"))
        self.assertEqual(changed["factors"]["attenuationColor"], dict(value=[0.65, 0.83, 1], via="shared"))
        self.assertEqual(changed["maps"]["refractionMap"]["via"], "shared")
        self.assertEqual(changed["maps"]["refractionMap"]["current"], {"file": MASK})
        self.assertEqual(changed["factors"]["attenuationDistance"]["value"], 0)
        self.assertEqual(changed["factors"]["thickness"]["value"], 0)
        fields["attenuationColor"] = [0.1, 0.4, 0.8]
        self.assertEqual(apply()["factors"]["attenuationColor"], dict(value=fields["attenuationColor"], via="slot"))

    def test_finish_extensions_and_relative_rotation(self):
        m = self.model.doc["materials"][0]
        m.setdefault("extensions", {}).update(
            {
                "KHR_materials_clearcoat": {
                    "clearcoatFactor": 0.74,
                    "clearcoatRoughnessFactor": 0.28,
                    "clearcoatTexture": {"index": 1},
                    "clearcoatRoughnessTexture": {"index": 0},
                    "clearcoatNormalTexture": {"index": 1, "scale": 0.3},
                },
                "KHR_materials_anisotropy": {
                    "anisotropyStrength": 0.7,
                    "anisotropyRotation": 0.45,
                    "anisotropyTexture": {"index": 1},
                },
                "KHR_materials_ior": {"ior": 1.6},
            }
        )
        (self.root / MODEL).write_bytes(self.model.bytes())
        self.session = Session(self.game)
        record = self.read()
        self.assertEqual(record["model"]["clearcoat"], 0.74)
        self.assertEqual(record["model"]["ior"], 1.6)
        self.assertEqual(record["maps"]["clearcoatMap"]["channels"], "r")
        self.assertEqual(record["maps"]["clearcoatRoughnessMap"]["channels"], "g")
        self.assertEqual(record["maps"]["anisotropyMap"]["space"], "linear")
        self.assertEqual(record["factors"]["clearcoatNormalScale"]["value"], 0.3)
        fields = {"clearcoat": 0.25, "anisotropyRotation": -1, "clearcoatNormal": MASK}
        self.session.doc.edit({"changes": [{"path": record["path"], "value": fields}]}, "ui")
        changed = self.read()
        self.assertEqual(changed["factors"]["clearcoatNormalScale"]["value"], 1)
        self.assertEqual(changed["factors"]["clearcoat"]["value"], 0.25)
        self.assertEqual(changed["factors"]["anisotropyRotation"]["value"], -0.55)

    def test_names_and_external_bin(self):
        gltf = self.model.doc
        gltf["buffers"][0]["uri"] = "sword.bin"
        gltf["materials"].append({"name": SLOT})
        primitive = gltf["meshes"][0]["primitives"][0]
        gltf["meshes"][0]["primitives"].append({**primitive, "material": 1})
        gltf["images"].append({"uri": "data:image/png;base64," + base64.b64encode(self.mask).decode("ascii")})
        (self.root / "assets/sword.bin").write_bytes(self.model.data)
        file = "assets/sword.gltf"
        write_json(self.root / file, gltf)
        scene = self.root / self.game.game["scene"]
        data = read_object(scene)
        data["entities"][-1]["mesh"]["lodModel"] = file
        data["entities"][-1]["mesh"]["lodDistance"] = 20
        write_json(scene, data)
        self.session = Session(self.game)

        def read(**kw):
            return self.op("materials", id="A/0", file=file, slot=SLOT, **kw)["detail"]

        self.assertEqual(read()["materialIndices"], [0, 1])
        self.assertIsNone(read(materialIndex=1)["maps"]["albedo"]["model"])
        items = [read()["maps"]["albedo"]["model"], {"file": file, "image": 3}]
        rows = self.op("textures", items=items)["items"]
        self.assertEqual(swatch(rows[0])[1], (12, 15, 33, 255))
        self.assertIn("preview", rows[1])
        retained = self.session.textures
        altered = bytearray(self.model.data)
        altered[:8] = bytes(8)
        (self.root / "assets/sword.bin").write_bytes(altered)
        self.session = Session(self.game)
        self.session.textures = retained
        self.assertEqual(self.op("textures", items=items)["items"][0]["code"], "invalid_texture")
