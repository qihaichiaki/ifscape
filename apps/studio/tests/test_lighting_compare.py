"""Bounded resolution comparisons read two independent first frames at one paused tick."""

from types import SimpleNamespace
from unittest import TestCase

from PIL import Image

from apps.studio import lighting_compare
from apps.studio.session import Session
from apps.studio.tests.asset_fixture import fixture
from apps.studio.tests.environment import studio_home
from toolchain.projects.project import Problem


class Trial(TestCase):
    def setUp(self):
        s = self.s = Session(fixture(studio_home(self)))
        self.state = dict(scene=s.doc.scene, seed=1, generation=1, ticks=44, frame=44, paused=True)
        self.calls = []
        self.size = tuple(s.doc.docs["game.json"][key] for key in ("width", "height"))
        self.frame = Image.new("RGBA", self.size, (0, 5, 10, 255))
        s.runtime = {**self.state, "entities": s.doc.current["entities"]}
        s.native = SimpleNamespace(status=lambda: self.state, content=s.doc.content, observe=self.draw)
        self.env = dict(renderScale=0.5, temporalAA=False, temporalSharpness=0.3)
        self.args = dict(environment=self.env, view="game")

    def draw(self, query, raw=False):
        self.calls.append(query)
        scaled = query["environment"]["renderScale"] < 1
        temporal = {
            "inputSize": [d // 2 for d in self.size] if scaled else list(self.size),
            "outputSize": list(self.size),
            "upscaling": scaled,
        }
        image = self.frame.copy()
        if scaled:
            temporal["samples"] = 1
            image.putpixel((0, 0), (5, 0, 0, 255))
            image.putpixel((self.size[0] - 1, self.size[1] - 1), (5, 0, 0, 255))
        return dict(session=dict(self.state), image=image.tobytes(), lighting=dict(temporal=temporal))

    def test_crop_corner_no_history_and_sparse_changes(self):
        args = {**self.args, "point": [0, 1], "size": [8, 6], "image": "pair", "ticks": 44}
        out = lighting_compare.sample(self.s, args).render()
        self.assertEqual(out["rect"], [0, 0, 8, 6])
        self.assertEqual([out["imageWidth"], out["imageHeight"]], [16, 6])
        self.assertEqual(out["difference"]["bounds"], [0, 0, 1, 1])
        self.assertEqual(out["difference"]["pixels"], 1)
        self.assertEqual(
            [v["path"] for v in out["changes"]], ["/environment/renderScale", "/environment/temporalSharpness"]
        )
        self.assertFalse(self.s.doc.diff())
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(self.calls[0], dict(self.calls[1], environment={**self.env, "renderScale": 1}))
        self.assertEqual(self.calls[1]["environment"], self.env)
        self.assertTrue(self.calls[0]["lightingStats"])
        w, h = self.size
        out = lighting_compare.sample(self.s, {**self.args, "point": [w - 1, h - 1]}).render()
        self.assertEqual(out["difference"]["bounds"], [159, 95, 1, 1])
        self.assertNotIn("png", out)

    def test_guard_stale_or_invalid_requests_before_draw(self):
        for change in (
            dict(image=True),
            dict(size=[1, 2]),
            dict(point=[0, 0], size=[False, 1]),
            dict(point=[-1, 1]),
            dict(point=[0.2, 0]),
            dict(point=[self.size[0], 2]),
            dict(ticks=45),
            dict(stamp="stale"),
            dict(content="stale"),
            dict(frame=13),
            dict(environment={}),
            dict(environment=dict(renderScale=True)),
            dict(environment=dict(renderScale=0.2)),
            dict(environment=dict(self.env, exposure=1)),
            dict(environment=dict(self.env, temporalAA=1)),
            dict(environment=dict(self.env, temporalSharpness=-1)),
            dict(environment=dict(atmosphere={}, renderScale=0.75)),
            dict(environment=dict(atmosphere={"unknown": 0})),
            dict(environment=dict(atmosphere={"mie": -1})),
            dict(environment=dict(atmosphere={"skyLight": True})),
            dict(environment=dict(atmosphere=False, direction=[0, 0, 0])),
        ):
            with self.subTest(change=change), self.assertRaises(Problem):
                lighting_compare.sample(self.s, {**self.args, **change})
        self.assertFalse(self.calls)

    def test_sky_trial_preserves_draft_fields_without_writing_it(self):
        path = "/environment/atmosphere"
        self.s.doc.edit(dict(path=path, value=dict(mie=2, scale=10)), "ui")
        original = self.s.doc.content
        self.s.native.content = original

        def draw(query, raw):
            self.calls.append(query)
            return dict(
                session=dict(self.state),
                image=self.frame.tobytes(),
                lighting=dict(
                    temporal=dict(inputSize=self.size, outputSize=self.size),
                    atmosphere=dict(enabled=query["environment"].get("atmosphere") is not False),
                ),
            )

        self.s.native.observe = draw
        for value, expected in ((dict(scale=3), dict(scale=3, mie=2)), (False, False)):
            args = dict(view="game", environment=dict(atmosphere=value))
            result = lighting_compare.sample(self.s, args).render()
            self.assertEqual(self.calls[-2]["environment"], {})
            self.assertEqual(self.calls[-1]["environment"], {"atmosphere": expected})
            self.assertEqual(result["kind"], "atmosphere")
            self.assertEqual(result["changes"], [{"path": path, "value": expected}])
            self.assertEqual(result["after"]["enabled"], bool(expected))
            self.assertEqual(original, self.s.doc.content)

    def test_refuse_missing_sizes_or_history(self):
        def draw(query, raw):
            result = self.draw(query, raw)
            if len(self.calls) == 1:
                result["lighting"].pop("temporal")
            elif len(self.calls) == 3:
                result["lighting"]["temporal"]["samples"] = 2
            return result

        self.s.native.observe = draw
        for expected in ("unsupported_host", "stale_frame"):
            with self.assertRaises(Problem) as error:
                lighting_compare.sample(self.s, self.args)
            self.assertEqual(error.exception.code, expected)
        self.assertFalse(self.s.doc.diff())
