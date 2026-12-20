"""Check the terrain compiler independently of the runtime's mesh loader."""

import argparse
from collections import Counter
from io import BytesIO
import json
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch

from toolchain.assets import terrain
from toolchain.paths import TOOLS
from toolchain.projects.project import Problem, Project, read_object, scratch_dir, write_json
from toolchain.projects.validate import validate

sys.path.insert(0, str(TOOLS / "python"))
import numpy as np
from PIL import Image
from toolchain.assets.terrain_mesh import hierarchy, normals, project, simplify


def glb(file):
    data = file.read_bytes()
    magic, version, length, size, tag = struct.unpack_from("<4s4I", data)
    assert (magic, version, length, tag) == (b"glTF", 2, len(data), 0x4E4F534A)
    model = json.loads(data[20 : 20 + size])

    def view(i):
        v = model["bufferViews"][i]
        k = 28 + size + v["byteOffset"]
        return data[k : k + v["byteLength"]]

    def attribute(i, width):
        return np.frombuffer(view(model["accessors"][i]["bufferView"]), dtype="<f4").reshape(-1, width)

    controls = np.asarray(Image.open(BytesIO(view(model["images"][3]["bufferView"]))))
    return model, attribute(0, 3), attribute(1, 3), attribute(3, 2), controls


