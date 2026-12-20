"""Assemble the local Windows Studio workbench from a verified release pair."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import sysconfig
import tempfile
import zipfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from scripts import export
from toolchain.paths import TOOLS
from toolchain.workspace.installation import (
    AUTHORING,
    PACKAGE_TOOLS,
    RUNTIME_FILES,
    _studio_files,
    authoring_files,
    core_files,
    engine_input,
)
from toolchain.workspace.locations import linked, protect_generated
from toolchain.build.package import sha256
from toolchain.projects.project import ROOT, VERSION, Problem, read_object, write_json
from scripts.evidence import personal, require
from toolchain.build import lua_players, web_sdk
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
    inputs = set()
    with zipfile.ZipFile(source) as archive:
        for entry in archive.infolist():
            name = entry.filename.removeprefix(export.PREFIX + "/")
            if entry.is_dir() or not engine_input(name):
                continue
            target = engine / name
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(entry) as src, target.open("xb") as dst:
                shutil.copyfileobj(src, dst)
            inputs.add(target)
    # Keep every member of the verified Studio component, including its test
    # helpers. The installed receipt must still describe the exact component.
    with zipfile.ZipFile(studio) as archive:
        archive.extractall(engine)
    for name, expected in read_object(engine / "Studio.json")["files"].items():
        require(sha256(engine / name) == expected, f"Installed Studio mismatch: {name}")
    return inputs


def copy_tree(source, target, skip=(), *, copied=None):
    """Copy only the selected runtime roots, rejecting redirects and local state."""
    require(source.exists() and not linked(source), f"Missing or redirected dependency: {source}")

    def copy(src, dst):
        result = shutil.copyfile(src, dst)
        if copied is not None:
            copied.add(Path(dst))
        return result

    if source.is_file():
        target.parent.mkdir(parents=True, exist_ok=True)
        copy(source, target)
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

    shutil.copytree(source, target, ignore=ignore, copy_function=copy)


def python_packages(wheels, *, native_only=False):
    # Use the installed files named by the pinned wheels. Reject mismatched
    # package versions and omit pip's machine-specific console wrappers.
    modules = ["PIL", "numpy", "numpy.libs"]
    if not native_only:
        modules.extend(["greenlet", "playwright", "pyee", "typing_extensions.py"])
    versions = {}
    for name in wheels:
        package, version, *_ = name.split("-")
        if native_only and package not in ("pillow", "numpy"):
            continue
        versions[package] = version
        modules.append(f"{package}-{version}.dist-info")
    for name in modules:
        require((TOOLS / "python" / name).exists(), f"Missing installed package: {name}")
        if name.endswith(".dist-info"):
            notices = TOOLS / "python" / name / "licenses"
            require(
                not linked(notices) and any(path.is_file() for path in notices.glob("LICENSE*")),
                f"Missing license for {name}. Restore the locked Python wheels before packaging.",
            )
    return modules, versions


def startup_guide(revision: str, *, standalone: bool, lua_only=False, platforms=()) -> str:
    sdk = "不含 Web 编译器" if lua_only else f"Web SDK {SDK_VERSION}（{'工作包自带' if standalone else '本机共享'}）"
    if platforms:
        names = "、".join({"windows": "Windows", "web": "Web"}[p] for p in platforms)
        note = f"随包提供 {names} 的 Lua 播放器。纯 Lua 工程在这些平台上可直接试玩、测试和导出，无需安装编译器。"
        if lua_only and "web" not in platforms:
            note += " 本机精简包不含 Web 播放器和浏览器自动化工具。Studio 的界面在系统浏览器中打开，游戏使用原生窗口。"
        if "windows" not in platforms:
            note += (
                " 只有 Web 播放器。请使用「Web 工作台」，命令行用 studio open 工程路径 --target web，构建和导出选 Web。"
            )
    else:
        note = "请先准备以下系统编译工具。"
    if not standalone and not lua_only:
        note += " 本机版依赖原有 SDK，换电脑请选择独立工作包。"
    # The same links work from apps/hub in a checkout and the root of the installed kit.
    body = (HERE / "WORKSHOP.md").read_text(encoding="utf-8").replace("](../../", "](Engine/")
    body = body.replace("`Runtime/LICENSE.txt`", "[Runtime/LICENSE.txt](Runtime/LICENSE.txt)")
    return f"# 若境中心 · Ifscape Hub\n\nWindows x64 工作包 v{VERSION} · {revision[:7]} · {sdk}\n\n{note}\n\n{body}"


def check_guide_links(dest, guide):
    """The extracted kit may omit files that exist in the source checkout."""
    from urllib.parse import unquote, urlsplit

    for label in re.findall(r"\]\(([^)\n]+)\)", guide):
        link = urlsplit(label)
        if link.scheme or link.netloc or not link.path:
            continue
        path = Path(unquote(link.path))
        require(
            not path.anchor and ".." not in path.parts and (dest / path).is_file(),
            f"Missing workbench guide file: {label}",
        )


def install_players(source, dest):
    """Check the compiler's actual engine inputs against the extracted source pair."""
    index = dest / lua_players.INDEX
    digest, files = lua_players.verify(source / "index.json", dest / "Engine")
    for name in (*files, "index.json"):
        path = index.parent / name
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source / name, path)
    lua_players.verify(index, dest / "Engine", digest=digest)
    prefix = index.parent.relative_to(dest).as_posix()
    return {lua_players.INDEX: digest, **{f"{prefix}/{name}": checksum for name, checksum in files.items()}}


