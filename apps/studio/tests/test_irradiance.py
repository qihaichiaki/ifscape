"""Mounted field queries use the same version and coordinates as the player."""

from math import prod
import shutil
import unittest

from apps.studio.session import Session
from apps.studio.tests.environment import studio_home, ROOT
from toolchain.assets.irradiance import HEADER, SH, MOMENTS, LIMIT, STRIDE
from toolchain.projects.project import Problem, Project, read_object, write_json

FIELD = "assets/双室.irradiance"


def volume(grid):
    header = HEADER.pack(b"IFSCIR01", *grid, -1, 0.5, 1, 0.5, 1, 0.25, 16)
    depths = MOMENTS.pack(*([65535] * 512))
    return header + b"".join(SH.pack(i, 2, 3, *([0] * 33)) + depths for i in range(prod(grid)))


class Field(unittest.TestCase):
    def setUp(self):
        path = studio_home(self) / "room"
        shutil.copytree(ROOT / "templates/basic3d", path)
        self.game = Project.load(str(path))
        self.source = self.game.path / self.game.game["scene"]
        self.file = self.game.path / FIELD
        self.data = volume([4, 3, 2])
        self.file.write_bytes(self.data)
        (self.game.path / "assets/bad.irradiance").write_bytes(self.data[:-1])
        write_json(self.source, {"name": "field", "entities": [], "environment": {"irradiance": FIELD}})
        self.s = Session(self.game)

    def op(self, op, **args):
        s = self.s
        return s.request(dict(v=1, session=s.id, copy=s.project.copy_id, base=s.revision, op=op, args=args))

    def test_list_layer_and_sliced_order(self):
        self.assertEqual(self.s.dimension, "3d")
        self.assertIn("irradiance", self.op("describe")["lighting"]["only"])
        before = self.op("lighting")["environment"]
        self.assertEqual(before["irradianceBias"], 0.06)
        self.assertEqual(before["irradiance"], FIELD)
        listing = self.op("lighting", only="irradiance")
        self.assertEqual(listing["total"], 1)
        metadata = listing["items"][0]["irradiance"]
        self.assertEqual(metadata["points"], 24)
        self.assertNotIn("samples", metadata)
        self.assertFalse(hasattr(self.s, "_field_samples"))
        self.assertFalse(self.op("lighting", only="irradiance", query="冷")["items"])
        page = self.op("lighting", only="irradiance", file=FIELD, layer=1, offset=3, limit=2)
        self.assertEqual(page["total"], 8)
        a, b = page["items"]
        self.assertEqual([a["index"], b["index"]], [7, 16])
        self.assertEqual(b["cell"], [0, 1, 1])
        self.assertEqual(b["position"], [-1, 1.5, 1.25])
        self.assertEqual(b["nominal"], b["position"])
        self.assertEqual(b["offset"], [0, 0, 0])
        self.assertFalse(b["inactive"])
        self.assertEqual(b["rgb"], [16, 2, 3])
        self.assertEqual(b["near"], b["distance"])
        self.assertEqual(self.op("lighting", only="irradiance", file=FIELD, offset=16, limit=1)["items"], [b])
        self.assertFalse(self.s.doc.diff())

    def test_adjusted_and_embedded_points_are_separate_and_keep_lattice_indices(self):
        data = bytearray(self.data)
        for index, move in ((3, [0.1, 0, 0, 0]), (7, [0.125, -0.25, 0.0625, 0]), (16, [0, 0.2, 0, 1])):
            start = HEADER.size + index * STRIDE
            coeff = list(SH.unpack_from(data, start))
            coeff[15:28:4] = move
            SH.pack_into(data, start, *coeff)
        self.file.write_bytes(data)
        self.s = Session(self.game)
        args = dict(only="irradiance", file=FIELD)
        shifted = self.op("lighting", **args, status="relocated", offset=1, limit=1)
        self.assertEqual(shifted["total"], 2)
        self.assertEqual(shifted["irradiance"]["relocated"], 2)
        p = shifted["items"][0]
        self.assertEqual(p["index"], 7)
        self.assertEqual(p["nominal"], [0.5, 1.5, 1])
        self.assertEqual(p["position"], [0.625, 1.25, 1.0625])
        self.assertEqual(self.op("lighting", **args, layer=1, status="relocated")["items"], [p])
        blocked = self.op("lighting", **args, layer=1, status="inactive")
        self.assertEqual(blocked["total"], 1)
        self.assertEqual(blocked["items"][0]["index"], 16)
        self.assertTrue(blocked["items"][0]["inactive"])
        self.assertEqual(self.op("lighting", **args, layer=0, status="inactive")["total"], 0)
        for extra in (dict(status="bad"), dict(status=True), dict(status="inactive", file=None)):
            with self.assertRaises(Problem):
                self.op("lighting", **{**args, **extra})

    def test_missing_or_modified_source(self):
        args = dict(only="irradiance", file=FIELD)
        self.op("lighting", **args)
        for override in (
            dict(file="../outside.irradiance"),
            dict(file=13),
            dict(file="assets/bad.irradiance"),
            dict(layer=3),
            dict(layer=True),
            dict(layer=-1),
            dict(limit=LIMIT + 1),
            dict(query="red"),
            dict(only="looks"),
        ):
            with self.subTest(override=override), self.assertRaises(Problem):
                self.op("lighting", **{**args, **override})
        fresh = "assets/新增.irradiance"
        (self.game.path / fresh).write_bytes(self.data)
        with self.assertRaises(Problem) as missing:
            self.op("lighting", only="irradiance", file=fresh)
        self.assertEqual(missing.exception.code, "missing_resource")
        self.file.write_bytes(volume([2, 3, 4]))
        with self.assertRaises(Problem) as stale:
            self.op("lighting", **args)
        self.assertEqual(stale.exception.code, "source_conflict")
        self.assertFalse(self.s.doc.diff())

    def test_sparse_write_undo_and_validation(self):
        values = {"irradianceIntensity": 2.5, "irradianceBlend": 0.25, "irradianceBias": 0.075}
        invalid = {
            "irradianceIntensity": 65,
            "irradianceBlend": -0.1,
            "irradianceBias": 0.6,
            "irradiance": "assets/absent.irradiance",
        }
        for k, v in invalid.items():
            with self.subTest(key=k), self.assertRaises(Problem):
                self.op("edit", path="/environment/" + k, value=v)
        self.assertFalse(self.s.doc.diff())
        start = self.s.doc.content
        self.op("edit", changes=[dict(path="/environment/" + k, value=v) for k, v in values.items()])
        self.op("undo")
        self.assertEqual(self.s.doc.content, start)
        self.op("redo")
        self.op("save", stamp=self.s.stamp, content=self.s.doc.content)
        self.assertEqual(read_object(self.source)["environment"], {"irradiance": FIELD, **values})
        self.assertEqual(self.file.read_bytes(), self.data)

    def test_live_grid_without_baked_source(self):
        path = "/environment/diffuseGI"
        write_json(self.source, {"name": "live", "entities": [], "camera3d": {}})
        self.s = Session(self.game)
        grid = dict(grid=[8, 3, 7], at=[-2.8, 0.5, -2.4], spacing=[0.8, 0.9, 0.8], response=0.18)
        self.assertEqual(self.op("describe")["lighting"]["diffuseGI"]["op"], "lighting.sample")
        self.assertIs(self.op("lighting")["environment"]["diffuseGI"], False)
        before = self.s.doc.content
        for broken in (
            True,
            0,
            {},
            {**grid, "unknown": True},
            {**grid, "grid": [2, True, 1]},
            {**grid, "grid": [128, 1, 65]},
            {**grid, "at": [0, -100001, 0]},
            {**grid, "spacing": [1, 0.024, 1]},
            {**grid, "response": 2.01},
            {**grid, "scroll": "xy"},
            {**grid, "scroll": True},
            {**grid, "period": 0},
            {**grid, "period": 9},
            {**grid, "period": 2.0},
            {**grid, "period": True},
        ):
            with self.subTest(broken=broken), self.assertRaises(Problem):
                self.op("edit", path=path, value=broken)
        self.assertEqual(self.s.doc.content, before)
        self.op("edit", path=path, value=grid)
        self.assertEqual(self.s.dimension, "3d")
        for off in (None, False):
            self.op("edit", path=path, value=off)
            self.assertIs(self.op("lighting")["environment"]["diffuseGI"], off)
            self.op("undo")
        self.assertEqual(self.op("lighting")["environment"]["diffuseGI"], grid)
        self.op("save", stamp=self.s.stamp, content=self.s.doc.content)
        self.assertEqual(read_object(self.source)["environment"], {"diffuseGI": grid})
        write_json(self.source, {"name": "live", "entities": [], "environment": {"diffuseGI": grid}})
        self.assertEqual(Session(self.game).dimension, "3d")

    def test_following_grid_round_trip_and_undo(self):
        original = self.source.read_bytes()
        path = "/environment/diffuseGI"
        shape = dict(grid=[25, 4, 25], at=[0, 0.5, 0], spacing=[1.5, 1, 1.5])
        for mode, period in (("fixed", 1), ("xz", 4), ("xyz", 8)):
            with self.subTest(mode=mode):
                value = dict(shape, scroll=mode, period=period)
                self.op("edit", path=path, value=value)
                self.op("save", stamp=self.s.stamp, content=self.s.doc.content)
                self.assertEqual(Session(self.game).doc.current["environment"]["diffuseGI"], value)
                self.assertEqual(self.op("lighting")["environment"]["diffuseGI"], value)
                self.op("undo")
                self.op("save", stamp=self.s.stamp, content=self.s.doc.content)
                self.assertEqual(self.source.read_bytes(), original)
