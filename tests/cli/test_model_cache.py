"""Check what a successful, self-contained GLB structural check may reuse."""

import json
import os
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch

from toolchain.assets import models
from toolchain.projects.project import Project, new_project, scratch_dir, write_json
from toolchain.projects.validate import validate


def glb(data, size=4):
    raw = json.dumps({"asset": {"version": "2.0"}, **data}, ensure_ascii=False).encode()
    raw += b" " * (-len(raw) % 4)
    header = struct.pack("<4sIII4s", b"glTF", 2, 28 + len(raw) + size, len(raw), b"JSON")
    return header + raw + struct.pack("<I4s", size, b"BIN\0") + bytes(size)


class ModelChecks(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=scratch_dir())
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "重复 存档"
        new_project(str(self.path), "basic3d", "modelcheck", "模型")
        self.game = Project.load(str(self.path))
        self.file = self.path / "assets/方块.glb"
        self.enterContext(patch.object(models, "_verified", type(models._verified)()))

    def test_unchanged_structure_still_checks_chunks_and_same_timestamp_edits(self):
        data = {"buffers": [{"byteLength": 4}]}
        payload = glb(data)
        self.file.write_bytes(payload)
        stamp = self.file.stat().st_mtime_ns
        with patch.object(models, "parse_object", wraps=models.parse_object) as parse:
            self.assertTrue(validate(self.game)["ok"])
            self.assertTrue(validate(self.game)["ok"])
            self.assertEqual(parse.call_count, 1)
            self.file.write_bytes(payload.replace(b"2.0", b"1.0"))
            os.utime(self.file, ns=(stamp, stamp))
            for _ in range(2):
                self.assertEqual(validate(self.game)["issues"][0]["path"], "/asset/version")
            self.assertEqual(parse.call_count, 3)  # Failures do not become cached successes.
            self.file.write_bytes(glb(data, 0))
            self.assertEqual(validate(self.game)["issues"][0]["path"], "/buffers/0")
            self.file.write_bytes(payload[:-12] + struct.pack("<I4sI", 3, b"BIN\0", 0))
            self.assertIn("chunk", validate(self.game)["issues"][0]["message"])

    def test_external_uri_must_still_resolve_to_the_right_local_file(self):
        shared = self.file.with_name("shared.bin")
        shared.write_bytes(b"1234")
        self.file.write_bytes(glb({"buffers": [{"uri": shared.name, "byteLength": 4}]}))
        self.assertTrue(validate(self.game)["ok"])
        self.assertFalse(models._verified)
        shared.write_bytes(b"123")
        self.assertEqual(validate(self.game)["issues"][0]["path"], "/buffers/0")
        self.file.write_bytes(glb({"images": [{"uri": shared.name}]}))
        self.assertTrue(validate(self.game)["ok"])
        self.assertFalse(models._verified)
        shared.unlink()
        self.assertEqual(validate(self.game)["issues"][0]["path"], "/images/0/uri")

    def test_scene_specific_node_filters_cannot_reuse_a_structural_check(self):
        self.file.write_bytes(glb({"nodes": [{"name": "prop"}]}))
        self.assertTrue(validate(self.game)["ok"])
        self.assertTrue(models._verified)
        scene = self.path / self.game.game["scene"]
        mesh = {"model": "assets/方块.glb", "nodes": {"absent": False}}
        write_json(scene, {"name": "room", "entities": [{"id": "crate", "mesh": mesh}]})
        self.assertIn("absent", str(validate(self.game)["issues"]))

    def test_mounted_names_require_a_fresh_checked_inventory(self):
        self.file.write_bytes(glb({}))
        scene = self.path / self.game.game["scene"]
        write_json(scene, {"name": "room", "entities": [{"id": "crate", "mesh": {"model": "assets/方块.glb"}}]})
        mounted = frozenset(
            p.relative_to(self.path).as_posix() for p in (self.path / "assets").rglob("*") if p.is_file()
        )
        self.assertTrue(validate(self.game, mounted_assets=mounted)["ok"])
        for names in (mounted | {"assets/ghost.glb"}, mounted - {"assets/方块.glb"}):
            self.assertFalse(validate(self.game, mounted_assets=names)["ok"])
        twin = self.path / "linked.glb"
        try:
            os.link(self.file, twin)
        except OSError as exc:
            self.skipTest(str(exc))
        self.assertFalse(validate(self.game, mounted_assets=mounted)["ok"])
