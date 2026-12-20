"""Color volume import, domain validation and project references."""

from argparse import Namespace
from pathlib import Path
import struct
import tempfile
import unittest

from toolchain.assets import look
from toolchain.projects.project import Project, Problem, scratch_dir, write_json
from toolchain.projects.validate import validate


class Look(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=scratch_dir())
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.source = self.root / "sample.cube"
        self.out = self.root / "assets/color/soft.look"
        self.rows = [f"{r} {g} {b}" for b in (0, 1) for g in (0, 1) for r in (0, 1)]
        self.text = "LUT_3D_SIZE 2\n" + "\n".join(self.rows)
        self.args = Namespace(file=self.source, out=self.out, space="srgb")

    def send(self, text):
        self.source.write_text(text, encoding="utf-8-sig")
        return look.dispatch(self.args)

    def test_order_domain_and_owned_output(self):
        self.args.space = "linear"
        doc = self.send('# channels\nTITLE "春天"\nDOMAIN_MIN -1 .0 -0.5\nDOMAIN_MAX 1 4e0 2 # input\n' + self.text)
        self.assertEqual(
            (doc["edge"], doc["space"], doc["minimum"], doc["maximum"]), (2, "linear", [-1, 0, -0.5], [1, 4, 2])
        )
        data = self.out.read_bytes()
        self.assertEqual(len(data), 40 + 8 * 8)
        self.assertEqual(struct.unpack_from("<4e", data, 48), (1, 0, 0, 1))
        self.assertEqual(struct.unpack_from("<4e", data, 72), (0, 0, 1, 1))
        with self.assertRaises(Problem):
            self.send("not a new file")
        self.assertEqual(self.out.read_bytes(), data)

    def test_reject_bad_or_combined_tables(self):
        for source in (
            "",
            self.text[:-1],
            self.text + "\n0 0 0",
            "LUT_1D_SIZE 2\n" + self.text,
            "LUT_3D_SIZE 2\n" + self.text,
            "DOMAIN_MAX 1 0 1\n" + self.text,
            "DOMAIN_MIN 1 1 1\nDOMAIN_MAX 1.00000000001 2 2\n" + self.text,
            "LUT_3D_SIZE 66\n",
            self.text.replace("1 0 1", "nan 0 1"),
            self.text.replace("0 1 0", "1e1000 1 0"),
            self.text.replace("0 1 0", "0 1 0 extra"),
            self.text + "\nTITLE late",
        ):
            with self.subTest(source=source):
                with self.assertRaises(Problem):
                    self.send(source)
                self.assertFalse(self.out.exists())

    def test_binary_damage(self):
        self.send(self.text)
        raw = self.out.read_bytes()
        for damaged in (raw[:-1], raw + b"\0", raw[:9], raw[:-2] + b"\0\xfc", raw[:8] + b"\0\0\0\0" + raw[12:]):
            self.out.write_bytes(damaged)
            with self.assertRaises(ValueError):
                look.inspect_look(self.out)

    def test_scene_fields(self):
        self.send(self.text)
        write_json(
            self.root / "game.json",
            dict(
                id="colors",
                title="Test",
                width=480,
                height=240,
                script="assets/scripts/game.lua",
                scene="scenes/main.json",
            ),
        )
        (self.root / "assets/scripts").mkdir()
        (self.root / "assets/scripts/game.lua").write_text("return {}", encoding="utf-8")
        scene = self.root / "scenes/main.json"
        write_json(
            scene,
            dict(
                name="chart",
                entities=[],
                environment=dict(
                    warmth=1,
                    tint=-1,
                    contrast=0.25,
                    filmic=True,
                    look="assets/color/soft.look",
                    lookStrength=0,
                    renderScale=0.5,
                ),
            ),
        )
        project = Project.load(str(self.root))
        before = validate(project)
        self.assertTrue(before["ok"], before["issues"])
        write_json(
            scene,
            dict(
                name="chart",
                entities=[],
                environment=dict(
                    warmth=1.1,
                    tint=-2,
                    contrast=0,
                    filmic=1,
                    look="assets/color/soft.cube",
                    lookStrength=-1,
                    renderScale=0.49,
                ),
            ),
        )
        paths = {i["path"] for i in validate(project)["issues"]}
        for key in ("warmth", "tint", "contrast", "filmic", "look", "lookStrength", "renderScale"):
            self.assertIn("/environment/" + key, paths)
