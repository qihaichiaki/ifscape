"""Pack or restore the project-local CPython 3.14 x64 and Emscripten dependencies offline."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import sysconfig
import tempfile
import zipfile

from bootstrap import DOWNLOADS, ROOT, SDK, SDK_SHA256, SDK_VERSION, WIN64, digest, install_web
from cli.project import scratch_dir

WHEELS = ROOT / ".deps/wheels-cp314-win_amd64"
LOCK = json.loads((ROOT / "tools/wheels-cp314-win_amd64.json").read_text(encoding="utf-8"))


def inputs():
    paths = {DOWNLOADS / f"emsdk-{SDK_VERSION}.zip": SDK_SHA256}
    for name, (_, _, checksum) in WIN64.items():
        paths[SDK / "downloads" / name] = checksum
    for name, checksum in LOCK.items():
        paths[WHEELS / name] = checksum
    return {p.relative_to(ROOT).as_posix(): value for p, value in paths.items()}


def compatible():
    if (sysconfig.get_platform() != "win-amd64" or sys.implementation.name != "cpython"
            or sys.version_info[:2] != (3, 14) or sysconfig.get_config_var("Py_GIL_DISABLED")):
        raise RuntimeError("This offline cache needs standard CPython 3.14 x64 for Windows. "
                           "For another Python version use tools/bootstrap.py --python --web.")


def pack(archive):
    compatible()
    files = inputs()
    for name, expected in files.items():
        source = ROOT / name
        if not source.is_file() or digest(source) != expected:
            raise RuntimeError(f"Missing or changed {name}. See docs/DEVKIT.md to prepare the original files.")
    archive.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive, "x", compression=zipfile.ZIP_STORED) as z:
        for name in sorted(files):
            info = zipfile.ZipInfo(name, (2026, 1, 1, 0, 0, 0))
            with (ROOT / name).open("rb") as source, z.open(info, "w") as target:
                shutil.copyfileobj(source, target, 1 << 20)
        for item in [ROOT / "docs/DEVKIT.md", *sorted((ROOT / "LICENSES").glob("*"))]:
            z.writestr(zipfile.ZipInfo(item.relative_to(ROOT).as_posix()), item.read_bytes())


def verify(archive, install):
    files = inputs()
    if install:
        compatible()
    # The list and all expected hashes come from the source checkout. Do not
    # derive an output path or execute an installer named by untrusted metadata.
    with zipfile.ZipFile(archive) as z, tempfile.TemporaryDirectory(dir=scratch_dir(), prefix="kit-") as staging:
        names = z.namelist()
        if len(set(names)) != len(names) or not files.keys() <= set(names):
            raise ValueError("Missing or repeated offline kit entries")
        for name, expected in files.items():
            h = hashlib.sha256()
            target = ROOT / name
            if not target.resolve().is_relative_to(ROOT):
                raise ValueError(f"Cache would escape the project at {name}")
            candidate = Path(staging) / target.name
            with z.open(name) as stream, candidate.open("xb") as output:
                for data in iter(lambda: stream.read(1 << 20), b""):
                    output.write(data)
                    h.update(data)
            if h.hexdigest() != expected:
                raise ValueError(f"Wrong SHA-256 for {name}")
            if install and target.exists() and digest(target) != expected:
                raise FileExistsError(f"{name} differs from the verified cache. Use a clean checkout.")
        if install:
            for name in files:
                target = ROOT / name
                if not target.exists():
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(Path(staging) / target.name, target)
    return len(files)


def restore():
    subprocess.run([sys.executable, "-m", "pip", "--isolated", "install", "--no-index", "--no-deps",
                    "--disable-pip-version-check", "--no-cache-dir", "--no-compile",
                    "--target", str(ROOT / ".tools/python"), *[str(WHEELS / p) for p in LOCK]], check=True)
    install_web()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["pack", "check", "install"])
    parser.add_argument("archive", type=Path)
    args = parser.parse_args()
    if args.action == "pack":
        pack(args.archive)
    checked = verify(args.archive, args.action == "install")
    if args.action == "install":
        restore()
    print(json.dumps({"ok": True, "action": args.action, "verified": checked,
                      "bytes": args.archive.stat().st_size, "sha256": digest(args.archive)}))


if __name__ == "__main__":
    main()
