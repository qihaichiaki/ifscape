"""Portable, sparse assembly recipes. The destination has no source actor or external project handle."""

import copy
import math
import shutil
from unittest import TestCase

from apps.studio import outfit, transforms
from apps.studio.session import Session
from apps.studio.tests.environment import ROOT, studio_home
from toolchain.projects.project import Project, Problem, read_object


class Outfit(TestCase):
    def setUp(self):
        work = studio_home(self).parent
        first, second = work / "演员", work / "信使"
        shutil.copytree(ROOT / "templates/locomotion", first)
        shutil.copytree(ROOT / "templates/thirdperson", second)
        for name in ("mantle.prefab.json", "models/mantle.glb", "models/mantle_proxy.glb"):
            shutil.copyfile(first / "assets" / name, second / "assets" / name)
        self.source, self.dest = first, second
        self.lamp = "assets/models/lamp.glb"
        shutil.copyfile(second / self.lamp, first / self.lamp)
        self.left = Session(Project.load(str(first)))
        self.right = Session(Project.load(str(second)))
        self.items = [
            dict(source="prefab:mantle", parentNode="spine_03"),
            dict(
                source=self.lamp,
                parentNode="hand_r",
                position=[0.04, 0.08, -0.03],
                rotation=[60, -30, 5],
                scale=[0.33] * 3,
            ),
        ]
        self.recipe = self.op(self.left, "outfit", id="actor", add=self.items)["recipe"]
        self.manual = dict(
            Head="helmet",
            spine_03="coat",
            spine_02="coat",
            spine_01="pelvis",
            lowerarm_l="mittL",
            lowerarm_r="mittR",
            hand_l="mittL",
            hand_r="mittR",
        )

    def op(self, s, action, **args):
        return s.request(dict(v=1, session=s.id, copy=s.project.copy_id, base=s.revision, op=action, args=args))

    def fit(self, **args):
        return self.op(self.right, "outfit", id="courier", recipe=self.recipe, **args)

    def test_courier_missing_then_manual(self):
        before = (self.dest / "assets/mantle.prefab.json").read_bytes()
        report = self.fit()
        self.assertEqual(set(report["unresolved"]), self.manual.keys())
        self.assertFalse(report["ready"])
        self.assertNotIn("add", report)
        self.assertFalse((self.dest / "assets/models/actor.glb").exists())
        result = self.fit(map=self.manual)
        self.assertTrue(result["ready"])
        self.assertFalse(result["sameRig"])
        self.assertEqual(result["add"][0]["parentNode"], "coat")
        self.assertEqual(result["add"][1]["parentNode"], "mittR")
        self.assertFalse(self.right.doc.patch)
        self.op(self.right, "plan", add=result["add"])
        self.assertFalse(self.right.doc.patch)
        self.op(self.right, "compose", add=result["add"])
        cloak = self.right.doc.current["entities"]["courier_mantle"]
        capsules = cloak["mesh"]["cloth"]["capsules"]
        self.assertEqual(capsules[3]["nodeA"], "thighR")
        self.assertEqual(capsules[3]["nodeB"], "shinR")
        self.assertEqual(capsules[4]["nodeB"], "mittL")
        self.assertEqual(capsules[4]["radius"], 0.064)
        self.op(self.right, "save", stamp=self.right.stamp, content=self.right.doc.content)
        self.assertEqual((self.dest / "assets/mantle.prefab.json").read_bytes(), before)
        saved = read_object(self.dest / self.right.doc.scene)
        row = next(r for r in saved["entities"] if r["id"] == "courier_mantle")
        hulls = [["coat"], ["mittL"], ["mittR"], ["shinL"], ["shinR"], ["helmet"]]
        self.assertEqual(row["mesh"], {"cloth": {"capsules": capsules, "hulls": hulls}})

    def test_bind_axes_preserve_model_space_offsets(self):
        report = self.fit(map=self.manual)
        target = outfit.Rig(self.right, "courier")
        for old, new in zip(self.recipe["items"], report["add"]):
            source = self.recipe["joints"][old["parentNode"]]["bind"]
            dest = target.bind(target.resolve(new["parentNode"]))
            point = transforms.mul(source, old["position"])
            self.assertLess(math.dist(point, transforms.mul(dest, new.get("position", old["position"]))), 1e-7)
            axes = transforms.matrix(source, transforms.rotation(old["rotation"]))
            other = transforms.matrix(dest, transforms.rotation(new.get("rotation", old["rotation"])))
            for i in range(3):
                a = [v * old["scale"][i] for v in axes[i]]
                b = [v * new.get("scale", old["scale"])[i] for v in other[i]]
                self.assertLess(math.dist(a, b), 1e-7)
        literal = self.fit(map=self.manual, alignment="local")
        self.assertEqual(literal["add"][1]["rotation"], self.items[1]["rotation"])
        self.assertNotIn("rotation", literal["add"][0])

    def test_same_actor_capture_roundtrip(self):
        self.op(self.left, "compose", add=[dict(v, parent="actor") for v in self.items])
        stored = self.op(self.left, "outfit", id="actor")["recipe"]
        self.assertEqual(self.recipe, stored)
        report = self.op(self.left, "outfit", id="actor", recipe=stored)
        self.assertTrue(report["sameRig"])
        self.assertNotIn("capsules", report["add"][0])
        self.assertNotIn("hulls", report["add"][0])
        self.assertEqual(report["add"][0]["parentNode"], "spine_03")
        self.assertFalse(self.left.doc.rows["actor_mantle"].get("mesh"))
        self.assertEqual(
            self.op(self.left, "outfit", id="actor", recipe=stored, alignment="body")["add"], report["add"]
        )

    def test_backpack_and_facing(self):
        result = self.fit(alignment="body", map=self.manual)
        self.assertTrue(result["ready"])
        body = result["bodyFit"]
        self.assertGreater(body["widthScale"], 1.3)
        self.assertLess(body["heightScale"], 0.7)
        self.assertLess(body["forward"][2], -0.98)
        cloak, lamp = result["add"]
        rig = outfit.Rig(self.right, "courier")
        coat = rig.resolve("coat")
        point = [x + y for x, y in zip(rig.position(coat), transforms.mul(rig.bind(coat), cloak["position"]))]
        self.assertGreater(point[2], 0.37, "Resting cloak faces forward or intersects pack")
        self.assertLess(point[2], 0.44)
        self.assertAlmostEqual(point[1], body["shoulders"][1], delta=0.02)
        self.assertLess(cloak["scale"][1], 0.71)
        self.assertGreater(cloak["scale"][0], 1.3)
        self.assertAlmostEqual(cloak["capsules"][4]["radius"], 0.064 * body["widthScale"])
        before = transforms.mul(self.recipe["joints"]["hand_r"]["bind"], self.items[1]["position"])
        after = transforms.mul(rig.bind(rig.resolve("mittR")), lamp["position"])
        self.assertLess(math.dist(after, [-before[0], before[1], -before[2]]), 1e-6)
        self.op(self.right, "plan", add=result["add"])
        self.op(self.right, "compose", add=result["add"])
        self.op(self.right, "undo")
        self.assertFalse(self.right.doc.patch)

    def test_invalid_body_cannot_publish(self):
        clean = self.recipe["body"].copy()
        for key, value in (("across", [0, 0, 0]), ("width", 0), ("torso", None), ("height", True)):
            with self.subTest(key=key), self.assertRaises(Problem):
                self.recipe["body"] = {**clean, key: value}
                self.fit(alignment="body", map=self.manual)
        del self.recipe["body"]
        self.assertTrue(self.fit(map=self.manual)["ready"])
        with self.assertRaises(Problem):
            self.fit(alignment="body", map=self.manual)
        self.assertFalse(self.right.doc.patch)

    def test_unknown_index_never_inherited(self):
        self.recipe["joints"]["hand_r"] = {"label": "#1"}
        report = self.fit(alignment="local")
        self.assertIn("hand_r", report["unresolved"])
        self.assertFalse(self.right.doc.patch)

    def test_grip_alignment_stores_ordinary_transform(self):
        goal = [0.01, 0.02, 0.03]
        grip = [0.16, 0.34, -0.48]
        values = dict(self.items[1], parent="actor", grip=grip, position=goal, scale=[0.6, 1.1, -0.9])
        direct = self.op(self.left, "outfit", id="actor", add=[values])["recipe"]["items"][0]
        self.op(self.left, "compose", add=[dict(values, id="actor_lamp")])
        lamp = self.left.doc.rows["actor_lamp"]
        self.assertEqual((direct["position"], direct["grip"]), (goal, grip))
        self.assertNotIn("grip", lamp)
        delta = transforms.mul(transforms.rotation(lamp["rotation"]), [x * s for x, s in zip(grip, lamp["scale"])])
        self.assertLess(math.dist(goal, [x + y for x, y in zip(lamp["position"], delta)]), 1e-8)
        self.op(self.left, "undo")
        self.assertFalse(self.left.doc.patch)
        for fields in (dict(grip=[0, True, 0]), dict(grip=[]), dict(parentNode="")):
            with self.subTest(fields=fields), self.assertRaises(Problem):
                self.op(self.left, "compose", add=[{**values, **fields}])
        self.assertFalse(self.left.doc.patch)

    def test_grip_overrides_only_prefab_origin(self):
        item = dict(self.items[0], parent="actor", grip=[0, 0, 0])
        self.op(self.left, "compose", add=[item])
        row = self.left.doc.rows["actor_mantle"]
        self.assertEqual(row["position"], [0, 0, 0])
        self.assertFalse({"rotation", "scale", "grip"} & row.keys())

    def test_missing_item_in_second_project(self):
        self.recipe["items"][1]["source"] = "assets/elsewhere.glb"
        with self.assertRaises(Problem):
            self.fit(map=self.manual)
        report = self.fit(map=self.manual, assets={"assets/elsewhere.glb": self.lamp})
        self.assertEqual(report["add"][1]["source"], self.lamp)
        with self.assertRaises(Problem):
            self.fit(map=self.manual, assets={"assets/elsewhere.glb": self.lamp, "typo": self.lamp})
        self.recipe["joints"]["stale"] = None
        with self.assertRaises(Problem):
            self.fit(map=self.manual, assets={"assets/elsewhere.glb": self.lamp})

    def test_malformed_recipe_and_explicit_targets(self):
        for field, value in (
            ("source", "../foreign.glb"),
            ("position", [1, True, 3]),
            ("capsules", [{}]),
            ("rotation", [1e18, 0, 0]),
            ("script", "run"),
        ):
            broken = copy.deepcopy(self.recipe)
            broken["items"][0][field] = value
            with self.subTest(field=field), self.assertRaises(Problem):
                self.op(self.right, "outfit", id="courier", recipe=broken, map=self.manual)
        for key in ("ghost", "#9999", "", []):
            with self.subTest(key=key), self.assertRaises(Problem):
                self.fit(map={**self.manual, "hand_r": key})
        self.recipe["joints"]["hand_r"]["bind"] = None
        result = self.fit(map=self.manual)
        self.assertFalse(result["ready"])
        self.assertEqual(result["incompatible"], ["hand_r"])
        self.assertTrue(self.fit(map=self.manual, alignment="local")["ready"])
