"""Paint across generated tiles with stable density and one scene transaction."""

from math import dist, hypot
from unittest import TestCase
from unittest.mock import patch

from apps.studio import collision_mesh
from apps.studio.session import Session
from apps.studio.tests.environment import studio_home
from apps.studio.tests.terrain_fixture import fixture, MAIN, RECIPE
from toolchain.assets import terrain
from toolchain.projects.project import Problem, read_object


class AcrossTiles(TestCase):
    def setUp(self):
        self.game = fixture(studio_home(self))
        self.value = read_object(self.game.path / RECIPE)
        self.map = terrain.plan(self.game, RECIPE, self.value, scene=MAIN, out="scenes/valley")
        result = terrain.publish(self.map)
        self.s = Session(self.game)
        self.s.open_scene({"scene": result["entry"]})
        self.spec = dict(
            surface="terrain",
            target="terrain_0_0",
            strokes=[[[-55, -8], [55, 8]]],
            radius=8,
            count=120,
            spacing=1.3,
            seed=42,
        )

    def op(self, op, ui=False, **args):
        s = self.s
        return s.request(
            dict(v=1, session=s.id, copy=self.game.copy_id, base=s.revision, op=op, args=args), "ui" if ui else "cli"
        )

    def place(self, op="plan", ui=False, **values):
        return self.op(op, ui, copy={"ids": ["marker"], "scatter": self.spec | values})

    def test_cross_seams_and_undo(self):
        before = self.s.doc.content
        observed = self.place()
        self.assertEqual(self.place(ui=True)["sites"], observed["sites"])
        self.assertEqual(observed["pattern"]["surface"]["tiles"], 8)
        self.assertEqual(len(observed["sites"]), 120)
        touched = set()
        for i, (x, y, z) in enumerate(observed["sites"]):
            sample = self.map.sample(x, z)
            touched.add(tuple(sample["tile"]))
            self.assertAlmostEqual(sample["position"][1], y, places=5)
            for u, _, v in observed["sites"][:i]:
                self.assertGreaterEqual(hypot(x - u, z - v), 1.3 - 1e-7)
        self.assertGreaterEqual(len(touched), 6)
        self.assertEqual(self.s.doc.content, before)
        written = self.place("compose")
        self.assertEqual(written["pattern"], observed["pattern"])
        self.assertEqual(len(written["created"]), 120)
        self.assertEqual(self.op("undo")["content"], before)

    def test_mask_density_threshold_and_inversion(self):
        for layer, minimum, invert in (("草坡", 0.8, False), ("河床", 0.95, True), ("岩壁", 0.3, False)):
            names = [r["name"] for r in self.value["layers"]]
            mask = dict(layer=layer, minWeight=minimum, invertLayer=invert)
            result = self.place(**mask)
            self.assertEqual(self.place(**mask, scale=[1, 1.3], yaw=[0, 45])["sites"], result["sites"])
            self.assertEqual(len(result["sites"]), 120)
            self.assertGreater(result["pattern"]["rejected"]["layer"], 0)
            for x, y, z in result["sites"]:
                w = self.map.sample(x, z)["layers"][names.index(layer)]
                self.assertGreaterEqual(1 - w if invert else w, minimum - 1e-7)
        self.assertNotEqual(self.place(layer="河床")["sites"], self.place(layer="草坡")["sites"])

    def test_only_reads_touched_tiles_and_verifies_cached_sources(self):
        self.spec.update(strokes=[], radius=3, count=4)
        with patch.object(collision_mesh, "mounted_bytes", wraps=collision_mesh.mounted_bytes) as read:
            self.assertEqual(self.place()["pattern"]["surface"]["loaded"], 0)
            self.assertEqual(read.call_count, 0)
            self.spec["strokes"] = [[[46, 15]]]
            result = self.place()
            self.assertEqual(result["pattern"]["surface"]["loaded"], 1)
            self.assertEqual(read.call_count, 1)
            self.assertEqual(self.place(), result)
            self.assertEqual(read.call_count, 2)
            path = read.call_args.args[1]
            self.assertTrue(path.endswith("/3_1.glb"), path)
        file = self.game.path / path
        file.write_bytes(file.read_bytes() + b"\0")
        with self.assertRaises(Problem) as error:
            self.place("compose")
        self.assertEqual(error.exception.code, "source_conflict")
        self.assertFalse(self.s.doc.diff())

    def test_layout_reuse_keeps_selection_and_edits_current(self):
        tile = "terrain_1_1"
        first = self.place(strokes=[])["pattern"]["surface"]
        layout = self.s.doc._terrain_layout
        self.assertEqual(self.place(target=tile, strokes=[])["pattern"]["surface"]["box"], first["box"])
        self.assertIs(self.s.doc._terrain_layout, layout)
        with self.assertRaises(Problem) as conflict:
            self.op("plan", copy={"ids": [tile], "scatter": self.spec})
        self.assertEqual(conflict.exception.code, "invalid_surface")
        self.op("edit", path=f"/entities/{tile}/position", value=[100, 20, 100])
        after = self.place(strokes=[])["pattern"]["surface"]
        self.assertGreater(after["box"][1][0], first["box"][1][0])
        self.assertEqual(self.place(strokes=[], targets=[self.spec["target"]])["pattern"]["surface"]["tiles"], 1)
        self.op("undo")
        self.assertEqual(self.place(strokes=[])["pattern"]["surface"], first)

    def test_rotated_reflected_subset_matches_generic_projection(self):
        tile = "terrain_2_0"
        self.op("edit", path=f"/entities/{tile}/rotation", value=[0, 37, 0])
        self.op("edit", path=f"/entities/{tile}/scale", value=[-1, 1.5, 0.7])
        spec = dict(target=tile, strokes=[[[16, -16]]], radius=9, count=32)
        selected = self.place(**spec, targets=[tile])
        normal = self.place(**spec, surface="model")
        self.assertEqual(len(selected["sites"]), 32)
        for key in ("sites", "normals"):
            for a, b in zip(selected[key], normal[key]):
                self.assertLess(dist(a, b), 1e-6)
        self.op("edit", path=f"/entities/{tile}/rotation", value=[30, 0, 0])
        with self.assertRaises(Problem):
            self.place(**spec, targets=[tile])

    def test_reject_bad_filters_or_missing_tiles(self):
        for spec in (
            dict(targets=[]),
            dict(targets=["terrain_1_0"]),
            dict(targets=["terrain_0_0", "marker"]),
            dict(targets=["terrain_0_0", "terrain_0_0"]),
            dict(target="marker"),
            dict(layer="none"),
            dict(layer="草坡", invertLayer=1),
            dict(minWeight=0),
            dict(layer="岩壁", minWeight=1.1),
            dict(surface="model", layer="河床"),
        ):
            with self.subTest(spec=spec), self.assertRaises(Problem):
                self.place(**spec)
        self.assertFalse(self.s.doc.diff())