def compile_guide(dest):
    """Build from this extracted revision, in the exact shipped interpreter."""
    subprocess.run(
        [
            dest / "Runtime/python.exe",
            "-I",
            "-S",
            "-B",
            "-X",
            "utf8",
            "-c",
            "import sys;sys.path[:0]=['.', '.local/tools/python'];"
            "from apps.cli.app import parser;from toolchain.reference.catalog import bundle;bundle(parser)",
        ],
        cwd=dest / "Engine",
        check=True,
    )


def compile_launch_modules(dest, inputs):
    """Cache only freshly staged sources. Never copy a packager's local bytecode."""
    sources = [path.relative_to(dest).as_posix() for path in inputs if path.suffix == ".py"]
    result = subprocess.run(
        [dest / "Runtime/python.exe", "-I", "-S", "-B", "-X", "utf8", HERE / "bytecode.py"],
        cwd=dest,
        input=json.dumps(sources),
        stdout=subprocess.PIPE,
        check=True,
        encoding="utf-8",
    )
    generated = set(json.loads(result.stdout))
    require(
        {"Engine/apps/cli/__pycache__/app.cpython-314.pyc", "Runtime/Lib/__pycache__/argparse.cpython-314.pyc"}
        <= generated,
        "The staged Python runtime did not compile the CLI.",
    )
    return generated


def portable_zip(root, archive, expected):
    """Write only this assembly's explicit inputs. Never walk project libraries or local state."""
    require(
        archive.suffix.casefold() == ".zip"
        and not archive.exists()
        and not archive.is_relative_to(root)
        and not any(linked(path) for path in (archive, *archive.parents)),
        "Choose a new ZIP outside the kit.",
    )
    archive.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".ifscape-zip-", dir=archive.parent) as tmp:
        staged = Path(tmp) / archive.name
        written = {}
        with zipfile.ZipFile(staged, "x") as output:
            for name, digest in sorted(expected.items()):
                require(
                    not personal(name)
                    and "\\" not in name
                    and ":" not in name
                    and all(p not in ("", ".", "..") and not p.endswith((".", " ")) for p in name.split("/")),
                    f"Unsafe workbench member: {name}",
                )
                source = root / name
                require(
                    source.is_file() and not linked(source) and source.resolve() == source,
                    f"Missing or redirected workbench file: {name}",
                )
                entry = zipfile.ZipInfo("Ifscape/" + name)
                entry.compress_type = zipfile.ZIP_DEFLATED
                entry.compress_level = 3
                entry.file_size = source.stat().st_size
                checksum = hashlib.sha256()
                with source.open("rb") as src, output.open(entry, "w") as dst:
                    for block in iter(lambda: src.read(1024 * 1024), b""):
                        checksum.update(block)
                        dst.write(block)
                require(digest is None or digest == checksum.hexdigest(), f"Changed while packing: {name}")
                written[entry.filename] = {"bytes": entry.file_size, "sha256": checksum.hexdigest()}
        info = export.archive_info(staged)
        require(info["files"] == written, "Re-reading the portable archive gave a different inventory.")
        if os.name == "nt":
            staged.rename(archive)  # no replacement, even for a concurrent packager
        else:
            os.link(staged, archive)
    return info


