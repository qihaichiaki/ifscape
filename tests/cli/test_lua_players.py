"""The script-only path is selected by verified installation data, never by extension alone."""

from __future__ import annotations

from contextlib import ExitStack
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from toolchain.build import identity, lua_players as players, windows_resources
from toolchain.build.content import sha256
from toolchain.build.package import package
from toolchain.projects.project import Problem, Project, build, read_object, write_json


class LuaPlayerFixture(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        root = Path(stack.enter_context(tempfile.TemporaryDirectory())).resolve()
        self.home = root / "安装 目录"
        self.engine = self.home / "Engine"
        self.index = self.home / players.INDEX
        icon = self.engine / players.ICON
        icon.parent.mkdir(parents=True)
        icon.write_bytes(b"brand")
        (self.home / "Ifscape.Cli.exe").write_bytes(b"launcher")
        stack.enter_context(patch.dict(os.environ, IFSCAPE_HOME=str(self.home)))
        stack.enter_context(patch.object(players, "ROOT", self.engine))
        stack.enter_context(patch.object(identity, "engine_inputs", return_value={"engine": "verified"}))
        self.compiler = stack.enter_context(
            patch("toolchain.build.build.environment", side_effect=RuntimeError("compiler requested"))
        )
        stack.enter_context(patch("toolchain.build.build.bake", side_effect=self.bake))
        self.branding = stack.enter_context(patch.object(windows_resources, "personalize", side_effect=self.brand))
        self.install()
        self.game = Project(
            root / "工程", {"id": "flight", "title": "山风", "script": "assets/start.lua", "width": 320, "height": 180}
        )
        write_json(self.game.path / "game.json", self.game.game)
        self.script = self.game.path / self.game.game["script"]
        self.script.parent.mkdir()
        self.script.write_text("return {}", encoding="ascii")

    @staticmethod
    def bake(_project, output, *_):
        output.mkdir(parents=True, exist_ok=True)
        (output / "font.png").write_bytes(b"png")
        (output / "font.json").write_bytes(b"{}")

    @staticmethod
    def brand(path, game, icon, _default):
        path.write_bytes(path.read_bytes() + game.id.encode() + (icon.read_bytes() if icon else b""))

    def install(self, platform="all"):
        files = {}
        for name in players.names(platform):
            target = self.index.parent / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(name.encode("utf-8"))
            files[name] = sha256(target)
        write_json(self.index, {**players.describe(self.engine), "platform": platform, "files": files})
        write_json(
            self.home / "package.json",
            {
                "version": players.VERSION,
                "sdkMode": "lua",
                "sha256": {players.INDEX: sha256(self.index)},
            },
        )

    def compile(self, platform="windows", profile="test", no_build=False, tests=False):
        dev, release = profile == "dev", profile == "release"
        return build(
            self.game,
            platform,
            self.game.build_dir(platform, None, dev, release),
            clean=False,
            no_build=no_build,
            quiet=True,
            dev=dev,
            release=release,
            tests=tests,
        )


class LuaPlayerTests(LuaPlayerFixture):
    def test_native_renderer_choice_is_packaged_data_for_every_prebuilt_profile(self):
        self.game.game["player"] = {"windowsRenderer": "d3d12"}
        write_json(self.game.path / "game.json", self.game.game)
        for profile in players.PROFILES:
            binary = self.compile(profile=profile)
            self.assertEqual(read_object(binary / "data/game.json")["player"]["windowsRenderer"], "d3d12")
        self.compiler.assert_not_called()

    def test_all_profiles_use_distinct_programs_and_reuse_unchanged_outputs(self):
        for platform, files in players.PROGRAMS.items():
            for profile in players.PROFILES:
                with self.subTest(platform=platform, profile=profile):
                    binary = self.compile(platform, profile)
                    expected = f"{platform}/{profile}/{files[0]}".encode()
                    if platform == "windows":
                        self.assertEqual((binary / "flight.exe").read_bytes(), expected + b"flight")
                    else:
                        self.assertEqual((binary / "game.js").read_bytes(), expected)
                    self.assertEqual(self.compile(platform, profile, no_build=True), binary)
                    self.assertEqual(self.compile(platform, profile), binary)
                    work = read_object(binary.parent / ".ifscape-work.json")
                    self.assertEqual(work["luaPlayer"]["copied"], [])
                    self.assertEqual(work["targets"]["compiled"], 0)
                    self.assertFalse((binary.parent / ".ifscape-inputs.json").exists())
        self.assertEqual(self.branding.call_count, 3)
        self.compiler.assert_not_called()

    def test_only_executable_resource_edits_rebrand_a_valid_windows_player(self):
        self.compile()
        self.script.write_bytes(b"return { value = 2 }")
        self.compile()
        self.assertEqual(self.branding.call_count, 1)
        self.game.game["title"] = "秋日"
        write_json(self.game.path / "game.json", self.game.game)
        self.compile()
        (self.game.path / "assets/icon.ico").write_bytes(b"icon")
        self.compile()
        self.assertEqual(self.branding.call_count, 3)

    def test_descriptor_changes_during_staging_are_rejected_before_reusing_the_player(self):
        self.compile()
        write_json(self.game.path / "game.json", dict(self.game.game, title="已变更"))
        with self.assertRaises(Problem) as caught:
            self.compile()
        self.assertEqual(caught.exception.code, "stale_build")
        self.assertEqual(self.branding.call_count, 1)

    def test_relative_engine_identity_script_and_program_checks(self):
        binary = self.compile()
        record = binary.parent / ".ifscape-identity.json"
        original = read_object(record)
        write_json(record, dict(original, profile="release"))
        with self.assertRaises(Problem):
            self.compile(no_build=True)
        write_json(record, original)
        (binary / "flight.exe").write_bytes(b"unexpected")
        with self.assertRaises(Problem):
            self.compile(no_build=True)
        self.compile()
        (binary / "data/assets/start.lua").write_bytes(b"stale")
        with self.assertRaises(Problem):
            self.compile(no_build=True)
        self.compile()
        before = self.script.stat()
        self.script.write_bytes(b"changed !")
        os.utime(self.script, ns=(before.st_atime_ns, before.st_mtime_ns))
        with self.assertRaises(Problem):
            self.compile(no_build=True)
        (self.script.parent / "icon.ico").write_bytes(b"new icon")
        self.assertTrue((self.compile() / "flight.exe").read_bytes().endswith(b"new icon"))
        with patch.object(identity, "engine_inputs", return_value={"engine": "new"}):
            with self.assertRaises(Problem) as error:
                self.compile()
            self.assertEqual(error.exception.code, "invalid_lua_players")
        self.compiler.assert_not_called()

    def test_corrupt_optional_web_does_not_block_windows(self):
        (self.index.parent / "web/dev/game.wasm").write_bytes(b"bad")
        self.compile("windows", "dev")
        with self.assertRaises(Problem) as error:
            self.compile("web", "dev")
        self.assertEqual(error.exception.code, "invalid_lua_players")
        self.assertIn("game.wasm", str(error.exception))
        self.index.write_bytes(self.index.read_bytes() + b" ")
        with self.assertRaises(Problem):
            self.compile()
        self.compiler.assert_not_called()

    def test_missing_host_needs_an_independent_matching_compiler_ledger(self):
        binary = self.compile()
        receipt = binary.parent / ".ifscape-identity.json"
        record = read_object(receipt)
        del record["luaPlayer"]
        write_json(receipt, record)
        inputs = {}
        identity.identify(self.game, inputs=inputs)
        ledger = binary.parent / ".ifscape-inputs.json"
        for stale in (None, {"sources": inputs}, {"sources": inputs, "program": {"flight.exe": "old"}}):
            if stale:
                write_json(ledger, stale)
            with self.assertRaises(Problem) as error:
                self.compile(no_build=True)
            self.assertEqual(error.exception.code, "stale_build")
            self.assertIn("--no-build", str(error.exception))
        # build --tests compiles from source even with a precompiled player.
        (binary.parent / ".ifscape-compiling").touch()
        identity.record_inputs(binary.parent, inputs, "", program=record["program"])
        self.assertEqual(self.compile(no_build=True), binary)
        self.assertEqual(
            identity.compiled_program(
                {"game.js": "js", "game.wasm": "wasm", "game.data": "data", "index.html": "html"}
            ),
            {"game.js": "js", "game.wasm": "wasm"},
        )

    def test_export_verifies_the_actual_player_even_with_consistent_local_receipts(self):
        for platform, name in (("windows", "flight.exe"), ("web", "game.wasm")):
            with self.subTest(platform=platform):
                binary = self.compile(platform, "release")
                dev = self.compile(platform, "dev")
                receipt = binary.parent / ".ifscape-identity.json"
                record = read_object(receipt)
                host = record["luaPlayer"]
                (binary / name).write_bytes((dev / name).read_bytes())
                changed = sha256(binary / name)
                record["program"][name] = host["program"][name] = changed
                write_json(receipt, record)
                with self.assertRaises(Problem) as error:
                    self.compile(platform, "release", no_build=True)
                self.assertEqual(error.exception.code, "stale_build")
                if platform == "windows":
                    # Recreate even the warm-build key. Export still has to
                    # reproduce the player independently of these local files.
                    host["windowsKey"] = players._windows_key(
                        self.game, record["versions"], host["indexSha256"], "release", changed
                    )
                    write_json(receipt, record)
                dest = self.home / ("delivery-" + platform)
                with self.assertRaises(Problem) as error:
                    package(self.game, platform, binary, dest, zip_only=True)
                self.assertEqual(error.exception.code, "stale_build")
                self.assertFalse(dest.exists())

    def test_export_rechecks_installed_player_after_build(self):
        binary = self.compile("windows", "release")
        (self.index.parent / "windows/release/player.exe").write_bytes(b"other")
        with self.assertRaises(Problem) as error:
            package(self.game, "windows", binary, self.home / "delivery")
        self.assertEqual(error.exception.code, "invalid_lua_players")

    def test_hybrid_core_tests_source_and_unbundled_platform_still_compile(self):
        self.install("windows")
        self.compile()
        with self.assertRaisesRegex(Problem, "compiler requested"):
            self.compile("web")
        with self.assertRaisesRegex(Problem, "compiler requested"):
            self.compile(tests=True)
        with patch.object(players, "ROOT", self.engine / "checkout"):
            with self.assertRaisesRegex(Problem, "compiler requested"):
                self.compile()
        unit = self.game.path / "src/nested/game.CPP"
        unit.parent.mkdir(parents=True)
        unit.write_bytes(b"// game source")
        with self.assertRaisesRegex(Problem, "compiler requested"):
            self.compile()
        self.assertEqual(self.compiler.call_count, 4)

    def test_reject_unknown_paths_duplicate_release_and_missing_scripts(self):
        self.script.unlink()
        with self.assertRaises(Problem) as error:
            self.compile()
        self.assertEqual(error.exception.code, "missing_script")
        for extra in ("../outside", "windows/release/player.exe"):
            doc = read_object(self.index)
            doc["files"][extra] = doc["files"]["windows/dev/player.exe"]
            write_json(self.index, doc)
            with self.assertRaises(Problem):
                players.verify(self.index, self.engine)
            self.install()

    def test_previous_precompiled_program_invalidates_old_ninja_tree(self):
        binary = self.compile()
        folder = binary.parent
        (folder / "build.ninja").touch()
        write_json(folder / ".ifscape-inputs.json", {"key": "", "sources": {}})
        self.assertRegex(identity.recovery_key(self.game, folder, {}, "windows"), r"^[0-9a-f]{8}$")

    def test_version_and_icon_inputs(self):
        data = windows_resources.version_info(self.game)
        self.assertIn("山风".encode("utf-16le"), data)
        self.assertIn("flight.exe".encode("utf-16le"), data)
        # Repeating one large image in many directory entries must not multiply memory use.
        duplicate = b"\0\0\x01\0\x02\0" + (b"\0" * 8 + b"\x0c\0\0\0\x26\0\0\0") * 2 + b"i" * 12
        for sample in (b"", b"garbage", b"\0\0\x01\0\x01\0" + b"\0" * 16, duplicate):
            with self.assertRaisesRegex(Problem, "icon.ico"):
                windows_resources.icons(sample)
        for bad in (None, " ", "name\0end", "🎨" * 20000):
            self.game.game["title"] = bad
            with self.assertRaises(Problem) as caught:
                windows_resources.version_info(self.game)
            self.assertEqual(caught.exception.code, "invalid_title")
