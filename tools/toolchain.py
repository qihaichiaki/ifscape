"""Locate project-local build dependencies without changing the user's environment."""
from __future__ import annotations
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
SDK_VERSION = "4.0.16"
SDK = ROOT / ".tools" / f"emsdk-{SDK_VERSION}"


def vs_root() -> Path | None:
    where = Path(os.environ.get("ProgramFiles(x86)", "C:/Program Files (x86)"))
    where /= "Microsoft Visual Studio/Installer/vswhere.exe"
    if not where.exists():
        return None
    path = subprocess.check_output([str(where), "-latest", "-products", "*", "-requires",
                                    "Microsoft.VisualStudio.Component.VC.Tools.x86.x64",
                                    "-property", "installationPath", "-utf8"]).decode("utf-8-sig").strip()
    return Path(path) if path else None


def environment(platform: str) -> tuple[dict[str, str], list[str]]:
    env = dict(os.environ)
    extra = []
    if sys.platform == "win32":
        vs = vs_root()
        if vs and platform == "windows":
            vcvars = vs / "VC/Auxiliary/Build/vcvars64.bat"
            # Only execute the bundled environment script. Keep the build path out of cmd.exe.
            output = subprocess.check_output(
                f'cmd.exe /d /u /s /c ""{vcvars}" >nul && set"', env=env
            ).decode("utf-16le")
            for line in output.splitlines():
                key, sep, value = line.partition("=")
                if key and sep:
                    env[key.upper()] = value
        if vs:
            tools = vs / "Common7/IDE/CommonExtensions/Microsoft/CMake"
            extra += [tools / "CMake/bin", tools / "Ninja"]
    flags = []
    if platform == "web":
        sdk = Path(os.environ.get("IFSCAPE_EMSDK", SDK))
        if not (sdk / "upstream/emscripten/emcc.py").exists():
            sdk = Path(os.environ.get("EMSDK", SDK))
        em = sdk / "upstream/emscripten"
        if not (em / "emcc.py").is_file():
            raise RuntimeError("Install Emscripten with python tools/bootstrap.py --web or set IFSCAPE_EMSDK")
        extra += [sdk, em]
        if (sdk / ".emscripten").exists():
            env["EM_CONFIG"] = str(sdk / ".emscripten")
        env["EMSDK"] = str(sdk)
        env["EMSDK_PYTHON"] = sys.executable
        flags.append(f"-DCMAKE_TOOLCHAIN_FILE={(em / 'cmake/Modules/Platform/Emscripten.cmake').as_posix()}")
    env["PATH"] = os.pathsep.join([*(str(p) for p in extra), env.get("PATH", "")])
    for tool in ["cmake", "ninja"] + (["cl"] if platform == "windows" and sys.platform == "win32" else []):
        if not shutil.which(tool, path=env["PATH"]):
            raise RuntimeError(f"{tool} missing. Install Visual Studio Desktop development with C++ and CMake tools.")
    return env, flags


def cmake(build: Path, platform: str, definitions: list[str], jobs: int, target: str | None = None,
          *, fresh: bool = False):
    env, flags = environment(platform)
    executable = shutil.which("cmake", path=env["PATH"])
    config = [executable, "-S", str(ROOT), "-B", str(build), "-G", "Ninja",
              "-DCMAKE_BUILD_TYPE=Release", *flags, *definitions]
    if fresh:
        if b"--fresh" not in subprocess.check_output([executable, "--help"], env=env):
            raise RuntimeError("Engine version or location changed. Select a new --build-dir or use CMake 3.24+.")
        config.append("--fresh")
    subprocess.run(config, env=env, check=True)
    command = [executable, "--build", str(build), "--parallel", str(jobs)]
    if target:
        command += ["--target", target]
    subprocess.run(command, env=env, check=True)


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Compile the minimum platform and GPU probe")
    parser.add_argument("platform", choices=["windows", "web"])
    args = parser.parse_args()
    cmake(ROOT / "build/probe" / args.platform, args.platform, ["-DIFSCAPE_PROBE_ONLY=ON"], 8)
