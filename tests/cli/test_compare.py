"""Check bounded differences, named replay snapshots, and real PNG inputs."""
from __future__ import annotations

from pathlib import Path
import sys
import tempfile
import unittest

from tests.support.cli import cli
from toolchain.paths import TOOLS
from toolchain.inspection.compare import differences
from toolchain.projects.project import ROOT, scratch_dir, write_json
sys.path.insert(0, str(TOOLS / "python"))


class CompareTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="ifscape-compare-", dir=scratch_dir())
        self.addCleanup(temp.cleanup)
        self.a = Path(temp.name) / "初始.json"
        self.b = Path(temp.name) / "修改.json"
        self.payload = {"state": {"x": 3.5}, "frame": 1, "entities": {}, "scene": "demo"}
        self.snapshot = {"name": "landing", "state": {**self.payload, "frame": 9}}
        write_json(self.a, {"ok": True, "final": self.payload, "snapshots": [self.snapshot]})

    def compare(self, *args, code=0):
        return cli("compare", self.a, self.b, *args, cwd=self.a.parent, expected=code, timeout=20)

    def test_named_checkpoint_and_volatile_fields(self):
        altered = {**self.payload, "frame": 30, "performance": {"fps": 60}}
        write_json(self.b, {"ok": True, "snapshots": [self.snapshot], "final": altered})
        diff = self.compare(code=1)
        self.assertEqual(diff["differences"], [{"path": "/frame", "change": "value", "before": 1, "after": 30}])
        self.assertEqual(diff["maxAbsoluteDelta"], 29)
        self.assertEqual(self.compare("--snapshot", "landing")["changed"], 0)
        self.assertEqual(self.compare("--select", "/state")["compared"], 1)
        self.assertEqual(self.compare("--snapshot", "lost", code=1)["error"]["code"], "bad_snapshot")

    def test_numeric_tolerance_and_usage(self):
        write_json(self.b, {**self.payload, "state": {"x": 3.50001}})
        self.assertEqual(self.compare(code=1)["maxPath"], "/state/x")
        self.assertTrue(self.compare("--tolerance", "0.0001")["ok"])
        self.assertEqual(self.compare("--tolerance", "nan", code=2)["error"]["code"], "usage")
        self.assertEqual(self.compare("--select", "/wrong", code=1)["error"]["code"], "missing_field")

    def test_observed_devices_do_not_change_the_simulation_comparison(self):
        for path, backend, renderer in ((self.a, "OpenGL", "gl43"), (self.b, "Direct3D 12", "d3d12")):
            state = {**self.payload, "resources": {"gpu": {"device": {"backend": backend, "path": renderer}}}}
            write_json(path, {"ok": True, "final": state})
        result = self.compare()
        self.assertEqual(result["changed"], 0)
        self.assertEqual(result["devices"]["before"]["path"], "gl43")
        self.assertEqual(result["devices"]["after"]["path"], "d3d12")
        self.assertEqual(self.compare("--select", "/resources/gpu/device/path", code=1)["changed"], 1)

    def test_simulation_keeps_game_data_and_diagnostics(self):
        a = {**self.payload, "generation": 1, "version": "old", "state": {"generation": 1}}
        b = {**a, "generation": 2, "version": "next"}
        write_json(self.a, {"final": a, "snapshots": [{"name": "begin", "state": a}]})
        write_json(self.b, {"final": b, "snapshots": [{"name": "begin", "state": b}]})
        self.assertEqual(self.compare(code=1)["changed"], 2)
        self.assertEqual(self.compare("--simulation")["changed"], 0)
        self.assertEqual(self.compare("--simulation", "--snapshot", "begin")["changed"], 0)
        for flags in (["--raw"], ["--select", "/frame"]):
            self.assertEqual(self.compare("--simulation", *flags, code=2)["error"]["code"], "usage")
        write_json(self.b, {**b, "state": {"generation": 2}, "warnings": ["check"]})
        delta = self.compare("--simulation", code=1)
        self.assertEqual([d["path"] for d in delta["differences"]], ["/state/generation", "/warnings"])

    def test_escaping_type_identity_and_limit(self):
        a = {"a~/": [True, "blue", 4, None], "lost": 5}
        b = {"a~/": [1, "blue"], "new": [50] * 2000}
        diff = differences(a, b, 0, 3)
        self.assertTrue(diff["truncated"])
        self.assertEqual(diff["changed"], 5)
        self.assertEqual(diff["differences"][0]["path"], "/a~0~1/0")
        self.assertEqual(diff["differences"][2]["change"], "removed")
        self.assertEqual(differences(a, b, 0, 8)["differences"][-1]["after"], {"type": "array", "size": 2000})
        self.assertEqual(differences(a, b, 0, 10, ["/a~0~1", "/a~0~1/0"])["changed"], 3)

    def test_failed_report_does_not_pass(self):
        write_json(self.b, {"ok": False, "final": self.payload})
        self.assertEqual(self.compare(code=1)["error"]["code"], "failed_report")
        self.assertEqual(self.compare("--raw", "--select", "/ok", code=1)["changed"], 1)

    def test_png_dimensions_and_real_changes(self):
        source = ROOT / "tests/fixtures/media/ui"
        files = list(sorted(source.glob("*.png")))
        from PIL import Image

        def size(path):
            with Image.open(path) as im:
                return im.size

        shapes = {p: size(p) for p in files}
        self.a = self.b = next(p for p in files if list(shapes.values()).count(shapes[p]) > 1)
        self.assertIsNone(self.compare()["bounds"])
        self.assertEqual(self.compare("--simulation", code=2)["error"]["code"], "usage")
        self.b = next(p for p in files if p != self.a and shapes[p] == shapes[self.a])
        self.assertGreater(self.compare(code=1)["changedPixels"], 0)
        self.assertTrue(self.compare("--mean-rgb", "255")["ok"])
        self.b = next(p for p in files if shapes[p] != shapes[self.a])
        self.assertEqual(self.compare(code=1)["error"]["code"], "dimensions")


if __name__ == "__main__":
    unittest.main()
