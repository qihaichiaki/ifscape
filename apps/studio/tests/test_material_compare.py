"""Same tick, explicit scene visibility, inherited settings and bounded output."""

from types import SimpleNamespace
from unittest import TestCase

from PIL import Image

from apps.studio import image_pair, paused_view, material_compare as compare
from apps.studio.session import Session
from apps.studio.tests.asset_fixture import ART, fixture
from apps.studio.tests.environment import studio_home
from toolchain.projects.project import Problem


class Difference(TestCase):
    def test_threshold_bounds_and_rgb_mean(self):
        a = Image.new("RGB", (4, 3))
        b = a.copy()
        b.putpixel((0, 0), (2, 0, 0))
        b.putpixel((2, 1), (3, 0, 0))
        b.putpixel((1, 2), (0, 1, 4))
        _, values = image_pair.changed_pixels(a, b)
        self.assertEqual(values["pixels"], 2)
        self.assertEqual(values["bounds"], [1, 1, 2, 2])
        self.assertEqual(values["ratio"], 2 / 12)
        self.assertEqual(values["maxChannel"], 4)
        self.assertAlmostEqual(values["meanAbsolute"], 10 / 36)

    def test_parent_solo_and_hidden_sprite_layers(self):
        entities = {
            "a": {},
            "b": {"parent": "a"},
            "c": {"parent": "b"},
            "d": {"parent": "a"},
            "e": {"sprite": {"layer": 2}},
            "f": {"parent": "e"},
        }
        view = dict(hidden=[], solo=["b"], hiddenLayers=[])
        self.assertEqual(paused_view.hidden_ids(view, entities), ["d", "e", "f"])
        self.assertEqual(paused_view.hidden_ids(dict(view, hidden=["a"]), entities), list(entities))
        self.assertEqual(paused_view.hidden_ids(dict(view, solo=[], hiddenLayers=[2]), entities), ["e", "f"])


class Trial(TestCase):
    def setUp(self):
        s = self.s = Session(fixture(studio_home(self)))
        self.state = dict(scene=s.doc.scene, seed=1, generation=1, ticks=44, frame=44, paused=True)
        self.calls = []
        self.size = (s.doc.docs["game.json"]["width"], s.doc.docs["game.json"]["height"])
        self.frame = Image.new("RGBA", self.size, (0, 5, 10, 255)).tobytes()
        s.runtime = {**self.state, "entities": s.doc.current["entities"]}
        s.native = SimpleNamespace(status=lambda: self.state, content=s.doc.content, observe=self.draw)
        self.args = dict(id="gate", slot="*", patch=dict(roughness=0.37))

    def draw(self, query, raw=False):
        self.calls.append(query)
        return {"session": dict(self.state), "image": self.frame}

    def test_sparse_patch_and_stable_frame(self):
        s = self.s
        before = (s.doc.content, s.revision)
        result = compare.sample(s, self.args).render()
        self.assertEqual(len(self.calls), 2)
        self.assertNotIn("previews", self.calls[0])
        self.assertEqual(
            self.calls[1]["previews"], [{"id": "gate", "materials": {"*": {"roughness": 0.37, "albedo": ART}}}]
        )
        self.assertEqual(self.calls[0], {k: v for k, v in self.calls[1].items() if k != "previews"})
        self.assertEqual(result["beforeSha256"], result["afterSha256"])
        self.assertEqual((s.doc.content, s.revision), before)
        self.assertNotIn("png", result)
        self.assertIsNone(result["difference"]["bounds"])
        pair = compare.sample(s, dict(changes=result["changes"], image="pair")).render()
        self.assertEqual((pair["imageWidth"], pair["imageHeight"]), (self.size[0] * 2, self.size[1]))
        cleared = compare.sample(s, {**self.args, "patch": {"albedo": None}}).render()
        self.assertEqual(cleared["changes"][0]["value"], {})

    def test_reject_stale_or_inapplicable_requests_before_draw(self):
        for change in [
            dict(image="save"),
            dict(stamp="stale"),
            dict(content="wrong"),
            dict(ticks=0),
            dict(frame=1),
            dict(generation=2),
            dict(point=[0, 0]),
            dict(material=None),
            dict(hidden=["gate", 1]),
            dict(timeOffset=-1),
            dict(slot=""),
            dict(id="other"),
            dict(patch={"source": "assets/missing.material.json"}),
            dict(patch={"metallic": 2}),
            dict(patch={"normal": "assets/bad.png"}),
            dict(patch={"pin": None}),
        ]:
            with self.subTest(change=change), self.assertRaises(Problem):
                compare.sample(self.s, {**self.args, **change})
        for changes in [
            [{"path": "/entities/gate/position", "value": [0, 0, 0]}],
            [{"path": "/entities/gate/mesh/materials/*", "value": {}}] * 2,
            [{"path": "/entities/gate/mesh/materials/~2", "value": {}}],
            [{"path": "/entities/gate/mesh/materials/*", "value": {}}] * 129,
        ]:
            with self.assertRaises(Problem):
                compare.sample(self.s, dict(changes=changes))
        self.state["paused"] = False
        with self.assertRaises(Problem) as error:
            compare.sample(self.s, self.args)
        self.assertEqual(error.exception.code, "not_paused")
        self.assertFalse(self.calls)

    def test_reject_resume_between_draws(self):
        def draw(query, raw):
            response = self.draw(query, raw)
            if len(self.calls) == 2:
                response["session"]["ticks"] += 1
            return response

        self.s.native.observe = draw
        with self.assertRaises(Problem) as error:
            compare.sample(self.s, self.args)
        self.assertEqual(error.exception.code, "stale_frame")
        self.assertEqual(len(self.calls), 2)
        self.assertFalse(self.s.doc.diff())

    def test_empty_pick_fails_before_render(self):
        def empty(query, raw):
            return {**self.draw(query, raw), "pick": {"id": "", "surface": None}}

        self.s.native.observe = empty
        with self.assertRaises(Problem) as error:
            compare.sample(self.s, dict(point=[0, 0], patch={"roughness": 0.2}))
        self.assertEqual(error.exception.code, "unknown_surface")
        self.assertEqual(len(self.calls), 1)
