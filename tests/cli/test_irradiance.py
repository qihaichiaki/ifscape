"""Validation and command contracts for diffuse baking and native studio tools."""

from pathlib import Path
import tempfile
import unittest

from apps.cli.app import parser
from toolchain.assets.capture import plan
from toolchain.assets.irradiance import HEADER, SH, MOMENTS, inspect_field
from toolchain.projects.project import Problem, Project, scratch_dir, write_json
from toolchain.projects.validate import validate


class Irradiance(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=scratch_dir())
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.file = self.root / "assets/room.irradiance"
        (self.root / "assets/scripts").mkdir(parents=True)
        (self.root / "assets/scripts/main.lua").write_text("return {}", encoding="utf-8")
        write_json(
            self.root / "game.json",
            dict(
                id="field",
                title="Field",
                width=320,
                height=180,
                scene="scenes/room.json",
                script="assets/scripts/main.lua",
            ),
        )
        self.scene = self.root / "scenes/room.json"
        write_json(self.scene, dict(name="room", entities=[]))
        self.project = Project.load(str(self.root))
        header = HEADER.pack(b"IFSCIR01", 2, 1, 1, -1, 0, 1, 0.5, 1, 1, 16)
        self.data = header + b"".join(SH.pack(i, 2, 3, *([0] * 33)) + MOMENTS.pack(*([65535] * 512)) for i in (4, 7))
        self.file.write_bytes(self.data)

    def prepare(self, *args):
        opts = parser("bake").parse_args(["bake", *map(str, args)])
        return plan(opts, self.project)

    def test_positions_coefficients_and_visibility(self):
        info = inspect_field(self.file)
        self.assertNotIn("samples", info)
        self.assertEqual(info["grid"], [2, 1, 1])
        self.assertEqual(info["bytes"], 48 + 1168 * 2)
        info = inspect_field(self.file, detail=True)
        self.assertEqual(info["samples"][1]["rgb"], [7, 2, 3])
        self.assertAlmostEqual(info["samples"][0]["distance"], 1.875)
        self.assertEqual(info["samples"][0]["near"], info["samples"][0]["distance"])

    def test_incomplete_or_unbounded(self):
        raw = self.data
        for data in (
            raw[:7],
            raw[:-1],
            raw + b"x",
            b"Z" + raw[1:],
            raw[:8] + bytes(4) + raw[12:],
            raw[:20] + b"\x00\x00\x80\x7f" + raw[24:],
            raw[:32] + bytes(4) + raw[36:],
            raw[:44] + bytes(4) + raw[48:],
            raw[:48] + b"\x00\x00\xc0\x7f" + raw[52:],
            raw[: 48 + 1168] + b"\x00\x00\x80\x7f" + raw[52 + 1168 :],
        ):
            self.file.write_bytes(data)
            with self.assertRaises(ValueError):
                inspect_field(self.file)
        self.assertFalse(validate(self.project)["ok"])

    def test_relocated_and_rejected_samples(self):
        raw = bytearray(self.data)
        for row in (0, 1):
            base = HEADER.size + row * (SH.size + MOMENTS.size)
            coeff = list(SH.unpack_from(raw, base))
            if row:
                coeff[27] = 1
            else:
                coeff[15], coeff[23] = -0.125, 0.25
            SH.pack_into(raw, base, *coeff)
        self.file.write_bytes(raw)
        info = inspect_field(self.file, detail=True)
        self.assertEqual((info["relocated"], info["inactive"]), (1, 1))
        self.assertEqual(info["samples"][0]["offset"], [-0.125, 0, 0.25])
        self.assertTrue(info["samples"][1]["inactive"])
        coeff[27] = 2
        SH.pack_into(raw, base, *coeff)
        self.file.write_bytes(raw)
        with self.assertRaisesRegex(ValueError, "placement"):
            inspect_field(self.file)
        self.assertFalse(validate(self.project)["ok"])

    def test_scene_reference(self):
        good = dict(irradiance="assets/room.irradiance", irradianceIntensity=64, irradianceBlend=0, irradianceBias=0.5)
        write_json(self.scene, dict(name="room", entities=[], environment=good))
        record = validate(self.project)
        self.assertTrue(record["ok"], record)
        bad = dict(irradiance="assets/main.lua", irradianceIntensity=-1, irradianceBlend=2, irradianceBias=0.6)
        write_json(self.scene, dict(name="room", entities=[], environment=bad))
        paths = {issue["path"] for issue in validate(self.project)["issues"]}
        self.assertTrue({"/environment/" + f for f in bad}.issubset(paths))
        good["irradiance"] = "assets/missing.irradiance"
        write_json(self.scene, dict(name="room", entities=[], environment=good))
        self.assertFalse(validate(self.project)["ok"])

    def test_live_volume(self):
        good = dict(at=[0, 1, 0], grid=[32, 8, 32], spacing=[0.5, 1, 0.5])
        for value in (good, dict(good, response=0, scroll="xz"), dict(good, scroll="xyz", period=8), False):
            write_json(self.scene, dict(name="room", entities=[], environment={"diffuseGI": value}))
            self.assertTrue(validate(self.project)["ok"])
        for value in (
            True,
            {},
            dict(good, grid=[33, 8, 32]),
            dict(good, grid=[1, 0.5, 2]),
            dict(good, spacing=[1, 0, 1]),
            dict(good, response=-1),
            dict(good, response=True),
            dict(good, scroll="xy"),
            dict(good, period=True),
            dict(good, period=2.5),
            dict(good, period=0),
            dict(good, period=9),
        ):
            write_json(self.scene, dict(name="room", entities=[], environment={"diffuseGI": value}))
            with self.subTest(value=value):
                self.assertTrue(
                    any(
                        issue["path"].startswith("/environment/diffuseGI") for issue in validate(self.project)["issues"]
                    )
                )

    def test_replay_and_single_capture_default(self):
        script, _, _ = self.prepare("--at", 0, 0, 0, "--out", "lamp.ibl")
        self.assertEqual(script["_probe"]["size"], 256)
        script, path, _ = self.prepare(
            "--at",
            -2,
            0,
            0,
            "--out",
            "hall.irradiance",
            "--grid",
            32,
            8,
            32,
            "--spacing",
            1,
            2,
            3,
            "--exclude",
            "runner",
            "--frames",
            15,
        )
        self.assertEqual(script["windowsRenderer"], "auto")
        self.assertEqual(
            script["_probe"],
            dict(
                at=[-2, 0, 0], exclude=["runner"], size=16, grid=[32, 8, 32], spacing=[1, 2, 3], bounces=1, exposure=0
            ),
        )
        self.assertEqual(path, self.file.with_name("hall.irradiance"))
        self.assertFalse(path.exists())

    def test_preflight_guards(self):
        origin = ("--at", 0, 0, 0)
        grid = ("--grid", 2, 2, 2)
        step = ("--spacing", 1, 1, 1)
        good = origin + grid + step
        direct, _, _ = self.prepare(*good, "--out", "field.irradiance", "--renderer", "d3d12")
        self.assertEqual(direct["windowsRenderer"], "d3d12")
        self.project.game["player"] = {"windowsRenderer": "d3d12"}
        configured, _, _ = self.prepare(*good, "--out", "field.irradiance")
        self.assertEqual(configured["windowsRenderer"], "d3d12")
        for args in (
            origin,
            origin + step,
            origin + grid,
            grid + step + ("--anchor", "lamp"),
            origin + grid + ("--spacing", ".01", 1, 1),
            origin + step + ("--grid", 64, 8, 17),
            good + ("--samples", 128),
            good + ("--size", 128),
            good + ("--exposure", "nan"),
            grid + step + ("--at", 0, 0, 100001),
        ):
            with self.subTest(args=args), self.assertRaises(Problem):
                self.prepare(*args, "--out", "field.irradiance")
        for out in ("room.irradiance", "../hall.irradiance", "wrong.ibl", ".hidden/room.irradiance"):
            with self.subTest(out=out), self.assertRaises(Problem):
                self.prepare(*good, "--out", out)
        self.assertEqual(self.file.read_bytes(), self.data)
