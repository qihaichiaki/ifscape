"""Constraints follow both endpoints together and never outlive either one."""

from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from apps.studio.session import Session
from apps.studio.tests.environment import studio_home
from apps.studio.tests.joint_fixture import fixture, SLIDE, SWING
from toolchain.build.identity import identify
from toolchain.projects.project import Problem, read_object


class Joints(TestCase):
    def setUp(self):
        self.game = fixture(studio_home(self))
        self.scene = self.game.path / self.game.game["scene"]
        self.before = self.scene.read_bytes()
        self.s = Session(self.game)

    def op(self, name, **args):
        s = self.s
        return s.request(dict(v=1, session=s.id, copy=self.game.copy_id, base=s.revision, op=name, args=args))

    def save(self):
        self.op("save", stamp=self.s.stamp, content=self.s.doc.content)

    def reopen(self):
        self.s.args = SimpleNamespace(collaborate=True)
        self.s.persist()
        with patch("apps.studio.session.project_host", return_value=(None, identify(self.game))):
            self.s = Session(self.game, self.s.args)

    def joints(self, **args):
        return self.op("joints", **args)["items"]

    def add_slider(self):
        trial = self.op("joints", put=SLIDE, unlock=True)
        self.assertEqual([r["path"] for r in trial["changes"]], ["/entities/cart/body3d", "/joints3d"])
        self.op("edit", changes=trial["changes"])

    def test_preview_unlock_and_rename_or_remove(self):
        self.assertIn("joints", self.op("describe"))
        self.assertEqual(self.joints(query="大门 door"), [SWING])
        self.assertFalse(self.joints(entity="post", offset=1))
        self.assertFalse(self.op("joints", replace=SWING["id"], put=SWING)["changes"])
        with self.assertRaises(Problem) as err:
            self.op("joints", put=SLIDE)
        self.assertEqual(err.exception.code, "locked_body")
        self.assertFalse(self.s.doc.diff())
        self.add_slider()
        self.assertEqual(self.joints(entity="cart"), [SLIDE])
        self.assertEqual(self.joints(limit=1, offset=1), [SLIDE])
        self.save()
        data = read_object(self.scene)
        self.assertEqual(next(e for e in data["entities"] if e["id"] == "cart")["body3d"], {"lockRotation": False})
        self.assertNotIn("lockRotation", data["prefabs"]["wagon"]["body3d"])
        row = {**SLIDE, "id": "轨道~1", "collide": True}
        self.op("edit", changes=self.op("joints", put=row, replace="rail")["changes"])
        self.assertEqual(self.joints(id=row["id"]), [row])
        self.op("edit", changes=self.op("joints", remove=row["id"])["changes"])
        self.assertEqual(self.joints(), [SWING])
        for _ in range(3):
            self.op("undo")
        self.save()
        self.assertEqual(self.scene.read_bytes(), self.before)
        self.assertNotIn("lockRotation", self.s.doc.current["entities"]["cart"]["body3d"])

    def test_single_end_and_whole_assembly_copy(self):
        self.assertNotIn("jointAdditions", self.op("plan", copy={"ids": ["door"]}))
        args = dict(copy=dict(ids=["post", "door"], count=2, step=[3, 0, 0]))
        plan = self.op("plan", **args)
        self.assertEqual(self.joints(), [SWING])
        self.assertEqual([r["anchor"] for r in plan["jointAdditions"]], [[2, 1, 0], [5, 1, 0]])
        result = self.op("compose", **args)
        self.assertEqual(result["createdJoints"], [r["id"] for r in plan["jointAdditions"]])
        for row in plan["jointAdditions"]:
            self.assertEqual(self.joints(entity=row["a"]), [row])
            self.assertIn(row["a"], result["created"])
            self.assertIn(row["b"], result["created"])
        self.save()
        self.assertEqual(read_object(self.scene)["joints3d"], [SWING, *plan["jointAdditions"]])
        self.op("undo")
        self.save()
        self.assertEqual(self.scene.read_bytes(), self.before)

    def test_confirm_connected_removal_and_recovery(self):
        args = {"ids": ["post"]}
        result = self.op("plan", remove=args)
        self.assertEqual(result["jointRemovals"], ["大门"])
        with self.assertRaises(Problem) as e:
            self.op("compose", remove=args)
        self.assertEqual(e.exception.code, "has_joints")
        self.assertFalse(self.s.doc.diff())
        self.assertEqual(self.op("compose", remove={**args, "joints": True})["removedJoints"], ["大门"])
        self.assertEqual(self.joints(), [])
        self.assertIn("door", self.s.doc.rows)
        self.reopen()
        self.assertEqual(self.joints(), [])
        self.assertNotIn("post", self.s.doc.rows)
        self.op("undo")
        self.assertEqual(self.joints(), [SWING])
        self.assertEqual(self.s.doc.diff(), [])

    def test_world_motion_and_recovery_keep_local_frames(self):
        self.add_slider()
        start = self.s.doc.current["entities"]
        changes = []
        for key in ("track", "cart"):
            x, y, z = start[key]["position"]
            for field, value in [
                ("position", [10 + 2 * z, 2 * y, -2 * x]),
                ("rotation", [0, 90, 0]),
                ("scale", [v * 2 for v in start[key]["scale"]]),
            ]:
                changes.append(dict(path=f"/entities/{key}/{field}", value=value))
        self.op("edit", space="world", changes=changes)
        updated = self.joints(entity="cart")[0]
        self.assertEqual(updated["anchor"], [14.2, 1, 0])
        self.assertEqual(updated["limits"], [-2.5, 2.5])
        self.assertAlmostEqual(updated["axis"][0], 0)
        self.assertAlmostEqual(updated["axis"][2], -1)
        self.assertEqual(updated["motor"], SLIDE["motor"])
        self.assertEqual(self.joints(entity="door"), [SWING])
        self.reopen()
        self.assertEqual(self.joints(entity="track"), [updated])

    def test_path_copy_turns_the_anchor_and_axis(self):
        self.add_slider()
        plan = self.op(
            "plan",
            copy=dict(ids=["track", "cart"], path=dict(points=[[0, 0.55, 5.1], [3, 0.55, 5.1]], spacing=6, align=True)),
        )
        rows = plan["jointAdditions"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["anchor"], [3, 0.5, 5.1])
        self.assertAlmostEqual(rows[0]["axis"][0], 0)
        self.assertAlmostEqual(rows[0]["axis"][2], -1)

    def test_cannot_introduce_nonuniform_joint_frame(self):
        self.op("edit", path="/entities/post/position", value=[-1, 1.25, 0])
        self.assertEqual(self.joints(), [SWING])
        with self.assertRaises(Problem) as err:
            self.op("edit", changes=[dict(path=f"/entities/{key}/scale", value=[1, 1, 2]) for key in ("post", "door")])
        self.assertEqual(err.exception.code, "joint_transform")
        self.assertEqual(self.joints(), [SWING])
        self.op("undo")
        self.assertFalse(self.s.doc.diff())

    def test_only_current_live_frame(self):
        live = {k: v for k, v in SWING.items() if k != "id"}
        live.update(broken=True, enabled=False, active=False, angle=38, force=[40, 0, 0], torque=[0, 2, 0])
        self.s.runtime = dict(
            scene=self.s.doc.scene,
            content=self.s.doc.content,
            ticks=18,
            frame=12,
            generation=2,
            joints3d={"大门": live},
        )
        self.assertTrue(self.joints(scope="live", entity="door", ticks=18, generation=2)[0]["broken"])
        for args in (dict(ticks=12), dict(generation=1), dict(remove="大门"), dict(put=SLIDE)):
            with self.subTest(args=args), self.assertRaises(Problem):
                self.op("joints", scope="live", **args)
        self.assertEqual(self.joints(), [SWING])

    def test_invalid_identity_or_body_is_not_editable(self):
        for args in (
            dict(put=SWING),
            dict(put={**SWING, "id": "dual", "a": "door", "b": "post"}),
            dict(put={**SLIDE, "a": "trigger"}),
            dict(put={**SLIDE, "b": "post"}),
            dict(put={**SLIDE, "b": "handle"}),
            dict(put={**SLIDE, "a": "cart"}),
            dict(put=SWING, replace="missing"),
            dict(remove="missing"),
            dict(put=SWING, remove="rail"),
        ):
            with self.subTest(args=args), self.assertRaises(Problem):
                self.op("joints", **args)
        self.assertFalse(self.s.doc.diff())

    def test_scene_validation_guards_raw_edits_and_removed_or_locked_bodies(self):
        for row in (
            {**SWING, "axis": [0, True, 0]},
            {**SWING, "limits": [-181, 30]},
            {**SWING, "motor": {"speed": 45, "maxForce": 0}},
            {**SWING, "axis": [0, 0, 0]},
            {**SWING, "breakForce": -1},
            {**SWING, "a": "trigger"},
            {**SWING, "type": "fixed"},
            {**SWING, "b": "ghost"},
            {**SWING, "a": "track", "b": "post"},
            {**SWING, "active": False},
        ):
            with self.subTest(row=row), self.assertRaises(Problem):
                self.op("edit", path="/joints3d", value=[row])
            with self.subTest(trial=row), self.assertRaises(Problem):
                self.op("joints", replace=SWING["id"], put=row)
        for args in (dict(remove=True), dict(set={"lockRotation": True}), dict(set={"sensor": True})):
            with self.subTest(args=args), self.assertRaises(Problem):
                self.op("colliders", ids=["door"], **args)
        for kind in ("ball", "fixed"):
            row = dict(type=kind, id="大门", a="post", b="door", anchor=[-1, 1, 0])
            self.assertEqual(self.op("joints", replace="大门", put=row)["changes"][0]["value"], [row])
        self.assertFalse(self.s.doc.diff())
        self.assertEqual(self.scene.read_bytes(), self.before)

    def test_flag_number_collision_in_an_unchanged_draft(self):
        row = {**SWING, "enabled": False}
        self.op("edit", path="/joints3d", value=[row])
        unchanged = self.op("joints", replace=row["id"], put={**row, "axis": [0.0, 1.0, 0.0]})
        self.assertEqual(unchanged["changes"], [])
        with self.assertRaises(Problem):
            self.op("edit", path="/joints3d", value=[{**row, "enabled": 0}])
        with self.assertRaises(Problem):
            self.op("joints", replace=row["id"], put={**row, "enabled": 0})
        self.assertIs(self.joints()[0]["enabled"], False)