class Triangles(unittest.TestCase):
    def test_watertight_and_bounded(self):
        # Independently rasterize the coarse mesh at *all* input points,
        # regardless of which split tree its generator used.
        rng = np.random.default_rng(271828)
        n = 32
        z, x = np.mgrid[: n + 1, : n + 1]
        for height, error, step in (
            (x * 0.0 + 2, 0, 8),
            (0.005 * x + 0.14 * np.cos(z / 4), 0.04, 8),
            (rng.uniform(-1, 1, size=x.shape), 0.75, 16),
            ((x == z) * 0.6, 0.16, 4),
            (x * z * 0.0005, 0.1, 1),
        ):
            faces, bound = simplify(height, error, step)
            self.assertLessEqual(bound, error + 1e-10)
            if step > 1:
                self.assertLess(len(faces), len(hierarchy(n)[-1]))
            else:
                self.assertEqual(len(faces), n * n * 2)
            # Unpaired edges must be precisely the unit-length perimeter.
            edges = Counter(tuple(sorted((a, b))) for tri in faces for a, b in zip(tri, tri[[1, 2, 0]]))
            self.assertEqual(Counter(edges.values())[1], 4 * n)
            self.assertLessEqual(max(edges.values()), 2)
            for (a, b), count in edges.items():
                if count != 1:
                    continue
                self.assertTrue(
                    (a // (n + 1) == b // (n + 1) in (0, n) and b - a == 1)
                    or (a % (n + 1) == b % (n + 1) in (0, n) and b - a == n + 1)
                )
            sampled = np.full_like(x, np.nan, dtype=float)
            for face in faces:
                j, i = np.divmod(face, n + 1)
                self.assertLessEqual(max(np.ptp(i), np.ptp(j)), step)
                m = np.array([i, j, [1, 1, 1]], dtype=float)
                self.assertLess(np.linalg.det(m), 0)
                v, u = np.mgrid[j.min() : j.max() + 1, i.min() : i.max() + 1].reshape(2, -1)
                weights = np.linalg.solve(m, np.array([u, v, np.ones_like(u)]))
                inside = weights.min(axis=0) >= -1e-9
                sampled[v[inside], u[inside]] = height[j, i] @ weights[:, inside]
            self.assertLessEqual(float(np.abs(sampled - height).max()), bound + 1e-9)
            target = project(height, normals(height, 1.0, 1.0), faces)
            np.testing.assert_allclose(target[:, 0], sampled.ravel(), rtol=1e-6, atol=1e-6)
            np.testing.assert_array_equal(target[faces, 0], height.ravel()[faces])


class Terrain(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(dir=scratch_dir())
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.art = self.root / "art/山谷"
        self.art.mkdir(parents=True)
        (self.root / "assets/scripts").mkdir(parents=True)
        (self.root / "assets/scripts/main.lua").write_text("return {update=function() end}")
        self.scene = "scenes/main.json"
        write_json(
            self.root / "game.json",
            dict(id="ridge", title="Ridge", width=512, height=256, scene=self.scene, script="assets/scripts/main.lua"),
        )
        write_json(self.root / "assets/avatar.prefab.json", dict(mesh=dict(model="@cube")))
        write_json(
            self.root / self.scene,
            dict(
                name="home",
                prefabs=dict(actor=dict(source="assets/avatar.prefab.json")),
                entities=[dict(id="hero", prefab="actor")],
            ),
        )
        self.project = Project.load(str(self.root))
        z, x = np.mgrid[0:17, 0:33]
        self.source = np.uint16(500 + x * 233 + z * 151 + x * z * 2)
        Image.fromarray(self.source).save(self.art / "map.png")
        Image.fromarray(np.uint8((x == 16) * 255)).save(self.art / "path.png")
        Image.fromarray(np.uint8(np.dstack((x * 6, z * 12, x * 0 + 20)))).save(self.art / "dirt.jpg")
        self.recipe = "art/山谷/settings.json"
        self.value = dict(
            height="map.png",
            size=[64, 12, 16],
            tile=16,
            atlas=64,
            id="ridge",
            layers=[
                dict(name="valley", albedo="dirt.jpg", relief="map.png"),
                dict(name="plateau", elevation=[1.2, 12, 0.3], albedo="#ffffff", slope=[0, 4, 3]),
                dict(name="trail", mask="path.png", albedo="#ff1112", repeat=2),
            ],
            lod=dict(distance=38, fade=6, error=0.04, step=8),
        )
        self.out = "scenes/谷"
        write_json(self.root / self.recipe, self.value)

    def prepare(self, **fields):
        return terrain.plan(
            self.project, self.recipe, {**self.value, **fields}, scene=self.scene, out=self.out, full=True
        )

    def test_cli_preview_samples_and_mixed_lod(self):
        original = (self.root / self.scene).read_bytes()
        game = (self.root / "game.json").read_bytes()
        parser = argparse.ArgumentParser()
        terrain.register(parser.add_subparsers())

        def run(*args):
            return terrain.dispatch(
                parser.parse_args(["terrain", str(self.root), "--recipe", self.recipe, "--scene", self.scene, *args])
            )

        preview = self.root / "preview.png"
        report = run("--preview", str(preview), "--at", "0", "0", "--at", "32", "8", "--at", "-32", "-8")
        self.assertEqual(report["bits"], 16)
        self.assertEqual(report["tiles"], [2, 1])
        self.assertTrue(report["preview"])
        self.assertEqual(report["samples"][0]["layers"], [0, 0, 1])
        self.assertAlmostEqual(report["samples"][1]["position"][1], 12 * int(self.source[-1, -1]) / 65535, places=5)
        self.assertEqual(report["samples"][2]["tile"], [0, 0])
        self.assertAlmostEqual(sum(row["coverage"] for row in report["layers"]), 1)
        with Image.open(preview) as image:
            self.assertEqual(image.size, (33, 17))
        self.assertFalse((self.root / "assets/terrain").exists())
        with self.assertRaises(Problem):
            run("--preview", str(preview))
        result = run("--out", self.out, "--full")
        self.assertFalse(result["preview"])
        self.assertLess(result["lodTriangles"], result["triangles"])
        self.assertEqual((self.root / self.scene).read_bytes(), original)
        self.assertEqual((self.root / "game.json").read_bytes(), game)
        doc = read_object(self.root / result["entry"])
        self.assertEqual(len(doc["entities"]), 3)
        left, right = doc["entities"][1:]
        a, p, n, uv, m = glb(self.root / left["mesh"]["model"])
        b, q, o, v, r = glb(self.root / right["mesh"]["lodModel"])
        self.assertEqual(a["materials"][0]["extras"]["ifscapeGround"]["span"], [32, 16])
        self.assertEqual(b["materials"][0]["extras"]["ifscapeGround"]["corner"], [0, -8])
        np.testing.assert_array_equal(p[uv[:, 0] == 1] + left["position"], q[v[:, 0] == 0] + right["position"])
        np.testing.assert_array_equal(n[uv[:, 0] == 1], o[v[:, 0] == 0])
        np.testing.assert_array_equal(m[:, -1], r[:, 0])
        self.assertEqual(validate(self.project)["issues"], [])
        with self.assertRaises(Problem):
            run("--out", self.out)

    def test_off_origin_shared_points(self):
        self.recipe = "art/山谷/elevated.json"
        prepared = self.prepare(origin=[-203.178, 2936.17, 0.2], size=[122.113, 6.2, 82.134])
        result = terrain.publish(prepared, write_recipe=True)
        left, right = read_object(self.root / result["entry"])["entities"][1:]
        self.assertGreater(left["position"][1], 2936)
        a, x, _, u, _ = glb(self.root / left["mesh"]["model"])
        _, y, _, v, _ = glb(self.root / right["mesh"]["lodModel"])
        self.assertIn("_IFSCAPE_LOD", a["meshes"][0]["primitives"][0]["attributes"])
        np.testing.assert_array_equal(
            x[u[:, 0] == 1] + np.float32(left["position"]), y[v[:, 0] == 0] + np.float32(right["position"])
        )

    def test_cell_entry_and_source_checks(self):
        self.recipe = "art/山谷/derived.json"
        prepared = self.prepare(partition=dict(follow="hero", loadDistance=10, keepDistance=11, prepareDistance=14))
        self.assertEqual(prepared.report["tileCount"], 2)
        self.assertEqual(
            {item["file"] for item in prepared.report["inputs"]},
            {"assets/avatar.prefab.json", self.scene, "art/山谷/path.png", "art/山谷/map.png", "art/山谷/dirt.jpg"},
        )
        terrain.publish(prepared, write_recipe=True)
        doc = read_object(self.root / prepared.report["entry"])
        self.assertEqual(len(doc["partition"]["cells"]), 2)
        self.assertEqual(len(doc["entities"]), 1)
        self.assertEqual(validate(self.project)["issues"], [])

    def test_generated_camera_fits_in_load_sphere(self):
        import math

        for distance in (2, 12, 32):
            prepared = terrain.plan(self.project, self.recipe, dict(self.value, partition=dict(loadDistance=distance)))
            camera = prepared.main["camera3d"]
            eye = camera["eye"]
            target = camera["target"]
            self.assertLess(math.dist(eye, target), distance * 0.5)
            self.assertAlmostEqual(target[1], prepared.sample(target[0], target[2])["position"][1], places=5)
            self.assertGreater(eye[1], prepared.sample(eye[0], eye[2])["position"][1])
        base = self.prepare(partition=dict(loadDistance=2))
        self.assertNotIn("camera3d", base.main)

    def test_transaction_detects_source_change(self):
        prepared = self.prepare()
        stream = prepared._files

        def dirty():
            yield from stream()
            (self.art / "map.png").write_bytes(b"new content")

        with patch.object(prepared, "_files", dirty), self.assertRaises(Problem) as e:
            terrain.publish(prepared)
        self.assertEqual(e.exception.code, "source_conflict")
        self.assertFalse((self.root / self.out).exists())
        self.assertFalse((self.root / "assets/terrain").exists())

    def test_bad_input(self):
        for obj in (
            dict(tile=12),
            dict(size=[1, 0, 0]),
            dict(height="path/../map.png"),
            dict(height="../map.png"),
            dict(height="dirt.jpg"),
            dict(id="x/y"),
            dict(heightBlend=True),
            dict(atlas=16),
            dict(layers=[dict(mask="path.png")]),
            dict(layers=[{}, dict(slope=[14, 7, 2])]),
            dict(layers=[{}, dict(orm="#ffeedd", roughness=0.1)]),
            dict(lod=dict(distance=3, fade=4)),
            dict(partition=dict(follow="absent")),
            dict(partition=dict(loadDistance=10, keepDistance=9)),
            dict(bogus=True),
        ):
            with self.subTest(obj=obj), self.assertRaises(Problem):
                self.prepare(**obj)
        for name in ("scenes/..", "scenes/userdata", "assets/foo", "scenes/bin/sub", "scenes/con"):
            self.out = name
            with self.assertRaises(Problem):
                self.prepare()
        with self.assertRaises(Problem):
            terrain.plan(self.project, self.recipe, self.value, samples=[(35, 1)])
