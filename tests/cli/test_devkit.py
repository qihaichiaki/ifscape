"""A current DevKit can be made and checked without an SDK, old ZIP or network."""

import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from scripts import devkit


class DevKitTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.kit = self.root / "kit.zip"
        self.entries = {"sdk/emsdk.zip": b"emsdk", "wheels/lib.whl": b"wheel"}
        self.notes = {"licenses/notice.txt": b"license"}
        notice = self.root / "notice.txt"
        notice.write_bytes(b"license")
        hashes = {name: hashlib.sha256(body).hexdigest() for name, body in self.entries.items()}
        self.enterContext(patch.object(devkit, "ROOT", self.root))
        self.enterContext(patch.object(devkit, "compatible"))
        self.enterContext(patch.object(devkit, "inputs", return_value=hashes))
        self.enterContext(patch.object(devkit, "notices", return_value={"licenses/notice.txt": notice}))
        self.enterContext(patch.object(devkit, "cache_path", side_effect=lambda name: self.root / "cache" / name))
        self.scratch = self.enterContext(patch.object(devkit, "scratch_dir", return_value=self.root))

    def archive(self, entries):
        with zipfile.ZipFile(self.kit, "w") as target:
            for name, data in entries.items():
                target.writestr(name, data)

    def test_verify_read_only_then_restore_and_repack(self):
        self.archive(self.entries | self.notes)
        self.assertEqual(devkit.verify(self.kit), 2)
        self.scratch.assert_not_called()
        self.assertFalse((self.root / "cache").exists())
        self.assertEqual(devkit.verify(self.kit, True), 2)
        for name, expected in self.entries.items():
            self.assertEqual(devkit.cache_path(name).read_bytes(), expected)
        output = self.root / "repacked.zip"
        devkit.pack(output)
        self.assertEqual(devkit.verify(output), 2)
        with self.assertRaises(FileExistsError):
            devkit.pack(output)

    def test_refuse_incomplete_extra_modified_and_untrusted_entries_before_install(self):
        good = self.entries | self.notes
        for entries in (
            self.entries,
            good | {"../escape": b""},
            good | {"wheels/lib.whl": b"bad"},
            good | {"licenses/notice.txt": b"changed"},
            self.notes,
        ):
            with self.subTest(names=list(entries)), self.assertRaises(ValueError):
                self.archive(entries)
                devkit.verify(self.kit, True)
            self.assertFalse((self.root / "cache").exists())

    def test_reuse_checks_sdk_archive_but_only_installs_python_files(self):
        self.archive(self.entries | self.notes)
        devkit.verify(self.kit, True, reuse=True)
        self.assertFalse(devkit.cache_path("sdk/emsdk.zip").exists())
        self.assertEqual(devkit.cache_path("wheels/lib.whl").read_bytes(), b"wheel")
        self.archive(self.entries | self.notes | {"sdk/emsdk.zip": b"wrong"})
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            devkit.verify(self.kit, True, reuse=True)

    def test_conflicting_local_file_stops_entire_restore(self):
        self.archive(self.entries | self.notes)
        wheel = devkit.cache_path("wheels/lib.whl")
        wheel.parent.mkdir(parents=True)
        wheel.write_bytes(b"local")
        with self.assertRaises(FileExistsError):
            devkit.verify(self.kit, True)
        self.assertEqual(wheel.read_bytes(), b"local")
        self.assertFalse(devkit.cache_path("sdk/emsdk.zip").exists())

    def test_check_declines_duplicate_members_and_install_declines_redirected_caches(self):
        self.archive(self.entries | self.notes)
        with patch.object(devkit, "linked", return_value=True), self.assertRaisesRegex(ValueError, "Redirected"):
            devkit.verify(self.kit, True)
        with zipfile.ZipFile(self.kit, "a") as out, self.assertWarns(UserWarning):
            out.writestr("wheels/lib.whl", b"wheel")
        with self.assertRaisesRegex(ValueError, "repeated"):
            devkit.verify(self.kit)
