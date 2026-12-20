"""Frozen collision diagnostics for simulated clothing."""

from types import SimpleNamespace
from unittest import TestCase

from apps.studio import cloth
from apps.studio.session import Session
from apps.studio.tests.asset_fixture import fixture
from apps.studio.tests.environment import studio_home
from toolchain.projects.project import Problem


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
