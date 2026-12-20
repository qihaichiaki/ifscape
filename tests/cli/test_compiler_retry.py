"""Distinguish a completed cl.exe syntax error from every other failed build."""

import io
import os
from pathlib import Path
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from toolchain.build import diagnostics, identity, retry
from toolchain.projects.project import Project, read_object, scratch_dir, write_json

OBJECT = "engine/CMakeFiles/ifscape_core.dir/src/scene.cpp.obj"
ERROR = (
    "FAILED: [code=2] " + OBJECT + "\r\n"
    '"C:\\VS\\cl.exe" /Yu /Fo' + OBJECT.replace("/", "\\") + " /Fdshared.pdb -c scene.cpp\r\n"
    "scene.cpp(37): error C2059: incorrect syntax\r\n"
)
STOP = "ninja: build stopped: subcommand failed.\r\n"


class CompilerRetryTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory(dir=scratch_dir(), prefix="retry-")
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.directory = self.root / "build"
        self.obj = self.directory / OBJECT
        self.obj.parent.mkdir(parents=True)
        self.obj.write_bytes(b"prior compiled object")
        self.marker = self.directory / ".ifscape-compiling"
        self.src = self.root / "engine/src/scene.cpp"
        self.src.parent.mkdir(parents=True)
        self.src.write_bytes(b"int x = ;")
        self.inputs = {"engine/src/scene.cpp": identity.digest(self.src.read_bytes())}
        for name in ("build.ninja", ".ninja_log", ".ninja_deps", ".ifscape-config"):
            (self.directory / name).write_text(name, encoding="ascii")
        self.marker.touch()
        self.time = self.marker.stat().st_mtime_ns
        self.set_time(self.obj, self.time - 1_000_000_000)
        for edit in (
            patch.object(retry, "ROOT", self.root),
            patch.object(identity, "ROOT", self.root),
            patch.object(identity, "engine_inputs", return_value=self.inputs.copy()),
            patch.object(identity, "token_hex", return_value="feedbeef"),
        ):
            edit.start()
            self.addCleanup(edit.stop)

    @staticmethod
    def set_time(path, timestamp):
        os.utime(path, ns=(timestamp, timestamp))

    def error(self, log=ERROR + STOP, *, command="ninja.exe", code=2):
        return subprocess.CalledProcessError(code, [command, "-C", str(self.directory)], output=log.encode("utf-8"))

    def remember(self, game=None, key=""):
        self.assertTrue(retry.remember(self.error(), self.directory, game, self.inputs, key))
        self.assertGreater(self.marker.stat().st_size, 0)

    def consume(self, expected=None, game=None):
        key = identity.begin_compile(game, self.directory, self.inputs, "windows" if game else None)
        self.assertEqual(key, expected if expected is not None else "feedbeef")
        self.assertEqual(self.marker.read_bytes(), b"")

    def test_known_compiler_failure_is_consumed_once_even_when_key_empty(self):
        self.remember()
        self.inputs["engine/src/scene.cpp"] = identity.digest(b"int x = 7;")
        self.set_time(self.src, self.marker.stat().st_mtime_ns + 1_000_000_000)
        self.consume("")
        # A process death on retry must not leave another usable checkpoint.
        self.consume()

    def test_punctuated_project_folders_do_not_disable_incremental_retry(self):
        for folder in ("光_盒（本地）", "Lighting_(2)", "[North]", "【西区】"):
            name = OBJECT.replace("src/", f"src/{folder}/")
            error = self.error(ERROR.replace("src/", f"src/{folder}/").replace("src\\", f"src\\{folder}\\") + STOP)
            self.assertEqual(retry.failures(error, self.directory), [name])

    def test_first_compile_errors_precede_the_log_tail_and_keep_reported_columns(self):
        project = SimpleNamespace(path=self.root / "光盒 (2)")
        source = project.path / "src/颜色 (新版).hpp"
        first = f"{source}(7,19): error C2065: “琥珀”: 未声明的标识符\n"
        output = first * 3 + "".join(f"{source}({n}): error C2065: missing\n" for n in range(8, 250))
        message, data = diagnostics.summarize(project, self.error(output))
        self.assertTrue(message.startswith("src/颜色 (新版).hpp(7,19) C2065 "))
        self.assertNotIn(str(self.root), message)
        self.assertTrue(data["moreDiagnostics"])
        self.assertEqual([row["line"] for row in data["diagnostics"]], list(range(7, 13)))
        self.assertEqual(data["diagnostics"][0]["scope"], "project")
        self.assertNotIn("column", data["diagnostics"][1])
        uncaptured = self.error("")
        self.assertEqual((message, data), diagnostics.summarize(project, uncaptured, io.BytesIO(output.encode())))

    def test_shader_link_and_unrecognized_failures_keep_separate_meanings(self):
        project = SimpleNamespace(path=self.root / "game")
        source = diagnostics.ROOT / "engine/src/rendering/dx12/shaders/example.hlsl"
        shader = self.error(f"{source.as_posix()}:13:7: error: expected expression\n")
        _, data = diagnostics.summarize(project, shader)
        issue = data["diagnostics"][0]
        self.assertEqual((issue["scope"], issue["line"], issue["column"]), ("engine", 13, 7))
        self.assertNotIn("code", issue)
        link = self.error("game.cpp.obj : error LNK2019: unresolved external symbol\n")
        line, data = diagnostics.summarize(project, link)
        self.assertIn("LNK2019", line)
        self.assertEqual(data["diagnostics"][0]["stage"], "link")
        self.assertNotIn("file", data["diagnostics"][0])
        self.assertNotIn("line", data["diagnostics"][0])
        for other in (self.error(ERROR, command="core_tests.exe"), self.error("ninja: error: unknown target")):
            self.assertEqual(diagnostics.summarize(project, other), (str(other), {}))

    def test_source_directives_never_trigger_file_access(self):
        project = SimpleNamespace(path=self.root / "game")
        error = self.error(f"{project.path}/src/../../unrelated.cpp(1): fatal error C1083: missing\n")
        with (
            patch.object(Path, "stat", side_effect=AssertionError),
            patch.object(Path, "open", side_effect=AssertionError),
        ):
            _, data = diagnostics.summarize(project, error)
        self.assertEqual(data["diagnostics"][0]["scope"], "reported")

    def test_repair_with_backdated_timestamp_and_changed_membership_require_full_recovery(self):
        for change in ("backdate", "remove", "rename", "add"):
            with self.subTest(change=change):
                original = self.inputs.copy()
                self.remember()
                if change == "backdate":
                    self.inputs["engine/src/scene.cpp"] = identity.digest(b"int x = 7;")
                    self.set_time(self.src, self.marker.stat().st_mtime_ns)
                elif change == "remove":
                    self.inputs.clear()
                elif change == "rename":
                    self.inputs["engine/src/new.cpp"] = self.inputs.pop("engine/src/scene.cpp")
                else:
                    self.inputs["engine/src/new.cpp"] = identity.digest(b"")
                self.consume()
                self.inputs = original

    def test_corrupted_marker_replaced_outputs_and_ledger_drift_keep_tree_dirty(self):
        for name in ("build.ninja", ".ninja_log", ".ninja_deps", ".ifscape-config", ".ifscape-inputs.json", OBJECT):
            with self.subTest(name=name):
                self.remember()
                file = self.directory / name
                file.write_bytes(b"different")
                self.consume()
        self.set_time(self.obj, self.time - 1_000_000_000)
        self.remember()
        doc = read_object(self.marker)
        doc.update(key="deadcafe")
        write_json(self.marker, doc)
        self.consume()
        self.marker.write_bytes(b"{")
        self.consume()

    def test_old_checkpoint_timestamp_does_not_hide_a_backdated_repair(self):
        self.remember()
        self.inputs["engine/src/scene.cpp"] = identity.digest(b"int x = 7;")
        self.set_time(self.src, self.time - 1_000_000_000)
        self.set_time(self.marker, self.time - 2_000_000_000)
        self.consume()

    def test_stable_game_identity_and_actual_program_are_required(self):
        game = Project(self.root / "sample", {"id": "demo"})
        program = self.directory / "bin/demo.exe"
        program.parent.mkdir()
        program.write_bytes(b"program")
        self.remember(game, "deadcafe")
        self.consume("deadcafe", game)
        self.remember(game)
        program.write_bytes(b"different")
        self.consume(game=game)

    def test_input_changed_during_the_failed_command_or_compiler_touched_failed_object(self):
        with patch.object(identity, "engine_inputs", return_value={}):
            self.assertFalse(retry.remember(self.error(), self.directory, None, self.inputs, ""))
        self.set_time(self.obj, self.time + 1_000_000_000)
        self.assertFalse(retry.remember(self.error(), self.directory, None, self.inputs, ""))
        self.assertEqual(self.marker.stat().st_size, 0)

    def test_dxc_requires_the_selected_compiler_matching_target_alias_and_in_tree_diagnostic(self):
        dxc = self.root / "Windows Kits/10/bin/dxc.exe"
        folder = self.root / "engine/src/rendering/dx12/shaders"
        output = "engine/dxil/ScreenVS.dxil.hpp"
        header = (self.directory / output).as_posix()
        shader = (folder / "screen.hlsl").as_posix()
        log = (
            f"FAILED: [code=2147500037] {output} {header} \r\n"
            f'cmd.exe /C "cd /D {self.directory} && "{dxc}" -nologo -T vs_6_6 -E ScreenVS -Vn dxil_ScreenVS '
            f'-Fh "{header}" "{shader}""\r\n'
            f"{folder.as_posix()}/fullscreen.hlsli:17:8: error: expected expression\r\n"
        )
        error = self.error(log + STOP, code=retry.DXC_FAILED)
        self.assertEqual(retry.failures(error, self.directory, dxc=dxc), [output])
        self.assertFalse(retry.failures(error, self.directory, dxc=self.root / "elsewhere/dxc.exe"))
        self.assertTrue(retry.remember(error, self.directory, None, self.inputs, "", dxc=dxc))
        self.consume("")
        for other in (
            log.replace(header, "elsewhere.h", 1),
            log.replace("ScreenVS -Vn", "Another -Vn"),
            log.replace("dxil_ScreenVS", "dxil_Other"),
            log.replace(shader, "foreign.hlsl"),
            log.replace("error:", "note:"),
            log.replace("fullscreen.hlsli", "../private.hlsli"),
            log.replace("2147500037", "130"),
            log + ERROR,
        ):
            failure = self.error(other + STOP, code=retry.DXC_FAILED)
            self.assertFalse(retry.failures(failure, self.directory, dxc=dxc), other)

    def test_rejects_linker_mixed_failures_incomplete_or_unrecognized_commands(self):
        self.assertEqual(retry.failures(self.error(), self.directory), [OBJECT])
        other = ERROR.replace("scene.cpp", "另一个 文件.cpp")
        self.assertEqual(len(retry.failures(self.error(ERROR + other + STOP), self.directory)), 2)
        legacy = ERROR.replace("[code=2] ", "")
        self.assertEqual(retry.failures(self.error(legacy + STOP, code=1), self.directory), [OBJECT])
        for error in (
            self.error(command="cmake.exe"),
            self.error(code=130),
            self.error(ERROR),
            self.error(ERROR + "FAILED: bin/a.exe\nLINK : fatal error LNK1104: access denied\n" + STOP),
            self.error(ERROR + "FAILED: generated.h\nbad\n" + STOP),
            self.error(ERROR.replace("[code=2]", "[code=1]") + STOP),
            self.error(ERROR.replace("cl.exe", "dxc.exe") + STOP),
            self.error(ERROR.replace("error C2059", "warning C4091") + STOP),
            self.error(ERROR.replace("error C2059", "fatal error C1060") + STOP),
            self.error(ERROR.replace("engine/", "../") + STOP),
            self.error(ERROR.replace("scene.cpp.obj", "scene.cxx.pch") + STOP),
            self.error(ERROR.replace("scene.cpp.obj", "cmake_pch.cxx.obj") + STOP),
            self.error(ERROR.replace("/Yu", "/Yc") + STOP),
            self.error(ERROR.replace("/Fo", "/Fi") + STOP),
        ):
            self.assertFalse(retry.failures(error, self.directory), error.output)
            self.assertFalse(retry.remember(error, self.directory, None, self.inputs, ""))
        self.assertEqual(self.marker.stat().st_size, 0)
