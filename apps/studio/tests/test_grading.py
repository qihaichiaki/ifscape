"""Discover and author mounted scene looks without changing the underlying color files."""

import unittest

from apps.studio.lighting import info
from apps.studio.sequences import checked
from apps.studio.session import Session
from apps.studio.tests.environment import studio_home
from apps.studio.tests.test_partitions import fixture as harbour, MAIN
from toolchain.assets.look import compile_cube
from toolchain.projects.project import Problem, read_object

ROTATE = "assets/color/置换.look"
WARM = "assets/color/蜜色.look"
LINEAR = "assets/color/linear.look"


def fixture(work):
    game = harbour(work)
    (game.path / "assets/color").mkdir()
    for path, edge, space, operation in (
        (ROTATE, 2, "srgb", lambda r, g, b: (b, r, g)),
        (LINEAR, 2, "linear", lambda r, g, b: (r, g, b)),
        (WARM, 9, "srgb", lambda r, g, b: (0.035 + 0.96 * r**0.76, 0.02 + 0.92 * g, 0.93 * b**1.2)),
    ):
        cube = work / (path.rsplit("/", 1)[-1] + ".cube")
        lines = [f"LUT_3D_SIZE {edge}"]
        for b in range(edge):
            for g in range(edge):
                for r in range(edge):
                    values = operation(r / (edge - 1), g / (edge - 1), b / (edge - 1))
                    lines.append(" ".join(map(str, values)))
        cube.write_text("\n".join(lines), encoding="ascii")
        (game.path / path).write_bytes(compile_cube(cube, space))
    return game


class Grading(unittest.TestCase):
    def setUp(self):
        self.game = fixture(studio_home(self))
        self.scene = self.game.path / MAIN
        self.s = Session(self.game)

    def op(self, op, **args):
        s = self.s
        return s.request(
            {"op": op, "v": 1, "base": s.revision, "session": s.id, "copy": self.game.copy_id, "args": args}
        )

    def save(self):
        self.op("save", stamp=self.s.stamp, content=self.s.doc.content)

    def test_mounted_looks_and_sparse_undo(self):
        original = self.scene.read_bytes()
        volume = (self.game.path / WARM).read_bytes()
        reads = self.op("lighting", only="looks", query="color srgb", offset=1, limit=1)
        self.assertEqual(reads["total"], 2)
        self.assertEqual(reads["items"][0]["path"], WARM)
        self.assertEqual(reads["items"][0]["look"]["edge"], 9)
        env = reads["environment"]
        expected = dict(filmic=True, warmth=0.25, tint=-0.18, contrast=1.12, look=WARM, lookStrength=0.55)
        baseline = dict(filmic=False, warmth=0, tint=0, contrast=1, look="", lookStrength=1)
        self.assertEqual({k: env[k] for k in expected}, baseline)
        self.op("edit", changes=[{"path": f"/environment/{k}", "value": v} for k, v in expected.items()])
        self.save()
        saved = read_object(self.scene)["environment"]
        self.assertEqual({k: saved[k] for k in expected}, expected)
        self.assertNotIn("saturation", saved)
        self.assertNotIn("exposure", saved)
        self.op("undo")
        self.save()
        self.assertEqual(self.scene.read_bytes(), original)
        self.assertEqual((self.game.path / WARM).read_bytes(), volume)

    def test_render_scale_trial_save_and_undo(self):
        original = self.scene.read_bytes()
        start = self.op("lighting")["environment"]
        self.assertEqual(start["renderScale"], 1)
        self.assertFalse(start["temporalAA"])
        self.assertEqual(start["temporalSharpness"], 0.18)
        settings = {"renderScale": 0.5, "temporalAA": True, "temporalSharpness": 0.25}
        self.op("edit", changes=[{"path": f"/environment/{k}", "value": v} for k, v in settings.items()])
        self.assertEqual(self.scene.read_bytes(), original)
        self.save()
        saved = read_object(self.scene)["environment"]
        self.assertEqual({k: saved[k] for k in settings}, settings)
        self.assertNotIn("fxaa", saved)
        self.op("undo")
        self.save()
        self.assertEqual(self.scene.read_bytes(), original)

    def test_reject_unsafe_or_invalid_values(self):
        for key, value in (
            ("look", "assets/../a.look"),
            ("look", "assets/color/absent.look"),
            ("look", "assets/color/test.cube"),
            ("filmic", 1),
            ("warmth", 1.01),
            ("tint", -1.3),
            ("contrast", 0.23),
            ("contrast", 2.2),
            ("lookStrength", -1),
            ("lookStrength", 1.2),
            ("renderScale", True),
            ("renderScale", "0.6"),
            ("renderScale", 0.49),
            ("renderScale", 1.01),
        ):
            with self.subTest(key=key, value=value), self.assertRaises(Problem):
                self.op("edit", path="/environment/" + key, value=value)
        self.assertFalse(self.s.doc.diff())
        file = self.game.path / WARM
        file.write_bytes(b"invalid")
        self.assertEqual(info(file, self.game.path), {})

    def test_sequence_requires_mounted_look(self):
        checked(
            self.s,
            [
                {"at": 0, "environment": {"look": WARM, "filmic": True}},
                {"at": 1, "environment": {"look": "", "warmth": 0.25}},
            ],
        )
        for path in ["../a.look", "assets/missing.look", MAIN, {}, False]:
            with self.subTest(path=path), self.assertRaises(Problem) as bad:
                checked(self.s, [{"at": 1, "environment": {"look": path}}])
            self.assertEqual(bad.exception.code, "invalid_sequence")

    def test_shutter_and_sparse_cut(self):
        original = self.scene.read_bytes()
        for bad in (-1, 360.1, False, "90"):
            with self.subTest(bad=bad), self.assertRaises(Problem):
                self.op("edit", path="/camera3d/shutter", value=bad)
        self.op("edit", path="/camera3d/shutter", value=144)
        self.save()
        self.assertEqual(read_object(self.scene)["camera3d"]["shutter"], 144)
        self.op("undo")
        self.save()
        self.assertEqual(self.scene.read_bytes(), original)
        cut = dict(at=1, cutFrom=dict(shutter=120), camera3d=dict(shutter=240))
        checked(self.s, [dict(at=0, camera3d={}), cut])
        for keys in ([cut], [dict(at=0, environment={}), cut], [dict(at=0, camera3d={}), dict(cut, cutFrom=1)]):
            with self.assertRaises(Problem):
                checked(self.s, keys)
