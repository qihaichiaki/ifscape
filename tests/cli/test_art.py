"""Round trips on project assets; all output stays in per-test directories."""
from pathlib import Path
import json
import sys
import tempfile
import unittest

from tools.cli import art
from tools.cli.project import ROOT, Problem, Project, build, read_object, scratch_dir, write_json
sys.path.insert(0, str(ROOT / ".tools/python"))
from PIL import Image


class ImportTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="art-", dir=scratch_dir())
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)
        self.assets = self.directory / "assets"
        self.assets.mkdir()
        self.icons = ROOT / "games/tide/assets/ui"
        self.models = ROOT / "games/vale/assets/models"

    def test_rig_info(self):
        courier = art.describe(self.models / "courier.glb")
        self.assertIn("glide", courier["animations"])
        self.assertGreater(courier["joints"][0], 2)
        self.assertGreater(courier["triangles"], 1000)

    def test_model_round_trip(self):
        source = self.models / "tower_maple.glb"
        before = art.describe(source)
        for embedded in (True, False):
            folder = self.assets / ("图集 " + str(embedded))
            info = art.unpack(source, folder, embedded)
            for key in ("triangles", "images", "materials", "animations", "primitives"):
                self.assertEqual(before[key], info[key])
            data = read_object(Path(info["file"]))
            self.assertEqual(data["images"][0]["uri"].startswith("data:"), embedded)
            if not embedded:
                self.assertTrue((folder / data["images"][0]["uri"]).exists())
                with self.assertRaises(Problem):
                    art.unpack(source, folder, False)

    def test_invalid_model(self):
        path = self.assets / "broken.gltf"
        for fields in ({"materials": None}, {"accessors": [{"count": -1}]},
                       {"meshes": [{"primitives": [{"attributes": {"POSITION": 23}}]}]}):
            write_json(path, {"asset": {"version": "2.0"}, **fields})
            with self.assertRaises(Problem):
                art.describe(path)

    def test_row_major_sprite_metadata(self):
        files = [self.icons / (name + ".png") for name in ("heart", "gem", "dash")]
        out = self.assets / "icons.png"
        info = art.atlas(files, out, 2, 8)
        self.assertEqual(json.loads(Path(info["metadata"]).read_bytes()), info["sprite"])
        self.assertEqual(info["sprite"]["texture"], "assets/icons.png")
        self.assertEqual(info["sprite"]["frames"], 3)
        with Image.open(out) as image, Image.open(files[2]) as source:
            w, h = source.size
            self.assertEqual(image.size, (2 * w, 2 * h))
            self.assertEqual(image.crop((0, h, w, 2 * h)).tobytes(), source.convert("RGBA").tobytes())
            self.assertIsNone(image.crop((w, h, w * 2, h * 2)).getbbox())
        with self.assertRaises(Problem):
            art.atlas(files, out, 2, 8)

    def test_unequal_frames(self):
        out = self.assets / "wrong.png"
        with self.assertRaises(Problem):
            art.atlas([self.icons / "heart.png", self.icons / "button.png"], out, 1, 0)
        self.assertFalse(out.exists())

    def test_in_progress_or_failed_build_cannot_be_reused(self):
        project = Project.load("vale")
        target = self.directory / "build"
        write_json(target / ".ifscape-source.json", {"project": str(project.path),
                                                     "platform": "web", "id": project.id})
        (target / ".ifscape-incomplete").touch()
        with self.assertRaises(Problem) as caught:
            build(project, "web", target, clean=False, no_build=True, quiet=True)
        self.assertEqual(caught.exception.code, "incomplete_build")


if __name__ == "__main__":
    unittest.main()
