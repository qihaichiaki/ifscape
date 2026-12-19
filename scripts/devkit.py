"""Pack or restore the project-local CPython 3.14 x64 and Emscripten dependencies offline."""
from __future__ import annotations

import argparse
from contextlib import nullcontext
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import sysconfig
import tempfile
import zipfile

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.bootstrap import (
    BASE,
    DOWNLOADS,
    ROOT,
    SDK,
    SDK_SHA256,
    SDK_URL,
    SDK_VERSION,
    WIN64,
    digest,
    existing_web,
    install_archive,
    install_web,
)
from toolchain.paths import DEPENDENCIES, TOOLS
from toolchain.projects.project import scratch_dir
from toolchain.workspace.locations import linked, protect_generated

WHEELS = DEPENDENCIES / "wheels-cp314-win_amd64"
LOCK = json.loads((ROOT / "scripts/wheels-cp314-win_amd64.json").read_text(encoding="utf-8"))


def inputs():
    return {
        f"sdk/emsdk-{SDK_VERSION}.zip": SDK_SHA256,
        **{f"sdk/{name}": checksum for name, (_, _, checksum) in WIN64.items()},
        **{f"wheels/{name}": checksum for name, checksum in LOCK.items()},
    }


def cache_path(name):
    # Only names from the source lock are used as paths.
    folder, filename = name.split("/")
    if folder == "wheels":
        return WHEELS / filename
    return (DOWNLOADS if filename.startswith("emsdk-") else SDK / "downloads") / filename


def prepare(archive: Path):
    """Build directly from the locked upstream inputs, without a pre-existing SDK or wheel cache."""
    compatible()
    protect_generated(archive)
    if archive.exists() or archive.is_symlink():
        raise FileExistsError(f"Choose a new file: {archive}")
    with tempfile.TemporaryDirectory(dir=scratch_dir(), prefix="kit-source-") as tmp:
        root = Path(tmp)
        requirements = root / "wheels.txt"
        pins = []
        for name, checksum in LOCK.items():
            package, version, *_ = name.split("-")
            pins.append(f"{package}=={version} --hash=sha256:{checksum}")
        requirements.write_text("\n".join(pins) + "\n", encoding="ascii")
        subprocess.run(
            [
                sys.executable,
                "-m",
                "pip",
                "--isolated",
                "download",
                "--disable-pip-version-check",
                "--no-cache-dir",
                "--no-deps",
                "--only-binary=:all:",
                "--require-hashes",
                "-r",
                requirements,
                "--dest",
                root / "wheels",
            ],
            check=True,
        )
        install_archive(SDK_URL, root / "sdk" / f"emsdk-{SDK_VERSION}.zip", SDK_SHA256)
        for name, (path, size, sha) in WIN64.items():
            install_archive(BASE + path, root / "sdk" / name, sha, size, cache=root)
        pack(archive, root)


def compatible():
    if (sysconfig.get_platform() != "win-amd64" or sys.implementation.name != "cpython"
            or sys.version_info[:2] != (3, 14) or sysconfig.get_config_var("Py_GIL_DISABLED")):
        raise RuntimeError("This offline cache needs standard CPython 3.14 x64 for Windows. "
                           "For another Python version use scripts/bootstrap.py --python --web.")


def notices():
    files = sorted((ROOT / "licenses").glob("*"))
    return {item.relative_to(ROOT).as_posix(): item for item in files if item.is_file()}


def pack(archive, local=None):
    compatible()
    files = inputs()
    for name, expected in files.items():
        source = local / name if local else cache_path(name)
        if not source.is_file() or digest(source) != expected:
            raise RuntimeError(
                f"Missing or changed {name}. Run 'python scripts/devkit.py prepare .local/dependencies/DevKit.zip' "
                "with a new archive path."
            )
    protect_generated(archive)
    archive.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive, "x", compression=zipfile.ZIP_STORED) as z:
        for name in sorted(files):
            info = zipfile.ZipInfo(name, (2026, 1, 1, 0, 0, 0))
            source_path = local / name if local else cache_path(name)
            with source_path.open("rb") as source, z.open(info, "w") as target:
                shutil.copyfileobj(source, target, 1 << 20)
        for name, item in notices().items():
            z.writestr(zipfile.ZipInfo(name), item.read_bytes())


def install_path(name):
    target = cache_path(name)
    if not target.is_relative_to(ROOT) or target.resolve() != target or linked(target):
        raise ValueError(f"Redirected project cache at {name}")
    protect_generated(target)
    return target


def verify(archive, install=False, *, reuse=False):
    files = inputs()
    if install:
        compatible()
    # Only install needs a scratch directory. A preflight can use a read-only checkout.
    staging = tempfile.TemporaryDirectory(dir=scratch_dir(), prefix="kit-") if install else nullcontext()
    with zipfile.ZipFile(archive) as z, staging as folder:
        names = z.namelist()
        notes = notices()
        if len(set(names)) != len(names) or set(names) != files.keys() | notes.keys():
            raise ValueError("Missing, extra or repeated offline kit entries")
        for name, path in notes.items():
            if z.getinfo(name).file_size != path.stat().st_size or z.read(name) != path.read_bytes():
                raise ValueError(f"Changed DevKit notice: {name}")
        pending = {}
        for name, expected in files.items():
            with z.open(name) as stream:
                if not install or (reuse and name.startswith("sdk/")):
                    actual = hashlib.file_digest(stream, "sha256").hexdigest()
                else:
                    # Stage every locked entry before touching any destination.
                    candidate = Path(folder) / name
                    candidate.parent.mkdir(exist_ok=True)
                    with candidate.open("xb") as output:
                        shutil.copyfileobj(stream, output, 1 << 20)
                    actual = digest(candidate)
                    target = install_path(name)
                    if not target.exists():
                        pending[name] = candidate
                    elif not target.is_file() or digest(target) != expected:
                        raise FileExistsError(f"{name} differs from the verified cache. Use a clean checkout.")
            if actual != expected:
                raise ValueError(f"Wrong SHA-256 for {name}")
        for name, candidate in pending.items():
            target = install_path(name)
            target.parent.mkdir(parents=True, exist_ok=True)
            with candidate.open("rb") as source, target.open("xb") as out:
                shutil.copyfileobj(source, out, 1 << 20)
    return len(files)


def restore():
    subprocess.run([sys.executable, "-m", "pip", "--isolated", "install", "--no-index", "--no-deps",
                    "--disable-pip-version-check", "--no-cache-dir", "--no-compile",
                    "--target", str(TOOLS / "python"), *[str(WHEELS / p) for p in LOCK]], check=True)
    install_web()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["prepare", "pack", "check", "install"])
    parser.add_argument("archive", type=Path)
    parser.add_argument("--direct", action="store_true", help="connect directly to upstream during prepare")
    args = parser.parse_args()
    if args.direct and args.action != "prepare":
        parser.error("--direct applies only to prepare")
    if args.action == "prepare":
        if args.direct:
            os.environ["NO_PROXY"] = "storage.googleapis.com,codeload.github.com,pypi.org,files.pythonhosted.org"
        prepare(args.archive)
    elif args.action == "pack":
        pack(args.archive)
    reuse = args.action == "install" and existing_web() is not None
    checked = verify(args.archive, args.action == "install", reuse=reuse)
    if args.action == "install":
        restore()
    print(json.dumps({"ok": True, "action": args.action, "verified": checked,
                      "bytes": args.archive.stat().st_size, "sha256": digest(args.archive)}))


if __name__ == "__main__":
    main()
