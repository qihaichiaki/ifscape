"""Upgrade the same external project and build directories from the original Git tag."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zipfile

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.integration.compatibility import files, IGNORE, simulation
from tests.support.host import ROOT, require, released
from tests.support.package_support import PLATFORMS, VERSION, now
from toolchain.paths import TOOLS
from toolchain.inspection.compare import differences
from toolchain.projects.project import read_object, parse_object, scratch_dir, write_json
from toolchain.build.toolchain import SDK


def old_sources(root, tag):
    archive = root / "base.zip"
    revision = subprocess.check_output(["git", "rev-parse", tag + "^{commit}"], cwd=ROOT, text=True).strip()
    subprocess.run(["git", "archive", "--format=zip", "--output", archive, revision, "--",
                    "CMakeLists.txt", "ifscape.py", "cmake", "engine", "tools", "templates",
                    "third_party", "LICENSES"], cwd=ROOT, check=True)
    with zipfile.ZipFile(archive) as z:
        z.extractall(root / "old")
    return revision


def cmake_home(directory):
    marker = "CMAKE_HOME_DIRECTORY:INTERNAL="
    for line in (directory / "CMakeCache.txt").read_text(encoding="utf-8").splitlines():
        if line.startswith(marker):
            return Path(line[len(marker):]).resolve()
    raise ValueError("Missing CMake home directory")


def test(platform, project, temp, jobs, env, previous):
    old = temp / "old"
    build = temp / platform
    common = [project, "-p", platform, "--build-dir", build]

    def cli(engine, cmd, *flags, expected=0):
        result = subprocess.run([sys.executable, "-B", "ifscape.py", cmd, *common, *flags, "--json"],
                                capture_output=True, env=env, cwd=engine, timeout=900)
        require(result.returncode == expected, (result.stdout[-2400:], result.stderr[-2400:]))
        return parse_object(result.stdout, cmd)

    def play(engine, name, version):
        report = temp / (platform + "-" + name + ".json")
        reply = cli(engine, "inspect", "--script", "journey.json", "--render", "--no-build",
                    "--report", report, "--select", "/version", "--select", "/state/complete")
        require(reply["ok"] and reply["selected"] == {"/version": version, "/state/complete": True}, reply)
        state = read_object(report)
        require(len(state["assertions"]) == 58 and state["ok"], "Unexpected journey")
        released(state["released"])
        return state

    require(cli(old, "build", "--jobs", jobs)["ok"] and cmake_home(build) == old, "Original build")
    before = play(old, "before", previous)
    marker = build / "retained.txt"
    marker.write_bytes(b"retained")
    stale = temp / (platform + "-stale.json")
    rejected = cli(ROOT, "inspect", "--no-build", "--report", stale, expected=1)
    require(rejected["error"]["code"] == "stale_build" and not stale.exists(), rejected)
    require(cli(ROOT, "build", "--jobs", jobs)["ok"] and cmake_home(build) == ROOT, "Upgrade failed")
    require(marker.read_bytes() == b"retained", "Unexpected clean of existing build")
    require((build / ".ifscape-version").read_text().strip() == VERSION, "Missing version stamp")
    after = play(ROOT, "after", VERSION)
    comparison = differences(simulation(before), simulation(after), 0, 8)
    require(comparison["ok"] and before["assertions"] == after["assertions"], comparison)
    return {"versions": [before["version"], after["version"]], "staleError": rejected["error"]["code"],
            "retainedBuildDirectory": marker.exists(), "updatedCMakeRoot": cmake_home(build) == ROOT,
            "assertionsPerVersion": len(after["assertions"]), "comparison": comparison,
            "released": [before["released"], after["released"]]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, required=True)
    parser.add_argument("--reports", type=Path, default=ROOT / ".local/reports/local/upgrade")
    parser.add_argument("--jobs", type=int, default=6)
    parser.add_argument("--previous", choices=("0.1.0", "0.1.1", "0.1.2", "0.2.0"), default="0.2.0")
    args = parser.parse_args()
    require(not args.reports.resolve().is_relative_to(args.project.resolve()), "Reports must be outside the game")
    original = files(args.project)
    result = {"version": VERSION, "startedUtc": now(), "platforms": {}}
    with tempfile.TemporaryDirectory(dir=scratch_dir(), prefix="migrate-") as raw:
        temp = Path(raw)
        project = temp / "LumenRelay"
        shutil.copytree(args.project, project, ignore=shutil.ignore_patterns(*IGNORE))
        require(original == files(project), "Different game input")
        result["previousRevision"] = old_sources(temp, "v" + args.previous)
        sdk = Path(os.environ.get("IFSCAPE_EMSDK", SDK))
        env = dict(os.environ, PYTHONPATH=str(TOOLS / "python"), IFSCAPE_EMSDK=str(sdk),
                   TMPDIR=raw, TMP=raw, TEMP=raw, PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1")
        for platform in PLATFORMS:
            result["platforms"][platform] = test(platform, project, temp, str(args.jobs), env, args.previous)
            print(platform, "same-directory migration and journey passed", flush=True)
        result["sourceUnchanged"] = files(args.project) == files(project) == original
        require(result["sourceUnchanged"], "Upgrade changed source files")
    result["finishedUtc"] = now()
    write_json(args.reports / "upgrade-build.json", result)


if __name__ == "__main__":
    main()
