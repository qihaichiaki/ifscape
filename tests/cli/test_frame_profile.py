"""Rendering profiles keep absent phases, unsupported timers and frame budgets explicit."""

from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import tempfile
import unittest

from apps.cli.app import main
from toolchain.inspection.frame_profile import analyze, viewer
from toolchain.projects.project import Problem, scratch_dir


def report():
    return {
        "project": "pilot",
        "ok": True,
        "platform": "windows",
        "benchmark": {"frames": 2, "warmup": 0, "p95Ms": 4.0},
        "frameProfile": {
            "schema": "ifscape.frame-profile/1",
            "timestampBits": 32,
            "rows": [
                {
                    "scene": "scenes/room.json",
                    "generation": 1,
                    "frame": 8,
                    "drawCalls": 5,
                    "elapsedMs": 2.0,
                    "updateMs": 0.1,
                    "waitMs": 0.9,
                    "readbackMs": 0.1,
                    "phases": {"canvas": [0.5, 0.2], "shadows": [0.1, 0.75]},
                },
                {
                    "scene": "scenes/other.json",
                    "generation": 2,
                    "frame": 1,
                    "drawCalls": 1,
                    "elapsedMs": 4.0,
                    "updateMs": 0.3,
                    "waitMs": 1.0,
                    "readbackMs": 0.1,
                    "phases": {"canvas": [1, None]},
                },
            ],
        },
        "final": {"state": {"secret": "player text not for the viewer"}},
    }


class ProfileTests(unittest.TestCase):
    def test_timing_subset_and_exceeded_budget(self):
        data = report()
        analyze(data, 3.5)
        self.assertFalse(data["ok"])
        self.assertEqual(data["benchmark"]["budget"]["overFrames"], 1)
        cost = data["benchmark"]["breakdown"]
        self.assertEqual(cost["gpu"]["meanMs"], 0.95)
        self.assertEqual(cost["cpuSubmit"]["meanMs"], 0.8)
        self.assertEqual(cost["validGpuFrames"], 1)
        self.assertEqual(cost["worst"]["frame"], 1)
        self.assertEqual(cost["worst"]["sample"], 2)
        self.assertEqual(cost["phases"][0]["name"], "shadows")
        self.assertEqual(cost["phases"][0]["frames"], 1)
        self.assertEqual(cost["phases"][0]["cpu"]["meanMs"], 0.1)

    def test_cpu_only_and_output_safety(self):
        data = report()
        data["frameProfile"]["rows"][0].update(scene="</script><script>bad", phases={"canvas": [1.0, None]})
        analyze(data, 4)
        self.assertTrue(data["ok"])
        self.assertIsNone(data["benchmark"]["breakdown"]["gpu"])
        with tempfile.TemporaryDirectory(dir=scratch_dir()) as folder:
            view = Path(folder) / "时序.html"
            viewer(view, data)
            html = view.read_text("utf8")
            self.assertNotIn("</script><script>bad", html)
            self.assertNotIn(data["final"]["state"]["secret"], html)
            self.assertNotIn("@REPORT@", html)
            with self.assertRaises(Problem):
                viewer(view, data)

    def test_memory_peak_growth_and_budget_are_independent(self):
        data = report()
        rows = data["frameProfile"]["rows"]
        rows[0]["memory"] = dict(
            defaultBytes=100,
            peakBytes=510,
            buffers=40,
            textures=30,
            targets=20,
            acceleration=10,
            upload=20,
            readback=10,
            localBudget=300,
            localUsage=340,
        )
        rows[1]["memory"] = dict(
            rows[0]["memory"], defaultBytes=190, buffers=30, targets=120, localUsage=460, localBudget=540
        )
        analyze(data)
        result = data["benchmark"]["breakdown"]["memory"]
        self.assertEqual(result["peak"]["sample"], 2)
        self.assertEqual(result["devicePeakBytes"], 510)
        self.assertEqual(result["changeBytes"], 90)
        self.assertEqual(result["growth"]["parts"]["targets"], 100)
        self.assertEqual(result["growth"]["parts"]["buffers"], -10)
        self.assertEqual(result["pressure"]["sample"], 1)
        self.assertEqual(result["pressure"]["overBudgetFrames"], 1)
        rows.pop(1)
        data["benchmark"]["frames"] = 1
        analyze(data)
        self.assertNotIn("growth", data["benchmark"]["breakdown"]["memory"])

    def test_usage_errors_precede_build(self):
        for flags in [
            ["--headless", "--profile"],
            ["--platform", "web", "--profile"],
            ["--budget-ms", "nan"],
            ["--budget-ms", "-1"],
            ["--timeline", "bad.txt"],
            ["--profile", "--frames", "12001"],
        ]:
            output = io.StringIO()
            with redirect_stdout(output):
                rc = main(["benchmark", "templates/basic3d", "--json", *flags])
            self.assertEqual(rc, 2, output.getvalue())
            self.assertEqual(json.loads(output.getvalue())["error"]["code"], "usage")

    def test_malformed_and_incomplete_samples(self):
        data = report()
        data["frameProfile"]["rows"].pop()
        with self.assertRaises(Problem):
            analyze(data)
        with self.assertRaises(Problem):
            analyze({})
