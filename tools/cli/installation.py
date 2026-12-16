"""On-demand local installation checks shared by the desktop packager and Hub."""
from __future__ import annotations

import re
import time

from tools.toolchain import SDK_VERSION
from . import locations, workspace
from .package import sha256
from .project import Problem, VERSION, read_object


def core_files():
    """Fixed, installation-relative inputs. Never follow a receipt to other roots."""
    return (
        "Ifscape.exe", "Ifscape.Cli.exe", "README.md",
        "Runtime/python.exe", "Runtime/python314.dll",
        f"Engine/.tools/emsdk-{SDK_VERSION}/upstream/bin/clang.exe",
        f"Engine/.tools/emsdk-{SDK_VERSION}/upstream/emscripten/emcc.py",
        f"Engine/.tools/emsdk-{SDK_VERSION}/.emscripten",
        "Engine/Studio.json", "Engine/CMakeLists.txt", "Engine/ifscape.py",
        "Engine/tools/build.py", "Engine/tools/toolchain.py",
        *(f"Engine/tools/cli/{module}.py" for module in (
            "app", "commands", "hub", "installation", "inventory", "live", "live_status",
            "locations", "package", "project", "recent", "sessions", "storage", "studio", "web",
            "web_preview", "windows_process", "workspace")),
        *(f"Engine/templates/{template}/{asset}" for template in ("basic2d", "basic3d")
          for asset in ("game.json", "assets/scripts/main.lua", "scenes/main.json", "tests/initial.json")),
        *(f"Engine/templates/{template}/game.json" for template in ("2d", "3d", "lua", "platformer")),
    )


def _studio_files(doc):
    # Only the verified Studio component can expand the fixed list. Its
    # release files all use simple portable names in known component roots.
    items = doc.get("files")
    if (doc.get("version") != VERSION or doc.get("component") != "Studio" or not isinstance(items, dict) or
            not {"Studio.cmd", "studio/service.py", "studio/web/index.html"} <= items.keys()):
        raise Problem("invalid_installation", "工作台清单不完整。请核对同一提交的工作包。")
    for name in items:
        if name != "Studio.cmd" and not re.fullmatch(
                r"studio/(?:(?:web|tests)/)?[a-zA-Z0-9_-][a-zA-Z0-9_.-]*\.(?:md|py|json|css|js|svg|html)", name):
            raise Problem("invalid_installation", "工作台清单包含未识别的条目。请核对原包。")
    return {"Engine/" + name: digest for name, digest in items.items()}


def verify():
    start = time.monotonic()
    home = locations.home()
    guard = workspace.policy().guard_project
    manifest = guard(home / "package.json")
    if not manifest.is_file():
        raise Problem("no_installation", "未找到安装清单。请在工作包中使用随附的 Ifscape.Cli.exe。")
    package = read_object(manifest)
    files = package.get("sha256")
    if (package.get("version") != VERSION or package.get("emsdk") != SDK_VERSION or
            not isinstance(files, dict) or not isinstance(package.get("revision"), str) or
            not re.fullmatch("[a-f0-9]{40}", package["revision"])):
        raise Problem("invalid_installation", "版本或安装清单不匹配。请在新目录中核对原包。")

    failures = {}
    checked = 0

    def check(name, expected):
        nonlocal checked
        try:
            file = guard(home / name)
            if not isinstance(expected, str) or not re.fullmatch("[0-9a-f]{64}", expected):
                failures[name] = "missing_digest"
            elif not file.is_file():
                failures[name] = "missing"
            elif sha256(file) != expected:
                failures[name] = "changed"
            else:
                checked += 1
        except (OSError, Problem):
            failures[name] = "unavailable"

    for name in core_files():
        check(name, files.get(name))
    component = "Engine/Studio.json"
    if component not in failures:
        for name, digest in _studio_files(read_object(guard(home / component))).items():
            check(name, digest)
    if failures:
        raise Problem("installation_changed", f"有 {len(failures)} 个安装项目未通过校验。保留本地改动，在新目录核对同版工作包。",
                      checked=checked, failures=failures, reason="\n".join(list(failures)[:12]))
    return {"revision": package["revision"], "checked": checked, "algorithm": "sha256",
            "elapsedMs": round((time.monotonic() - start) * 1000),
            "scope": "工作包关键文件及 Studio 组件。未检查整个 SDK、系统组件或外置工程。"}
