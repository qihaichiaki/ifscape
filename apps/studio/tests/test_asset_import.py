"""Constrain file transfers and publish only the bytes accepted by the candidate."""

import base64
import json
from pathlib import Path
import struct
from unittest import TestCase
from unittest.mock import patch

from apps.studio import asset_import
from apps.studio.session import Session
from apps.studio.tests.asset_fixture import ART, NEW, SET, fixture
from apps.studio.tests.environment import studio_home
from toolchain.assets import publish
from toolchain.projects.project import Problem


def external_glb():
    data = dict(asset={"version": "2.0"}, meshes=[{}], buffers=[{"uri": "outside.bin", "byteLength": 16}])
    payload = json.dumps(data).encode()
    payload += b" " * (-len(payload) % 4)
    return struct.pack("<4sIII4s", b"glTF", 2, 20 + len(payload), len(payload), b"JSON") + payload


class AssetImport(TestCase):
    def setUp(self):
        self.s = Session(fixture(studio_home(self)))
        self.s.target = "windows"
        self.s.client = "original"
        self.addCleanup(self.s.release_resources)
        self.root = self.s.project.path
        self.raw = (self.root / ART).read_bytes()

    def upload(self, action, actor="ui", **kwargs):
        s = self.s
        return s.request(
            dict(
                v=1,
                session=s.id,
                copy=s.project.copy_id,
                base=s.revision,
                op="resources.upload",
                args=dict(action=action, **kwargs),
            ),
            actor=actor,
        )

    def start(self, files, **kwargs):
        return self.upload(
            "begin",
            stamp=self.s.stamp,
            files=[dict(file=name, bytes=len(data)) for name, data in files.items()],
            **kwargs,
        )["token"]

    def write(self, token, index, offset, data):
        return self.upload("write", token=token, index=index, offset=offset, data=base64.b64encode(data).decode())

    def prepare(self, files):
        token = self.start(files)
        for i, data in enumerate(files.values()):
            self.write(token, i, 0, data)
        pending = asset_import.Import(self.s, {"token": token}).prepare(self.s)
        self.addCleanup(pending.work.cleanup)
        return pending

    def test_paths_and_limits(self):
        invalid = (
            "assets/../escape.png",
            "assets/CON.png",
            "assets/.hidden/ok.jpg",
            "assets/main.lua",
            "art/new.png",
            "assets/link.gltf",
            "assets/code.exe",
            "assets/UserData/log.png",
            "assets/feedback/copy.ogg",
            "assets/edit.json",
            ART,
            "assets/./logo.png",
            "assets/a\\b.png",
        )
        for file in invalid:
            with self.subTest(file=file), self.assertRaises(Problem):
                self.start({file: self.raw})
        for pair in [
            ("assets/A.png", "assets/a.png"),
            ("assets/x.png", "assets/x.png/Y.png"),
            ("assets/Fog/a.jpg", "assets/fog/b.jpg"),
        ]:
            with self.subTest(pair=pair), self.assertRaises(Problem):
                self.start(dict.fromkeys(pair, self.raw))
        for size in (0, -1, True, 1.5, asset_import.BUDGET + 1):
            with self.assertRaises(Problem):
                self.upload("begin", stamp=self.s.stamp, files=[dict(file=NEW, bytes=size)])
        with self.assertRaises(Problem):
            self.start({NEW: self.raw}, actor="cli")
        self.assertIsNone(self.s.upload)

    def test_cancel_order_and_ownership(self):
        token = self.start({NEW: self.raw})
        root = self.s.upload.root
        for index, offset, raw in ((1, 0, b"aa"), (0, 1, b"a"), (0, 0, self.raw + b"x"), (True, 0, b"a")):
            with self.assertRaises(Problem):
                self.write(token, index, offset, raw)
        with self.assertRaises(Problem):
            self.upload("write", token=token, index=0, offset=0, data="%%%")
        self.assertEqual(self.write(token, 0, 0, self.raw[:24]), dict(index=0, offset=24))
        with self.assertRaises(Problem):
            asset_import.Import(self.s, {"token": token})
        self.s.client = "second"
        with self.assertRaises(Problem):
            self.write(token, 0, 24, self.raw[24:])
        newer = self.start({NEW: self.raw})
        self.assertFalse(root.exists())
        next_root = self.s.upload.root
        with self.assertRaises(Problem):
            self.upload("cancel", token=token)
        self.assertTrue(next_root.exists())
        self.upload("cancel", token=newer)
        self.assertFalse(next_root.exists())
        self.assertFalse((self.root / NEW).exists())

    def test_invalid_media_or_external_uri(self):
        for file, data in (("assets/test.glb", external_glb()), ("assets/test.jpg", self.raw), (NEW, self.raw[:24])):
            with self.subTest(file=file), self.assertRaises(Problem) as result:
                self.prepare({file: data})
            self.assertEqual(result.exception.code, "external_media" if file.endswith(".glb") else "bad_import")
            self.assertIsNone(self.s.upload)
            self.assertFalse((self.root / file).exists())

    def test_split_transfer_accepted_once(self):
        token = self.start({NEW: self.raw})
        self.write(token, 0, 0, self.raw[:5])
        self.write(token, 0, 5, self.raw[5:])
        temp = self.s.upload.root
        pending = asset_import.Import(self.s, {"token": token}).prepare(self.s)
        self.addCleanup(pending.work.cleanup)
        self.assertFalse(temp.exists())
        self.assertFalse((self.root / NEW).exists())
        self.assertIsNone(self.s.upload)
        self.assertEqual(pending.preload, [NEW])
        pending.accept(self.s, pending.key)
        self.assertEqual((self.root / NEW).read_bytes(), self.raw)
        self.assertEqual(self.s.asset_update["files"], [NEW])
        self.assertEqual(self.s.versions["resources"][NEW], self.s.versions["resources"][ART])
        with self.assertRaises(Problem):
            self.start({NEW: self.raw})

    def test_tampered_stage_and_late_collision(self):
        second = "assets/临时/色卡.png"
        payload = {NEW: self.raw, second: (self.root / SET).read_bytes()}
        first = self.prepare(payload)
        (first.binary / "data" / second).write_bytes(b"wrong copy")
        with self.assertRaises(Problem):
            first.accept(self.s, first.key)
        self.assertFalse(any((self.root / file).exists() for file in payload))

        pending = self.prepare(payload)
        install = publish.install_new

        def compete(source: Path, target: Path):
            if target == self.root / second:
                target.write_bytes(b"concurrent writer")
            install(source, target)

        with patch.object(publish, "install_new", compete), self.assertRaises(Problem):
            pending.accept(self.s, pending.key)
        self.assertFalse((self.root / NEW).exists())
        self.assertEqual((self.root / second).read_bytes(), b"concurrent writer")
        self.assertNotIn(NEW, self.s.versions["resources"])
