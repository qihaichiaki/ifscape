"""Same-frame surface lanes, authored provenance and paused-player guards."""

from struct import pack
from types import SimpleNamespace
from unittest import TestCase

from PIL import Image

from apps.studio import pixel
from apps.studio.session import Session
from apps.studio.tests.asset_fixture import fixture
from apps.studio.tests.environment import studio_home
from toolchain.inspection.surfaces import RECORD, point_samples
from toolchain.projects.project import Problem


def planes(size, points, draw):
    # Alternate a visible placement and a miss. Simulate the native packet
    # without depending on a display, swap chain or specific D3D12 adapter.
    values = [
        ("II", (7, 2)),
        ("ff", (0.25, 3)),
        ("eeee", (0.25, 0.5, 0.5, 1)),
        ("eeee", (0, 1, 0, 0.125)),
        ("eeee", (0.5, 0.25, 0, -1)),
        ("eeee", (0.25, 0.25, 0, 0.75)),
        ("eeee", (0.5, 0, 0.75, 0.25)),
        ("ff", (0.5, 0.625)),
    ]
    raw = b"".join(
        pack("<" + fmt, *(v if i % 2 == 0 else (0,) * len(v))) for fmt, v in values for i in range(len(points))
    )
    camera = {"jitter": [0.5, -0.5], "inverseVP": [[int(i == j) for i in range(4)] for j in range(4)]}
    return dict(
        width=size[0],
        height=size[1],
        pixels=points,
        packed=list(raw),
        readbackBytes=4096,
        schema=RECORD,
        decals={"3": {"entity": "brand", "priority": -1, "mask": 1}},
        camera=camera,
        draws=[{"id": 7, **draw}],
    )


class Stream(TestCase):
    def test_points(self):
        frame = Image.new("RGB", (16, 4), (32, 56, 47))
        points = [[n, 1] for n in range(16)]
        packet = planes(frame.size, points, {"entity": "tree"})
        samples = point_samples(packet, points, frame)
        self.assertEqual([r["pixel"] for r in samples], points)
        self.assertEqual(samples[8]["instance"], 1)
        self.assertEqual(samples[8]["position"], [0, 0, 0.25])
        self.assertEqual(samples[8]["decal"]["entity"], "brand")
        self.assertEqual(samples[8]["uv"], [0.5, 0.625])
        self.assertEqual(samples[8]["beforeFog"], [1.25, 0.5, 0.75])
        self.assertIsNone(samples[8]["sunVisibility"])
        self.assertEqual(samples[1], {"pixel": [1, 1], "hit": False, "finalRGB": [32, 56, 47]})
        empty = dict(packet, packed=[], draws=[], readbackBytes=0)
        self.assertTrue(all(not r["hit"] for r in point_samples(empty, points, frame)))
        for change in (
            dict(packed=[]),
            dict(packed=packet["packed"][:-1]),
            dict(draws=[]),
            dict(decals={}),
            dict(width=8),
            dict(readbackBytes=42),
            dict(pixels=list(reversed(points))),
            dict(schema="unknown"),
        ):
            with self.subTest(change=change), self.assertRaises(Problem):
                point_samples({**packet, **change}, points, frame)

    def test_descriptor(self):
        desc = dict(
            schema=RECORD, packing="point-planes", limit=16, views=["gameOnly", "scene", "preview"], coordinates="game"
        )
        self.assertTrue(pixel.supported(dict(pixels=desc)))
        for value in (
            None,
            True,
            "yes",
            dict(desc, views=["scene"]),
            dict(desc, views=None),
            dict(desc, coordinates="physical"),
        ):
            self.assertFalse(pixel.supported(dict(pixels=value)))


