"""Locate project-local build dependencies without changing the user's environment."""
from __future__ import annotations
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from toolchain.paths import ROOT
from toolchain.build import web_sdk

SDK_VERSION = web_sdk.SDK_VERSION
SDK = web_sdk.SDK
DXC_HINT = (
    "Windows 源码构建需要 DXC。请在 Visual Studio Installer 补装含 DXC 的 Windows 10/11 SDK，"
    "或将 IFSCAPE_DXC 指向本机 x64 版 dxc.exe 的完整路径。"
)


def windows_dxc(env):
    """Prefer the selected toolchain. Never search the current project for a compiler."""
    value = env.get("IFSCAPE_DXC", "").strip()
    if value:
        file = Path(value.strip('"'))
        if file.is_absolute() and file.name.casefold() == "dxc.exe" and file.is_file():
            return file
        raise RuntimeError(f"IFSCAPE_DXC 无效。{file}。{DXC_HINT}")
    if env.get("WINDOWSSDKVERBINPATH"):
        file = Path(env["WINDOWSSDKVERBINPATH"]) / "x64/dxc.exe"
        if file.is_absolute() and file.is_file():
            return file
    if env.get("WINDOWSSDKDIR"):
        root = Path(env["WINDOWSSDKDIR"]) / "bin"
        if root.is_absolute():
            version = env.get("WINDOWSSDKVERSION", "").rstrip("\\/")
            if re.fullmatch(r"\d+(?:\.\d+){3}", version):
                file = root / version / "x64/dxc.exe"
                if file.is_file():
                    return file
            versions = [p for p in root.glob("*") if re.fullmatch(r"\d+(?:\.\d+){3}", p.name)]
            for folder in sorted(versions, key=lambda p: tuple(map(int, p.name.split("."))), reverse=True):
                file = folder / "x64/dxc.exe"
                if file.is_file():
                    return file
    for directory in env.get("PATH", "").split(os.pathsep):
        file = Path(directory.strip('"')) / "dxc.exe"
        if file.is_absolute() and file.is_file():
            return file
    raise RuntimeError(DXC_HINT)


def vs_root() -> Path | None:
    where = Path(os.environ.get("ProgramFiles(x86)", "C:/Program Files (x86)"))
    where /= "Microsoft Visual Studio/Installer/vswhere.exe"
    if not where.exists():
        return None
    path = subprocess.check_output([str(where), "-latest", "-products", "*", "-requires",
                                    "Microsoft.VisualStudio.Component.VC.Tools.x86.x64",
                                    "-property", "installationPath", "-utf8"]).decode("utf-8-sig").strip()
    return Path(path) if path else None


def _stamp(file: Path):
    try:
        return [str(file), file.stat().st_mtime_ns]
    except FileNotFoundError:
        return [str(file), None]


