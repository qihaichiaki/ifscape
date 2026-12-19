"""Numerical conventions shared by the HDR baker and both runtime renderers."""
from pathlib import Path
import sys
import tempfile
import unittest

from tests.support.cli import cli
from toolchain.assets.capture import unwrap
from toolchain.assets.iblfile import HEADER, LUT, inspect_probe
from toolchain.paths import TOOLS
from toolchain.projects.project import Project, new_project, read_object, scratch_dir, write_json
from toolchain.projects.validate import validate

sys.path.insert(0, str(TOOLS / "python"))
import numpy as np
from PIL import Image
from toolchain.assets.ibl import _cube, bake, directions
from toolchain.assets.panorama import load


def data(payload):
    _, edge, levels, lut, *values = HEADER.unpack_from(payload)
    sh = np.array(values).reshape(9, 3)
    dfg = np.frombuffer(payload, "<f2", count=lut*lut*2, offset=HEADER.size).reshape(lut, lut, 2)
    cubes = []
    offset = HEADER.size + dfg.nbytes
    for level in range(levels):
        n = edge >> level
        pixels = np.frombuffer(payload, "<f2", count=6*n*n*4, offset=offset)
        cubes.append(pixels.reshape(6, n, n, 4)[:, :, :, :3].astype(float))
        offset += pixels.nbytes
    return sh, dfg, cubes


class ProbeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="ibl-", dir=scratch_dir())
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name)

    def test_white_furnace(self):
        # Constant radiance must stay constant across all roughness levels.
        image = np.full((51, 102, 3), (8, .5, .03125), np.float32)
        payload = bake(image, 16, samples=32, exposure=-1)
        self.assertEqual(payload, bake(image, 16, samples=32, exposure=-1))
        sh, dfg, cubes = data(payload)
        np.testing.assert_allclose(sh[0], image[0, 0]*.5, atol=1.e-6)
        np.testing.assert_allclose(sh[1:], 0, atol=.002)
        self.assertEqual(dfg.shape, (LUT, LUT, 2))
        self.assertTrue(np.isfinite(dfg).all())
        self.assertGreaterEqual(dfg.min(), 0)
        self.assertLess(abs(float(dfg[0, -1, 0])-1), .002)
        self.assertGreater(dfg[0, 0, 1], .9)
        self.assertGreater(float(dfg[-1, -1].sum()), .29)
        self.assertLess(float(dfg[-1, -1].sum()), .34)
        for cube in cubes:
            self.assertLess(np.abs(cube-image[0, 0]*.5).max(), .001)

    def test_direction_lobes_and_face_orientation(self):
        # Linear functions have an exact analytical diffuse convolution.
        d = directions(256, 128)
        image = 1+d
        sh, _, cubes = data(bake(image, 32, samples=128))
        np.testing.assert_allclose(sh[0], [1, 1, 1], atol=.0001)
        np.testing.assert_allclose(sh[[3, 1, 2]], np.eye(3)*(2/3), atol=.0002)
        np.testing.assert_allclose(sh[4:], 0, atol=.0002)
        axes = np.repeat(np.eye(3), 2, axis=0)
        axes[1::2] *= -1
        centre = cubes[0][:, 15:17, 15:17].mean(axis=(1, 2))
        np.testing.assert_allclose(centre, 1+axes, atol=.002)
        # The top row of -Z must face north. The +X side of this GL face is on the left.
        self.assertGreater(cubes[0][5, 0, 0, 1], 1.5)
        self.assertGreater(cubes[0][5, 0, 0, 0], 1.5)
        self.assertLess(cubes[-1][0, 0, 0, 0], 1.8)
        self.assertGreater(cubes[-1][0, 0, 0, 0], 1.56)

    def test_radiance(self):
        path = self.path / "夜窗.hdr"
        header = b"#?RADIANCE\nFORMAT=32-bit_rle_rgbe\n\n-Y 4 +X 8\n"
        line = bytes([2, 2, 0, 8, 136, 192, 136, 98, 136, 1, 136, 132])
        path.write_bytes(header+line*4)
        image = load(path)
        self.assertEqual(image.shape, (4, 8, 3))
        np.testing.assert_allclose(image[0, 0], np.array([192.5, 98.5, 1.5])/16)
        # Flat (non-RLE) files are legal too, including the all-zero pixel.
        path.write_bytes(header+bytes([192, 98, 1, 132])*31+bytes(4))
        np.testing.assert_allclose(load(path)[0], image[0])
        np.testing.assert_allclose(load(path)[-1, -1], 0)
        for bad in (b"", header, header+line[:-1], header+line[:4]+b"\xff", header+line[:4]+b"\x00"):
            path.write_bytes(bad)
            with self.assertRaises(ValueError):
                load(path)

    def test_capture_round_trip(self):
        rgb = np.stack([1+_cube(i, 32).reshape(32, 32, 3) for i in range(6)])
        panorama = unwrap(rgb)
        np.testing.assert_allclose(panorama, 1+directions(128, 64), atol=.016)
        _, _, cubes = data(bake(panorama, 32, samples=32, exposure=1, base_faces=rgb))
        np.testing.assert_allclose(cubes[0], 2*rgb, atol=.001)
        with self.assertRaises(ValueError):
            bake(panorama, 32, base_faces=rgb[:-1])

    def test_invalid_fields_and_corruption(self):
        rgb = np.ones((8, 16, 3), np.float32)
        for invalid in (rgb*float("nan"), -rgb, rgb[:, :-1], rgb[:, :, 0]):
            with self.assertRaises(ValueError):
                bake(invalid, 16)
        for settings in (dict(size=10), dict(samples=-1), dict(exposure=float("inf"))):
            with self.assertRaises(ValueError):
                bake(rgb, **settings)
        payload = bake(rgb, 16, samples=16)
        path = self.path / "broken.ibl"
        for contents in (payload[:12], b"NO"+payload[2:], payload[:-1], payload[:-2]+b"\x00\x7c"):
            path.write_bytes(contents)
            with self.assertRaises(ValueError):
                inspect_probe(path)

    def test_projected_spot_cookie(self):
        project = self.path / "room"
        new_project(str(project), "basic3d", "studio", "Studio")
        scene = project / "scenes/main.json"
        raw = read_object(scene)
        light = {"cone": 35, "cookie": "assets/灯片.JPEG"}
        raw["entities"].append({"id": "lamp", "light": light})
        Image.new("RGB", (32, 32)).save(project / light["cookie"])
        write_json(scene, raw)
        loaded = Project.load(str(project))
        self.assertTrue(validate(loaded)["ok"])
        for bad in ("assets/leaf.png.json", "assets/leaf", "assets/" + "灯" * 77 + ".jpg"):
            (project / bad).write_bytes(b"{}")
            light["cookie"] = bad
            write_json(scene, raw)
            paths = [i["path"] for i in validate(loaded)["issues"]]
            self.assertTrue(any(p.endswith("/light/cookie") for p in paths), bad)

    def test_cli_scene_and_protected_output(self):
        project = self.path / "灯光 检验"
        new_project(str(project), "basic3d", "studio", "Studio")
        path = self.path / "window.png"
        Image.new("RGB", (64, 32), (255, 128, 0)).save(path)
        probe = project / "assets/window.ibl"
        args = ["asset", "ibl", path, "--out", probe, "--size", "16", "--samples", "16"]
        report = cli(*args)
        self.assertEqual(report["levels"], 5)
        np.testing.assert_allclose(report["average"], [1, .21586, 0], atol=.0001)
        original = probe.read_bytes()
        self.assertEqual(cli(*args, expected=1)["error"]["code"], "exists")
        self.assertEqual(probe.read_bytes(), original)
        scene = project / "scenes/main.json"
        raw = read_object(scene)
        raw.setdefault("environment", {}).update(ibl="assets/window.ibl", iblBackground=1)
        box = {"map": "assets/window.ibl", "size": [3, 4, 5], "fade": .5}
        raw.setdefault("entities", []).append({"id": "room", "probe": box})
        write_json(scene, raw)
        loaded = Project.load(str(project))
        self.assertTrue(validate(loaded)["ok"])
        box.update(priority=True, size=[0, 1, -1], map="assets/missing.ibl")
        write_json(scene, raw)
        paths = [i["path"] for i in validate(loaded)["issues"]]
        for key in ("size", "map", "priority"):
            self.assertTrue(any(p.endswith("/probe/"+key) for p in paths))


if __name__ == "__main__":
    unittest.main()
