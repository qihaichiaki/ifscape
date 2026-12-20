"""On-demand local installation checks shared by the desktop packager and Hub."""
from __future__ import annotations

import re
import time

from toolchain.build.identity import CMAKE_FILES
from toolchain.build import lua_players, web_sdk
from toolchain.build.toolchain import SDK_VERSION
from toolchain.workspace import locations, workspace
from toolchain.build.content import ordered_map, sha256
from toolchain.projects.project import BUNDLED_EXAMPLES, RESERVED, STARTER_FILES, Problem, VERSION, read_object

PACKAGE_TOOLS = ".local/tools"
STUDIO_SOURCE_LAUNCHER = "scripts/Studio.cmd"


def studio_launcher(root):
    """Only a standalone installation places the shortcut beside its receipt."""
    return root / ("Studio.cmd" if (root / "Studio.json").is_file() else STUDIO_SOURCE_LAUNCHER)


def packaged_studio_launcher(source: bytes) -> bytes:
    """Relocate the source shortcut to the engine root when assembling the component."""
    entry = rb'"%~dp0..\ifscape.py"'
    if source.count(entry) != 1:
        raise ValueError("Unexpected Studio launcher entry point")
    return source.replace(entry, b'"%~dp0ifscape.py"').replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")


AUTHORING = "Engine/Authoring.json"
RUNTIME_FILES = (
    "python.exe",
    "pythonw.exe",
    "python3.dll",
    "python314.dll",
    "vcruntime140.dll",
    "vcruntime140_1.dll",
    "LICENSE.txt",
)
SOURCE_TREES = (
    "engine/",
    "templates/",
    "tests/fixtures/media/",
    "third_party/",
    "toolchain/",
    "licenses/",
    "apps/cli/",
    *(f"examples/{sample}/" for sample in BUNDLED_EXAMPLES),
)
SOURCE_FILES = {
    ".gitattributes",
    "CMakeLists.txt",
    "ifscape.py",
    "apps/__init__.py",
    "apps/hub/branding/ifscape.ico",
    "scripts/requirements.txt",
    "scripts/showcase/launcher.cpp",
}


def engine_input(name):
    return (
        name in SOURCE_FILES or name.startswith(SOURCE_TREES) or bool(re.fullmatch(r"docs/[a-z][a-z0-9_-]*\.md", name))
    )


def core_files():
    """Fixed entry points and anchors. Component receipts account for their dependencies."""
    return (
        "Ifscape.exe",
        "Ifscape.Cli.exe",
        "README.md",
        *(f"Runtime/{name}" for name in RUNTIME_FILES),
        "Runtime/Lib/site-packages/ifscape.pth",
        web_sdk.BINDING,
        AUTHORING,
        "Engine/Studio.json",
        "Engine/ifscape.py",
        *(f"Engine/{name}" for name in CMAKE_FILES),
        "Engine/apps/hub/branding/ifscape.ico",
        "Engine/apps/cli/app.py",
        "Engine/toolchain/reference/guide.json",
        "Engine/toolchain/build/emsdk-python.cmd",
        "Engine/engine/include/ifscape/ifscape.hpp",
        "Engine/third_party/recastnavigation/Recast/Include/Recast.h",
        "Engine/third_party/recastnavigation/Detour/Include/DetourNavMesh.h",
        "Engine/licenses/README.md",
        *(f"Engine/{name}" for name in STARTER_FILES),
    )


BYTECODE = re.compile(
    r"((?:Runtime/Lib|Engine/(?:toolchain|apps/cli))(?:/[A-Za-z_]\w*)*)/"
    r"__pycache__/([A-Za-z_]\w*)\.cpython-314\.pyc",
    re.ASCII,
)


def authoring_files(doc):
    """Validate the whole inventory before any path from it can be opened."""
    items = doc.get("files")
    if doc.get("version") != VERSION or not isinstance(items, dict) or not items:
        raise Problem("invalid_installation", "创作工具清单不完整。请在新目录解压完整工作包。")
    core = set(core_files())
    seen = {name.casefold() for name in core}
    for name in items:
        parts = name.split("/")
        if any(p.casefold() == "__pycache__" for p in parts) or name.casefold().endswith((".pyc", ".pyo")):
            match = BYTECODE.fullmatch(name)
            source = f"{match[1]}/{match[2]}.py" if match else None
            if source not in items and source not in core:
                raise Problem("invalid_installation", "启动缓存缺少对应的源码或路径无效。请核对原包。", entry=name)
        runtime = (
            name.startswith(("Runtime/Lib/", "Runtime/tcl/", "Runtime/DLLs/", "Engine/.local/tools/python/"))
            or name == "Engine/.local/tools/Ifscape.Mesh.exe"
        )
        if (
            not (runtime or (name.startswith("Engine/") and engine_input(name[7:])))
            or not re.fullmatch(r"[\w./+-]+", name)
            or name.casefold() in seen
            or any(
                not part
                or part.endswith(".")
                or RESERVED.fullmatch(part.split(".")[0])
                or part.casefold() in {".git", "userdata", "feedback"}
                for part in parts
            )
        ):
            raise Problem("invalid_installation", "创作工具清单包含未知或重复路径。请核对原包。", entry=name)
        seen.add(name.casefold())
    return items