def _vc_checksum(record):
    return hashlib.sha256(json.dumps(record, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _vcvars(vs, env, cache):
    """Cache only build variables, never the inherited shell environment."""
    script = vs / "VC/Auxiliary/Build/vcvars64.bat"
    keys = ("INCLUDE", "EXTERNAL_INCLUDE", "LIB", "LIBPATH", "VCTOOLSINSTALLDIR", "VCTOOLSVERSION",
            "VCINSTALLDIR", "VSINSTALLDIR", "VISUALSTUDIOVERSION", "WINDOWSSDKDIR", "WINDOWSSDKVERSION",
            "WINDOWSSDKVERBINPATH", "UCRTVERSION", "UNIVERSALCRTSDKDIR", "VSCMD_ARG_TGT_ARCH")
    inputs = ["PATH", *keys, "VSCMD_VER", "VSCMD_ARG_HOST_ARCH"]
    signature = hashlib.sha256(json.dumps([env.get(k) for k in inputs]).encode()).hexdigest()
    files = [script, vs / "VC/Auxiliary/Build/Microsoft.VCToolsVersion.default.txt",
             vs / "VC/Tools/MSVC", Path(__file__)]
    if cache and cache.is_file():
        try:
            saved = json.loads(cache.read_bytes())
            if not isinstance(saved, dict):
                raise ValueError("Invalid build environment cache")
            checksum = saved.pop("checksum", None)
            if checksum != _vc_checksum(saved):
                raise ValueError("Incomplete build environment cache")
            variables = saved["variables"]
            sdk = Path(variables["WINDOWSSDKDIR"])
            if (
                saved["input"] == signature
                and set(variables).issubset(keys)
                and sdk.is_absolute()
                and Path(variables["VSINSTALLDIR"]) == vs
                and Path(variables["VCTOOLSINSTALLDIR"]).is_relative_to(vs)
                and variables["VSCMD_ARG_TGT_ARCH"] == "x64"
                and saved["files"] == [_stamp(p) for p in [*files, sdk / "Include", sdk / "Lib"]]
                and all(isinstance(v, str) for v in variables.values())
                and isinstance(saved["prefix"], str)
                and all(Path(p).is_absolute() for p in saved["prefix"].split(os.pathsep) if p)
            ):
                env.update(variables)
                env["PATH"] = saved["prefix"] + env.get("PATH", "")
                return
        except (OSError, ValueError, TypeError, KeyError):
            pass
    original_path = env.get("PATH", "")
    # Only execute the installed Visual Studio script. No project path goes through cmd.
    output = subprocess.check_output(f'cmd.exe /d /u /s /c ""{script}" >nul && set"', env=env).decode("utf-16le")
    for line in output.splitlines():
        key, sep, value = line.partition("=")
        if key and sep and key.upper() in (*keys, "PATH"):
            env[key.upper()] = value
    # VsDevCmd may deduplicate, normalize or reorder inherited PATH entries.
    # Keep its additions only. Apply the same precedence on cold and warm builds.
    inherited = {os.path.normcase(os.path.normpath(p)) for p in original_path.split(os.pathsep)}
    additions = [p for p in env["PATH"].split(os.pathsep)
                 if p and os.path.normcase(os.path.normpath(p)) not in inherited]
    prefix = os.pathsep.join(additions) + os.pathsep if additions else ""
    env["PATH"] = prefix + original_path
    if cache and env.get("WINDOWSSDKDIR"):
        from toolchain.workspace import locations, workspace

        sdk = Path(env["WINDOWSSDKDIR"])
        settings = {"input": signature, "variables": {k: env[k] for k in keys if k in env},
                    "prefix": prefix,
                    "files": [_stamp(p) for p in [*files, sdk / "Include", sdk / "Lib"]]}
        # Simultaneous projects may discover the same compiler before either
        # obtains an engine lock. Publish a complete snapshot in one rename.
        settings["checksum"] = _vc_checksum(settings)
        workspace.guard(cache)
        locations.protect_generated(cache)
        try:
            locations.atomic_json(cache, settings, recheck=lambda: locations.protect_generated(cache))
        except PermissionError:
            # The tools are ready even when a concurrent reader holds the file.
            pass


def environment(platform: str, *, cache: Path | None = None) -> tuple[dict[str, str], list[str]]:
    env = dict(os.environ, PYTHONUTF8="1")
    extra = []
    if sys.platform == "win32":
        vs = vs_root()
        if vs and platform == "windows":
            _vcvars(vs, env, cache)
        if vs:
            tools = vs / "Common7/IDE/CommonExtensions/Microsoft/CMake"
            extra += [tools / "CMake/bin", tools / "Ninja"]
    flags = []
    if platform == "web":
        sdk, mode = web_sdk.select()
        em = sdk / "upstream/emscripten"
        extra += [sdk, em]
        env.update(
            EM_CONFIG=str(sdk / ".emscripten"),
            EMSDK=str(sdk),
            IFSCAPE_SDK_MODE=mode,
            EMSDK_PYTHON=sys.executable,
            PYTHONDONTWRITEBYTECODE="1",
        )
        if sys.platform == "win32":
            # This pinned release ships the complete sysroot. Do not let compiler probes,
            # symbol caches or Python bytecode change even a freshly shared installation.
            env.update(
                EM_FROZEN_CACHE="1",
                EM_CACHE=str(em / "cache"),
                IFSCAPE_BUILD_PYTHON=sys.executable,
                EMSDK_PYTHON=str(Path(__file__).with_name("emsdk-python.cmd")),
            )
        flags.append(f"-DCMAKE_TOOLCHAIN_FILE={(em / 'cmake/Modules/Platform/Emscripten.cmake').as_posix()}")
    env["PATH"] = os.pathsep.join([*(str(p) for p in extra), env.get("PATH", "")])
    for tool in ["cmake", "ninja"] + (["cl"] if platform == "windows" and sys.platform == "win32" else []):
        if not shutil.which(tool, path=env["PATH"]):
            raise RuntimeError(f"{tool} missing. Install Visual Studio Desktop development with C++ and CMake tools.")
    if platform == "windows" and sys.platform == "win32":
        compiler = windows_dxc(env)
        env["IFSCAPE_DXC"] = str(compiler)
        flags.append(f"-DIFSCAPE_DXC:FILEPATH={compiler.as_posix()}")
    return env, flags


def cmake_plan(build, platform, definitions, prepared):
    """Compute the exact command and compiler signature without touching the Ninja cache."""
    env, flags = prepared
    executable = shutil.which("cmake", path=env["PATH"])
    ninja = shutil.which("ninja", path=env["PATH"])
    config = [executable, "-S", str(ROOT), "-B", str(build), "-G", "Ninja",
              "-DCMAKE_BUILD_TYPE=Release", *flags, *definitions]
    variables = (
        "CC",
        "CXX",
        "CFLAGS",
        "CXXFLAGS",
        "LDFLAGS",
        "CL",
        "_CL_",
        "LINK",
        "INCLUDE",
        "LIB",
        "VCTOOLSVERSION",
        "WINDOWSSDKVERSION",
        "EM_CONFIG",
        "EMSDK",
        "EM_CACHE",
        "EM_FROZEN_CACHE",
        "EMSDK_PYTHON",
        "EMCC_CFLAGS",
    )
    tools = [Path(executable), Path(ninja)]
    if platform == "web":
        tools.extend((Path(env["EMSDK"]) / "upstream/emscripten/emcc.py", Path(env["EMSDK_PYTHON"])))
    elif sys.platform == "win32":
        tools.append(Path(shutil.which("cl", path=env["PATH"])))
        dxc = Path(env["IFSCAPE_DXC"])
        tools.extend((dxc, dxc.with_name("dxcompiler.dll"), dxc.with_name("dxil.dll")))
    fingerprint = hashlib.sha256(json.dumps(
        [[_stamp(p) for p in tools], [env.get(k) for k in variables]]).encode()).hexdigest()
    options = hashlib.sha256(json.dumps(config).encode()).hexdigest()
    return config, ninja, fingerprint + "\n" + options + "\n"


def cmake(
    build: Path,
    platform: str,
    definitions: list[str],
    jobs: int,
    target: str | None = None,
    *,
    fresh: bool = False,
    prepared=None,
    incremental=False,
    log=None,
):
    prepared = prepared or environment(platform)
    env = prepared[0]
    config, ninja, signature = cmake_plan(build, platform, definitions, prepared)
    stamp = build / ".ifscape-config"
    configured = True
    if incremental and stamp.is_file() and (build / "build.ninja").is_file() and (build / "CMakeCache.txt").is_file():
        # A different toolchain is not a normal source edit. Regenerate the cache too.
        previous = stamp.read_text(encoding="utf-8", errors="replace")
        fresh |= previous.partition("\n")[0] != signature.partition("\n")[0]
        configured = fresh or previous != signature
    if fresh:
        if b"--fresh" not in subprocess.check_output([config[0], "--help"], env=env):
            raise RuntimeError("Engine version or location changed. Select a new --build-dir or use CMake 3.24+.")
        config.append("--fresh")
    if configured:
        subprocess.run(config, env=env, check=True, stdout=log, stderr=subprocess.STDOUT)
        if incremental:
            stamp.write_text(signature, encoding="ascii", newline="\n")
    # Ninja's RERUN_CMAKE and VERIFY_GLOBS still check CMake code and source membership.
    command = [ninja, "-C", str(build), "-j", str(jobs)]
    if target:
        command.append(target)
    if platform == "windows" and incremental and log is not None and sys.platform == "win32":
        from toolchain.build.retry import run_ninja

        run_ninja(command, env, log)
    else:
        subprocess.run(command, env=env, check=True, stdout=log, stderr=subprocess.STDOUT)
    return configured


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Compile the minimum platform and GPU probe")
    parser.add_argument("platform", choices=["windows", "web"])
    args = parser.parse_args()
    from toolchain.workspace.locations import location
    cmake(location("build") / "probe" / args.platform, args.platform, ["-DIFSCAPE_PROBE_ONLY=ON"], 8)
