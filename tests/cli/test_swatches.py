"""Isolated material staging and numeric comparison, without a GPU or project build."""

import argparse
from io import BytesIO
from pathlib import Path
import tempfile
import unittest

from tests.cli.test_prefabs import pier
from toolchain.assets import swatches
from toolchain.inspection import swatch
from toolchain.projects.project import Problem, scratch_dir, write_json


class MaterialSheet(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="glaze-", dir=scratch_dir())
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "烧瓷"
        self.project = pier(self.root)
        self.script = self.root / "assets/scripts/main.lua"
        self.script.write_text('error("must not run")', encoding="utf8")
        self.name = "assets/颜色.material.json"
        self.slot = {"color": "#aaccbb", "albedo": "assets/中.png", "clearcoat": 0.4}
        write_json(self.root / self.name, self.slot)
        (self.root / "assets/中.png").write_bytes(b"fixture")

    def samples(self, vary=None, materials=None):
        return swatches._samples(argparse.Namespace(materials=materials, vary=vary), self.project)

    def test_optical_target_is_bound_only_to_transmitting_cells(self):
        from toolchain.paths import TOOLS
        import sys

        sys.path.insert(0, str(TOOLS / "python"))
        try:
            from toolchain.inspection.bake_swatches import optical_target
        finally:
            sys.path.pop(0)

        slots = [{}, dict(refraction=0), dict(refraction=-1), dict(transmission=1), dict(refraction=0.5)]
        frame = swatch.sheet(slots, columns=3, rows=2, angle=42)
        self.assertTrue(frame["isolated"])
        rows = frame["additions"]
        self.assertEqual(len(rows), 6)
        self.assertEqual(rows[5]["position"], rows[4]["position"])
        self.assertNotIn("rotation", rows[5])
        self.assertEqual(swatch.assets()[rows[5]["mesh"]["model"]], optical_target())
        full = swatch.sheet([dict(refraction=1)] * 64, columns=8, rows=8)["additions"]
        self.assertEqual(len({item["id"] for item in full}), 128)
        self.assertEqual([row["position"] for row in full[:64]], [row["position"] for row in full[64:]])

    def test_only_declared_media_use_private_content_paths(self):
        samples = self.samples(["roughness", "0.2", "0.4"])
        self.assertEqual([s["name"] for s in samples], [self.name] * 2)
        self.assertEqual([s["override"]["roughness"] for s in samples], [0.2, 0.4])
        slots, media, images = swatches._media(self.project, samples)
        self.assertEqual(set(images), {"assets/中.png"})
        self.assertEqual(set(media) - set(swatch.assets()), {slots[0]["albedo"]})
        self.assertEqual(slots[1]["albedo"], slots[0]["albedo"])
        self.assertTrue(slots[0]["albedo"].startswith("assets/samples/"))
        self.assertEqual(media[slots[0]["albedo"]], b"fixture")
        self.assertEqual(samples[0]["settings"]["albedo"], "assets/中.png")
        self.assertEqual(swatch.sheet(slots, rows=2)["additions"][1]["mesh"]["materials"]["surface"], slots[1])
        self.assertNotIn(b"must not run", b"".join(media.values()))

    def test_reject_noncanonical_and_nonscalar_inputs(self):
        for field in (
            ["ior", "0"],
            ["albedo", "0"],
            ["pin", "1"],
            ["clearcoat", "NaN"],
            ["xyz", "2"],
            ["sway"],
            ["sway"] + ["1"] * 65,
        ):
            with self.subTest(field=field), self.assertRaises(Problem):
                self.samples(field)
        for path in [
            "assets/../outside.png",
            "scripts/main.lua",
            "assets/.file.png",
            "assets/x:y.png",
            "assets/f.png/",
        ]:
            write_json(self.root / self.name, dict(self.slot, albedo=path))
            with self.subTest(path=path), self.assertRaises(Problem):
                self.samples()
        with self.assertRaises(Problem):
            self.samples(materials=["assets/../x.material.json"])

    def test_each_sweep_starts_a_new_reference_across_rows(self):
        from toolchain.paths import TOOLS
        import sys

        sys.path.insert(0, str(TOOLS / "python"))
        try:
            from PIL import Image
        finally:
            sys.path.pop(0)
        frame = BytesIO()
        png = Image.new("RGB", (3, 2))
        png.putdata([(254, 1, 1), (252, 1, 1), (1, 1, 1), (1, 4, 1), (0, 0, 0), (0, 0, 0)])
        png.save(frame, "PNG")
        diff = swatches._differences({"tile": frame.getvalue()}, 4, 1, 3, 2)
        self.assertEqual([row["reference"] for row in diff], [1, 1, 3, 3])
        self.assertEqual(diff[1]["tile"], dict(mean=0.66667, peak=2, changed=0))
        self.assertEqual(diff[3]["tile"], dict(mean=1.0, peak=3, changed=1))
