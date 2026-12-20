"""Windows renderer selection, device evidence and compiler discovery without hardware."""

import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from apps.cli import app, commands
from toolchain.build import identity, toolchain
from toolchain.inspection.replay import compose, needs_render, validate_replay
from toolchain.projects.project import ROOT, WINDOWS_RENDERERS, Problem, Project, read_object, write_json
from toolchain.projects.validate import Check
from toolchain.sessions.runner import _renderer_report


class RendererTests(unittest.TestCase):
    def setUp(self):
        folder = ROOT / "templates/basic3d"
        self.project = Project(folder, read_object(folder / "game.json"))

    def test_manifest_commands_and_replay_share_vocabulary(self):
        self.assertIn("d3d12", WINDOWS_RENDERERS)
        for renderer in WINDOWS_RENDERERS:
            with self.subTest(renderer=renderer):
                self.project.game["player"] = {"windowsRenderer": renderer}
                check = Check(self.project)
                check.manifest()
                self.assertEqual(check.issues, [])
                validate_replay(self.project, {"windowsRenderer": renderer, "steps": []}, "fixture")
                for command in ("run", "inspect", "screenshot", "benchmark", "study", "test"):
                    args = app._parse([command, "--renderer", renderer])
                    self.assertEqual(args.renderer, renderer)
        self.project.game["player"]["windowsRenderer"] = "unknown"
        check = Check(self.project)
        check.manifest()
        self.assertIn("d3d12", str(check.issues))
        with self.assertRaises(Problem):
            validate_replay(self.project, {"windowsRenderer": 42, "steps": []}, "fixture")
        with self.assertRaises(Problem):
            app._parse(["run", "--renderer", "typo"])

    def test_renderer_requires_windows_drawing_before_build(self):
        for flags in (["--platform", "web"], ["--headless"]):
            args = app._parse(["run", str(self.project.path), "--renderer", "d3d12", *flags])
            with patch.object(commands, "build") as build, self.assertRaises(Problem):
                commands.dispatch(args, None)
            build.assert_not_called()

    def test_renderer_replay_enables_drawing_and_explicit_cli_wins(self):
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / "route.json"
            write_json(file, {"windowsRenderer": "d3d12", "steps": []})
            args = app._parse(["benchmark"])
            route = compose(self.project, args, file)
            self.assertEqual(route["windowsRenderer"], "d3d12")
            self.assertTrue(route["steps"][-1]["render"])
            self.assertTrue(needs_render({"steps": [], "windowsRenderer": "d3d12"}))
            override = compose(self.project, app._parse(["inspect", "--renderer", "gl33"]), file)
            self.assertEqual(override["windowsRenderer"], "gl33")
            self.assertEqual(read_object(file)["windowsRenderer"], "d3d12")
            for args in (["inspect", "--headless"], ["inspect", "-p", "web"]):
                with self.assertRaises(Problem):
                    compose(self.project, app._parse(args), file)

    def test_interactive_windows_player_receives_explicit_selection_only(self):
        for flags in ([], ["--renderer", "d3d12"]):
            args = app._parse(["run", "--detach", *flags])
            with patch.object(commands.subprocess, "Popen", return_value=SimpleNamespace(pid=10)) as start:
                result = commands._interactive(args, self.project, self.project.path, None)
                command = start.call_args.args[0]
                self.assertEqual("--renderer" in command, bool(flags))
                if flags:
                    self.assertEqual(command[-2:], flags)
                    self.assertEqual(result["requestedRenderer"], "d3d12")

    def test_report_uses_actual_device_and_refuses_an_unrequested_fallback(self):
        def report(path):
            backend = "Direct3D 12" if path == "d3d12" else "OpenGL"
            gpu = {"device": {"path": path, "backend": backend, "requested": "auto"}}
            return {"ok": True, "final": {"resources": {"gpu": gpu}}}

        self.project.game["player"] = {"windowsRenderer": "d3d12"}
        for target, render, name in (
            ("web", True, "webgl2"),
            ("windows", False, "headless"),
            ("windows", True, "d3d12"),
        ):
            result = report("d3d12")
            _renderer_report(self.project, target, {}, render, result)
            self.assertEqual(result["host"], name)
        result = report("gl43")
        with self.assertRaises(Problem) as mismatch:
            _renderer_report(self.project, "windows", {}, True, result)
        self.assertEqual(mismatch.exception.code, "renderer_mismatch")
        _renderer_report(self.project, "windows", {"windowsRenderer": "auto"}, True, result)
        self.assertEqual(result["host"], "opengl")
        self.assertEqual(result["device"]["path"], "gl43")
        failed = {"ok": False, "errors": ["unsupported device"]}
        _renderer_report(self.project, "windows", {}, True, failed)
        self.assertEqual(failed["errors"], ["unsupported device"])
        self.assertNotEqual(failed["host"], "opengl")


class ShaderCompilerTests(unittest.TestCase):
    def test_active_sdk_override_and_neighbouring_versions(self):
        with tempfile.TemporaryDirectory() as tmp:
            sdk = Path(tmp) / "SDK 自选"

            def compiler(folder):
                exe = folder / "dxc.exe"
                exe.parent.mkdir(parents=True)
                exe.touch()
                return exe

            legacy = compiler(sdk / "bin/10.0.9000.0/x64")
            latest = compiler(sdk / "bin/10.0.26000.0/x64")
            alternate = compiler(Path(tmp) / "tools")
            env = {"PATH": str(alternate.parent), "WINDOWSSDKDIR": str(sdk)}
            self.assertEqual(toolchain.windows_dxc(env), latest)
            env["WINDOWSSDKVERSION"] = "10.0.9000.0\\"
            self.assertEqual(toolchain.windows_dxc(env), legacy)
            env["IFSCAPE_DXC"] = str(alternate)
            self.assertEqual(toolchain.windows_dxc(env), alternate)
            env["IFSCAPE_DXC"] = str(Path(tmp) / "missing/dxc.exe")
            with self.assertRaisesRegex(RuntimeError, "IFSCAPE_DXC"):
                toolchain.windows_dxc(env)
            with self.assertRaisesRegex(RuntimeError, "DXC"):
                toolchain.windows_dxc({"PATH": "."})
            self.assertEqual(toolchain.windows_dxc({"PATH": os.pathsep + str(alternate.parent)}), alternate)

    def test_shader_source_uses_the_same_checkout_normalization_as_cpp(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            shader = root / "engine/src/rendering/dx12/preview.hlsl"
            shader.parent.mkdir(parents=True)
            shader.write_bytes(b"source\r\n")
            a = identity.hashes(root, ["engine/src"], source=True)
            shader.write_bytes(b"source\n")
            self.assertEqual(a, identity.hashes(root, ["engine/src"], source=True))
            shader.write_bytes(b"changed\n")
            self.assertNotEqual(a, identity.hashes(root, ["engine/src"], source=True))
