"""World-preserving hierarchy changes across irregular source rows, saves and undo."""

from math import dist
from types import SimpleNamespace
import unittest
from unittest import mock

from apps.studio.session import Session
from apps.studio.tests.environment import studio_home
from apps.studio.tests.test_partitions import fixture, MAIN, TIMBER
from apps.studio.transforms import pose
from toolchain.build.identity import identify
from toolchain.projects.project import Problem, read_object, write_json


class Parenting(unittest.TestCase):
    def setUp(self):
        self.project = fixture(studio_home(self))
        self.scene = self.project.path / MAIN
        scene = read_object(self.scene)
        scene["entities"] += [
            {"id": "pivot", "position": [2, 3, -1], "rotation": [-5, 31, 11], "scale": [-2, 2, 2]},
            {"id": "tilted", "rotation": [33, 5, 13], "scale": [1.3, 2.8, 0.6]},
            {"id": "a", "position": [0, 0.2, -1], "rotation": [13, 8, 43], "mesh": {"model": "@cube"}},
            {"id": "arm", "parent": "tilted", "position": [1, 0, 1], "rotation": [0, 23, -34]},
            {"id": "cap", "parent": "tilted", "position": [3, 1, 0]},
            {"id": "支架/灯~01", "parent": "a", "light": {"cone": 27}, "scale": [1, 2, -3]},
            {"id": "anchor", "body3d": {"shape": "box", "type": "static", "size": [2, 1, 2]}},
        ]
        write_json(self.scene, scene)
        self.raw = self.scene.read_bytes()
        self.source = self.project.path / TIMBER
        self.asset = self.source.read_bytes()
        self.s = Session(self.project)

    def op(self, op, **args):
        return self.s.request(
            {
                "op": op,
                "args": args,
                "session": self.s.id,
                "base": self.s.revision,
                "copy": self.project.copy_id,
                "v": 1,
            }
        )

    def save(self):
        self.op("save", stamp=self.s.stamp, content=self.s.doc.content)

    def bases(self):
        rows = self.s.doc.current["entities"]
        return {key: pose(rows, key, {}) for key in rows}

    def unchanged(self, original):
        for key, (pos, axes, _) in original.items():
            world, basis, _ = pose(self.s.doc.current["entities"], key, {})
            self.assertLess(dist(world, pos), 1e-8, key)
            for before, after in zip(axes, basis):
                self.assertLess(dist(before, after), 1e-8, key)

    def test_group_pivot_prefab_recovery_repeat_and_release(self):
        original = self.bases()
        params = {"id": "灯桥/总组~1", "ids": ["arch", "a", "支架/灯~01", "arch/lamp"], "pivot": "last"}
        self.op("select", ids=params["ids"])
        before = self.s.revision
        plan = self.op("plan", group=params)
        self.assertEqual(self.s.revision, before)
        self.assertEqual([m["id"] for m in plan["moved"]], ["arch", "a"])
        self.assertEqual(plan["parentPosition"], original["arch/lamp"][0])
        group = self.op("compose", group=params)
        self.assertEqual(group["created"], [params["id"]])
        self.assertEqual(group["selectedIds"], group["created"])
        self.unchanged(original)
        self.save()
        saved = self.s.doc.content
        self.assertEqual(self.op("undo")["selectedIds"], params["ids"])
        self.save()
        self.assertEqual(self.scene.read_bytes(), self.raw)
        self.op("redo")
        self.save()
        self.s = Session(self.project)
        self.assertEqual(self.s.doc.content, saved)
        self.unchanged(original)
        self.assertEqual(self.s.doc.rows["arch"].keys(), {"id", "prefab", "position", "parent"})
        self.assertEqual(self.s.doc.current["entities"]["arch/lamp"]["parent"], "arch")
        self.op("compose", ungroup={"id": params["id"]})
        self.unchanged(original)
        self.assertNotIn("parent", self.s.doc.rows["arch"])
        self.assertNotIn(params["id"], self.s.doc.rows)
        self.assertEqual(self.asset, self.source.read_bytes())

    def test_reflection_orientation_and_subtree_drag(self):
        original = self.bases()
        query = {"ids": ["a", "支架/灯~01", "arch"], "parent": "pivot"}
        self.assertEqual(len(self.op("compose", reparent=query)["moved"]), 2)
        self.unchanged(original)
        self.assertEqual(self.s.doc.rows["支架/灯~01"]["parent"], "a")
        self.assertEqual(self.s.doc.rows["a"]["scale"], [-0.5, 0.5, 0.5])
        self.op("compose", reparent={"ids": ["a", "arch"], "parent": ""})
        self.unchanged(original)
        self.assertFalse(self.s.doc.changes)

    def test_nested_siblings_keep_common_parent_and_local_axes(self):
        original = self.bases()
        group = self.op("compose", group={"ids": ["arm", "cap"]})["created"][0]
        self.assertEqual(self.s.doc.rows[group]["parent"], "tilted")
        self.assertEqual(self.s.doc.rows["arm"]["rotation"], [0, 23, -34])
        self.unchanged(original)
        self.op("compose", ungroup={"id": group})
        self.assertFalse(self.s.doc.changes)

    def test_draft_pivot_can_disappear_before_a_new_light_is_saved(self):
        self.op("compose", group={"ids": ["a", "arch"], "id": "outer"})
        self.op("compose", group={"ids": ["a"], "id": "inner"})
        self.op("compose", add=[{"source": "@spot", "id": "later", "parent": "inner"}])
        initial = self.s.doc.packet()["world"]["later"]
        self.op("compose", ungroup={"id": "inner"})
        self.op("compose", ungroup={"id": "outer"})
        for native in (False, True):
            packet = self.s.doc.packet(native_view=native)
            self.assertEqual(packet["originalWorld"]["later"], initial)
            self.assertTrue({"inner", "outer"}.isdisjoint(packet["originalWorld"]))
            self.assertNotIn("parent", packet["values"]["entities"]["later"])
        self.save()
        self.op("undo")
        self.assertEqual(self.s.doc.packet()["world"]["later"]["position"], initial["position"])

    def test_copy_and_prefab_extract_preserve_the_new_hierarchy(self):
        self.op("compose", reparent={"ids": ["支架/灯~01"], "parent": "pivot"})
        self.op("compose", group={"ids": ["pivot", "arch"], "id": "assembly", "pivot": [1, 2, 3]})
        extraction = self.op("prefab.extract", id="assembly")
        self.assertEqual(extraction["nodes"], 10)
        before = self.bases()
        copy = self.op("compose", copy={"ids": ["assembly"], "step": [0, 0, 4]})
        parent = copy["selection"]
        rows = self.s.doc.current["entities"]
        child = next(key for key in copy["created"] if rows[key].get("light"))
        link = rows[child]["parent"]
        self.assertEqual(rows[link]["parent"], parent)
        expected = before["支架/灯~01"][0].copy()
        expected[2] += 4
        self.assertLess(dist(self.bases()[child][0], expected), 1e-8)
        self.assertEqual(self.source.read_bytes(), self.asset)

    def test_parent_edits_need_explicit_intent_and_fail_atomically(self):
        state = self.s.doc.content
        for operation, expected in (
            (dict(reparent={"ids": ["a"], "parent": "tilted"}), "sheared_transform"),
            (dict(reparent={"ids": ["arm"], "parent": ""}), "sheared_transform"),
            (dict(reparent={"ids": ["a"], "parent": "支架/灯~01"}), "parent_cycle"),
            (dict(reparent={"ids": ["a"], "parent": "a"}), "parent_cycle"),
            (dict(reparent={"ids": ["a"], "parent": "arch/lamp"}), "prefab_member"),
            (dict(reparent={"ids": ["arch/lamp"], "parent": ""}), "prefab_member"),
            (dict(reparent={"ids": ["a"], "parent": "absent"}), "unknown_parent"),
            (dict(reparent={"ids": ["a"], "parent": ""}), "same_parent"),
            (dict(group={"ids": ["a", "anchor"]}), "physics_root"),
            (dict(group={"ids": ["a"], "id": "pivot"}), "duplicate_id"),
            (dict(ungroup={"id": "arch"}), "not_group"),
            (dict(ungroup={"id": "a"}), "not_group"),
        ):
            for method in ("plan", "compose"):
                with self.assertRaises(Problem) as error:
                    self.op(method, **operation)
                self.assertEqual(error.exception.code, expected, operation)
        with self.assertRaises(Problem) as error:
            self.op("edit", path="/entities/a/parent", value="pivot")
        self.assertEqual(error.exception.code, "read_only")
        self.assertEqual(self.s.doc.content, state)
        self.assertFalse(self.s.doc.undo)
        self.assertEqual(self.raw, self.scene.read_bytes())

    def test_recovery_of_new_group_and_changed_parent(self):
        args = SimpleNamespace(collaborate=True)
        with mock.patch("apps.studio.session.project_host", return_value=(None, identify(self.project))):
            self.s = Session(self.project, args)
            original = self.bases()
            self.op("compose", group={"ids": ["a", "arch"], "id": "gate"})
            self.op("compose", reparent={"ids": ["gate"], "parent": "pivot"})
            content = self.s.doc.content
            self.s = Session(self.project, args)
            self.assertEqual(self.s.doc.content, content)
            self.unchanged(original)
            self.op("discard")
            self.assertFalse(self.s.doc.changes)
