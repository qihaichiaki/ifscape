"""Resolve one installed Web toolchain. Only a local workbench carries a machine-specific binding."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from toolchain.build.package import is_link, sha256
from toolchain.paths import ROOT, TOOLS
from toolchain.projects.project import Problem, read_object, write_json

SDK_VERSION = "4.0.16"
SDK = TOOLS / f"emsdk-{SDK_VERSION}"
BINDING = "Engine/.local/web-sdk.json"
VERSION_FILE = "upstream/emscripten/emscripten-version.txt"
# These names come only from the current toolchain. Never follow arbitrary keys from a receipt.
REQUIRED = (
    ".emscripten",
    VERSION_FILE,
    "upstream/emscripten/emcc.py",
    "upstream/bin/clang.exe",
    "upstream/bin/wasm-ld.exe",
    "upstream/bin/wasm-opt.exe",
    "upstream/emscripten/cmake/Modules/Platform/Emscripten.cmake",
    "upstream/emscripten/cache/sysroot_install.stamp",
    "upstream/emscripten/cache/sysroot/lib/wasm32-emscripten/libc.a",
    "node/22.16.0_64bit/bin/node.exe",
    "python/3.13.3_64bit/python.exe",
)


def check(root: Path):
    if not root.is_absolute() or root.resolve() != root:
        raise ValueError(f"Web SDK {SDK_VERSION} 需要未重定向的绝对目录。")
    for name in REQUIRED if sys.platform == "win32" else (".emscripten", VERSION_FILE, "upstream/emscripten/emcc.py"):
        path = root / name
        if not path.is_file() or path.resolve() != path or is_link(path) or not path.stat().st_size:
            raise ValueError(f"Web SDK {SDK_VERSION} 缺少文件或包含链接。请检查 {path}")
    version = (root / VERSION_FILE).read_text(encoding="utf-8").strip()
    if version != json.dumps(SDK_VERSION):
        raise ValueError(f"Web SDK 版本不匹配，需要 {SDK_VERSION}，在 {root} 发现 {version[:48]}。")
    return root


def source():
    chosen = os.environ.get("IFSCAPE_EMSDK")
    if not chosen and not (SDK / VERSION_FILE).exists():
        chosen = os.environ.get("EMSDK")
    return check(Path(chosen) if chosen else SDK)


def fingerprints(root):
    return {name: sha256(root / name) for name in REQUIRED}


def bind(home, root, *, standalone):
    """Only the local package references another installation. A portable copy uses relative layout."""
    check(root)
    data = {"version": SDK_VERSION, "mode": "standalone" if standalone else "shared", "sha256": fingerprints(root)}
    if not standalone:
        data["root"] = str(root)
    write_json(home / BINDING, data)


def installed(home, receipt):
    path = home / BINDING
    if (
        not isinstance(receipt, dict)
        or not path.is_file()
        or path.resolve() != path
        or is_link(path)
        or sha256(path) != receipt.get(BINDING)
    ):
        raise ValueError("工作包 Web SDK 设置缺失或已改变，请使用完整的本机工作包。")
    data = read_object(path)
    if data == {"mode": "lua", "version": None}:
        raise Problem("no_web_compiler", "当前工作包未包含 Web 编译器。Web C++ 工程请使用带 Emscripten 的完整工作包。")
    if data.get("version") != SDK_VERSION or data.get("mode") not in ("standalone", "shared"):
        raise ValueError(f"工作包需要 Web SDK {SDK_VERSION}。")
    if data["mode"] == "shared":
        if not isinstance(data.get("root"), str):
            raise ValueError("工作包未指定共享 Web SDK。")
        root = Path(data["root"])
    else:
        root = home / "Engine/.local/tools" / SDK.name
    if fingerprints(check(root)) != data.get("sha256"):
        raise ValueError(f"Web SDK {SDK_VERSION} 关键文件已改变。请核对 {root}")
    return root, data["mode"]


def select():
    # App.cs clears process overrides. A workbench must not silently switch to a different compiler.
    if ROOT.name.casefold() == "engine" and (ROOT.parent / "Ifscape.Cli.exe").is_file():
        receipt = ROOT.parent / "package.json"
        if receipt.resolve() != receipt or not receipt.is_file() or is_link(receipt):
            raise Problem("invalid_installation", "未找到工作包安装清单。")
        return installed(ROOT.parent, read_object(receipt).get("sha256", {}))
    return source(), "source"
