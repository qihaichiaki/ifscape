"""Asset staging has to preserve spelling on both native and Web hosts."""
import os
from pathlib import Path
import sys
import tempfile
import unittest

from tools.cli.project import ROOT, VERSION, Project, new_project, scratch_dir
from tools.cli.validate import validate

sys.path.insert(0, str(ROOT / "tools"))
from build import needs_reconfigure, stage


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

    def test_generated_font_recovers_from_interruption(self):
        data = self.sync("web")
        for name in ("font.json", "font.png"):
            path = data / "engine" / name
            encoded = path.read_bytes()
            path.write_bytes(encoded[:7])
            self.sync("web")
            self.assertEqual(path.read_bytes(), encoded)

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