def build(source, studio, dest, workspace_config=None, *, standalone=False, archive=None, players=None, lua_only=False):
    require(sysconfig.get_platform() == "win-amd64" and sys.implementation.name == "cpython"
            and sys.version_info[:2] == (3, 14) and not sysconfig.get_config_var("Py_GIL_DISABLED"),
            "Run with regular Windows CPython 3.14 x64.")
    require(
        not lua_only or (players is not None and not standalone), "--lua-only needs --players and omits --standalone."
    )
    library = dest.parent / "Projects"
    from toolchain.workspace.workspace import policy
    rules = policy(config=workspace_config)
    rules.guard(dest)
    rules.guard(library)
    if archive is not None:
        require(
            (standalone or lua_only) and workspace_config is None,
            "A portable ZIP needs --standalone or --lua-only, and no --workspace-config.",
        )
        archive = rules.guard(archive)
        protect_generated(archive)
        require(
            archive.suffix.casefold() == ".zip"
            and not archive.exists()
            and not any(archive.is_relative_to(path) for path in (dest, library)),
            "Choose a new ZIP outside the kit and project library.",
        )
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
    platforms = []
    if players is not None:
        players = rules.guard(players)
        _, hosts = lua_players.verify(players / "index.json", ROOT)
        platforms = [p for p in lua_players.PROGRAMS if any(k.startswith(p + "/") for k in hosts)]
    modules, versions = python_packages(wheels, native_only=lua_only and platforms == ["windows"])
    runtime = Path(sys.base_prefix)
    runtime_parts = (*RUNTIME_FILES, "DLLs", "Lib", "tcl")
    sdk = None if lua_only else web_sdk.source()
    sdk_parts = ("LICENSE", ".emscripten", "upstream", "node", "python")
    desktop_parts = (
        "build.ps1",
        "WORKSHOP.md",
        "package.py",
        "bytecode.py",
        "players.py",
        "App.cs",
        "Launcher.cs",
        "HubViews.cs",
        "PlayerSettings.cs",
        "Launcher.xaml",
        "branding/ifscape.ico",
    )
    # The executable and its instructions must match the commit advertised
    # by the pair. A local edit after export is not part of that commit.
    with zipfile.ZipFile(source) as inputs:
        for name in desktop_parts:
            path = HERE / name
            member = export.PREFIX + "/" + path.relative_to(ROOT).as_posix()
            require(
                not linked(path) and member in inputs.namelist() and path.read_bytes() == inputs.read(member),
                f"Desktop input differs from Source: {path.name}. Re-export from a matching checkout.",
            )
    for root, parts in ((runtime, runtime_parts), (sdk, sdk_parts), (HERE, desktop_parts)):
        if root is None:
            continue
        for name in parts:
            require((root / name).exists() and not linked(root / name), f"Missing or linked {root / name}")
    if sdk:
        require(not dest.resolve().is_relative_to(sdk), "Choose a workbench outside the shared SDK")
        require(archive is None or not archive.is_relative_to(sdk), "Choose a ZIP outside the shared SDK.")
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
    inputs = extract_engine(source, studio, engine)
    player_files = install_players(players, dest) if players else {}
    hashes.update(player_files)
    for name in runtime_parts:
        copy_tree(runtime / name, dest / "Runtime" / name, {"site-packages", "test", "tests"}, copied=inputs)
    # A standalone art script can use the same pinned packages as the CLI,
    # even from an independently copied project or after moving the kit.
    packages = dest / "Runtime/Lib/site-packages"
    packages.mkdir(exist_ok=True)
    (packages / "ifscape.pth").write_text("../../../Engine\n../../../Engine/.local/tools/python\n", encoding="ascii")
    tools = engine / PACKAGE_TOOLS
    from toolchain.build import cluster_compiler

    geometry = tools / cluster_compiler.PROGRAM
    geometry.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(cluster_compiler.compiler(engine), geometry)
    inputs.add(geometry)
    for name in modules:
        copy_tree(TOOLS / "python" / name, tools / "python" / name, {"direct_url.json", "RECORD"}, copied=inputs)
    compile_guide(dest)
    names = {file.relative_to(dest).as_posix() for file in inputs} - set(core_files())
    names.update(compile_launch_modules(dest, inputs))
    receipt = {"version": VERSION, "files": {name: sha256(dest / name) for name in sorted(names)}}
    authoring_files(receipt)
    write_json(dest / AUTHORING, receipt)
    sdk_files = set() if archive is not None else None
    if standalone:
        # The activation config computes paths relative to EM_CONFIG. Keep the prebuilt sysroot.
        for notice in (
            "upstream/emscripten/LICENSE",
            "node/22.16.0_64bit/bin/LICENSE",
            "python/3.13.3_64bit/LICENSE.txt",
        ):
            require((sdk / notice).is_file(), f"Missing SDK license: {notice}")
        for name in sdk_parts:
            skip = {"Scripts", "site-packages"} if name == "python" else {"sanity.txt", "symbol_lists"}
            copy_tree(sdk / name, tools / SDK.name / name, skip, copied=sdk_files)
        sdk = tools / SDK.name
    if lua_only:
        write_json(dest / web_sdk.BINDING, {"mode": "lua", "version": None})
    else:
        web_sdk.bind(dest, sdk, standalone=standalone)
    guide = startup_guide(revision, standalone=standalone, lua_only=lua_only, platforms=platforms)
    check_guide_links(dest, guide)
    (dest / "README.md").write_text(guide, encoding="utf-8", newline="\n")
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
            "emsdk": None if lua_only else SDK_VERSION,
            "sdkMode": "lua" if lua_only else "standalone" if standalone else "shared",
            "luaPlayers": platforms,
            "packages": versions,
            "sha256": hashes,
        },
    )
    print(f"Built Ifscape {VERSION} ({revision[:7]}) at {dest}")
    if archive is not None:
        members = {name: hashes[name] for name in core_files()}
        members.update(player_files)
        members.update(receipt["files"])
        members.update(_studio_files(read_object(engine / "Studio.json")))
        members.update({file.relative_to(dest).as_posix(): None for file in sdk_files})
        members["package.json"] = sha256(dest / "package.json")
        info = portable_zip(dest, archive, members)
        print(f"Verified {archive} ({len(info['files'])} files, {info['bytes']} bytes, SHA-256 {info['sha256']})")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ("source", "studio", "dest"):
        parser.add_argument("--" + option, required=True, type=Path)
    parser.add_argument("--standalone", action="store_true", help="include an independent relocatable SDK")
    parser.add_argument("--players", type=Path, help="include verified precompiled Lua hosts from players.py")
    parser.add_argument("--lua-only", action="store_true", help="omit Emscripten, requires --players")
    parser.add_argument("--archive", type=Path, help="also save a new portable ZIP with --standalone or --lua-only")
    parser.add_argument("--workspace-config", type=Path, help="apply this machine-local scope before first launch")
    args = parser.parse_args()
    try:
        build(
            args.source.absolute(),
            args.studio.absolute(),
            args.dest.absolute(),
            args.workspace_config.absolute() if args.workspace_config else None,
            standalone=args.standalone,
            archive=args.archive.absolute() if args.archive else None,
            players=args.players.absolute() if args.players else None,
            lua_only=args.lua_only,
        )
    except (OSError, ValueError, Problem, zipfile.BadZipFile, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"Desktop package failed: {exc}\n")


if __name__ == "__main__":
    main()
