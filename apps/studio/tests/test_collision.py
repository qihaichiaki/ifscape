"""Body-only placement, fitting in body coordinates and sparse undo."""

import base64
import shutil
import struct
import unittest

from apps.studio.session import Session
from apps.studio.tests.collision_fixture import ramp
from apps.studio.tests.environment import ROOT, studio_home, template
from toolchain.projects.project import Problem, Project, read_object, write_json


class Collision(unittest.TestCase):
    def setUp(self):
        root = studio_home(self) / "entrance"
        shutil.copytree(ROOT / "templates/basic3d", root)
        self.project = Project.load(str(root))
        self.scene = root / self.project.game["scene"]
        self.prefab = {
            "mesh": {"model": "@cube"},
            "body3d": {
                "type": "kinematic",
                "size": [3, 1, 4],
                "localOffset": [0, 0, 2],
                "category": 2,
                "mask": 7,
                "custom": {"type": 4},
            },
        }
        data = {
            "name": "doors",
            "prefabs": {"gate": self.prefab},
            "entities": [
                {
                    "id": "a/~",
                    "prefab": "gate",
                    "scale": [2, 1, 4],
                    "rotation": [0, 90, 0],
                    "position": [1, 0, 2],
                    "body3d": {"friction": 0.3, "mask": None, "note": "keep"},
                },
                {
                    "id": "slat",
                    "parent": "a/~",
                    "position": [0, 0.5, 1],
                    "scale": [0.5, 1, 0.5],
                    "mesh": {"model": "@cube"},
                },
                {"id": "b", "prefab": "gate", "body3d": None},
                {"id": "orb", "mesh": {"model": "@sphere"}, "scale": [1, 1.5, -1]},
                {"id": "area", "body3d": {"sensor": True, "size": [4, 5, 2], "category": 4}},
                {"id": "marker"},
            ],
        }
        write_json(self.scene, data)
        self.raw = self.scene.read_bytes()
        self.s = Session(self.project)

    def op(self, name, **args):
        s = self.s
        return s.request(
            {"session": s.id, "copy": s.project.copy_id, "v": 1, "base": s.revision, "op": name, "args": args}
        )

    def apply(self, **args):
        before = self.s.doc.content
        plan = self.op("colliders", **args)
        self.assertEqual(self.s.doc.content, before)
        return self.op("edit", changes=plan["changes"])

    def save(self):
        self.op("save", stamp=self.s.stamp, content=self.s.doc.content)

    def test_mesh_proxy_is_sparse_and_switching_shape_drops_its_source(self):
        ramp(self.project.path / "assets")
        self.s = Session(self.project)
        ids = ["a/~"]
        file = "assets/road.gltf"
        self.apply(ids=ids, fit="mesh", set={"model": file})
        item = self.op("colliders", query="mesh road")["items"][0]
        self.assertEqual((item["collisionModel"], item["scale"], item["center"]), (file, [2, 1, 4], [1, 0, 2]))
        self.assertEqual(item["body3d"]["type"], "static")
        with self.assertRaises(Problem):
            self.op("colliders", ids=ids, set={"type": "kinematic"})
        self.save()
        saved = read_object(self.scene)
        self.assertEqual(saved["prefabs"]["gate"], self.prefab)
        self.assertEqual(saved["entities"][0]["body3d"]["note"], "keep")
        self.assertEqual(saved["entities"][0]["body3d"]["model"], file)
        self.apply(ids=ids, fit="box")
        self.assertNotIn("model", self.op("colliders", ids=ids)["items"][0]["body3d"])
        self.op("undo")
        self.assertEqual(self.op("colliders", ids=ids)["items"][0]["collisionModel"], file)
        self.op("undo")
        self.save()
        self.assertEqual(self.scene.read_bytes(), self.raw)

    def test_spin_damping_and_static_mesh_reset_are_sparse_and_reversible(self):
        ramp(self.project.path / "assets")
        self.s = Session(self.project)
        ids = ["a/~"]
        values = dict(lockRotation=False, angularVelocity=[0, 32.5, -20], linearDamping=0.25, angularDamping=1.5)
        self.apply(ids=ids, set=values)
        self.save()
        saved = read_object(self.scene)
        self.assertEqual(saved["prefabs"]["gate"], self.prefab)
        self.assertEqual(saved["entities"][0]["body3d"], {"friction": 0.3, "mask": None, "note": "keep", **values})
        self.apply(ids=ids, fit="mesh", set={"model": "assets/road.gltf"})
        self.assertEqual(self.op("colliders", ids=ids)["items"][0]["body3d"]["angularVelocity"], [0, 0, 0])
        self.op("undo")
        self.assertEqual(self.op("colliders", ids=ids)["items"][0]["body3d"]["angularVelocity"], [0, 32.5, -20])
        self.op("undo")
        self.save()
        self.assertEqual(self.scene.read_bytes(), self.raw)

    def test_source_faces_are_paginated_transformed_and_version_checked(self):
        assets = self.project.path / "assets"
        ramp(assets)
        self.s = Session(self.project)
        file = "assets/road.gltf"
        result = self.op("colliders.mesh", model=file, offset=1, limit=2)
        self.assertEqual((result["total"], result["sampled"]), (4, False))
        a, b = result["triangles"]
        self.assertEqual((a["face"], a["node"], b["primitive"], b["material"]), (1, 1, 1, "青铜"))
        self.assertEqual(b["points"], [[0, 0, -3], [-8, 2, 3], [0, 0, 3]])
        summary = self.op("colliders.mesh", model=file, sample=True, limit=2)
        self.assertTrue(summary["sampled"])
        self.assertEqual([r["face"] for r in summary["triangles"]], [0, 3])
        self.assertEqual(self.op("colliders.mesh", model=file, offset=5)["triangles"], [])
        for args in (
            {"limit": 513},
            {"limit": True},
            {"sample": True, "offset": 1},
            {"stamp": "expired"},
            {"model": "assets/../bad.glb"},
            {"model": "assets/slope grid.bin"},
        ):
            with self.subTest(args=args), self.assertRaises(Problem):
                self.op("colliders.mesh", **{"model": file, **args})
        part = assets / "slope grid.bin"
        part.write_bytes(part.read_bytes() + b"\x00")
        with self.assertRaises(Problem) as error:
            self.op("colliders.mesh", model=file)
        self.assertEqual(error.exception.code, "source_conflict")
        self.assertEqual(self.s.revision, 0)

    def test_shape_change_masks_an_inherited_proxy_on_just_one_instance(self):
        ramp(self.project.path / "assets")
        scene = read_object(self.scene)
        body = scene["prefabs"]["gate"]["body3d"]
        body.update(type="static", shape="mesh", model="assets/road.gltf")
        write_json(self.scene, scene)
        original = self.scene.read_bytes()
        self.s = Session(self.project)
        self.apply(ids=["a/~"], set={"shape": "box"})
        self.save()
        saved = read_object(self.scene)
        self.assertEqual(saved["prefabs"], scene["prefabs"])
        self.assertIsNone(saved["entities"][0]["body3d"]["model"])
        self.assertNotIn("collisionModel", self.op("colliders", ids=["a/~"])["items"][0])
        self.op("undo")
        self.save()
        self.assertEqual(self.scene.read_bytes(), original)

    def test_sparse_positions_and_embedded_buffers(self):
        assets = self.project.path / "assets"
        doc = ramp(assets)
        sparse = struct.pack("<B3x3f", 4, 8, 3, 3)
        doc["buffers"].append(
            {
                "byteLength": len(sparse),
                "uri": "data:application/octet-stream;base64," + base64.b64encode(sparse).decode(),
            }
        )
        doc["bufferViews"].extend([{"buffer": 1, "byteLength": 1}, {"buffer": 1, "byteOffset": 4, "byteLength": 12}])
        doc["accessors"][0].update(
            max=[8, 3, 3],
            sparse={"count": 1, "indices": {"bufferView": 2, "componentType": 5121}, "values": {"bufferView": 3}},
        )
        write_json(assets / "road.gltf", doc)
        self.s = Session(self.project)
        rows = self.op("colliders.mesh", model="assets/road.gltf", offset=2)["triangles"]
        self.assertEqual(rows[0]["points"][1], [-8, 3, 3])
        self.assertIn([-8, 2, -3], rows[1]["points"])

    def test_suggestions_include_children_once_and_leave_prefabs_sparse(self):
        bodies = self.op("colliders", limit=1)
        self.assertEqual(bodies["total"], 2)
        self.assertEqual(bodies["items"][0]["center"], [3, 0, 2])
        self.assertEqual(self.op("colliders", only="sensor", query="area")["items"][0]["id"], "area")
        subjects = {"ids": ["a/~", "orb"]}
        listing = self.op("colliders", **subjects, suggest=True)
        self.assertEqual(listing["items"][0]["fit"]["box"], [2, 1.5, 7])
        self.assertEqual(listing["items"][1]["fit"]["sphere"], [1.5] * 3)
        actor = self.op("colliders", ids=["a/~"], fit="character")["changes"][0]["value"]
        self.assertEqual(actor["shape"], "capsule")
        self.assertEqual(actor["size"], [0.54, 1.5, 0.54])
        self.assertEqual(actor["localOffset"], [0, 0.25, 0])
        self.apply(**subjects, fit="box", set={"mask": 5})
        self.assertEqual(self.op("colliders", **subjects)["items"][0]["center"], [2.5, 0.25, 2])
        self.assertEqual(len(self.s.doc.undo), 1)
        self.save()
        saved = read_object(self.scene)
        self.assertEqual(self.prefab, saved["prefabs"]["gate"])
        self.assertEqual(
            saved["entities"][0]["body3d"],
            {
                "friction": 0.3,
                "note": "keep",
                "mask": 5,
                "shape": "box",
                "size": [2, 1.5, 7],
                "offset": [0, 0, 0],
                "localOffset": [0, 0.25, 1.5],
            },
        )
        self.assertEqual(saved["entities"][3]["body3d"]["size"], [1, 1.5, 1])
        self.op("undo")
        self.save()
        self.assertEqual(self.scene.read_bytes(), self.raw)
        self.op("redo")
        self.save()
        self.assertEqual(read_object(self.scene), saved)

    def test_remove_restore_and_mask(self):
        self.apply(ids=["a/~", "area"], remove=True)
        self.apply(ids=["b"], set={"sensor": True, "category": 4})
        self.save()
        rows = read_object(self.scene)["entities"]
        self.assertIsNone(rows[0]["body3d"])
        self.assertNotIn("body3d", rows[4])
        self.assertIsNone(rows[2]["body3d"]["size"])
        self.assertEqual(self.op("colliders", ids=["b"])["items"][0]["body3d"], {"sensor": True, "category": 4})
        self.apply(ids=["a/~", "b"], inherit=True)
        self.save()
        rows = read_object(self.scene)["entities"]
        self.assertEqual(rows[0]["body3d"], {"note": "keep"})
        self.assertNotIn("body3d", rows[2])
        for _ in range(3):
            self.op("undo")
        self.save()
        self.assertEqual(self.scene.read_bytes(), self.raw)

    def test_blocker_and_sensor_carry_no_mesh(self):
        self.op(
            "compose", add=[{"source": "@blocker", "rotation": [0, 90, 0], "size": [7, 2, 0.1]}, {"source": "@sensor"}]
        )
        self.apply(ids=["sensor"], set={"mask": 3, "shape": "capsule", "size": [1, 2, 1], "offset": [1, 2, 3]})
        self.save()
        wall, zone = read_object(self.scene)["entities"][-2:]
        self.assertEqual(wall, {"id": "blocker", "rotation": [0, 90, 0], "body3d": {"size": [7, 2, 0.1]}})
        self.assertEqual(
            zone,
            {
                "id": "sensor",
                "body3d": {"mask": 3, "sensor": True, "shape": "capsule", "size": [1, 2, 1], "offset": [1, 2, 3]},
            },
        )
        self.assertEqual(self.op("colliders", ids=["sensor"])["items"][0]["center"], [1, 2, 3])

    def test_atomic_rejections(self):
        for args in (
            {"ids": ["marker"], "fit": "box"},
            {"ids": ["slat"], "set": {}},
            {"ids": ["a/~", "missing"]},
            {"set": {"sensor": True}},
            {"ids": ["area"], "set": {"shape": "capsule", "size": [2, 1, 2]}},
            {"ids": ["marker"], "set": {"shape": "capsule"}},
            {"ids": ["area"], "set": {"velocity": [1, 2]}},
            {"ids": ["area"], "set": {"angularVelocity": [2, 0, 0], "lockRotation": False}},
            {"ids": ["a/~"], "set": {"angularVelocity": [0.1, 0, 0]}},
            {"ids": ["a/~"], "set": {"angularVelocity": [0.1, 0]}},
            {"ids": ["a/~"], "set": {"linearDamping": -0.1}},
            {"ids": ["a/~"], "set": {"angularDamping": -0.1}},
            {"ids": ["a/~"], "set": {"density": -2}},
            {"ids": ["area"], "set": {"sensor": 1}},
            {"ids": ["area"], "remove": True, "set": {}},
            {"ids": ["b"], "set": {"category": 65536}},
            {"ids": ["b"], "set": {"mask": 1.0}},
            {"ids": ["b"], "set": {"extra": True}},
            {"ids": ["a/~", "b"], "set": {}, "limit": 1},
        ):
            with self.subTest(args=args), self.assertRaises(Problem):
                self.op("colliders", **args)
        with self.assertRaises(Problem):
            self.op(
                "edit",
                changes=[{"path": "/entities/orb/body3d", "value": {}}, {"path": "/entities/slat/body3d", "value": {}}],
            )
        with self.assertRaises(Problem):
            self.op("compose", add=[{"source": "@sensor", "scale": [1, 2, 1]}])
        self.assertEqual(self.s.revision, 0)
        self.assertFalse(self.s.doc.undo)
        self.s = Session(template("2d"))
        with self.assertRaises(Problem):
            self.op("colliders")

    def test_live_scope_cannot_author(self):
        self.s.runtime = {
            "content": self.s.doc.content,
            "ticks": 14,
            "generation": 3,
            "frame": 2,
            "scene": self.s.doc.scene,
            "entities": {
                "player": {
                    "id": "player",
                    "position": [4, 2, 1],
                    "rotation": [0, 90, 0],
                    "body3d": {"offset": [0, 1, 0], "localOffset": [0, 0, -1]},
                }
            },
            "contacts": [{"a": "area", "b": "player", "sensor": True}],
        }
        live = self.op("colliders", scope="live", ticks=14)
        self.assertNotIn("path", live["items"][0])
        self.assertEqual(live["items"][0]["center"], [3, 3, 1])
        self.assertEqual((live["contactCount"], live["generation"], live["frame"]), (1, 3, 2))
        for args in ({"ticks": 2}, {"generation": 2}, {"ids": ["player"], "set": {}}, {"scene": "wrong"}):
            with self.assertRaises(Problem):
                self.op("colliders", scope="live", **args)


if __name__ == "__main__":
    unittest.main()
