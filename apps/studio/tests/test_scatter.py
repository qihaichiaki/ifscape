"""Surface sampling, deterministic placement and transactional authoring."""

from hashlib import sha256
from math import dist, hypot
import unittest

from apps.studio.session import Session
from apps.studio.surface import Surface
from apps.studio.tests.collision_fixture import ramp
from apps.studio.tests.environment import studio_home
from apps.studio.tests.scatter_fixture import fixture, GROUP, HILL, MAIN, TREE
from apps.studio.transforms import pose
from toolchain.assets.instances import compile_instances
from toolchain.projects.project import Problem, read_object, write_json

BRUSH = {
    "target": "hills",
    "center": [0, 0],
    "radius": 11,
    "seed": 19,
    "count": 80,
    "spacing": 1.35,
    "scale": [0.75, 1.35],
    "minHeight": 0.15,
    "maxSlope": 35,
    "align": True,
}


class Brush(unittest.TestCase):
    def setUp(self):
        self.game = fixture(studio_home(self))
        self.main = self.game.path / MAIN
        ramp(self.game.path / "assets")
        scene = read_object(self.main)
        scene["entities"].append(
            {
                "id": "ramp",
                "mesh": {"model": "assets/road.gltf"},
                "scale": [-1, 1, 1],
                "body3d": {"type": "static", "shape": "mesh", "offset": [0, 5, 0], "localOffset": [0, 1, 0]},
            }
        )
        write_json(self.main, scene)
        self.s = Session(self.game)

    def op(self, op, *, ui=False, revision=None, **args):
        s = self.s
        return s.request(
            {
                "op": op,
                "session": s.id,
                "copy": self.game.copy_id,
                "args": args,
                "v": 1,
                "base": s.revision if revision is None else revision,
            },
            "ui" if ui else "cli",
        )

    def brush(self, op="plan", *, ids=None, ui=False, revision=None, **values):
        spec = {**BRUSH, **values}
        if "strokes" in values and "center" not in values:
            del spec["center"]
        return self.op(op, ui=ui, revision=revision, copy={"ids": ids or ["larch"], "scatter": spec})

    def test_preview_sparse_save_and_undo(self):
        tree = (self.game.path / TREE).read_bytes()
        self.op("edit", path="/entities/larch~1trunk/scale", value=[0.3, 0.8, 0.3])
        before = self.op("select", id="larch")
        plan = self.brush()
        self.assertEqual(plan, self.brush())
        ui = self.brush(ui=True)
        self.assertEqual(plan["sites"], ui["sites"])
        self.assertEqual(ui["pattern"], plan["pattern"])
        self.assertNotIn("additions", ui)
        self.assertEqual((ui["visualCount"], len(ui["visuals"])), (160, 64))
        self.assertEqual(self.s.doc.content, before["content"])
        self.assertEqual(self.s.revision, before["revision"])
        self.assertEqual(plan["pattern"]["surface"]["faces"], 1536)
        self.assertEqual(self.brush(yaw=[0, 5], scale=[1, 1])["sites"], plan["sites"])
        self.assertNotEqual(self.brush(seed=29)["sites"], plan["sites"])
        result = self.brush("compose")
        self.assertEqual(result["pattern"], plan["pattern"])
        self.assertEqual(result["selectedIds"], ["larch_81"])
        self.assertEqual(result["created"], [row["id"] for row in plan["additions"]])
        for i, (site, normal, row) in enumerate(zip(plan["sites"], plan["normals"], plan["additions"])):
            x, y, z = site
            self.assertLessEqual(hypot(x, z), 11)
            self.assertGreaterEqual(y, 0.15)
            for u, _, v in plan["sites"][:i]:
                self.assertGreaterEqual(hypot(x - u, z - v), 1.35 - 1e-7)
            p, _, axes = pose(self.s.doc.current["entities"], row["id"], {})
            self.assertLess(dist(p, site), 1e-6)
            self.assertLess(dist(normal, axes[1]), 1e-6)
            self.assertEqual(len(set(row["scale"])), 1)
            self.assertTrue(0.75 <= row["scale"][0] <= 1.35)
            self.assertEqual(self.s.doc.rows[row["id"]], row)
            self.assertNotIn("mesh", row)
            self.assertEqual(row["children"], {"trunk": {"scale": [0.3, 0.8, 0.3]}})
        # A second stroke in a later transaction avoids existing larches.
        for x, _, z in self.brush(count=12)["sites"]:
            for u, _, v in plan["sites"]:
                self.assertGreaterEqual(hypot(x - u, z - v), 1.35 - 1e-7)
        self.assertEqual(self.op("undo")["content"], before["content"])
        self.assertEqual(self.s.selected_ids, ["larch"])
        self.assertEqual(self.op("redo")["content"], result["content"])
        self.op("save", stamp=self.s.stamp, content=self.s.doc.content)
        self.assertEqual(read_object(self.main)["entities"][5:], plan["additions"])
        self.assertEqual((self.game.path / TREE).read_bytes(), tree)

    def test_mirrored_slope_and_proxy(self):
        args = dict(
            target="ramp",
            count=9,
            center=[0, 0],
            radius=7,
            minSlope=10,
            maxSlope=20,
            spacing=0.7,
            minHeight=-2,
            lift=0.2,
        )
        model = self.brush(**args)
        body = self.brush(**args, surface="collider")
        self.assertEqual(len(model["sites"]), 9)
        self.assertGreater(model["pattern"]["rejected"]["slope"], 0)
        self.assertGreater(model["pattern"]["rejected"]["surface"], 0)
        for (x, y, z), n, p in zip(model["sites"], model["normals"], body["sites"]):
            self.assertGreater(x, 0)
            self.assertAlmostEqual(y, x * 0.25 + 0.2)
            self.assertLess(dist(n, [-1 / 17**0.5, 4 / 17**0.5, 0]), 1e-7)
            self.assertLess(dist(p, [x, y + 6, z]), 1e-7)
        self.op("edit", path="/entities/ramp/position", value=[0, 3, 0])
        changed = self.brush(**args)
        self.assertAlmostEqual(changed["sites"][0][1], model["sites"][0][1] + 3)

    def test_disconnected_strokes_and_cube(self):
        args = dict(
            target="lake", minHeight=-1, count=15, radius=0.75, spacing=0.2, strokes=[[[-9, -6], [-6, -6]], [[9, 6]]]
        )
        plan = self.brush(**args)
        self.assertEqual(plan["sites"], self.brush(**{**args, "strokes": args["strokes"] * 4})["sites"])
        self.assertTrue(any(x > 0 for x, _, z in plan["sites"]))
        self.assertTrue(any(x < 0 for x, _, z in plan["sites"]))
        for x, y, z in plan["sites"]:
            self.assertAlmostEqual(y, -0.02)
            self.assertLessEqual(min(hypot(x - 9, z - 6), hypot(x - min(-6, max(-9, x)), z + 6)), 0.75)

    def test_scaled_group_anchor_and_primitive_offsets(self):
        self.op(
            "compose",
            add=[
                {"source": "@cube", "id": "post", "position": [0, 1, 0], "scale": [0.4, 2, 0.4]},
                {"source": "@sphere", "id": "cap", "position": [0, 2, 0]},
            ],
        )
        self.op(
            "edit",
            path="/entities/post/body3d",
            value={"size": [0.4, 2, 0.4], "offset": [0.5, 0, 0], "localOffset": [0, 0.15, 0]},
        )
        plan = self.brush(
            target="lake",
            ids=["post", "cap"],
            center=[4, 0],
            radius=1,
            minHeight=-1,
            count=1,
            yaw=[90, 90],
            scale=[2, 2],
            align=False,
        )
        post, cap = plan["additions"]
        x, y, z = plan["sites"][0]
        self.assertEqual(post["position"], [x, y + 2, z])
        self.assertEqual(cap["position"], [x, y + 4, z])
        self.assertEqual(post["body3d"]["offset"], [0, 0, -1])
        self.assertEqual(post["body3d"]["localOffset"], [0, 0.3, 0])
        self.assertEqual(post["body3d"]["size"], post["scale"])
        self.assertEqual(self.s.doc.rows["post"]["body3d"]["size"], [0.4, 2, 0.4])

    def test_upper_envelope_and_vertical_face(self):
        faces = [
            [[0, -1, 0], [2, -1, 0], [0, -1, 2]],
            [[0, 4, 0], [0, 4, 2], [2, 4, 0]],
            [[0, 0, 0], [0, 10, 0], [0, 1, 2]],
        ]
        s = Surface(None, faces, {})
        self.assertEqual(s.count, 2)
        pick = s.projector()
        self.assertEqual(pick(0.25, 0.25)[0], 4)
        self.assertEqual(pick(2, 0)[0], 4)
        self.assertIsNone(pick(2, 2))
        self.assertIsNone(pick(-1, 0))

    def test_strict_and_empty(self):
        args = dict(target="lake", minHeight=-1, center=[5, 0], radius=0.1, count=3, strict=True)
        partial = self.brush(**args)["pattern"]
        self.assertEqual((partial["copies"], partial["shortfall"]), (1, 2))
        self.assertGreater(partial["rejected"]["spacing"], 0)
        self.assertEqual(self.brush(ui=True, strokes=[])["visuals"], [])
        for spec in (args, {"strokes": []}, {"minHeight": 100}, {"minSlope": 89, "maxSlope": 90}):
            with self.assertRaises(Problem) as caught:
                self.brush("compose", **spec)
            self.assertEqual(caught.exception.code, "scatter_shortfall")
        self.assertFalse(self.s.doc.undo)
        args["strict"] = False
        self.assertEqual(self.brush("compose", **args)["created"], ["larch_02"])

    def test_model_buffer_change_invalidates_cached_placement(self):
        self.brush()
        file = self.game.path / "assets/valley.bin"
        data = file.read_bytes()
        file.write_bytes(data[::-1])
        with self.assertRaises(Problem) as caught:
            self.brush("compose")
        self.assertEqual(caught.exception.code, "source_conflict")
        self.assertFalse(self.s.doc.undo)
        file.write_bytes(data)
        revision = self.s.revision
        self.op("edit", path="/entities/hills/position", value=[0, 1, 0])
        with self.assertRaises(Problem) as caught:
            self.brush("compose", revision=revision)
        self.assertEqual(caught.exception.code, "stale_revision")

    def test_catalog_checks_the_mounted_instance_stream(self):
        self.assertEqual([item["path"] for item in self.s.files if item["type"] == "instances"], [GROUP])
        card = self.op("catalog.preview", source=GROUP)["item"]
        self.assertEqual(card["kind"], "instances")
        self.assertEqual(card["instances"]["count"], 73)
        self.assertEqual(card["instances"]["clusters"], 2)
        self.assertEqual(card["instances"]["minPosition"], [0, 0, -72])
        (self.game.path / GROUP).write_bytes(compile_instances([{}]))
        with self.assertRaises(Problem) as caught:
            self.op("catalog.preview", source=GROUP)
        self.assertEqual(caught.exception.code, "source_conflict")

    def test_draft_compiles_only_static_mesh_rows_without_writing_files(self):
        self.op("compose", add=[{"source": "assets/larch.gltf", "id": "crown", "rotation": [0, 30, 0]}])
        before = self.s.doc.content
        pattern = {"ids": ["crown"], "scatter": BRUSH}
        plan = self.op("plan", copy=pattern, instances={"clusterSize": 8})
        draft = plan["instanceDraft"]
        self.assertEqual(draft["count"], 80)
        self.assertEqual(draft["mesh"], {"model": "assets/larch.gltf"})
        for row, placement in zip(plan["additions"], draft["source"]["instances"]):
            self.assertEqual(placement, {k: row[k] for k in ("position", "rotation", "scale")})
        packed = compile_instances(draft["source"]["instances"], 8)
        self.assertEqual(len(packed), draft["bytes"])
        self.assertEqual(sha256(packed).hexdigest(), draft["sha256"])
        self.assertEqual(draft, self.op("plan", copy=pattern, instances={"clusterSize": 8}, ui=True)["instanceDraft"])
        with self.assertRaises(Problem) as caught:
            self.op("plan", copy={**pattern, "ids": ["larch"]}, instances={})
        self.assertEqual(caught.exception.code, "unsupported_instance_group")
        with self.assertRaises(Problem):
            self.op("plan", copy=pattern, instances={"clusterSize": 1})
        with self.assertRaises(Problem):
            self.op("compose", copy=pattern, instances={})
        self.assertEqual(self.s.doc.content, before)
        self.assertEqual(list(self.game.path.rglob("*.instances")), [self.game.path / GROUP])

    def test_placement_refuses_a_translucent_model(self):
        path = self.game.path / "assets/larch.gltf"
        source = read_object(path)
        source["materials"][0]["alphaMode"] = "BLEND"
        write_json(path, source)
        self.s = Session(self.game)
        self.op("compose", add=[{"source": "assets/larch.gltf", "id": "crown"}])
        with self.assertRaises(Problem) as caught:
            self.op("plan", copy={"ids": ["crown"], "scatter": BRUSH}, instances={})
        self.assertEqual(caught.exception.code, "bad_instances")

    def test_model_and_proxy_respect_distinct_node_rules(self):
        model = self.game.path / HILL
        asset = read_object(model)
        asset["nodes"].append({"mesh": 0, "name": "bridge", "translation": [0, 5, 0]})
        asset["scenes"][0]["nodes"].append(1)
        write_json(model, asset)
        source = read_object(self.main)
        hill = source["entities"][1]
        hill["mesh"]["nodes"] = {"bridge": False}
        hill["body3d"]["nodes"] = {"*": False, "bridge": True}
        write_json(self.main, source)
        self.s = Session(self.game)
        sites = self.brush(count=8, minHeight=-100)["sites"]
        proxy = self.brush(count=8, minHeight=-100, surface="collider")["sites"]
        self.assertEqual(len(sites), 8)
        for (x, y, z), point in zip(sites, proxy):
            self.assertLess(dist(point, [x, y + 5, z]), 1e-7)

    def test_rejections_are_atomic(self):
        for bad in (
            {"seed": True},
            {"seed": 2**32},
            {"radius": 0},
            {"spacing": -0.2},
            {"height": 2},
            {"minSlope": -1},
            {"maxSlope": 91},
            {"minSlope": 45},
            {"maxHeight": 0},
            {"target": "larch/trunk"},
            {"scale": [0, 1]},
            {"yaw": [10, -2]},
            {"align": 1},
            {"anchor": "auto"},
            {"count": 1025},
            {"surface": "collider", "target": "lake"},
            {"center": [float("nan"), 3]},
            {"strokes": [[[0, 0]]] * 33},
            {"strokes": [[[0, 0]] * 257]},
            {"strokes": [[]]},
            {"avoid": [10]},
        ):
            with self.subTest(spec=bad), self.assertRaises(Problem):
                self.brush("compose", **bad)
        self.assertFalse(self.s.doc.undo)
        self.assertFalse(self.s.doc.patch)
