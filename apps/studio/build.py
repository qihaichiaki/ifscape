"""Check or assemble an independent, reproducible offline Studio component."""
from __future__ import annotations

import argparse
import hashlib
import io
import json
from pathlib import Path
import re
import sys
import zipfile

BASE = Path(__file__).resolve().parent
ROOT = BASE.parents[1]
sys.path.insert(0, str(ROOT))
from toolchain.workspace.installation import packaged_studio_launcher, studio_launcher
from toolchain.workspace.locations import install_bytes, linked, protect_generated
from toolchain.projects.project import Problem, VERSION, read_object


def check(condition, message):
    if not condition:
        raise ValueError(message)


def sources():
    lock = read_object(BASE / "frontend.lock.json")
    check(lock["version"] == VERSION and lock["schema"] == 1 and lock["runtime"] == {}, "Unexpected front-end lock")
    requirements = (ROOT / "scripts/requirements.txt").read_text(encoding="utf-8").splitlines()
    check(all(k + "==" + v in requirements for k, v in lock["tests"].items()), "Test dependency drift")
    files = {}
    scripts = list(BASE.glob("*.py")) + list((BASE / "tests").glob("*.py"))
    frontend = BASE / "frontend"
    check(sorted(p.name for p in frontend.iterdir()) == sorted(lock["entries"]), "Update frontend.lock.json")
    for file in [*scripts, BASE / "README.md", BASE / "frontend.lock.json", *(frontend / k for k in lock["entries"])]:
        check(file.is_file() and not linked(file) and file.resolve().is_relative_to(BASE), f"Unexpected {file}")
        data = file.read_text(encoding="utf-8")
        if file.suffix == ".py":
            compile(data, file.name, "exec")
        elif file.suffix == ".js":
            for module in re.findall(r"""^\s*import.*?['"]([^'"]+)['"]""", data, re.M):
                check(module.startswith("./") and module[2:] in lock["entries"], "Missing module " + module)
        elif file.suffix == ".html":
            for path in re.findall(r'(?:src|href)="([^"]+)"', data):
                check(path in lock["entries"], "Missing Web file " + path)
        files[file.relative_to(ROOT).as_posix()] = data.encode()
    launcher = studio_launcher(ROOT)
    check(launcher.is_file() and not linked(launcher) and not linked(launcher.parent), f"Missing or linked {launcher}")
    data = launcher.read_bytes()
    files["Studio.cmd"] = data if launcher.parent == ROOT else packaged_studio_launcher(data)
    return files


def assemble(target=None):
    files = sources()
    receipt = {"version": VERSION, "component": "Studio", "files": {
        key: hashlib.sha256(files[key]).hexdigest() for key in sorted(files)}}
    files["Studio.json"] = (json.dumps(receipt, indent=2) + "\n").encode()
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as output:
        for key in sorted(files):
            info = zipfile.ZipInfo(key)
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            output.writestr(info, files[key], compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
    packet = data.getvalue()
    with zipfile.ZipFile(data) as check_zip:
        check(all(check_zip.read(k) == v for k, v in files.items()), "Studio verification failed")
    if target:
        protect_generated(target)
        check(target.suffix.lower() == ".zip" and not target.exists(), "Choose a new ZIP")
        install_bytes(target, packet)
    return {"version": VERSION, "files": len(files), "bytes": len(packet),
            "sha256": hashlib.sha256(packet).hexdigest()}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, help="New ZIP file (otherwise check only)")
    try:
        print(json.dumps(assemble(parser.parse_args().out)))
    except (ValueError, OSError, Problem) as error:
        parser.error(str(error))
