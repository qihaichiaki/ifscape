"""Check the same tools as a build, without opening a project or installing anything."""

from __future__ import annotations

from pathlib import Path
import re
import shutil
import subprocess
import sys

from toolchain.paths import ROOT, TOOLS
from toolchain.projects.project import Problem


TARGETS = {
    "windows": ("windows", "fonts"),
    "studio": ("windows", "fonts", "browser", "studio"),
    "studio-windows": ("windows", "fonts", "browser", "studio"),
    "windows-cpp": ("windows-cpp", "fonts"),
    "web": ("web", "fonts"),
    "web-cpp": ("web-cpp", "fonts"),
    "studio-web": ("web", "fonts", "browser", "studio"),
    "web-test": ("web", "fonts", "browser", "playwright"),
    "art": ("fonts", "numpy"),
}
BUILD_HINT = "安装 CMake 3.22 或更高版本和 Ninja，将两者的可执行文件目录加入 PATH 后重新启动若境中心。"
NATIVE_HINT = (
    "在 Visual Studio Installer 中选择「使用 C++ 的桌面开发」，包含 MSVC x64、"
    "Windows SDK（Windows 10 或 11，含 DXC）和 CMake 工具。"
)
PACKAGE_HINT = "请在新目录完整解压同一版本的工作包，再运行 Ifscape.Cli.exe hub verify。"


def _binary(env, name):
    found = shutil.which(name, path=env["PATH"])
    if not found:
        raise RuntimeError(f"未找到 {name}。")
    return found


def _versions(env):
    versions = []
    for name in ("cmake", "ninja"):
        binary = _binary(env, name)
        output = subprocess.check_output(
            [binary, "--version"], env=env, cwd=ROOT, timeout=10, stderr=subprocess.STDOUT
        ).decode("utf-8", errors="replace")
        version = re.search(r"(\d+)\.(\d+)(?:\.\d+)?", output[:100])
        if not version or (name == "cmake" and tuple(map(int, version.groups())) < (3, 22)):
            raise RuntimeError(f"请检查 {name} 版本。{output[:80].strip()}")
        versions.append(f"{name} {version[0]}    {binary}")
    return versions


def _build(platform):
    from toolchain.build import toolchain

    env, _ = toolchain.environment(platform)
    lines = _versions(env)
    if platform == "web":
        mode = {"standalone": "随包", "shared": "共享", "source": "源码环境"}.get(env["IFSCAPE_SDK_MODE"], "")
        return [f"Emscripten {toolchain.SDK_VERSION} · {mode}    {env['EMSDK']}", *lines]
    if sys.platform != "win32":
        raise RuntimeError("Windows 原生开发需要 Windows x64 主机。")
    compiler = _binary(env, "cl")
    _binary(env, "link")
    _binary(env, "rc")
    for key, names in (("INCLUDE", ("Windows.h", "stdio.h")), ("LIB", ("kernel32.lib", "ucrt.lib"))):
        folders = [Path(value.strip('"')) for value in env.get(key, "").split(";") if value]
        for name in names:
            if not any((folder / name).is_file() for folder in folders):
                raise RuntimeError(f"Windows SDK 缺少 {name}，请核对 {key}。")
    sdk = env.get("WINDOWSSDKVERSION", "").strip("\\")
    dxc = env["IFSCAPE_DXC"]
    try:
        result = subprocess.run([dxc, "--version"], env=env, capture_output=True, timeout=10, check=True)
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError(f"无法运行 {dxc}。请检查同目录下的 dxcompiler.dll、dxil.dll。{toolchain.DXC_HINT}") from exc
    version = result.stdout.decode("utf-8", "replace").strip().replace("\n", " ")[:150]
    return [f"MSVC    {compiler}", f"Windows SDK    {sdk}", f"DXC    {dxc}    {version}", *lines]


def _browser():
    from toolchain.sessions.web import browser_path

    binary = browser_path()
    if not binary:
        raise RuntimeError("未找到本机 Chrome、Edge 或 Chromium。")
    return [binary]


