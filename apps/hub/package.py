"""Assemble the local Windows Studio workbench from a verified release pair."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import sysconfig
import zipfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from scripts import export
from toolchain.paths import TOOLS
from toolchain.workspace.installation import PACKAGE_TOOLS, core_files
from toolchain.workspace.locations import linked, protect_generated
from toolchain.build.package import sha256
from toolchain.projects.project import BUNDLED_EXAMPLES, ROOT, VERSION, Problem, read_object, write_json
from scripts.evidence import personal, require
from toolchain.build import web_sdk
from toolchain.build.toolchain import SDK, SDK_VERSION


def releases(source, studio):
    """Use the same manifest and exact Studio/Source pairing rules as export."""
    require(source.name == export.SOURCE + ".zip" and studio == source.with_name(export.STUDIO + ".zip"),
            "Keep the original Source and Studio ZIP names and manifests together.")
    info = export.archive_info(source)
    export.check_source(info)
    with zipfile.ZipFile(source) as archive:
        revision = archive.comment.decode("ascii")
        require(re.fullmatch("[0-9a-f]{40}", revision), "Missing Git archive revision")
        wheels = json.loads(archive.read(export.PREFIX + "/scripts/wheels-cp314-win_amd64.json"))
    manifest = source.with_suffix(".manifest.json")
    require(not linked(manifest) and read_object(manifest) == dict(info, version=VERSION, revision=revision),
            "Source manifest mismatch")
    checks = export.studio_component(source.parent, info, revision, create=False)
    return revision, wheels, {source.name: info["sha256"], studio.name: checks[studio.name]}


def extract_engine(source, studio, engine):
    # The Hub is compiled separately. CMake only needs its icon to build a Windows game.
    trees = (
        "engine/",
        "templates/",
        "tests/fixtures/media/",
        "third_party/",
        "toolchain/",
        "licenses/",
        "apps/cli/",
        *(f"examples/{sample}/" for sample in BUNDLED_EXAMPLES),
    )
    files = {
        ".gitattributes",
        "CMakeLists.txt",
        "ifscape.py",
        "apps/__init__.py",
        "apps/hub/branding/ifscape.ico",
        "scripts/requirements.txt",
        "scripts/showcase/launcher.cpp",
    }
    with zipfile.ZipFile(source) as archive:
        for entry in archive.infolist():
            name = entry.filename.removeprefix(export.PREFIX + "/")
            guide = re.fullmatch(r"docs/[a-z][a-z0-9_-]*\.md", name)
            if entry.is_dir() or not (guide or name in files or name.startswith(trees)):
                continue
            target = engine / name
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(entry) as src, target.open("xb") as dst:
                shutil.copyfileobj(src, dst)
    # Keep every member of the verified Studio component, including its test
    # helpers. The installed receipt must still describe the exact component.
    with zipfile.ZipFile(studio) as archive:
        archive.extractall(engine)
    for name, expected in read_object(engine / "Studio.json")["files"].items():
        require(sha256(engine / name) == expected, f"Installed Studio mismatch: {name}")


def copy_tree(source, target, skip=()):
    """Copy only the selected runtime roots, rejecting redirects and local state."""
    require(source.exists() and not linked(source), f"Missing or redirected dependency: {source}")
    if source.is_file():
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
        return

    def ignore(folder, names):
        excluded = set()
        for name in names:
            path = Path(folder) / name
            if (name in skip or name in {".git", "__pycache__", ".pytest_cache", ".cache", ".env"}
                    or name.endswith((".pyc", ".pyo", ".log", ".tmp")) or personal(name)):
                excluded.add(name)
            else:
                require(not linked(path), f"Redirected dependency: {path}")
        return excluded

    shutil.copytree(source, target, ignore=ignore, copy_function=shutil.copyfile)


def python_packages(wheels):
    # Use the installed files named by the pinned wheels. Reject mismatched
    # package versions and omit pip's machine-specific console wrappers.
    modules = ["PIL", "numpy", "numpy.libs", "greenlet", "playwright", "pyee", "typing_extensions.py"]
    versions = {}
    for name in wheels:
        package, version, *_ = name.split("-")
        versions[package] = version
        modules.append(f"{package}-{version}.dist-info")
    for name in modules:
        require((TOOLS / "python" / name).exists(), f"Missing installed package: {name}")
    return modules, versions


def startup_guide(revision: str, *, standalone: bool) -> str:
    sdk = "工作包自带" if standalone else "本机共享"
    return rf"""# 若境中心 · Ifscape Hub