class Trial(TestCase):
    def setUp(self):
        s = self.s = Session(fixture(studio_home(self)))
        self.state = dict(scene=s.doc.scene, seed=4, generation=2, ticks=31, frame=11, paused=True)
        self.size = tuple(s.doc.docs["game.json"][k] for k in ("width", "height"))
        self.calls = []
        s.runtime = {**self.state, "entities": s.doc.current["entities"]}
        s.native = SimpleNamespace(status=lambda: self.state, content=s.doc.content, observe_pixels=self.draw)
        self.changes = [dict(path="/entities/gate/mesh/materials/*", value=dict(metallic=1))]
        self.surface = dict(entity="gate", model=s.doc.current["entities"]["gate"]["mesh"]["model"], material="a/b~1")

    def draw(self, query, points, *, game):
        self.calls.append((query, game))
        color = (3, 4, 5, 255) if game else (7, 0, 0, 255) if "previews" in query else (0, 0, 0, 255)
        return dict(
            session=dict(self.state),
            image=Image.new("RGBA", self.size, color).tobytes(),
            surfaces=planes(self.size, points, self.surface),
        )

    def test_original_and_proposal_do_not_mount(self):
        prior = (self.s.doc.content, self.s.revision)
        result = pixel.sample(self.s, dict(point=[16, 24], view="game")).render()
        self.assertEqual(self.calls, [({}, True)])
        self.assertEqual(result["samples"][0]["finalRGB"], [3, 4, 5])
        source = result["samples"][0]["source"]
        self.assertTrue(source["editable"])
        self.assertEqual(source["path"], "/entities/gate/mesh/materials/a~1b~01")
        self.assertEqual(source["fromSlot"], "*")
        self.assertEqual(result["capture"], "gameOnly")
        result = pixel.sample(
            self.s,
            dict(
                pixels=[[16, 24], [2, 3]],
                view="scene",
                changes=self.changes,
                hidden=["a"],
                timeOffset=0.5,
                compare=True,
            ),
        ).render()
        original, trial = self.calls[1:]
        self.assertFalse(original[1] or trial[1])
        self.assertEqual(original[0], {k: v for k, v in trial[0].items() if k != "previews"})
        self.assertEqual(original[0]["hidden"], ["a"])
        self.assertIn("camera3d", original[0])
        self.assertEqual(result["before"]["samples"][0]["finalRGB"], [0, 0, 0])
        self.assertEqual(result["samples"][0]["finalRGB"], [7, 0, 0])
        self.assertNotIn("changes", result["before"])
        self.assertNotIn("source", result["samples"][1])
        self.assertEqual(result["capture"], "preview")
        self.assertEqual((self.s.doc.content, self.s.revision), prior)

    def test_no_edit_across_runtime_and_cell_boundaries(self):
        for updates, origin in [(dict(model="assets/not-staged.glb"), "runtime"), (dict(entity="else"), "runtime")]:
            self.surface.update(updates)
            source = pixel.sample(self.s, dict(point=[0, 0])).render()["samples"][0]["source"]
            self.assertFalse(source["editable"])
            self.assertEqual(source["origin"], origin)
        cell = {"scene": "scenes/side.json", "entity": "gate", "id": "pier"}
        self.surface["entity"] = "pier/gate"
        self.s.runtime = {**self.s.runtime, "entities": {"pier/gate": {"cell": cell}}}
        source = pixel.sample(self.s, dict(point=[0, 0])).render()["samples"][0]["source"]
        self.assertNotIn("path", source)
        self.assertEqual(source["cell"], cell)
        self.assertEqual(source["origin"], "partition")

    def test_scene_preview_reports_inactive_cell_but_never_an_edit_path(self):
        self.s.native.player = SimpleNamespace(descriptor={"observe": ["cells", "clearFog"]})
        self.s.runtime["partition"] = {"active": []}
        self.surface["entity"] = "pier/gate"
        cell = {"scene": "scenes/side.json", "origin": [-4, 2, 1], "entities": 1}

        def frame(*args, **kwargs):
            return {**self.draw(*args, **kwargs), "cells": {"extra": {"pier": cell}}}

        self.s.native.observe_pixels = frame
        result = pixel.sample(self.s, dict(point=[0, 0], view="scene", clearFog=True)).render()
        source = result["samples"][0]["source"]
        self.assertNotIn("path", source)
        self.assertFalse(source["editable"])
        self.assertTrue(source["cell"]["preview"])
        self.assertEqual(source["cell"]["entity"], "gate")
        self.assertEqual(source["cell"]["origin"], cell["origin"])
        self.assertEqual(self.calls[0][0]["cells"], "camera")
        self.assertTrue(self.calls[0][0]["clearFog"])
        self.s.native.observe_pixels = self.draw
        pixel.sample(self.s, dict(point=[0, 0], view="scene", previewCells=False))
        self.assertNotIn("cells", self.calls[-1][0])
        with self.assertRaises(Problem):
            pixel.sample(self.s, dict(point=[0, 0], view="game", previewCells=True))

    def test_fail_closed_before_render(self):
        for args in (
            {},
            dict(point=[1, 2], pixels=[[2, 3]]),
            dict(pixels=[]),
            dict(pixels=[[0, 0]] * 17),
            dict(point=[2.0, 2]),
            dict(point=[True, 2]),
            dict(point=[0, -1]),
            dict(point=list(self.size)),
            dict(point=[0, 1], compare=True),
            dict(point=[0, 1], ticks=2),
            dict(point=[0, 1], generation=1),
            dict(point=[0, 1], stamp="changed"),
            dict(point=[0, 1], changes=[dict(path="/entities/gate/position", value=[0, 0, 0])]),
        ):
            with self.subTest(args=args), self.assertRaises(Problem):
                pixel.sample(self.s, args)
        self.assertFalse(self.calls)

    def test_focus_reference_preserves_trial_material_and_sun(self):
        region = dict(at=[0, 0, 0], radius=1, resolution=128)
        sun = dict(direction=[0, 1, 0], intensity=3, shadows=True)
        result = pixel.sample(
            self.s, dict(point=[2, 1], caustics=region, sun=sun, changes=self.changes, compare=True)
        ).render()
        (a, _), (b, _) = self.calls
        self.assertEqual(a["previews"], b["previews"])
        self.assertEqual(a["environment"], dict(**sun, caustics=False))
        self.assertEqual(b["environment"], dict(**sun, caustics=region))
        self.assertFalse(result["before"]["caustics"])
        self.assertEqual(result["before"]["changes"], result["changes"])
        for extra in (dict(sun=sun), dict(caustics=True), dict(caustics=region, sun={"unmounted": 42})):
            with self.assertRaises(Problem):
                pixel.sample(self.s, dict(point=[2, 1], **extra))
        self.assertEqual(len(self.calls), 2)

    def test_reject_resume_between_draws(self):
        def changed(*args, **kwargs):
            result = self.draw(*args, **kwargs)
            if len(self.calls) == 2:
                result["session"]["ticks"] += 1
            return result

        self.s.native.observe_pixels = changed
        with self.assertRaises(Problem) as error:
            pixel.sample(self.s, dict(point=[2, 1], changes=self.changes, compare=True))
        self.assertEqual(error.exception.code, "stale_frame")
        self.assertFalse(self.s.doc.diff())

    def test_search_requires_a_live_region_and_one_point(self):
        base = dict(point=[5, 5], caustics=dict(at=[0, 0, 0], radius=1), searchSun={})
        for extra in (
            dict(searchSun=True),
            dict(searchSun=dict(degrees=True)),
            dict(searchSun=dict(degrees=0)),
            dict(searchSun=dict(degrees=21)),
            dict(searchSun=dict(count=100)),
            dict(caustics=False),
            dict(caustics=dict(at=[0, 0, 0], radius=2, blend=0)),
        ):
            with self.subTest(extra=extra), self.assertRaises(Problem):
                pixel.sample(self.s, {**base, **extra})
        with self.assertRaises(Problem):
            pixel.sample(self.s, dict(pixels=[[5, 5]], caustics=base["caustics"], searchSun={}))
        self.assertFalse(self.calls)
        with self.assertRaises(Problem) as error:
            pixel.sample(self.s, base)
        self.assertEqual(error.exception.code, "no_caustics")
        self.assertEqual(len(self.calls), 1)
