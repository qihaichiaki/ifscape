"""Placement file order, reproducibility, corrupt payloads and author diagnostics."""

from argparse import Namespace
import json
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch

from toolchain.assets.instances import (
    HEADER,
    MAGIC,
    MIN_SCALE,
    RECORD,
    array_backend,
    compile_instances,
    dispatch,
    inspect_instances,
)
from toolchain.projects.project import Project, Problem, scratch_dir, write_json
from toolchain.projects.validate import validate


class Instances(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=scratch_dir())
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.source = self.root / "林地.json"
        self.out = self.root / "assets/林地.instances"
        self.args = Namespace(file=self.source, out=self.out, cluster_size=8)

    def test_compact_reproducible_spatial_clusters(self):
        rows = [dict(position=[i % 2 * 100, i // 2, 0], scale=[1e-4, 1, 1e4], color=f"#{i:02x}aabe") for i in range(17)]
        write_json(self.source, dict(instances=rows))
        info = dispatch(self.args)
        self.assertEqual((17, 8, 3, 17 * 64), tuple(info[k] for k in ("count", "clusterSize", "clusters", "gpuBytes")))
        self.assertEqual([100, 8, 0], info["maxPosition"])
        self.assertEqual(info, dispatch(Namespace(file=self.out, out=None, cluster_size=None)))
        raw = self.out.read_bytes()
        self.assertEqual(raw, compile_instances(rows, 8))
        unpacked = list(struct.iter_unpack("<9f4B", raw[16:]))
        self.assertTrue(all(v[0] == 0 for v in unpacked[:8]))
        self.assertEqual(sorted(v[9] for v in unpacked), list(range(17)))
        self.assertTrue(all(v[-3:] == (170, 190, 255) and v[9] == 2 * v[1] + v[0] / 100 for v in unpacked))
        with self.assertRaises(Problem):
            dispatch(self.args)
        self.assertEqual(raw, self.out.read_bytes())

    def test_invalid_source(self):
        for row in (
            {"angle": 5},
            {"rotation": [0, False, 0]},
            {"position": [0, 1, 1e8]},
            {"position": [float("nan"), 0, 0]},
            {"color": "aabbcc00"},
            {"color": 1},
            {"scale": [1, -1, 1]},
            {"scale": [0, 1, 1]},
            {"scale": 2},
            None,
        ):
            with self.subTest(row=row), self.assertRaises(ValueError):
                compile_instances([row])
        for rows, size in (([], 8), ([{}], 0), ([{}], 513), ([{}], 9.5), ({"id": 1}, 8)):
            with self.assertRaises(ValueError):
                compile_instances(rows, size)

    def test_invalid_binary(self):
        raw = compile_instances([{}])
        self.out.parent.mkdir()
        for damaged in (
            raw[1:],
            raw + b"#",
            raw[:-1],
            raw[:6],
            b"*" + raw[1:],
            raw[:8] + bytes(4) + raw[12:],
            raw[:12] + bytes(4) + raw[16:],
            raw[:16] + struct.pack("<f", float("nan")) + raw[20:],
            raw[:40] + bytes(4) + raw[44:],
            raw[:-1] + bytes(1),
        ):
            self.out.write_bytes(damaged)
            with self.assertRaises(ValueError):
                inspect_instances(self.out)

    def test_large_stream_has_the_same_first_error_and_extrema_without_numpy(self):
        self.out.parent.mkdir()
        count = 16387
        row = RECORD.pack(-0.0, -1e7, 1e7, -1e6, 1e6, 72, MIN_SCALE, 1e4, 1.25, 255, 255, 255, 255)
        raw = bytearray(HEADER.pack(MAGIC, count, 64) + row * count)
        last = HEADER.size + (count - 1) * RECORD.size
        struct.pack_into("<3f", raw, last, 0.0, 82, -57)
        self.out.write_bytes(raw)
        with patch.dict(sys.modules, {"numpy": None}):
            self.assertIsNone(array_backend(1 << 20))
            fallback = inspect_instances(self.out)
        self.assertEqual(fallback["minPosition"], [0, -1e7, -57])
        self.assertEqual(fallback["maxPosition"], [0, 82, 1e7])
        self.assertIsNone(array_backend(1024))
        if array_backend(count, cold=1) is None:
            self.skipTest("NumPy is optional")
        self.assertEqual(json.dumps(fallback), json.dumps(inspect_instances(self.out)))
        # Two failures in different blocks. Every vector field rejects
        # NaN or an out-of-domain value, including one ULP below min scale.
        scale_min_bits = struct.unpack("<I", struct.pack("<f", MIN_SCALE))[0]
        for i, bad in enumerate((float("nan"), -1e8, 1e8, 1e7, -1e7, float("inf"), 0, 1e5, -1, None)):
            index = 16383 if i % 2 else 16385
            data = raw.copy()
            data[-1] = 1
            offset = HEADER.size + index * RECORD.size
            if bad is None:
                data[offset + RECORD.size - 1] = 0
            elif i == 6:
                struct.pack_into("<I", data, offset + 4 * i, scale_min_bits - 1)
            else:
                struct.pack_into("<f", data, offset + 4 * i, bad)
            self.out.write_bytes(data)
            with self.assertRaisesRegex(ValueError, f"packed index {index}$"):
                inspect_instances(self.out)
            with (
                patch("toolchain.assets.instances.array_backend", return_value=None),
                self.assertRaisesRegex(ValueError, f"packed index {index}$"),
            ):
                inspect_instances(self.out)

    def test_scene(self):
        from toolchain.assets import Mesh, BinaryScene

        self.out.parent.mkdir()
        self.out.write_bytes(compile_instances([{}]))
        (self.root / "assets/scripts").mkdir()
        (self.root / "assets/scripts/main.lua").write_text("return {}", encoding="utf8")
        write_json(
            self.root / "game.json",
            dict(
                id="grove",
                title="Grove",
                width=500,
                height=300,
                scene="scenes/main.json",
                script="assets/scripts/main.lua",
            ),
        )
        tree = Mesh("tree")
        tree.box([0, 0, 0], [1, 1, 1], "77a852")
        gltf = BinaryScene(tree)
        gltf.doc["materials"][0]["alphaMode"] = "BLEND"
        (self.root / "assets/tree.glb").write_bytes(gltf.bytes())
        project = Project.load(str(self.root))

        def report(**fields):
            body = fields.pop("body", None)
            mesh = dict(model="@cube", instances="assets/林地.instances") | fields
            entity = dict(id="row", mesh=mesh)
            if body:
                entity["body3d"] = body
            write_json(self.root / "scenes/main.json", dict(name="wood", entities=[entity]))
            return validate(project)

        before = report()
        self.assertTrue(before["ok"], before["issues"])
        for fields in (
            dict(model="assets/tree.glb"),
            dict(model="assets/scripts/main.lua"),
            dict(instances="assets/tree.glb"),
            dict(color="#ffffff88"),
            dict(animation="Walk"),
            dict(body=dict(shape="mesh")),
            dict(instances="assets/missing.instances"),
            dict(materials={"*": {"color": [0.1, 1, 1, 0.3]}}),
        ):
            with self.subTest(fields=fields):
                self.assertFalse(report(**fields)["ok"])
        self.out.write_bytes(b"damaged")
        self.assertFalse(report()["ok"])
