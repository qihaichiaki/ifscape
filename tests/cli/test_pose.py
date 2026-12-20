"""Measure solved pose intervals, carrier coordinates and animation events."""

import unittest
from argparse import Namespace

from toolchain.inspection.pose import brief, summarize
from toolchain.inspection.replay import diagnostics, validate_replay
from toolchain.projects.project import Problem


def row(tick, x=0, gap=0, floor="lift", generation=1, **pose):
    point = {"floor": floor, "gap": gap, "anchor": [x, 0, 0], "world": [x + tick, gap, 0]}
    return {
        "tick": tick,
        "frame": tick,
        "generation": generation,
        "pose": {
            "model": "hero.glb",
            "joints": {"hand": {"local": [x, 0, 0]}},
            "probes": {"boot": {"heel": point}},
            **pose,
        },
    }


def summary(*rows, every=1):
    return summarize({"pose": {"entity": "a"}, "rows": rows, "every": every, "truncated": False})


EVENT = {"tag": "boot", "name": "step", "fraction": 0.25, "phase": 0.58}


class PoseTraceTests(unittest.TestCase):
    def test_replay_options(self):
        spec = {"entity": "actor", "probes": {"boot": {"tip": {"node": "#3", "offset": [0, 0.02, -0.12]}}}}
        for valid in (spec, {"entity": "a", "joints": [], "probes": {}}, {"entity": "a", "mask": 65535}):
            validate_replay(None, {"steps": [], "trace": {"pose": valid}}, "source")
        for bad in (
            [],
            {},
            {"entity": ""},
            {"entity": "a\0"},
            {"entity": "龙" * 86},
            {**spec, "mask": True},
            {**spec, "mask": 65536},
            {**spec, "extra": False},
            {**spec, "joints": ["hip", "hip"]},
            {**spec, "joints": ["a"] * 33},
            {**spec, "probes": {"boot": {"tip": {"node": "#2", "offset": [0, 1]}}}},
            {**spec, "probes": {"boot": {str(n): {"node": "a"} for n in range(17)}}},
        ):
            with self.subTest(bad=bad), self.assertRaises(Problem):
                validate_replay(None, {"steps": [], "trace": {"pose": bad}}, "source")
        args = Namespace(pose="hero", joint=["hip"], trace=["/frame"], trace_start=2)
        self.assertEqual(
            diagnostics(args, {})["trace"],
            {"paths": ["/frame"], "pose": {"entity": "hero", "joints": ["hip"]}, "start": 2},
        )
        with self.assertRaises(Problem):
            diagnostics(Namespace(joint=["hip"]), {})

    def test_event_fraction_and_transition_motion(self):
        rows = [
            row(1, 0, 0.04),
            row(2, 0.01, 0, events=[EVENT], phase=0.7, transition={"rule": "start"}),
            row(3, 0.04, -0.01, evaluated=True, fading="start", fadeWeight=0.5),
            row(4, 0.16, 0),
        ]
        data = summary(*rows)
        self.assertEqual(data["contacts"]["boot"]["slide"]["count"], 2)
        self.assertEqual(data["contacts"]["boot"]["lowest"]["gap"], -0.01)
        self.assertEqual(data["markers"][0]["gap"], 0.03)
        self.assertEqual(data["markers"][0]["phase"], 0.7)
        self.assertEqual(data["markers"][0]["eventPhase"], 0.58)
        self.assertEqual(data["markerNear"], 1)
        self.assertEqual(data["transitions"][0]["peakChange"], {"node": "hand", "tick": 3, "metres": 0.02})
        self.assertEqual(data["peakChange"]["metres"], 0.09)
        self.assertEqual(data["peakTravel"]["tick"], 4)
        self.assertNotIn("joints", brief(data))

    def test_marker_keeps_current_contact_separate_from_interpolated_gap(self):
        contact = {"id": "lift", "probe": "heel", "gap": 0.002, "point": [1, 0, 3], "surface": "rock"}
        observed = row(2, gap=0.002, events=[{**EVENT, "contact": contact}])
        marker = summary(row(1, gap=0.04), observed)["markers"][0]
        self.assertEqual(marker["gap"], 0.0305)
        self.assertEqual(marker["contact"], contact)
        # No corresponding prior sample is required for an instantaneous ray.
        lone = summary(observed)["markers"][0]
        self.assertNotIn("gap", lone)
        self.assertEqual(lone["contact"], contact)

    def test_no_comparisons_across_generations_missing_entities_pauses_or_models(self):
        rows = [
            row(1),
            row(2, generation=2),
            {"pose": {"missing": "entity"}},
            row(4),
            row(5, model="a.glb"),
            row(7),
            {**row(8), "frame": 7},
        ]
        data = summary(*rows)
        self.assertEqual(data["coverage"], "partial")
        self.assertEqual(data["observed"], 6)
        self.assertIsNone(data["peakTravel"])
        self.assertIsNone(data["contacts"]["boot"]["slide"]["peak"])
        self.assertIsNone(data["contacts"]["boot"]["slide"]["mean"])
        self.assertEqual(data["contacts"]["boot"]["slide"]["byPoint"], {})
        self.assertEqual(summary()["coverage"], "noSamples")
        self.assertEqual(summary({"pose": {"missing": "model"}})["coverage"], "neverFound")

    def test_sparse_samples_and_carrier_changes(self):
        rows = [row(1), row(3, events=[EVENT]), row(5, floor="deck")]
        data = summary(*rows, every=2)
        self.assertEqual(data["contacts"]["boot"]["slide"]["count"], 1)
        self.assertEqual(data["contacts"]["boot"]["slide"]["peak"]["metres"], 0)
        self.assertNotIn("gap", data["markers"][0])
        self.assertNotIn("gap", summary(row(1), row(2, floor="other", events=[EVENT]))["markers"][0])

    def test_shoe_does_not_jump_when_lowest_point_changes(self):
        a, b = row(1, 0, 0.01), row(2, 0, 0.02)
        for sample, gap in ((a, 0.02), (b, 0.01)):
            sample["pose"]["probes"]["boot"]["toe"] = {"floor": "lift", "gap": gap, "anchor": [0.25, 0, 0]}
        self.assertEqual(summary(a, b)["contacts"]["boot"]["slide"]["peak"]["metres"], 0)

    def test_slide_by_point_splits_support_without_counting_an_interval_twice(self):
        rows = [row(1), row(2, 0.001), row(3, 0.004, 0.003), row(4, 0.008, 0.004), row(5, floor="dock")]
        for sample, x, y in zip(rows, (0.25, 0.36, 0.38, 0.41, 1.0), (0.02, 0.005, 0.0, 0.001, 0.0)):
            points = sample["pose"]["probes"]["boot"]
            points["ball"] = {"floor": points["heel"]["floor"], "gap": y, "anchor": [x, 0, 0]}
            points["tip"] = {"floor": "lift", "gap": 0.06, "anchor": [x, 0, 0]}
        slide = summary(*rows)["contacts"]["boot"]["slide"]
        self.assertEqual(slide["count"], 3)
        self.assertEqual(slide["total"], 0.034)
        self.assertEqual(slide["mean"], 0.011333)
        self.assertEqual(set(slide["byPoint"]), {"heel", "ball"})
        heel = slide["byPoint"]["heel"]
        self.assertEqual((heel["count"], heel["mean"], heel["p95"]), (2, 0.002, 0.003))
        self.assertEqual(heel["peak"]["tick"], 3)
        self.assertEqual(heel["peak"]["gap"], 0.003)
        self.assertEqual(slide["byPoint"]["ball"]["total"], 0.03)
        self.assertEqual(slide["byPoint"]["ball"]["peak"]["floor"], "lift")


if __name__ == "__main__":
    unittest.main()
