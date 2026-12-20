"""Exercise the Studio component with real optional sources and tiny delivery fixtures."""
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from scripts import export
from toolchain.projects.project import ROOT, Problem, read_object, scratch_dir, write_json
from toolchain.build.package import sha256


@unittest.skipUnless((ROOT/"apps/studio/build.py").is_file(), "Optional installation not present")
class StudioComponentTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="component-", dir=scratch_dir())
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.commit = "a" * 40

    def source(self, wrong=False, *, extra=()):
        from apps.studio.build import sources
        if (ROOT / "Studio.json").is_file():
            self.skipTest("Requires the companion Source tree")
        path = self.root/(export.SOURCE+".zip")
        with zipfile.ZipFile(path, "w") as archive:
            for name, data in sources().items():
                if name == "Studio.cmd":
                    name = "scripts/Studio.cmd"
                    data = (ROOT / name).read_bytes().replace(b"\r\n", b"\n")
                if wrong and name == "apps/studio/frontend/app.js":
                    data += b"\n"
                archive.writestr(export.PREFIX+"/"+name, data)
            archive.write(ROOT/"scripts/requirements.txt", export.PREFIX+"/scripts/requirements.txt")
            for name in extra:
                archive.writestr(export.PREFIX + "/" + name, b"fixture")
        return export.archive_info(path)

    def test_independent_component_inventory_and_repeated_build(self):
        from apps.studio.build import assemble
        source = self.source()
        first = export.studio_component(self.root, source, self.commit, create=True)
        self.assertEqual(first, export.studio_component(self.root, source, self.commit, create=False))
        self.assertEqual(first[export.STUDIO+".zip"], assemble()["sha256"])
        self.assertEqual(sha256(self.root/(export.STUDIO+".zip")), first[export.STUDIO+".zip"])
        with self.assertRaisesRegex(ValueError, "Studio manifest"):
            export.studio_component(self.root, source, "b"*40, create=False)
        with zipfile.ZipFile(self.root/(export.STUDIO+".zip"), "a") as archive:
            archive.writestr("apps/studio/debug.log", b"extra")
        with self.assertRaisesRegex(ValueError, "Incomplete Studio"):
            export.studio_component(self.root, source, self.commit, create=False)

    def test_same_version_wrong_component_refused(self):
        with self.assertRaisesRegex(ValueError, "differs from Source"):
            export.studio_component(self.root, self.source(wrong=True), self.commit, create=True)

    def test_standalone_shortcut_and_rebuild_after_cli_only_install(self):
        from apps.studio import build
        from tests.e2e.offline import prepare
        source = self.source(extra={"ifscape.py", "scripts/Play-Web.cmd"})
        delivery = export.studio_component(self.root, source, self.commit, create=True)
        engine, _ = prepare(self.root, self.root / (export.SOURCE + ".zip"))
        self.assertTrue((engine / "scripts/Play-Web.cmd").is_file())
        self.assertFalse((engine / "scripts/Studio.cmd").exists())
        with zipfile.ZipFile(self.root / (export.STUDIO + ".zip")) as archive:
            archive.extractall(engine)
        self.assertIn(b'"%~dp0ifscape.py" studio open', (engine / "Studio.cmd").read_bytes())
        self.assertIn(rb'"%~dp0..\Ifscape.Cli.exe" studio open %*', (engine / "Studio.cmd").read_bytes())
        with patch.object(build, "ROOT", engine), patch.object(build, "BASE", engine / "apps/studio"):
            self.assertEqual(build.assemble()["sha256"], delivery[export.STUDIO + ".zip"])

    def test_workbench_startup_guide_matches_sdk_mode(self):
        from apps.hub.package import check_guide_links, startup_guide

        for standalone, mode in ((False, "本机共享"), (True, "工作包自带")):
            with self.subTest(standalone=standalone):
                guide = startup_guide(self.commit, standalone=standalone)
                for term in (
                    self.commit[:7],
                    mode,
                    "Ifscape.exe",
                    "Ifscape.Cli.exe",
                    "hub doctor",
                    "hub create",
                    "paths migrate",
                    "hub export $game",
                    "Runtime\\python.exe",
                    "](Runtime/LICENSE.txt)",
                    "](Engine/docs/build.md#",
                    "](Engine/templates/locomotion/PLAY.md)",
                    "](Engine/templates/optics/PLAY.md)",
                    "CMake",
                    "Ninja",
                ):
                    self.assertIn(term, guide)
                self.assertNotIn("](../../", guide)
        guide = startup_guide(self.commit, standalone=False, lua_only=True, platforms=["web"])
        self.assertIn("Web 工作台", guide)
        self.assertIn("--target web", guide)
        (self.root / "Engine").mkdir()
        (self.root / "Engine/help.md").touch()
        check_guide_links(self.root, "[help](Engine/help.md#intro)")
        for link in ("../Engine/help.md", "Engine/%2e%2e/Engine/help.md", "Engine/missing.md"):
            with self.assertRaisesRegex(ValueError, "Missing workbench guide file"):
                check_guide_links(self.root, f"[bad]({link})")

    @unittest.skipUnless(sys.implementation.cache_tag == "cpython-314", "For the Windows workbench runtime")
    def test_launch_bytecode_is_relocatable_and_checks_the_source_even_with_original_timestamp(self):
        from apps.hub.bytecode import compile_sources
        from toolchain.workspace.installation import authoring_files, VERSION

        name = "Engine/toolchain/probe.py"
        saved = []
        for index, folder in enumerate(("新 工作包", "second")):
            root = self.root / folder
            source = root / name
            source.parent.mkdir(parents=True)
            source.write_bytes(b"value = 123")
            stamp = 1600000000 + 100 * index
            os.utime(source, (stamp, stamp))
            (cache,) = compile_sources(root, [name, "Engine/templates/example/art.py"])
            self.assertEqual(cache, "Engine/toolchain/__pycache__/probe.cpython-314.pyc")
            checks = {path: sha256(root / path) for path in (cache, name)}
            self.assertEqual(authoring_files({"version": VERSION, "files": checks}), checks)
            content = (root / cache).read_bytes()
            self.assertEqual(content[4:8], (3).to_bytes(4, "little"))
            self.assertEqual(content[8:16], importlib.util.source_hash(source.read_bytes()))
            self.assertNotIn(str(root).encode("utf-8"), content)
            saved.append(content)
            source.write_bytes(b"value = 456")
            os.utime(source, (stamp, stamp))
            check = "import sys; sys.path.insert(0, sys.argv[1]); import probe; print(probe.value)"
            value = subprocess.check_output([sys.executable, "-I", "-B", "-c", check, source.parent])
            self.assertEqual(value.strip(), b"456")
            self.assertEqual((root / cache).read_bytes(), content)
        self.assertEqual(saved[0], saved[1])

    def test_portable_zip_is_scoped_read_back_and_never_overwritten(self):
        from apps.hub.package import portable_zip

        kit = self.root / "本机 目录" / "Kit"
        kit.mkdir(parents=True)
        public = kit / "Ifscape.Cli.exe"
        public.write_bytes(b"launcher")
        (kit / "userdata").mkdir()
        (kit / "userdata/private").write_bytes(b"private")
        (kit / ".ifscape.local.json").write_bytes(b"private")
        archive = self.root / "result.zip"
        expected = {public.name: sha256(public)}
        info = portable_zip(kit, archive, expected)
        self.assertEqual(set(info["files"]), {"Ifscape/" + public.name})
        self.assertEqual(info["sha256"], sha256(archive))
        with self.assertRaisesRegex(ValueError, "new ZIP"):
            portable_zip(kit, archive, expected)
        other = self.root / "other.zip"
        public.write_bytes(b"modified")
        with self.assertRaisesRegex(ValueError, "Changed while packing"):
            portable_zip(kit, other, expected)
        for name in ("userdata/private", "../elsewhere", "Engine/path:stream", r"Engine\demo", "/absolute"):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "Unsafe"):
                portable_zip(kit, other, {name: None})
        self.assertFalse(other.exists())
        self.assertEqual(info["sha256"], sha256(archive))

    def test_workbench_extracts_runtime_and_licenses(self):
        from apps.hub.package import extract_engine
        from toolchain.workspace.installation import core_files, _studio_files

        include = {
            "apps/__init__.py",
            "apps/cli/hub.py",
            "apps/hub/branding/ifscape.ico",
            "CMakeLists.txt",
            "engine/CMakeLists.txt",
            "engine/Player.cmake",
            "toolchain/build/build.py",
            "toolchain/paths.py",
            "templates/basic3d/game.json",
            "templates/locomotion/NOTICE.txt",
            "templates/locomotion/art/SOURCE.md",
            "engine/shaders/light_grid.comp",
            "examples/minnow/game.json",
            "examples/skyway/game.json",
            "docs/morph3d.md",
            "tests/fixtures/media/ui/sound.png",
            "scripts/showcase/launcher.cpp",
            "licenses/glm.txt",
            "licenses/README.md",
        }
        exclude = {
            "examples/prototype/game.json",
            "docs/RESUME.md",
            "README.md",
            "VISION.md",
            "AGENTS.md",
            "apps/hub/Launcher.cs",
            "apps/hub/branding/icon.py",
            "apps/hub/branding/banner.svg",
            "scripts/export.py",
            "games/mine/game.json",
            ".local/tools/old.py",
            "reports/build.json",
        }
        source = self.source(extra=include | exclude)
        export.studio_component(self.root, source, self.commit, create=True)
        engine = self.root / "Engine"
        extract_engine(self.root / (export.SOURCE + ".zip"), self.root / (export.STUDIO + ".zip"), engine)
        for name in include:
            self.assertEqual((engine / name).read_bytes(), b"fixture", name)
        for name in exclude:
            self.assertFalse((engine / name).exists(), name)
        self.assertIn("Engine/apps/hub/branding/ifscape.ico", core_files())
        self.assertIn("Engine/engine/Player.cmake", core_files())
        self.assertIn("Engine/templates/locomotion/NOTICE.txt", core_files())
        self.assertIn("Engine/templates/optics/cover.png", core_files())
        component = _studio_files(read_object(engine / "Studio.json"))
        self.assertIn("Engine/apps/studio/frontend/index.html", component)
        self.assertIn("Engine/Studio.cmd", component)
        self.assertNotIn("Engine/scripts/Studio.cmd", component)
        self.assertTrue(all(sha256(self.root / name) == digest for name, digest in component.items()))

    def test_installed_frontend_is_checked_before_launch(self):
        from apps.studio import service
        from apps.studio.build import assemble
        path = self.root/"component.zip"
        assemble(path)
        with zipfile.ZipFile(path) as archive:
            archive.extractall(self.root)
        receipt = self.root/"Studio.json"
        expected = read_object(receipt)
        static = self.root/"apps/studio/frontend"
        self.assertEqual(service.STATIC, ROOT / "apps/studio/frontend")
        with patch.object(service, "STATIC", static):
            service.check_component()
            write_json(receipt, {**expected, "version": "0.0.1"})
            with self.assertRaises(Problem) as caught:
                service.check_component()
            self.assertEqual(caught.exception.code, "studio_version")
            write_json(receipt, expected)
            (static/"timing.js").write_text("changed", encoding="utf-8")
            with self.assertRaises(Problem) as caught:
                service.check_component()
            self.assertEqual(caught.exception.code, "studio_incomplete")


if __name__ == "__main__":
    unittest.main()
