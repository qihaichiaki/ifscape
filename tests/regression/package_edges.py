"""Check actual release allowlists against dirty copies of two compiled player folders."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.support.host import ROOT, require
from tests.support.package_support import now, PLATFORMS
from toolchain.build.package import sha256
from toolchain.projects.project import VERSION, Project, read_object, write_json, scratch_dir


def exercise(game, platform, source, host, root):
    tree = root / platform
    release, dest = tree / "candidate", tree / "zip"
    for name in (".ifscape-source.json", ".ifscape-version", ".ifscape-identity.json"):
        release.mkdir(exist_ok=True, parents=True)
        shutil.copyfile(source / name, release / name)
    shutil.copytree(source / "bin", release / "bin")
    binary = release / "bin"

    def cli(*flags, directory=release, error=None):
        args = [sys.executable, "-B", str(ROOT / "ifscape.py"), "package", str(game.path), "-p", platform,
                "--no-build", "--dest", str(dest), "--build-dir", str(directory), "--json", *flags]
        r = subprocess.run(args, capture_output=True, encoding="utf-8", timeout=120)
        value = json.loads(r.stdout)
        require(r.returncode == (1 if error else 0) and value.get("error", {}).get("code") == error, value)
        return value

    clean = cli()
    names = ["apps/studio/frontend/index.html", "debug.pdb", "logs/history.txt", ".ifscape-engine.json",
             "userdata/saves/game.json", "private.iffeedback.json", "ifscape_sim.exe", "game.wasm.map"]
    if platform == "windows":
        names.extend(["data/engine/playtest.json", "data/assets/leftover.lua", "data/.ifscape.local.json"])
    for name in names:
        target = binary / name
        target.parent.mkdir(exist_ok=True, parents=True)
        with target.open("xb") as output:
            output.write(b"synthetic development residue")
    dirty = cli()
    require(dirty["sha256"] == clean["sha256"] and dirty["profile"] == "release", dirty)
    files = read_object(Path(dirty["manifest"]))["files"]
    require(not (set(names) & files.keys()), "Extra files in release")
    cli("--test-host", error="wrong_build")
    cli("--dev", error="wrong_build")
    cli(directory=host, error="wrong_build")
    targets = ["game.wasm", "game.data", "index.html"] if platform == "web" else [game.id + ".exe", "data/game.json"]
    for name in targets:
        target = binary / name
        original = target.read_bytes()
        target.write_bytes(original + b"unexpected change")
        cli(error="stale_build")
        target.write_bytes(original)
    require(sha256(Path(clean["archive"])) == clean["sha256"], "Existing ZIP changed after failed check")
    return {"sha256": clean["sha256"], "sameAfterResidue": True, "skipped": names, "checkedChanges": targets,
            "rejectedMismatchedProfiles": 3, "identity": clean["identity"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True)
    parser.add_argument("--reports", required=True, type=Path)
    parser.add_argument("--hosts", type=Path, help="Parent of the windows and web test build directories")
    parser.add_argument("--build", type=Path, help="Parent of the windows-release and web-release builds")
    args = parser.parse_args()
    game = Project.load(args.project)
    info = {"version": VERSION, "startedUtc": now(), "project": game.id, "platforms": {}}
    with tempfile.TemporaryDirectory(prefix="allowlist-", dir=scratch_dir()) as temp:
        for platform in PLATFORMS:
            release = args.build / (platform + "-release") if args.build else game.build_dir(platform, None, release=True)
            host = args.hosts / platform if args.hosts else game.build_dir(platform, None)
            if args.hosts:
                require(read_object(host / ".ifscape-source.json")["id"] == game.id, "Wrong host project")
            info["platforms"][platform] = exercise(game, platform, release, host, Path(temp))
    info.update(ok=True, finishedUtc=now())
    write_json(args.reports / "package-edges.json", info)
    print("Both profiles rejected mismatches. Release ZIPs identical despite extra files.")


if __name__ == "__main__":
    main()
