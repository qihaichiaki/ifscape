"""Frozen collision diagnostics for simulated clothing."""

import shutil
from types import SimpleNamespace
from unittest import TestCase

from apps.studio import cloth
from apps.studio.session import Session
from apps.studio.tests.asset_fixture import fixture
from apps.studio.tests.environment import ROOT, studio_home
from toolchain.projects.project import Problem, Project, read_object, write_json


class Cloth(TestCase):
    def setUp(self):
        s = self.s = Session(fixture(studio_home(self)))
        self.state = dict(scene=s.doc.scene, seed=4, generation=2, ticks=31, frame=11, paused=True)
        self.calls = []
        local = dict(a=[0, 0, 0], b=[0, 1, 0], radius=0.25)
        self.caps = [
            dict(a=[1, 2, 3], nodeA="shoulder", nodeB="arm", radius=0.1),
            dict(a=[0, 1, 0], nodeA="arm", radius=0.12),
            local,
        ]
        self.key = "jacket"
        entities = dict(s.doc.current["entities"])
        entities["gate"] = dict(position=[0, 0, 0], rotation=[0, 0, 0], scale=[1, 1, 1])
        entities[self.key] = dict(
            parent="gate",
            position=[0, 1, 0],
            scale=[2, 3, 4],
            rotation=[0, 0, 0],
            mesh=dict(model="assets/jacket.glb", cloth=dict(capsules=self.caps)),
        )
        s.runtime = {
            **self.state,
            "entities": entities,
            "cloth3d": {
                self.key: {
                    "stretch": 0.1,
                    "edgeCenter": [0, 0, 0],
                    "pinOverlap": dict(position=[1, 0, 0], point=2, depth=0.05, capsule=1),
                }
            },
        }
        s.native = SimpleNamespace(status=lambda: self.state, content=s.doc.content, observe=self.draw)

    def draw(self, query, raw=False):
        self.calls.append(query)
        axes = [[0, 1, 0], [-2, 0, 0], [0, 0, 1]]
        frames = dict(arm=[*axes, [1, 1, 0]], shoulder=[*axes, [0, 0, 0]])
        return dict(session=dict(self.state), motion=dict(nodeFrames=frames))

    def test_world_endpoints_and_markers(self):
        r = cloth.sample(self.s, dict(id="gate", ticks=31)).render()
        self.assertEqual(r["id"], self.key)
        self.assertNotIn("path", r)
        self.assertEqual(self.calls, [dict(onlyMotion=True, motion=dict(id="gate", nodeFrames=["arm", "shoulder"]))])
        a, b, c = r["capsules"]
        self.assertEqual(a["a"], [-4, 1, 3])
        self.assertEqual(a["b"], [-3, 2, 3])
        self.assertEqual(b["a"], b["b"])
        self.assertEqual(b["b"], [-1, 1, 0])
        self.assertEqual(c["a"], [0, 1, 0])
        self.assertEqual(c["b"], [0, 4, 0])
        self.assertEqual(c["radius"], 0.25)
        self.assertEqual([m["kind"] for m in r["markers"]], ["edgeCenter", "pinOverlap"])

    def test_ambiguous_or_unrelated_target(self):
        entities = self.s.runtime["entities"]
        entities["cape"] = entities[self.key]
        for key in ("gate", "", "missing", [], {}):
            with self.subTest(key=key), self.assertRaises(Problem):
                cloth.sample(self.s, dict(id=key))
        self.assertFalse(self.calls)

    def test_local_only_and_unsolved(self):
        del self.caps[:2]
        self.s.runtime.pop("cloth3d")
        r = cloth.sample(self.s, dict(id=self.key)).render()
        self.assertFalse(r["solved"])
        self.assertFalse(r["markers"])
        self.assertFalse(self.calls)

    def test_refuse_mismatched_pose(self):
        for args in (
            dict(ticks=11),
            dict(frame=31),
            dict(generation=1),
            dict(timeOffset=0.25),
            dict(image="frame"),
            dict(unknown=True),
        ):
            with self.subTest(args=args), self.assertRaises(Problem):
                cloth.sample(self.s, dict(id=self.key, **args))
        self.assertFalse(self.calls)


