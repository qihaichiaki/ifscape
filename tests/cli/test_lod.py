"""Model levels keep skeletons, all retained vertex streams and shared views intact."""

from argparse import ArgumentParser
from collections import Counter
from pathlib import Path
import struct
import tempfile
from types import SimpleNamespace
import unittest

from tests.cli.test_root_motion import MODEL, variant
from toolchain.assets import art
from toolchain.assets.gltf import BinaryScene
from toolchain.assets.lod_error import _distance, _nearest, _tree
from toolchain.assets.lod_glb import geometry
from toolchain.assets.models import _metadata
from toolchain.assets.preflight_data import Streams
from toolchain.build.package import sha256
from toolchain.projects.project import Problem, scratch_dir
import numpy as np


def grid():
    # One dense patch and one unchanged triangle sharing vertex streams,
    # including a sparse shape key and a normalized RGB channel.
    n = 9
    scene = BinaryScene(SimpleNamespace(name="Patch", parts={}, triangles=2 * (n - 1) ** 2))
    doc = scene.doc
    rows = b"".join(struct.pack("<3f3Bx", x, y, 0, x * 10, y * 10, 255) for y in range(n) for x in range(n))
    interleaved = scene.view(rows)
    scene.views[interleaved]["byteStride"] = 16
    scene.accessors.extend(
        [
            dict(
                bufferView=interleaved,
                count=n * n,
                componentType=5126,
                type="VEC3",
                min=[0, 0, 0],
                max=[n - 1, n - 1, 0],
            ),
            dict(bufferView=interleaved, byteOffset=12, count=n * n, componentType=5121, type="VEC3", normalized=True),
            dict(
                count=n * n,
                componentType=5126,
                type="VEC3",
                min=[0, 0, 0],
                max=[0, 0, 1],
                sparse=dict(
                    count=2,
                    indices=dict(bufferView=scene.view(bytes([0, n * n // 2])), componentType=5121),
                    values=dict(bufferView=scene.view(struct.pack("<6f", 0, 0, 1, 0, 0, 0.2))),
                ),
            ),
        ]
    )
    indices = []
    for y in range(n - 1):
        for x in range(n - 1):
            v = y * n + x
            indices.extend([v, v + 1, v + n + 1, v, v + n + 1, v + n])
    mesh = doc["meshes"][0]
    mesh.update(weights=[0.4], extras=dict(targetNames=["Raise"]))
    for faces in (indices, indices[:3]):
        mesh["primitives"].append(
            dict(
                attributes=dict(POSITION=0, COLOR_0=1),
                indices=scene.accessor(faces, "SCALAR", "u1"),
                targets=[dict(POSITION=2)],
            )
        )
    doc["animations"] = [
        dict(
            name="Raise",
            channels=[dict(sampler=0, target=dict(node=0, path="weights"))],
            samplers=[
                dict(
                    input=scene.accessor([0.0, 1.0], "SCALAR", bounds=True), output=scene.accessor([0.0, 1.0], "SCALAR")
                )
            ],
        )
    ]
    doc["buffers"][0]["byteLength"] = len(scene.data)
    return scene.bytes()


def streams(path):
    return Streams(_metadata(path)[0], path.read_bytes())


def boundary(faces):
    edges = faces[:, [0, 1, 1, 2, 2, 0]].reshape(-1, 2)
    counts = Counter(tuple(e) for e in np.sort(edges, axis=1))
    return {e for e, n in counts.items() if n == 1}


class Levels(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.parser = ArgumentParser()
        art.register(lambda _, help_text: cls.parser)
        temp = tempfile.TemporaryDirectory(dir=scratch_dir())
        cls.addClassCleanup(temp.cleanup)
        cls.root = Path(temp.name)
        cls.grid = cls.root / "seam.glb"
        cls.grid.write_bytes(grid())

    def generate(self, source, *args):
        return art.dispatch(self.parser.parse_args(["lod", str(source), *map(str, args)]))

    def check_geometry(self, before, after):
        for prev, item in zip(before.doc["meshes"][0]["primitives"], after.doc["meshes"][0]["primitives"], strict=True):
            _, _, original, src, _ = geometry(before, prev, "source")
            _, _, triangles, dst, _ = geometry(after, item, "target")

            # Every row, including normalized values, sparse morph targets,
            # UV2, joints, normals and weights, must be a byte-exact survivor.
            def combined(fields):
                return [
                    b"".join(row.tobytes() for row in rows)
                    for rows in zip(*(field[2] for field in fields), strict=True)
                ]

            source = combined(src)
            target = combined(dst)
            self.assertEqual([key for _, key, _ in src], [key for _, key, _ in dst])
            self.assertFalse(Counter(target) - Counter(source))

            def edges(faces, s):
                return Counter(tuple(sorted([s[a], s[b]])) for a, b in boundary(faces))

            self.assertEqual(edges(original, source), edges(triangles, target))
            self.assertEqual(prev.get("material"), item.get("material"))

    def test_sample_distances_match_exhaustive_surface(self):
        # The collapsed representative is not necessarily next to the closest
        # triangle. Include degenerate faces, odd tree levels and many cells.
        rng = np.random.default_rng(2816)
        for total in (1, 2, 17, 109):
            points = rng.normal(size=(3 * total, 3))
            faces = np.arange(3 * total).reshape(-1, 3)
            points[0] = points[1]
            tree = _tree(points, faces)
            queries = rng.normal(size=(366, 3))
            anchors = rng.integers(len(points), size=(len(queries), 1))
            measured = _nearest(queries, anchors, points, tree)
            exact = np.minimum.reduce(
                [_distance(queries, *[np.broadcast_to(points[i], queries.shape) for i in face]) for face in faces]
            )
            np.testing.assert_allclose(measured, exact, rtol=1.0e-12, atol=1.0e-13)
        points = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [1, 1, 0]], dtype=float)
        tree = _tree(points, np.array([[0, 1, 2], [1, 3, 2]]))
        actual = _nearest(np.array([[0.9, 0.9, 0.2]]), np.array([[0]]), points, tree)
        self.assertAlmostEqual(float(actual[0]), 0.04)

    def test_actor(self):
        digest = sha256(MODEL)
        out = self.root / "distant.glb"
        report = self.generate(
            MODEL,
            "--out",
            out,
            "--clip",
            "Sprint",
            "--clip",
            "Sword_Attack",
            "--samples",
            7,
            "--max-deviation",
            0.02,
            "--max-pose-deviation",
            0.021,
        )
        self.assertEqual(digest, sha256(MODEL))
        self.assertEqual(report["sha256"], sha256(out))
        self.assertEqual(report["sha256"], self.generate(MODEL)["sha256"])
        self.assertEqual((13744, 6872), (report["sourceTriangles"], report["triangles"]))
        self.assertTrue(report["goalReached"])
        self.assertLess(report["bytes"], report["sourceBytes"])
        self.assertGreater(report["samplePeak"], 0.01)
        self.assertLess(report["sampleRms"], 0.002)
        self.assertEqual(len(report["clips"]), 2)
        for clip in report["clips"]:
            self.assertEqual(7 * report["sampleCount"], clip["sampleCount"])
            self.assertLess(clip["sampleRms"], 0.002)
            self.assertGreater(clip["samplePeak"], 0.01)
        before = streams(MODEL)
        after = streams(out)
        self.check_geometry(before, after)
        for key in ("asset", "nodes", "animations", "skins", "materials", "images", "scenes", "scene", "extras"):
            self.assertEqual(before.doc.get(key), after.doc.get(key), key)
        accessors = {skin["inverseBindMatrices"] for skin in before.doc["skins"]}
        for clip in before.doc["animations"]:
            for sampler in clip["samplers"]:
                accessors.update((sampler["input"], sampler["output"]))
        views = {image["bufferView"] for image in before.doc.get("images", [])}
        for index in accessors:
            self.assertEqual(before.accessors[index], after.accessors[index])
            views.add(before.accessors[index]["bufferView"])

        def read(stream, index):
            start, size, _ = stream.view(index, "")
            return stream.data[start : start + size]

        for v in views:
            self.assertEqual(read(before, v), read(after, v), v)

    def test_shared_sparse_and_interleaved(self):
        out = self.root / "small.glb"
        report = self.generate(self.grid, "--out", out, "--clip", "Raise")
        first, second = report["primitives"]
        self.assertEqual((32, 32), (first["boundaryEdges"], first["lockedVertices"]))
        self.assertLess(first["triangles"], 128)
        self.assertEqual(second["triangles"], 1)
        before = streams(self.grid)
        after = streams(out)
        self.check_geometry(before, after)
        a, b = after.doc["meshes"][0]["primitives"]
        self.assertEqual(b, before.doc["meshes"][0]["primitives"][1])
        self.assertNotEqual(a["attributes"]["POSITION"], b["attributes"]["POSITION"])
        self.assertIn("sparse", after.accessors[2])
        self.assertNotIn("sparse", after.accessors[a["targets"][0]["POSITION"]])
        color = after.accessors[a["attributes"]["COLOR_0"]]
        self.assertEqual(4, after.views[color["bufferView"]]["byteStride"])
        self.assertEqual(after.doc["animations"], before.doc["animations"])
        self.assertEqual(after.doc["meshes"][0]["extras"], dict(targetNames=["Raise"]))

    def test_preserved_when_seams_prevent_reduction(self):
        single = self.root / "single.glb"

        def one(doc):
            doc["meshes"][0]["primitives"].pop(0)

        variant(self.grid, single, one)
        result = self.generate(single)
        self.assertEqual(result["sha256"], sha256(single))
        self.assertEqual(result["ratio"], 1)
        self.assertFalse(result["goalReached"])
        self.assertEqual(result["primitives"][0]["lockedVertices"], 3)

    def test_guardrails(self):
        out = self.root / "derived.glb"
        result = self.generate(self.grid, "--out", out)
        old = sha256(out)
        for args in (
            ["--ratio", 0],
            ["--ratio", "nan"],
            ["--error", "inf"],
            ["--out", self.grid],
            ["--max-deviation", -1],
            ["--samples", 2],
            ["--replace", old],
            ["--out", out],
            ["--clip", "absent"],
            ["--clip", "Raise", "--samples", 1],
            ["--out", out, "--replace", "0" * 64],
        ):
            with self.subTest(args=args), self.assertRaises(Problem):
                self.generate(self.grid, *args)
        for options, code in (
            (["--max-deviation", 0.001], "lod_deviation"),
            (["--clip", "Jog", "--samples", 2, "--max-pose-deviation", 0.001], "lod_pose_deviation"),
        ):
            with self.assertRaises(Problem) as exc:
                self.generate(MODEL, "--out", out, "--replace", old, *options)
            self.assertEqual(exc.exception.code, code)
            self.assertGreater(exc.exception.details["samplePeak"], 0.001)
        self.assertEqual(sha256(out), old)
        data = self.generate(self.grid, "--out", out, "--replace", old, "--ratio", 0.8)
        self.assertNotEqual(result["sha256"], data["sha256"])