Windows 工作包 v{VERSION} · {revision[:7]} · Web SDK {SDK_VERSION}（{sdk}）

请保留 `Engine` 和 `Runtime` 目录，把工作包放在可写位置。
准备好 Windows x64、.NET Framework、CMake、Ninja 和支持 WebGL 2 的桌面浏览器。
构建 Windows 游戏还需 Visual Studio C++ 桌面开发工具和 Windows SDK。

1. 双击 **Ifscape.exe**，在「开发环境」中点「校验安装」。
2. 点「新建工程」，选择 2D、3D 或「示例工程」。填写名称并确认位置，点「创建并打开工作台」。首次编译可能需要几分钟。
3. 在浏览器里的 Studio 按 **F5** 运行，点击游戏画面开始操作。按 **F8** 暂停并标记，按 **Shift + F5** 停止。

按 **Ctrl + O** 选择已有工程的 `game.json`，只打开可信工程。更多操作见若境中心的「三分钟上手」。
在工作包目录打开 PowerShell，运行 `.\Ifscape.Cli.exe --help` 查看命令，运行 `.\Ifscape.Cli.exe paths --json` 核对资料位置。
升级前请备份工程、存档、设置和反馈。
"""


def build(source, studio, dest, workspace_config=None, *, standalone=False):
    require(sysconfig.get_platform() == "win-amd64" and sys.implementation.name == "cpython"
            and sys.version_info[:2] == (3, 14) and not sysconfig.get_config_var("Py_GIL_DISABLED"),
            "Run with regular Windows CPython 3.14 x64.")
    library = dest.parent / "Projects"
    from toolchain.workspace.workspace import policy
    rules = policy(config=workspace_config)
    rules.guard(dest)
    rules.guard(library)
    require(not dest.exists() and not any(linked(p) for p in (dest, *dest.parents)),
            "Choose a new directory without junctions or symbolic links.")
    protect_generated(dest)
    if workspace_config is not None:
        # Installation-local only. Apply before invoking either executable,
        # without adding machine paths to Source, Studio or package receipts.
        require(rules.root is not None, "Choose a configured workspace root.")
        rules.guard_project(dest)
        rules.guard_project(library)
    require(not linked(library) and (not library.exists() or library.is_dir()) and library != dest,
            "Invalid Projects directory")
    revision, wheels, hashes = releases(source, studio)
    modules, versions = python_packages(wheels)
    runtime = Path(sys.base_prefix)
    runtime_parts = ("python.exe", "pythonw.exe", "python3.dll", "python314.dll", "vcruntime140.dll",
                     "vcruntime140_1.dll", "LICENSE.txt", "DLLs", "Lib", "tcl")
    sdk = web_sdk.source()
    require(not dest.resolve().is_relative_to(sdk), "Choose a workbench outside the shared SDK")
    sdk_parts = ("LICENSE", ".emscripten", "upstream", "node", "python")
    desktop_parts = (
        "build.ps1",
        "package.py",
        "App.cs",
        "Launcher.cs",
        "HubViews.cs",
        "Launcher.xaml",
        "branding/ifscape.ico",
    )
    # The executable and its instructions must match the commit advertised
    # by the pair. A local edit after export is not part of that commit.
    with zipfile.ZipFile(source) as archive:
        for name in desktop_parts:
            path = HERE / name
            member = export.PREFIX + "/" + path.relative_to(ROOT).as_posix()
            require(not linked(path) and member in archive.namelist() and path.read_bytes() == archive.read(member),
                    f"Desktop input differs from Source: {path.name}. Re-export from a matching checkout.")
    for root, parts in ((runtime, runtime_parts), (sdk, sdk_parts), (HERE, desktop_parts)):
        for name in parts:
            require((root / name).exists() and not linked(root / name), f"Missing or linked {root / name}")
    config = (sdk / ".emscripten").read_text(encoding="utf-8")
    require("EM_CONFIG" in config and not re.search(r"[A-Za-z]:[\\/]", config), "Need a relocatable SDK")
    shell = shutil.which("pwsh.exe") or shutil.which("powershell.exe")
    require(shell, "Cannot find PowerShell")
    dest.mkdir(parents=True, exist_ok=False)
    subprocess.run([shell, "-NoProfile", "-NonInteractive", "-File", str(HERE / "build.ps1"),
                    "-Dest", str(dest), "-Version", VERSION], check=True)
    for name in ("Ifscape.exe", "Ifscape.Cli.exe"):
        require((dest / name).is_file() and not linked(dest / name), f"Missing {name}")
    engine = dest / "Engine"
    extract_engine(source, studio, engine)
    for name in runtime_parts:
        copy_tree(runtime / name, dest / "Runtime" / name, {"site-packages", "test", "tests"})
    # A standalone art script can use the same pinned packages as the CLI,
    # even from an independently copied project or after moving the kit.
    packages = dest / "Runtime/Lib/site-packages"
    packages.mkdir(exist_ok=True)
    (packages / "ifscape.pth").write_text("../../../Engine\n../../../Engine/.local/tools/python\n", encoding="ascii")
    tools = engine / PACKAGE_TOOLS
    for name in modules:
        copy_tree(TOOLS / "python" / name, tools / "python" / name,
                  {"direct_url.json", "RECORD"})
    if standalone:
        # The activation config computes paths relative to EM_CONFIG. Keep the prebuilt sysroot.
        for name in sdk_parts:
            skip = {"Scripts", "site-packages"} if name == "python" else {"sanity.txt", "symbol_lists"}
            copy_tree(sdk / name, tools / SDK.name / name, skip)
        sdk = tools / SDK.name
    web_sdk.bind(dest, sdk, standalone=standalone)
    (dest / "README.md").write_text(startup_guide(revision, standalone=standalone), encoding="utf-8", newline="\n")
    if workspace_config is not None:
        own = dest / "userdata/hub/workspace.json"
        write_json(own, {"root": str(rules.root), "exclude": list(map(str, rules.exclude)),
                         "materials": list(map(str, rules.materials)),
                         "ports": {str(path): port for path, port in rules.ports.items()},
                         "sites": {str(path): str(site) for path, site in rules.sites.items()}})
    # The default library is computed by the launcher after extraction. Do not
    # persist an absolute build machine path or touch an existing Projects tree.
    for name in core_files():
        hashes[name] = sha256(dest / name)
    write_json(
        dest / "package.json",
        {
            "version": VERSION,
            "revision": revision,
            "python": sys.version.split()[0],
            "emsdk": SDK_VERSION,
            "sdkMode": "standalone" if standalone else "shared",
            "packages": versions,
            "sha256": hashes,
        },
    )
    print(f"Built Ifscape {VERSION} ({revision[:7]}) at {dest}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ("source", "studio", "dest"):
        parser.add_argument("--" + option, required=True, type=Path)
    parser.add_argument("--standalone", action="store_true", help="include an independent relocatable SDK")
    parser.add_argument("--workspace-config", type=Path, help="apply this machine-local scope before first launch")
    args = parser.parse_args()
    try:
        build(
            args.source.absolute(),
            args.studio.absolute(),
            args.dest.absolute(),
            args.workspace_config.absolute() if args.workspace_config else None,
            standalone=args.standalone,
        )
    except (OSError, ValueError, Problem, zipfile.BadZipFile, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"Desktop package failed: {exc}\n")


if __name__ == "__main__":
    main()
