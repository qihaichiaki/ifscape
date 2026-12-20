"""Check workbench SDK selection and integrity using small disposable file trees."""

import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import bootstrap
from toolchain.build import toolchain, web_sdk
from toolchain.build.package import sha256
from toolchain.projects.project import write_json


class WebSdkTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.home = self.root / "new package"
        self.engine = self.home / "Engine"
        self.engine.mkdir(parents=True)
        (self.home / "Ifscape.Cli.exe").touch()
        self.sdk = self.root / "SDK 共用"
        for name in web_sdk.REQUIRED:
            target = self.sdk / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(b"fixture")
        (self.sdk / web_sdk.VERSION_FILE).write_text(json.dumps(web_sdk.SDK_VERSION), encoding="utf-8")
        self.enterContext(patch.object(web_sdk, "ROOT", self.engine))
        self.enterContext(patch.dict(os.environ, IFSCAPE_EMSDK=str(self.root / "wrong-sdk")))

    def receipt(self):
        files = {web_sdk.BINDING: sha256(self.home / web_sdk.BINDING)}
        write_json(self.home / "package.json", {"sha256": files})
        return files

    def test_explicit_binding_wins_and_rejects_changed_keys(self):
        web_sdk.bind(self.home, self.sdk, standalone=False)
        self.receipt()
        self.assertEqual(web_sdk.select(), (self.sdk, "shared"))
        self.assertFalse((self.engine / ".local/tools").exists())
        if os.name == "nt":
            with (
                patch.object(toolchain, "vs_root", return_value=None),
                patch("shutil.which", return_value="fixture"),
                patch.object(toolchain, "windows_dxc", side_effect=AssertionError("DXC is Windows-only")),
            ):
                env, _ = toolchain.environment("web")
            self.assertEqual(env["EMSDK"], str(self.sdk))
            self.assertEqual(env["EM_FROZEN_CACHE"], "1")
            self.assertEqual(Path(env["EMSDK_PYTHON"]).name, "emsdk-python.cmd")
        key = self.sdk / "upstream/bin/clang.exe"
        key.write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "关键文件"):
            web_sdk.select()
        key.unlink()
        with self.assertRaisesRegex(ValueError, "clang.exe"):
            web_sdk.select()

    def test_wrong_version_or_redirected_binding_never_falls_back(self):
        web_sdk.bind(self.home, self.sdk, standalone=False)
        self.receipt()
        (self.sdk / web_sdk.VERSION_FILE).write_text('"0.0.1"', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "0.0.1"):
            web_sdk.select()
        path = self.home / web_sdk.BINDING
        write_json(path, {"root": str(self.root / "private")})
        with patch.object(web_sdk, "check", side_effect=AssertionError("read changed target")):
            with self.assertRaisesRegex(ValueError, "设置"):
                web_sdk.select()
        path.unlink()
        with self.assertRaisesRegex(ValueError, "缺失"):
            web_sdk.select()

    def test_independent_binding_is_relative_and_relocatable(self):
        own = self.engine / ".local/tools" / web_sdk.SDK.name
        own.parent.mkdir(parents=True)
        self.sdk.rename(own)
        web_sdk.bind(self.home, own, standalone=True)
        files = self.receipt()
        self.assertNotIn("root", json.loads((self.home / web_sdk.BINDING).read_bytes()))
        relocated = self.root / "relocated"
        self.home.rename(relocated)
        self.assertEqual(
            web_sdk.installed(relocated, files), (relocated / "Engine/.local/tools" / web_sdk.SDK.name, "standalone")
        )

    def test_bootstrap_reuses_configured_sdk_without_activating_or_writing(self):
        with patch("scripts.bootstrap.install_archive") as fetch, patch("subprocess.run") as command:
            with self.assertRaisesRegex(ValueError, "Web SDK"):
                bootstrap.install_web()
            with patch.dict(os.environ, IFSCAPE_EMSDK=str(self.sdk)):
                bootstrap.install_web()
            fetch.assert_not_called()
            command.assert_not_called()