class CapsuleEditing(TestCase):
    def setUp(self):
        root = studio_home(self).parent / "披风"
        shutil.copytree(ROOT / "templates/locomotion", root)
        self.scene = root / "scenes/main.json"
        self.raw = root / "assets/mantle.prefab.json"
        self.caps = read_object(self.raw)["mesh"]["cloth"]["capsules"]
        doc = read_object(self.scene)
        doc["entities"].append(dict(id="cloak", prefab="mantle", parent="actor", parentNode="spine_03"))
        write_json(self.scene, doc)
        self.before, self.prefab = self.scene.read_bytes(), self.raw.read_bytes()
        self.game = Project.load(str(root))
        self.s = Session(self.game)
        self.path = "/entities/cloak/mesh/cloth/capsules"

    def op(self, name, **args):
        s = self.s
        return s.request(dict(v=1, session=s.id, copy=self.game.copy_id, base=s.revision, op=name, args=args))

    def edit(self, caps):
        self.op("edit", changes=[dict(path=self.path, value=caps)])

    def save(self):
        self.op("save", stamp=self.s.stamp, content=self.s.doc.content)

    def test_sparse_prefab_changes_and_undo(self):
        updated = [dict(self.caps[0], radius=0.15, nodeA="spine_01"), dict(a=[0, 0, 0], radius=0.07)]
        self.edit(updated)
        self.save()
        saved = read_object(self.scene)["entities"][-1]
        self.assertEqual(saved["mesh"], dict(cloth=dict(capsules=updated)))
        self.assertEqual(self.raw.read_bytes(), self.prefab)
        self.op("undo")
        self.save()
        self.assertEqual(self.scene.read_bytes(), self.before)
        self.op("redo")
        self.assertEqual(self.s.doc.current["entities"]["cloak"]["mesh"]["cloth"]["capsules"], updated)

    def test_preview_attachment_keeps_prefab_offsets_and_runtime_id_free(self):
        data = self.op("catalog.preview", source="prefab:mantle")["item"]
        self.assertEqual(data["attachment"]["position"], [0, 0.136, -0.185])
        args = dict(add=[dict(source="prefab:mantle", parent="actor", parentNode="spine_03")])
        plan = self.op("plan", **args)
        self.assertEqual(
            plan["additions"], [dict(id="actor_mantle", prefab="mantle", parent="actor", parentNode="spine_03")]
        )
        self.assertFalse(self.s.doc.patch)
        self.op("compose", **args)
        self.assertEqual(self.s.doc.current["entities"]["actor_mantle"]["position"], [0, 0.136, -0.185])
        self.op("undo")
        self.assertFalse(self.s.doc.patch)

    def test_skinned_regions_are_a_single_undoable_override(self):
        path = self.path.rsplit("/", 1)[0] + "/hulls"
        for groups in ([[]], [["spine_03", "spine_03"]], [["missing"]], [["spine_01"]] * 17):
            with self.subTest(groups=groups), self.assertRaises(Problem):
                self.op("edit", changes=[dict(path=path, value=groups)])
        self.assertFalse(self.s.doc.patch)
        groups = [["spine_02", "spine_03"], ["hand_l"]]
        self.op("edit", changes=[dict(path=path, value=groups)])
        self.save()
        self.assertEqual(read_object(self.scene)["entities"][-1]["mesh"], dict(cloth=dict(hulls=groups)))
        self.op("undo")
        self.save()
        self.assertEqual(self.scene.read_bytes(), self.before)

    def test_invalid_bone_radius_and_parent(self):
        for change in (dict(nodeA="lost"), dict(nodeB="#9999"), dict(radius=0), dict(a=[False, 0.04, 0])):
            with self.subTest(change=change), self.assertRaises(Problem):
                self.edit([dict(self.caps[0], **change), *self.caps[1:]])
        with self.assertRaises(Problem):
            self.edit(self.caps * 6)
        with self.assertRaises(Problem):
            self.op(
                "edit",
                changes=[
                    dict(path="/entities/cloak/parentNode", value=""),
                    dict(path="/entities/cloak/parent", value=""),
                ],
            )
        self.assertFalse(self.s.doc.patch)