def _studio_files(doc):
    # Studio releases use simple portable names in known component roots.
    items = doc.get("files")
    if (doc.get("version") != VERSION or doc.get("component") != "Studio" or not isinstance(items, dict) or
            not {"Studio.cmd", "apps/studio/service.py", "apps/studio/frontend/index.html"} <= items.keys()):
        raise Problem("invalid_installation", "工作台清单不完整。请核对同一提交的工作包。")
    for name in items:
        if name != "Studio.cmd" and not re.fullmatch(
                r"apps/studio/(?:(?:frontend|tests)/)?[a-zA-Z0-9_-][a-zA-Z0-9_.-]*\.(?:md|py|json|css|js|svg|html)", name):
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
    compact = package.get("sdkMode") == "lua"
    if (
        package.get("version") != VERSION
        or package.get("emsdk") != (None if compact else SDK_VERSION)
        or not isinstance(files, dict)
        or not isinstance(package.get("revision"), str)
        or not re.fullmatch("[a-f0-9]{40}", package["revision"])
    ):
        raise Problem("invalid_installation", "版本或安装清单不匹配。请在新目录中核对原包。")

    failures = {}
    checked = 0

    def inspect(entry):
        name, expected = entry
        try:
            file = guard(home / name)
            if not isinstance(expected, str) or not re.fullmatch("[0-9a-f]{64}", expected):
                return "missing_digest"
            if not file.is_file():
                return "missing"
            if sha256(file) != expected:
                return "changed"
        except (OSError, Problem):
            return "unavailable"

    def check(entries):
        nonlocal checked
        # Each worker guards the full path immediately before reading it.
        # Fold in receipt order so diagnostics do not depend on I/O timing.
        for name, issue in zip(entries, ordered_map(inspect, list(entries.items()))):
            if issue:
                failures[name] = issue
            else:
                checked += 1

    anchors = {name: files.get(name) for name in core_files()}
    hosts = package.get("luaPlayers", [])
    if compact or hosts or lua_players.INDEX in files:
        anchors[lua_players.INDEX] = files.get(lua_players.INDEX)
        if hosts not in (["windows"], ["web"], ["windows", "web"]):
            raise Problem("invalid_installation", "工作包未登记所含 Lua 播放器平台。")
        coverage = hosts[0] if len(hosts) == 1 else "all"
        for name in lua_players.names(coverage):
            entry = "Engine/.local/players/" + name
            anchors[entry] = files.get(entry)
    check(anchors)
    if AUTHORING not in failures:
        check(authoring_files(read_object(guard(home / AUTHORING))))
    component = "Engine/Studio.json"
    if component not in failures:
        check(_studio_files(read_object(guard(home / component))))
    if failures:
        raise Problem("installation_changed", f"有 {len(failures)} 个安装项目未通过校验。保留本地改动，在新目录核对同版工作包。",
                      checked=checked, failures=failures, reason="\n".join(list(failures)[:12]))
    if hosts:
        _, inventory = lua_players.verify(
            guard(home / lua_players.INDEX), home / "Engine", digest=files[lua_players.INDEX]
        )
        if inventory.keys() != set(lua_players.names(coverage)):
            raise Problem("invalid_installation", "Lua 播放器覆盖的平台与工作包不匹配。")
    if compact:
        if read_object(guard(home / web_sdk.BINDING)) != {"mode": "lua", "version": None}:
            raise Problem("invalid_web_sdk", "工作包不应绑定外部 Web SDK。")
        web = {"mode": "lua", "root": None, "version": None, "checked": 0}
    else:
        try:
            sdk, mode = web_sdk.installed(home, files)
        except (OSError, ValueError, Problem) as error:
            raise Problem("invalid_web_sdk", f"Web SDK 校验未通过。{error}") from error
        web = {"mode": mode, "root": str(sdk), "version": SDK_VERSION, "checked": len(web_sdk.REQUIRED)}
    return {
        "revision": package["revision"],
        "checked": checked + web["checked"],
        "webSDK": web,
        "luaPlayers": hosts,
        "algorithm": "sha256",
        "elapsedMs": round((time.monotonic() - start) * 1000),
        "scope": "引擎、着色器、第三方库、创作工具、模板、示例、Studio、随附播放器和所配 SDK 关键文件。未校验系统组件或外置工程。",
    }
