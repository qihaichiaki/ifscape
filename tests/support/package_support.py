"""Common checks for distribution archives and evidence collection."""
from __future__ import annotations
from datetime import datetime, timezone
from pathlib import Path
import subprocess
import zipfile

from tests.support import host
from tests.support.host import require, ROOT
from toolchain.build.package import inventory, sha256
from toolchain.projects.project import VERSION, DIST, Project, read_object, write_json
from toolchain.sessions.runner import execute

GAMES = ("tide", "vale")
PLATFORMS = ("windows", "web")


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def game(name):
    return Project.load(str(ROOT / "examples" / name))


def extract(dist: Path, stem: str, destination: Path):
    """Require the exact file inventory and SHA-256 before executing a package."""
    metadata = read_object(dist / (stem + ".manifest.json"))
    zip_path = dist / (stem + ".zip")
    require(zip_path.stat().st_size == metadata["bytes"] and sha256(zip_path) == metadata["sha256"],
            f"Wrong archive hash for {stem}")
    with zipfile.ZipFile(zip_path) as source:
        require(source.testzip() is None, f"Bad ZIP CRC in {stem}")
        names = source.namelist()
        require(len(names) == len(set(names)) and set(names) == set(metadata["files"]), "Bad inventory")
        require(all((destination / name).resolve().is_relative_to(destination.resolve()) for name in names),
                "Out-of-tree member")
        source.extractall(destination)
    require(inventory(destination) == metadata["files"], f"Unpacked files changed for {stem}")
    return {"sha256": metadata["sha256"], "zipBytes": metadata["bytes"], "files": len(names),
            "installedBytes": sum(f["bytes"] for f in metadata["files"].values())}


def run(project: Project, platform, binary: Path, script, out: Path, render=False):
    report = execute(project, platform, binary, script, out, timeout=180, render=render)
    require(report["ok"] and not report["errors"], report.get("errors", [])[:4])
    require(not report["final"]["errors"] and not report["final"]["warnings"], "Diagnostics in replay")
    if "browser" in report:
        require(not report["browser"]["log"], report["browser"]["log"][:5])
    host.released(report["released"])
    return report


def entrypoints(exe: Path):
    """Read direct import names using the VS toolchain. This is for deployment auditing."""
    from toolchain.build.toolchain import environment
    import re
    import shutil
    env, _ = environment("windows")
    dumpbin = shutil.which("dumpbin", path=env["PATH"])
    result = subprocess.run([dumpbin, "/nologo", "/dependents", str(exe)], check=True, env=env, capture_output=True)
    imports = sorted(set(re.findall(r"(?im)^\s*([a-z0-9._-]+\.dll)\s*$", result.stdout.decode("ascii", "ignore"))))
    require(imports and not any(n.lower().startswith(("msvcp", "msvcr", "vcruntime", "python")) for n in imports),
            f"Unexpected runtime dependency for {exe.name}: {imports}")
    return imports
