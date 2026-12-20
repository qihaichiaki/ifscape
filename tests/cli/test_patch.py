"""Trusted local release updates preserve both original files byte for byte."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import random
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from toolchain.build import patch as updates
from toolchain.build.package import publish, sha256
from toolchain.build.patch_archive import MAX_FILE
from toolchain.build.patch_stream import RECORD
from toolchain.projects.project import Problem, read_object, scratch_dir, write_json


class UpdateTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="ifscape-update-", dir=scratch_dir())
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.old = self.build("一", 1)
        self.new = self.build("二", 2)
        self.delta = self.root / "Δ.ifpatch"
        self.dest = self.root / "新目录"

    def build(self, label, version, project="bay"):
        source = self.root / label / "source"
        (source / "data/assets").mkdir(parents=True)
        (source / "LICENSES").mkdir()
        (source / "LICENSES/README.md").write_text("Local test license")
        (source / "README.md").write_text("release")
        (source / "NOTICE.txt").write_text(f"edition {version}")
        (source / (project + ".exe")).write_bytes(b"MZ test fixture " + bytes([version]))
        title = {1: "灯塔", 2: "灯塔 · Lueur", 3: "灯台"}[version]
        write_json(source / "data/game.json", {"id": project, "title": title, "config": {"language": title}})
        (source / "data/assets" / ("灯塔.png" if version == 1 else "海边.png")).write_bytes(
            random.Random(14).randbytes(100000)
        )
        (source / f"data/assets/script{version}.lua").write_text("return {}")
        info = publish(
            project,
            "windows",
            source,
            source.parent / "out",
            project + "-windows",
            profile="release",
            identity=str(version) * 64,
            zip_only=True,
        )
        name = Path(info["manifest"])
        write_json(name, {**read_object(name), "version": f"0.{version}.0"})
        return Path(info["archive"])

    def make(self):
        return updates.make(self.old, self.new, self.delta)

    def apply(self, **kwargs):
        return updates.apply(self.old, self.delta, self.dest, **kwargs)

    def exact(self, report, target):
        self.assertEqual(Path(report["archive"]).read_bytes(), target.read_bytes())
        self.assertEqual(Path(report["manifest"]).read_bytes(), target.with_suffix(".manifest.json").read_bytes())
        self.assertEqual(report["archiveSha256"], sha256(target))
        self.assertEqual(report["reusedBytes"] + report["literalBytes"], target.stat().st_size)
        self.assertEqual(len(list(Path(report["directory"]).iterdir())), 2)

    def test_chain_without_old_manifest_and_deterministic_update(self):
        proof = self.make()
        self.assertEqual((proof["added"], proof["removed"], proof["modified"]), (2, 2, 3))
        self.assertLess(proof["patchBytes"], proof["archiveBytes"] // 10)
        self.assertEqual(proof["patchSha256"], sha256(self.delta))
        second = self.root / "second.ifpatch"
        updates.make(self.old, self.new, second)
        self.assertEqual(second.read_bytes(), self.delta.read_bytes())
        self.old.with_suffix(".manifest.json").unlink()
        restored = self.apply(expected=proof["patchSha256"].upper())
        self.assertEqual((restored["baseVersion"], restored["targetVersion"]), ("0.1.0", "0.2.0"))
        self.exact(restored, self.new)
        latest = self.build("三", 3)
        next_update = self.root / "更新/2-3.ifpatch"
        updates.make(self.new, latest, next_update)
        result = updates.apply(restored["archive"], next_update, self.root / "新一版")
        self.exact(result, latest)
        self.exact(restored, self.new)

    def test_zip64_release_and_delta(self):
        with zipfile.ZipFile(self.new) as archive:
            files = [(entry.filename, archive.read(entry)) for entry in archive.infolist()]
        with patch.object(zipfile, "ZIP64_LIMIT", 256):
            with zipfile.ZipFile(self.new, "w") as archive:
                for name, raw in files:
                    archive.writestr(name, raw)
            sidecar = self.new.with_suffix(".manifest.json")
            write_json(sidecar, {**read_object(sidecar), "sha256": sha256(self.new), "bytes": self.new.stat().st_size})
            self.make()
        self.assertIn(b"PK\x06\x06", self.delta.read_bytes()[-98:])
        self.exact(self.apply(), self.new)

    def test_manifest_only_changes_and_identical_release(self):
        for same in (True, False):
            with self.subTest(same=same):
                output = self.root / f"{same}.ifpatch"
                target = self.old if same else self.new
                if not same:
                    target.write_bytes(self.old.read_bytes())
                    manifest = read_object(self.old.with_suffix(".manifest.json"))
                    write_json(target.with_suffix(".manifest.json"), {**manifest, "version": "2.0.1"})
                info = updates.make(self.old, target, output)
                self.assertEqual(info["literalBytes"], 0)
                self.exact(updates.apply(self.old, output, self.root / f"restore{same}"), target)

    def reject(self, operation, code=None):
        with self.assertRaises(Problem) as error:
            operation()
        if code:
            self.assertEqual(error.exception.code, code)
        self.assertFalse(self.dest.exists())
        self.assertFalse(list(self.root.glob(".ifscape-update-*")))

    def test_wrong_base_project_transfer_or_damaged_release(self):
        other = self.build("other", 2, "harbor")
        self.reject(lambda: updates.make(self.old, other, self.delta), "wrong_project")
        self.assertFalse(self.delta.exists())
        self.make()
        self.reject(lambda: updates.apply(other, self.delta, self.dest), "wrong_base")
        self.reject(lambda: updates.apply(self.new, self.delta, self.dest), "wrong_base")
        self.reject(lambda: self.apply(expected="1" * 64), "wrong_patch")
        with self.old.open("r+b") as stream:
            stream.write(b"xx")
        self.reject(self.apply, "wrong_base")
        out = self.root / "invalid.ifpatch"
        self.reject(lambda: updates.make(self.old, self.new, out), "changed_package")
        self.assertFalse(out.exists())

    def test_reject_unverified_publications(self):
        sidecar = self.new.with_suffix(".manifest.json")
        data = read_object(sidecar)
        for extra in (
            {"platform": "web"},
            {"profile": "test"},
            {"profile": "dev"},
            {"sha256": "0" * 64},
            {"version": True},
            {"project": "../bay"},
            {"files": {}},
        ):
            with self.subTest(fields=extra):
                write_json(sidecar, {**data, **extra})
                self.reject(self.make)
        game = data["files"]["data/game.json"]
        game["sha256"] = "a" * 64
        write_json(sidecar, data)
        self.reject(self.make, "changed_package")
        game["bytes"] = MAX_FILE + 1
        write_json(sidecar, data)
        self.reject(self.make, "invalid_manifest")
        self.assertFalse(self.delta.exists())

    def test_zip_names_and_internal_project_are_checked_even_with_matching_digests(self):
        sidecar = self.new.with_suffix(".manifest.json")
        original = read_object(sidecar)
        with zipfile.ZipFile(self.new) as archive:
            raw = {entry.filename: archive.read(entry) for entry in archive.infolist()}
        for name in (
            "data/../a",
            "data/a.",
            "data/CON.txt",
            "data/A:B",
            "data/USERDATA/hidden",
            "data/Game.json",
            "data/game.json/other",
            "data/engine/playtest/control",
            "data/game.json",
        ):
            with self.subTest(name=name):
                files = {**raw, name: b'{"id":"elsewhere"}'}
                with zipfile.ZipFile(self.new, "w") as archive:
                    for key, value in files.items():
                        archive.writestr(key, value)
                inventory = {
                    key: {"bytes": len(value), "sha256": hashlib.sha256(value).hexdigest()}
                    for key, value in files.items()
                }
                write_json(
                    sidecar,
                    {**original, "sha256": sha256(self.new), "bytes": self.new.stat().st_size, "files": inventory},
                )
                self.reject(self.make)
                self.assertFalse(self.delta.exists())

    def test_broken_range_data_and_unexpected_members(self):
        self.make()
        with zipfile.ZipFile(self.delta) as archive:
            entries = {name: archive.read(name) for name in archive.namelist()}
        for name, data in (
            ("ranges.bin", RECORD.pack(-2, 5)),
            ("ranges.bin", RECORD.pack(0, 0)),
            ("ranges.bin", RECORD.pack(0, 1 << 63)),
            ("ranges.bin", entries["ranges.bin"][:-1]),
            ("literals.bin", b"x" * len(entries["literals.bin"])),
            ("target.manifest.json", entries["target.manifest.json"] + b" "),
            ("update.json", json.dumps({**json.loads(entries["update.json"]), "project": "another"}).encode()),
            ("../over.txt", b""),
        ):
            with self.subTest(name=name):
                with zipfile.ZipFile(self.delta, "w") as archive:
                    for key, value in {**entries, name: data}.items():
                        archive.writestr(key, value)
                self.reject(self.apply)
        self.delta.write_bytes(self.delta.read_bytes()[:-2])
        self.reject(self.apply)

    def test_preserve_existing_output_and_refuse_links(self):
        self.make()
        before = sha256(self.delta)
        self.reject(self.make, "output_exists")
        self.assertEqual(before, sha256(self.delta))
        self.dest.mkdir()
        for empty in (True, False):
            if not empty:
                (self.dest / "save").write_bytes(b"original")
            with self.assertRaises(Problem) as error:
                self.apply()
            self.assertEqual(error.exception.code, "output_exists")
        self.assertEqual((self.dest / "save").read_bytes(), b"original")
        other = self.root / "alias.zip"
        os.link(self.old, other)
        with self.assertRaises(Problem) as error:
            updates.apply(other, self.delta, self.root / "unused")
        self.assertEqual(error.exception.code, "linked_path")

    def test_changed_inputs_and_failed_replay_never_publish(self):
        generate = updates.generate

        def edit(*args):
            generate(*args)
            with self.new.with_suffix(".manifest.json").open("ab") as stream:
                stream.write(b" ")

        with patch.object(updates, "generate", edit):
            self.reject(self.make, "changed_package")
            self.assertFalse(self.delta.exists())
        self.make()
        with patch("toolchain.build.patch_stream.shutil.disk_usage") as disk:
            disk.return_value.free = 1
            self.reject(self.apply, "disk_full")

    def test_late_occupant_cannot_be_replaced(self):
        install = updates._place

        def race(source, target):
            target.mkdir()
            (target / "keep").write_bytes(b"other export")
            install(source, target)

        self.make()
        with patch.object(updates, "_place", race), self.assertRaises(Problem) as error:
            self.apply()
        self.assertEqual(error.exception.code, "output_exists")
        self.assertEqual((self.dest / "keep").read_bytes(), b"other export")
        self.assertFalse((self.dest / "bay-windows.zip").exists())
