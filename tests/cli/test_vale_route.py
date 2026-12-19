"""Clock, failure and pixel checks without launching a game or touching the desktop."""
from copy import deepcopy
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from toolchain.paths import TOOLS
from toolchain.projects.project import scratch_dir
from tests.e2e.vale_evidence import check_vale, check_vale_timing

with patch.object(sys, "path", [str(TOOLS / "python"), *sys.path]):
    import numpy as np
    from PIL import Image
    from tests.e2e import vale_route as vale
    from tests.e2e.retail import observe


def frame(stage):
    data = np.zeros((720, 1280, 3), dtype=np.uint8)

    def square(x, y, r, color):
        data[y-r:y+r+1, x-r:x+r+1] = color

    if stage == "won":
        square(124, 146, 14, (255, 207, 113))
    elif stage == "gate":
        for x, color in zip((455, 640, 825), vale.ACCENTS):
            square(x, 425, 12, color)
        for x, index in zip((455, 606, 757), (2, 0, 1)):
            square(x, 308, 6, vale.ACCENTS[index])
    elif stage != "blank":
        lights = {"tide": (3,), "maple": (1, 3), "snow": (1, 2, 3)}[stage]
        for note, x in enumerate((55, 140, 225), 1):
            if note in lights:
                square(x, 91, 2, (138, 255, 224))
            else:
                square(x, 91, 6, vale.ACCENTS[note-1])
    return data


class Simulated:
    id = "vale"

    def __init__(self):
        self.record = {"captures": {}}
        self.clock = 0.
        self.keys = []
        self.frames = []
        self.fake = {}

    def wait(self, duration):
        self.clock += duration

    def key(self, name, down):
        self.keys.append((name, down))

    def image(self):
        self.wait(.12)
        return Image.new("RGB", (16, 16))

    def capture(self, player, out, name):
        self.frames.append(name)
        self.record["captures"][name+".png"] = "a"*64
        self.wait(.19)
        return frame(self.fake.get(name, name))


class ValeRoute(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="vale-clock-", dir=scratch_dir())
        self.addCleanup(folder.cleanup)
        self.player = Simulated()
        self.trial = vale.Trial(self.player, Path(folder.name), self.player.capture, False)
        clock = patch.object(vale.time, "perf_counter", side_effect=lambda: self.player.clock)
        clock.start()
        self.addCleanup(clock.stop)

    def test_capture_time_excluded_and_evidence_bound_to_stages(self):
        self.trial.play(vale.route())
        self.trial.victory(frame("won"))
        seen = self.player.record
        events = seen["events"]
        self.assertEqual(len(events), 28)
        self.assertGreater(events[-1]["captureMs"], 1000)
        for event in events:
            self.assertAlmostEqual(event["actualMs"]-event["captureMs"], event["tick"]*1000/60, places=2)
        seen.update(reference={"phase": "won", "sha256": "b"*64}, referenceStages={},
                    saved={"journey": {"muted": True, "best": 27}},
                    afterToggle={"journey": {"muted": False, "best": 27}})
        seen["captures"]["victory.png"] = "a"*64
        for stage in (*vale.STAGES, "won"):
            file = "reference.png" if stage == "won" else "reference-"+stage+".png"
            seen["referenceStages"][stage] = {**vale.measure(frame(stage)), "file": file, "sha256": "b"*64}
        check_vale(seen, "web", None)
        for field in ("stages", "referenceStages"):
            altered = deepcopy(seen)
            altered[field]["gate"]["order"] = [1, 2, 3]
            with self.assertRaisesRegex(ValueError, "echo order"):
                check_vale(altered, "web", None)
        with self.assertRaisesRegex(ValueError, "release observations"):
            check_vale({**seen, "coverage": "inputAndSaveOnly"}, "web", None)

    def test_late_frame_never_replaces_a_missed_bell(self):
        self.player.fake.update(tide="maple", **{"failure-after": "tide"})
        with self.assertRaisesRegex(AssertionError, "route failure at tide") as caught:
            self.trial.play(vale.route())
        self.trial.failed(caught.exception)
        self.assertEqual(self.player.frames, ["tide", "failure-after"])
        self.assertEqual(self.player.keys.count(("E", True)), 1)
        self.assertEqual(self.player.record["afterFailure"]["lights"], [3])
        self.assertIn("failure-before.png", self.player.record["captures"])
        self.assertEqual(self.player.record["failure"]["kind"], "route")

    def test_unrecognized_screen_and_save_failures_are_distinct(self):
        self.player.fake.update(tide="blank", **{"failure-after": "blank"})
        with self.assertRaisesRegex(AssertionError, "image failure at tide"):
            self.trial.play(vale.route())
        self.assertEqual(self.player.record["checking"]["kind"], "image")
        self.trial.visual = False
        self.player.read = lambda: {}
        with self.assertRaisesRegex(AssertionError, "not saved"):
            observe(self.player, vale.route(), self.trial.out, self.trial)
        self.assertEqual(self.player.record["checking"]["kind"], "save")

    def test_offsets_only_change_last_held_segment(self):
        baseline = []
        for key in "WDADWS":
            baseline.extend(
                [
                    {"op": "key", "key": key, "down": True},
                    {"op": "advance", "frames": 4},
                    {"op": "advance", "frames": 40},
                    {"op": "key", "key": key, "down": False},
                ]
            )
        original = deepcopy(baseline)
        normal = vale.perturbed(baseline, [0]*6)
        shifted = vale.perturbed(baseline, [1, 0, 0, 0, 0, 0])
        changed = [(a, b) for a, b in zip(normal, shifted, strict=True) if a != b]
        self.assertEqual(changed, [({"op": "step", "frames": 40}, {"op": "step", "frames": 41})])
        self.assertEqual(original, baseline)

    def test_timing_requires_distinct_samples_and_the_test_host(self):
        offsets = [[d, 0, 0, 0, 0, 0] for d in range(-9, 10)]
        offsets.extend([[1, i, 1, j, 0, 0] for i in (-1, 1) for j in (-1, 1)])
        rows = [{"offsets": o, "phase": "won", "order": [3, 1, 2], "rescues": 0} for o in offsets]
        sample = {"host": "test", "baselineSha256": "original", "hostSha256": "automation", "runs": 23,
                  "fixed": {"cases": deepcopy(rows), "won": 23}, "live": {"cases": rows, "won": 23}}
        check_vale_timing(sample, "original", "automation")
        with self.assertRaises(ValueError):
            check_vale_timing(sample, "original", "release")
        rows[0]["offsets"] = rows[1]["offsets"]
        with self.assertRaises(ValueError):
            check_vale_timing(sample, "original", "automation")

    def test_failed_frame_acquisition_does_not_request_another_screen_read(self):
        self.trial.mark("gate", "image")
        self.trial.failed(AssertionError("Not in foreground"))
        self.assertEqual(self.player.frames, [])
        self.assertEqual(self.player.record["failure"]["stage"], "gate")
        self.assertIn("unavailable", self.player.record["afterFailure"])
