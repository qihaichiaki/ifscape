"""Asset staging has to preserve spelling on both native and Web hosts."""
import os
import hashlib
import json
import struct
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import subprocess

from toolchain.projects.project import ROOT, VERSION, Problem, Project, build, new_project, scratch_dir
from toolchain.projects.validate import validate

from toolchain.build.build import needs_reconfigure, stage, web_data


class StagingTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="stage-", dir=scratch_dir())
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = self.root / "demo"
        new_project(str(self.source), "2d", "pilot", "Pilot")
        self.project = Project.load(str(self.source))
        self.assets = self.source / "assets"

    def sync(self, platform):
        build = self.root / platform
        build.mkdir(exist_ok=True)
        stage(self.project, build, platform)
        return build / ("staging" if platform == "web" else "bin") / "data"

    def test_version_and_source_tree_changes(self):
        cache = self.root / "CMakeCache.txt"
        stamp = self.root / ".ifscape-version"
        self.assertFalse(needs_reconfigure(self.root))
        cache.write_text("CMAKE_HOME_DIRECTORY:INTERNAL=" + str(ROOT), encoding="utf-8")
        self.assertTrue(needs_reconfigure(self.root))
        stamp.write_text(VERSION + "\n", encoding="utf-8")
        self.assertFalse(needs_reconfigure(self.root))
        cache.write_text("CMAKE_HOME_DIRECTORY:INTERNAL=" + str(self.source), encoding="utf-8")
        self.assertTrue(needs_reconfigure(self.root))

    def test_source_player_resources_follow_staged_bytes_and_reject_a_stale_title_or_icon(self):
        from toolchain.build import windows_resources

        folder = self.root / "windows"
        folder.mkdir()
        receipt = {}
        stage(self.project, folder, "windows", receipt=receipt)

        def metadata():
            return windows_resources.stage(self.project, folder, receipt["versions"])

        target = folder / "ifscape-player.res"
        self.assertTrue(metadata())
        first = target.read_bytes()
        self.assertIn("Pilot".encode("utf-16le"), first)
        self.assertFalse(metadata())
        target.write_bytes(b"X" * len(first))
        self.assertTrue(metadata())
        self.assertEqual(target.read_bytes(), first)
        self.project.game["title"] = "未落盘"
        with self.assertRaisesRegex(Problem, "game.json"):
            metadata()
        self.project.game["title"] = "Pilot"
        icon = self.assets / "icon.ico"
        icon.write_bytes((ROOT / "examples/tidal/assets/icon.ico").read_bytes())
        stage(self.project, folder, "windows", receipt=receipt)
        staged = folder / "bin/data/assets/icon.ico"
        staged.write_bytes(b"changed after staging")
        with self.assertRaisesRegex(Problem, "icon.ico"):
            metadata()
        self.assertEqual(target.read_bytes(), first)
        staged.write_bytes(icon.read_bytes())
        retained = self.root / "retained.res"
        os.link(target, retained)
        with self.assertRaisesRegex(ValueError, "Hard-linked build output"):
            metadata()
        self.assertEqual(retained.read_bytes(), first)
        retained.unlink()
        self.assertTrue(metadata())
        self.assertNotEqual(target.read_bytes(), first)

    def test_red_test_keeps_compilation_cache_but_blocks_launch(self):
        directory = self.root / "native"
        keys = []

        def link(root, platform, definitions, *rest):
            keys.append(next(d for d in definitions if d.startswith("-DIFSCAPE_RECOVERY=")))
            (root / "build.ninja").touch()
            (root / "bin" / "pilot.exe").write_bytes(b"linked")
            return {"compiled": 1, "links": ["pilot.exe"]}

        def attempt(no_build=False):
            return build(self.project, "windows", directory, clean=False,
                         no_build=no_build, quiet=True, tests=True)

        where = "toolchain.build.build."
        with patch(where+"compile_targets", side_effect=link), patch(where+"environment", return_value={}), \
                patch(where+"subprocess.run") as run:
            run.side_effect = subprocess.CalledProcessError(1, "core_tests.exe")
            with self.assertRaises(Problem) as failure:
                attempt()
            self.assertEqual(failure.exception.code, "build_failed")
            self.assertFalse((directory / ".ifscape-compiling").exists())
            with self.assertRaises(Problem) as launch:
                attempt(no_build=True)
            self.assertEqual(launch.exception.code, "incomplete_build")
            run.side_effect = None
            self.assertEqual(attempt(), directory / "bin")
            self.assertEqual(keys, ["-DIFSCAPE_RECOVERY="] * 2)
            self.assertFalse((directory / ".ifscape-incomplete").exists())

    def test_case_only_names_and_file_type_changes(self):
        folder = self.assets / "Blue"
        folder.mkdir()
        (folder / "Item").write_bytes(b"a")
        for platform in ("windows", "web"):
            self.sync(platform)
        folder = folder.rename(self.assets / "tmp").rename(self.assets / "BLUE")
        (folder / "Item").rename(folder / "tmp").rename(folder / "ITEM")
        (self.assets / "pilot.png").rename(self.assets / "tmp").rename(self.assets / "PILOT.png")
        self.assertFalse(validate(self.project)["ok"], "Stale source references must fail validation")
        for platform in ("windows", "web"):
            data = self.sync(platform)
            actual = {p.relative_to(data).as_posix() for p in (data / "assets").rglob("*")}
            self.assertEqual(actual, {"assets/BLUE", "assets/BLUE/ITEM", "assets/night.png", "assets/PILOT.png"})
        leaf = folder / "ITEM"
        leaf.unlink()
        leaf.mkdir()
        (leaf / "nested").write_bytes(b"child")
        self.assertEqual((self.sync("web") / "assets/BLUE/ITEM/nested").read_bytes(), b"child")
        (leaf / "nested").unlink()
        leaf.rmdir()
        leaf.write_bytes(b"file")
        self.assertEqual((self.sync("web") / "assets/BLUE/ITEM").read_bytes(), b"file")

    def test_deletion_and_unchanged_timestamp(self):
        payload = self.assets / "test.bin"
        payload.write_bytes(b"old")
        web = self.sync("web")
        digest = self.root / "web/data.sha256"
        first = digest.read_bytes()
        self.sync("web")
        before = payload.stat()
        payload.write_bytes(b"new")
        os.utime(payload, ns=(before.st_atime_ns, before.st_mtime_ns))
        self.sync("web")
        self.assertEqual((web / "assets/test.bin").read_bytes(), b"new")
        second = digest.read_bytes()
        self.assertNotEqual(first, second)
        payload.unlink()
        self.sync("web")
        self.assertFalse((web / "assets/test.bin").exists())
        self.assertNotEqual(second, digest.read_bytes())

    def test_relocate_assets_without_copying_and_repack_web_paths(self):
        payload = self.assets / "models/original.bin"
        payload.parent.mkdir()
        body = b"large asset" * 16000
        payload.write_bytes(body)
        for platform in ("windows", "web"):
            self.sync(platform)
        payload.rename(self.assets / "moved.bin")
        for platform in ("windows", "web"):
            folder = self.root / platform
            with patch("toolchain.build.build.shutil.copyfile", side_effect=AssertionError("unnecessary copy")):
                work = stage(self.project, folder, platform)
            data = (folder / ("staging" if platform == "web" else "bin")) / "data"
            self.assertFalse((data / "assets/models").exists())
            self.assertEqual((data / "assets/moved.bin").read_bytes(), body)
            self.assertEqual((work["moved"], work["movedBytes"], work["copied"]), (1, len(body), 0))
            self.assertIn("assets/models/original.bin", work["deleted"])
            if platform == "web":
                self.assertTrue(work["dataPacked"])
                bundle = (folder / "bin/game.data").read_bytes()
                self.assertIn(b"assets/moved.bin", bundle)
                self.assertNotIn(b"assets/models/original.bin", bundle)

    def test_relocation_checks_bytes_even_if_size_and_mtime_match(self):
        payload = self.assets / "source.bin"
        payload.write_bytes(b"old contents")
        data = self.sync("windows")
        stamp = payload.stat()
        moved = payload.rename(self.assets / "renamed.bin")
        moved.write_bytes(b"new contents")
        os.utime(moved, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
        work = stage(self.project, self.root / "windows", "windows")
        self.assertEqual((work["moved"], work["movedBytes"], work["copied"]), (0, 0, 1))
        self.assertEqual((data / "assets/renamed.bin").read_bytes(), b"new contents")

    def test_relocate_complete_leaf_folders_but_never_unclaimed_children(self):
        source = self.assets / "district"
        source.mkdir()
        for i in range(6):
            (source / f"unit-{i}.bin").write_bytes(bytes([i]) * 1024)
        data = self.sync("windows")
        identity = (data / "assets/district").stat().st_ino
        source.rename(self.assets / "block")
        first = stage(self.project, self.root / "windows", "windows")
        self.assertEqual((first["moved"], first["movedBytes"], first["copied"]), (6, 6144, 0))
        self.assertEqual((data / "assets/block").stat().st_ino, identity)
        (data / "assets/block/unused.tmp").write_bytes(b"orphan")
        (self.assets / "block").rename(source)
        second = stage(self.project, self.root / "windows", "windows")
        self.assertEqual((second["moved"], second["copied"]), (6, 0))
        self.assertEqual({p.name for p in (data / "assets/district").iterdir()}, {p.name for p in source.iterdir()})

    def test_relocation_never_moves_a_hardlinked_slot(self):
        payload = self.assets / "source.bin"
        payload.write_bytes(b"retained")
        data = self.sync("windows")
        retained = self.root / "retained.bin"
        os.link(data / "assets/source.bin", retained)
        payload.rename(self.assets / "other.bin")
        with self.assertRaisesRegex(ValueError, "Hard-linked build output"):
            stage(self.project, self.root / "windows", "windows")
        self.assertEqual(retained.read_bytes(), b"retained")
        self.assertFalse((data / "assets/other.bin").exists())

    def test_generated_font_recovers_from_interruption(self):
        data = self.sync("web")
        for name in ("font.json", "font.png"):
            path = data / "engine" / name
            encoded = path.read_bytes()
            path.write_bytes(encoded[:7])
            self.sync("web")
            self.assertEqual(path.read_bytes(), encoded)
        metrics = data / "engine/font.json"
        changed = json.loads(metrics.read_bytes())
        changed["baseline"] = 123
        metrics.write_text(json.dumps(changed), encoding="utf-8")
        self.sync("web")
        self.assertNotEqual(json.loads(metrics.read_bytes())["baseline"], 123)

    def test_glyph_dependencies_and_corrupt_index(self):
        data = self.sync("windows")
        build = self.root / "windows"
        first = stage(self.project, build, "windows")
        self.assertFalse(first["fontBaked"])
        self.assertEqual(first["glyphRescans"], 0)
        text = self.source / "assets/labels.json"
        text.write_text('{"speed":280}', encoding="utf-8")
        numeric = stage(self.project, build, "windows")
        self.assertEqual(numeric["glyphRescans"], 1)
        self.assertFalse(numeric["fontBaked"])
        original = (data / "engine/font.png").read_bytes()
        text.write_text('{"title":"\\u841d\\u535c"}', encoding="utf-8")
        self.assertTrue(stage(self.project, build, "windows")["fontBaked"])
        self.assertNotEqual((data / "engine/font.png").read_bytes(), original)
        (build / ".ifscape-glyphs").write_bytes(b"interrupted")
        repaired = stage(self.project, build, "windows")
        self.assertEqual(repaired["glyphRescans"], repaired["glyphInputs"])
        self.assertFalse(repaired["fontBaked"])
        text.unlink()
        self.sync("windows")
        self.assertEqual((data / "engine/font.png").read_bytes(), original)

    def test_web_bundle_exact_inventory_and_repair(self):
        file = self.assets / "枫叶.txt"
        file.write_bytes(b"first")
        data = self.sync("web")
        target = self.root / "web/bin/game.data"
        content = target.read_bytes()
        self.assertEqual(content[:8], b"IFSRES1\n")
        offset = 12 + struct.unpack_from("<I", content, 8)[0]
        index = json.loads(content[12:offset])
        self.assertEqual([name for name, _, _ in index],
                         sorted(p.relative_to(data).as_posix() for p in data.rglob("*") if p.is_file()))
        for name, size, digest in index:
            item = content[offset:offset+size]
            self.assertEqual(hashlib.sha256(item).hexdigest(), digest)
            self.assertEqual(item, (data / name).read_bytes())
            offset += size
        self.assertEqual(offset, len(content))
        self.assertFalse(stage(self.project, self.root / "web", "web")["dataPacked"])
        target.write_bytes(content[:-1] + b"!")
        self.assertTrue(stage(self.project, self.root / "web", "web")["dataPacked"])
        self.assertEqual(target.read_bytes(), content)
        target.unlink()
        self.sync("web")
        self.assertEqual(target.read_bytes(), content)
        (self.root / "web/data.sha256").write_bytes(b"\xff")
        self.sync("web")
        self.assertFalse(stage(self.project, self.root / "web", "web")["dataPacked"])

    def test_changed_source_during_pack_preserves_last_bundle(self):
        data = self.sync("web")
        directory = self.root / "web"
        binary = directory / "bin"
        target = binary / "game.data"
        stamp = directory / "data.sha256"
        prior = target.read_bytes(), stamp.read_bytes()
        name = "assets/pilot.png"
        expected = (data / name).read_bytes()
        entries = [(name, len(expected), hashlib.sha256(expected).hexdigest())]
        existing = set(directory.iterdir())
        for changed in (b"!" * len(expected), expected[:-1], expected + b"extra"):
            (data / name).write_bytes(changed)
            with self.assertRaisesRegex(ValueError, "changed while packing"):
                web_data(data, binary, entries, {})
            self.assertEqual((target.read_bytes(), stamp.read_bytes()), prior)
            self.assertEqual(set(directory.iterdir()), existing)

    def test_native_studio_mounts_a_single_unpublished_input_without_touching_the_project(self):
        folder = self.root / "windows"
        source = folder / ".input/bird.json"
        source.parent.mkdir(parents=True)
        source.write_bytes(b'{"steps":[]}')
        stage(self.project, folder, "windows", dev=True, sequence=source)
        candidate = folder / "bin/data/assets/inputs/bird.json"
        self.assertEqual(candidate.read_bytes(), source.read_bytes())
        self.assertFalse((self.assets / "inputs").exists())
        for kwargs in ({}, {"release": True}, {"dev": True, "release": True}):
            with self.assertRaisesRegex(ValueError, "requires a development player"):
                stage(self.project, folder, "windows", sequence=source, **kwargs)
        stage(self.project, folder, "windows", dev=True)
        self.assertFalse(candidate.exists())

    def test_no_write_through_linked_output(self):
        data = self.sync("windows")
        external = self.root / "outside"
        external.write_bytes(b"keep")
        leaf = data / "assets/pilot.png"
        leaf.unlink()
        os.link(external, leaf)
        with self.assertRaisesRegex(ValueError, "linked"):
            self.sync("windows")
        self.assertEqual(external.read_bytes(), b"keep")

    def test_staging_batches_preserve_order_and_detect_equal_length_edits(self):
        from toolchain.build.content import sha256
        from toolchain.build.identity import identify

        folder = self.assets / "world"
        folder.mkdir()
        for i in reversed(range(48)):
            (folder / f"chunk-{i:02}.bin").write_bytes(bytes([i]) * (i * 16384 + 23))
        binary = self.root / "web"
        binary.mkdir()
        receipt = {}
        stage(self.project, binary, "web", receipt=receipt)
        self.assertEqual(receipt["versions"], identify(self.project))
        files = {name: (size, digest) for name, size, digest in receipt["files"]}
        chunks = [key for key in files if key.startswith("assets/world/")]
        self.assertEqual(chunks, sorted(chunks))
        for name in chunks:
            content = (self.source / name).read_bytes()
            self.assertEqual(files[name], (len(content), hashlib.sha256(content).hexdigest()))
        data = binary / "staging/data"
        previous = sha256(binary / "bin/game.data")
        for root, name in ((data, chunks[2]), (self.source, chunks[-1])):
            file = root / name
            info = file.stat()
            file.write_bytes(b"x" * info.st_size)
            os.utime(file, ns=(info.st_atime_ns, info.st_mtime_ns))
        result = stage(self.project, binary, "web")
        self.assertTrue(result["dataPacked"])
        self.assertEqual(result["updated"], [chunks[2], chunks[-1]])
        self.assertNotEqual(sha256(binary / "bin/game.data"), previous)
        for path in (chunks[2], chunks[-1]):
            self.assertEqual(sha256(data / path), sha256(self.source / path))