def _studio():
    for name in ("apps/studio/service.py", "apps/studio/frontend/index.html", "apps/studio/frontend.lock.json"):
        if not (ROOT / name).is_file():
            raise RuntimeError(f"缺少 {name}")
    return [str(ROOT / "apps/studio")]


def _package(name):
    # Import the binary plugins as well. A copied .dist-info folder alone is not enough.
    directory = str(TOOLS / "python")
    sys.path.insert(0, directory)
    try:
        if name == "fonts":
            from PIL import ImageFont

            font = ROOT / "third_party/fonts/NotoSansSC.ttf"
            ImageFont.truetype(str(font), 12)
            return [str(ImageFont.__file__), str(font)]
        if name == "playwright":
            from playwright import sync_api

            return [str(sync_api.__file__)]
        import numpy

        return [f"NumPy {numpy.__version__}    {numpy.__file__}"]
    finally:
        sys.path.remove(directory)


def inspect_tools(*, installed, players=(), compact=False):
    """Report independent capabilities, including optional compiler tools."""
    tools = []
    python_hint = PACKAGE_HINT if installed else "请按源码指引准备 scripts/requirements.txt 中的 Python 依赖。"

    def probe(key, title, check, hint, *, optional=False):
        try:
            lines = check()
            tools.append({"id": key, "title": title, "ready": True, "detail": "\n".join(lines)})
        except (OSError, ValueError, RuntimeError, ImportError, Problem, subprocess.SubprocessError) as exc:
            tools.append({"id": key, "title": title, "ready": False, "detail": str(exc), "remedy": hint})
        if optional:
            tools[-1]["optional"] = True

    def hosts(platform):
        from toolchain.build import lua_players

        digest = lua_players.installed()
        if not digest:
            raise RuntimeError("当前安装未登记 Lua 播放器。")
        _, files = lua_players.verify(ROOT.parent / lua_players.INDEX, ROOT, digest=digest, platform=platform)
        if not files:
            raise RuntimeError("当前安装缺少对应平台的 Lua 播放器。")
        return ["测试、共创、正式版已校验。纯 Lua 工程无需编译器。"]

    web_hint = (
        "请使用带 Web 编译器的完整工作包。"
        if compact
        else BUILD_HINT + (PACKAGE_HINT if installed else "请检查 IFSCAPE_EMSDK 和 SDK 版本。")
    )
    for platform, title, hint in (("windows", "Windows", NATIVE_HINT), ("web", "Web", web_hint)):
        if platform in players:
            probe(platform, title + " · Lua 播放器", lambda: hosts(platform), PACKAGE_HINT)
            probe(platform + "-cpp", title + " · C++ 编译", lambda: _build(platform), hint, optional=True)
        else:
            if compact:
                hint = (
                    "Web Lua 创作请选择双平台包，C++ 请选择带 Web 编译器的完整工作包。"
                    if platform == "web"
                    else "Windows Lua 创作请选择原生包或双平台包。" + NATIVE_HINT
                )
            probe(platform, title + " 构建", lambda: _build(platform), hint, optional=compact)
    probe(
        "browser", "预览浏览器", _browser, "安装支持 WebGL 2 的 Edge 或 Chrome，或设置 IFSCAPE_BROWSER 指向本机浏览器。"
    )
    probe("studio", "Studio 编辑器", _studio, PACKAGE_HINT if installed else "请使用包含 Studio 的同版源码或组件。")
    probe("fonts", "Pillow 和中文字库", lambda: _package("fonts"), python_hint)
    probe("numpy", "模型与贴图制作", lambda: _package("numpy"), python_hint)
    native = compact and "web" not in players
    probe(
        "playwright",
        "Web 自动回放",
        lambda: _package("playwright"),
        "Web 自动回放请选择双平台包。" if native else python_hint,
        optional=native,
    )
    missing = {tool["id"] for tool in tools if not tool["ready"]}
    targets = {}
    for target, required in TARGETS.items():
        if target.endswith("-cpp") and target[:-4] not in players:
            required = TARGETS[target[:-4]]
        blocked = [key for key in required if key in missing]
        targets[target] = {"ready": not blocked, "blockedBy": blocked}
    return {"checks": tools, "targets": targets}
