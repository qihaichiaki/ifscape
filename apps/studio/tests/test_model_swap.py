"""Whitebox-to-final mesh replacement, sparse prefab writeback and stale plans."""

from pathlib import Path
import shutil
from unittest import TestCase

from apps.studio import collision
from apps.studio.document import Document
from apps.studio.session import Session
from apps.studio.tests.asset_fixture import fixture, SCENE, KIT
from apps.studio.tests.environment import studio_home, ROOT
from apps.studio.transforms import pose, mul
from toolchain.projects.project import Problem, read_object, write_json

GARDEN = "assets/garden.glb"
LAMP = "assets/lamp.glb"
ACTOR = "assets/actor.glb"
RACK = "assets/kits/rack.prefab.json"


class Replacement(TestCase):
    def setUp(self):
        self.project = fixture(studio_home(self))
        root = self.project.path
        for file in (GARDEN, LAMP, ACTOR):
            source = "locomotion" if file == ACTOR else "thirdperson"
            shutil.copyfile(ROOT / f"templates/{source}/assets/models" / Path(file).name, root / file)
        write_json(
            root / RACK,
            {
                "scale": [-1.8, 0.75, 1.2],
                "rotation": [8, -38, 30],
                "children": {
                    "tray": {
                        "mesh": {"model": "@cube"},
                        "rotation": [33, 8, 15],
                        "position": [0.5, 0.25, 0],
                        "scale": [0.8, -0.7, 2],
                    }
                },
            },
        )
        scene = read_object(root / SCENE)
        scene["prefabs"]["Rack"] = dict(source=RACK)
        scene["entities"][0].update(
            rotation=[0, 40, 0],
            body3d=dict(shape="box", size=[0.95, 1.2, 0.75], offset=[0.05, 0, 0], localOffset=[0.2, 0, 0.3]),
        )
        scene["entities"].extend(
            [
                dict(id="wall", mesh={"model": LAMP}, position=[2, 0, -3], body3d={"shape": "mesh"}),
                dict(id="hero", mesh={"model": ACTOR, "animation": "Walk"}),
                dict(id="prop", mesh={"model": LAMP}),
                dict(id="stand", mesh={"model": "@cube", "materials": {"missing": {"color": "#caefeb"}}}),
                dict(id="shelf", position=[4, 2, -3], prefab="Rack"),
            ]
        )
        write_json(root / SCENE, scene)
        self.session = Session(self.project)
        self.addCleanup(self.session.release_resources)
        self.doc = self.session.doc
        self.raw = {name: (root / name).read_bytes() for name in (SCENE, KIT, RACK, GARDEN, LAMP, ACTOR)}

    def op(self, op, **args):
        s = self.session
        return s.request(dict(v=1, op=op, args=args, session=s.id, copy=s.project.copy_id, base=s.revision))

    def preview(self, ids, source=GARDEN, **options):
        return self.op("plan", replace=dict(ids=ids, source=source, **options))

    def apply(self, result, *, approve=True):
        return self.op("compose", replace=result["replace"], planHash=result["planHash"], acceptWarnings=approve)

    def assertVector(self, a, b):
        for u, v in zip(a, b, strict=True):
            self.assertAlmostEqual(u, v, places=7)

    def test_non_uniform_mirrored_parent_one_instance_and_undo_after_save(self):
        key = "shelf/tray"
        before = self.doc.content
        p = self.preview([key, "gate"], fit="bounds", materials="clear")
        self.assertTrue(p["canApply"], p["issues"])
        self.assertEqual(self.doc.content, before)
        for row in p["items"]:
            self.assertVector(row["before"]["anchor"], row["after"]["anchor"])
            self.assertVector(row["before"]["size"], row["after"]["size"])
        reply = self.apply(p)
        self.assertEqual(reply["replaced"], [key, "gate"])
        objects = self.doc.current["entities"]
        self.assertLess(objects[key]["scale"][1], 0)
        origin, axes, _ = pose(objects, key, {})
        box = self.session.catalog[GARDEN]["box"]
        center = mul(axes, [(a + b) / 2 for a, b in zip(*box)])
        self.assertVector([a + b for a, b in zip(origin, center)], p["items"][0]["before"]["center"])
        self.op("save", stamp=self.session.stamp, content=self.doc.content)
        changed = read_object(self.project.path / SCENE)
        rows = {r["id"]: r for r in changed["entities"]}
        self.assertEqual(rows["gate"]["mesh"], dict(model=GARDEN, materials={"*": None}))
        self.assertEqual(rows["gate"]["prefab"], "Bridge")
        self.assertEqual(rows["shelf"]["children"]["tray"]["mesh"], dict(model=GARDEN))
        self.assertNotIn("rotation", rows["shelf"]["children"]["tray"])
        self.assertNotIn(key, rows)
        self.assertEqual(Document(self.project).current["entities"][key]["mesh"]["model"], GARDEN)
        self.op("undo")
        self.assertEqual(self.doc.content, before)
        self.op("save", stamp=self.session.stamp, content=self.doc.content)
        for name, raw in self.raw.items():
            self.assertEqual((self.project.path / name).read_bytes(), raw, name)

    def test_preserved_primitive_and_explicit_refit(self):
        obj = self.doc.current["entities"]["lamp"]
        old = collision.center(obj, obj["body3d"])
        result = self.preview(["lamp"])
        row = result["items"][0]
        self.assertVector(row["before"]["anchor"], row["after"]["anchor"])
        self.assertVector(row["collision"]["before"], row["collision"]["after"])
        self.apply(result)
        changed = self.doc.current["entities"]["lamp"]
        self.assertNotEqual(changed["position"], obj["position"])
        self.assertVector(collision.center(changed, changed["body3d"]), old)
        self.assertEqual(changed["body3d"]["size"], obj["body3d"]["size"])
        self.assertEqual(changed["body3d"]["localOffset"], obj["body3d"]["localOffset"])
        self.op("undo")
        result = self.preview(["lamp"], collision="fit", anchor="origin")
        self.apply(result)
        fitted = self.doc.current["entities"]["lamp"]
        self.assertEqual(fitted["position"], obj["position"])
        self.assertNotEqual(fitted["body3d"]["size"], obj["body3d"]["size"])
        self.assertVector(collision.center(fitted, fitted["body3d"]), result["items"][0]["after"]["center"])

    def test_collision_proxy_keeps_original_world_transform(self):
        old = self.doc.current["entities"]["wall"]
        refused = self.preview(["wall"])
        self.assertFalse(refused["canApply"])
        self.assertIn("mesh_scale", [r["code"] for r in refused["issues"]])
        keep = self.preview(["wall"], fit="scale", anchor="center")
        self.assertTrue(keep["canApply"])
        self.apply(keep)
        changed = self.doc.current["entities"]["wall"]
        self.assertEqual(changed["body3d"]["model"], LAMP)
        self.assertEqual(old["scale"], changed["scale"])
        self.assertEqual(old["rotation"], changed["rotation"])
        self.assertVector(collision.center(old, old["body3d"]), collision.center(changed, changed["body3d"]))
        self.op("undo")
        follow = self.preview(["wall"], collision="follow")
        self.apply(follow)
        self.assertNotIn("model", self.doc.current["entities"]["wall"]["body3d"])

    def test_incompatible_binding_is_atomic_and_requires_deliberate_review(self):
        bad = self.preview(["hero", "stand", "lamp"])
        codes = {issue["code"] for issue in bad["issues"]}
        self.assertTrue({"missing_clips", "missing_slots"} <= codes, codes)
        for spec, expected, approve in [
            (bad, "unsafe_replacement", True),
            (self.preview(["stand"], materials="clear"), "review_required", False),
        ]:
            with self.assertRaises(Problem) as error:
                self.apply(spec, approve=approve)
            self.assertEqual(error.exception.code, expected)
            self.assertEqual(self.doc.diff(), [])
        p = self.preview(["stand"], materials="clear")
        self.apply(p)
        self.assertEqual(self.doc.current["entities"]["stand"]["mesh"], dict(model=GARDEN))
        with self.assertRaises(Problem) as error:
            self.apply(p)
        self.assertEqual(error.exception.code, "stale_plan")
        self.op("undo")
        with self.assertRaises(Problem) as error:
            self.op("edit", path="/entities/hero/mesh/model", value=GARDEN)
        self.assertEqual(error.exception.code, "read_only")
        self.assertEqual(self.doc.diff(), [])

    def test_assign_motion_to_new_character_and_restore_sparse_draft(self):
        p = self.preview(["sign", "prop"], source=ACTOR, materials="clear")
        self.apply(p)
        self.op(
            "edit",
            changes=[dict(path="/entities/" + key + "/mesh/animation", value="Walk") for key in ("sign", "prop")],
        )
        journal = self.doc.diff()
        other = Document(self.project)
        other.edit({"changes": journal}, "test", recovery=True)
        self.assertEqual(self.doc.content, other.content)
        self.assertEqual(self.doc.current["entities"]["sign"]["mesh"]["animation"], "Walk")
        self.op("undo")
        self.op("undo")
        self.assertEqual(self.doc.diff(), [])

    def test_explicit_motion_detach_is_reviewed_and_does_not_change_source_clip(self):
        before = self.doc.content
        p = self.preview(["hero"], motion="detach")
        self.assertTrue(p["canApply"])
        self.assertEqual(next(issue["clips"] for issue in p["issues"] if issue["code"] == "stop_motion"), ["Walk"])
        with self.assertRaises(Problem) as error:
            self.apply(p, approve=False)
        self.assertEqual(error.exception.code, "review_required")
        self.apply(p)
        self.assertEqual(self.doc.current["entities"]["hero"]["mesh"]["animation"], "")
        self.op("undo")
        self.assertEqual(self.doc.content, before)
        self.assertEqual(self.doc.current["entities"]["hero"]["mesh"]["animation"], "Walk")
        self.assertEqual((self.project.path / ACTOR).read_bytes(), self.raw[ACTOR])

    def test_plan_reopened_for_an_offline_transaction_and_tampered_options(self):
        result = self.preview(["gate", "prop"], anchor="origin", fit="scale", materials="clear")
        fresh = Session(self.project)
        self.addCleanup(fresh.release_resources)
        recipe = dict(replace=result["replace"], planHash=result["planHash"], acceptWarnings=True)

        def save(options):
            fresh.request(
                dict(
                    v=1,
                    op="transaction",
                    base=fresh.revision,
                    session=fresh.id,
                    copy=self.project.copy_id,
                    args=dict(compose=options, stamp=fresh.stamp, content=result["candidateContent"], save=True),
                )
            )

        with self.assertRaises(Problem) as error:
            save({**recipe, "replace": dict(result["replace"], fit="bounds")})
        self.assertEqual(error.exception.code, "stale_plan")
        self.assertEqual((self.project.path / SCENE).read_bytes(), self.raw[SCENE])
        save(recipe)
        doc = Document(self.project)
        for key in ("gate", "prop"):
            obj = doc.current["entities"][key]
            self.assertEqual(obj["mesh"]["model"], GARDEN)
            self.assertEqual(obj["position"], self.doc.current["entities"][key]["position"])
        self.assertEqual((self.project.path / KIT).read_bytes(), self.raw[KIT])
