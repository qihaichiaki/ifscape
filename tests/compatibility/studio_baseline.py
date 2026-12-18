"""Verify an unmodified 0.2.0 Source archive, its feedback workflow and seven copies on both hosts."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.support.host import ROOT, require
from tests.support.package_support import PLATFORMS, extract, run, VERSION, now
from tests.integration.project_parity import batch
from toolchain.build.identity import identify, fingerprint
from toolchain.build.package import sha256
from toolchain.projects.project import Project, read_object, write_json, scratch_dir
from scripts.export import archive_info


ORIGINAL = "fcd6daae10135fe1c2bdedac6b426a0f9ac94e0b28969b7051928432dd50f5c2"
GAMES = ("skyway", "tidal", "tide", "vale", "lumenrelay", "ash", "ashold")


def execute(root, env, *args):
    print(root.name, args[0], args[1], flush=True)
    task = subprocess.run([sys.executable, "-B", *map(str, args)], cwd=root, env=env,
                          capture_output=True, encoding="utf-8", errors="replace", timeout=2400)
    require(task.returncode == 0, task.stderr[-2000:] + task.stdout[-3000:])
    return task.stdout


def exercise(args, temp):
    out = args.reports
    source = args.previous / "Ifscape-v0.2.0-Source.zip"
    archive_info(source, ORIGINAL)
    with zipfile.ZipFile(source) as archive:
        archive.extractall(temp)
    old = temp / "Ifscape-v0.2.0"
    env = dict(os.environ, TEMP=str(temp), TMP=str(temp), TMPDIR=str(temp), PYTHONUTF8="1",
               LOCALAPPDATA=str(temp/"profile/local"), APPDATA=str(temp/"profile/roaming"),
               IFSCAPE_HOME=str(old), PYTHONNOUSERSITE="1", PIP_NO_INDEX="1")
    for name in ("LOCALAPPDATA", "APPDATA"):
        Path(env[name]).mkdir(parents=True)
    execute(old, env, "tools/devkit.py", "install", args.kit)
    execute(old, env, "tests/playtest.py", "--work", temp/"proposals", "--reports", out/"v020",
            "--dist", args.previous, "--jobs", args.jobs)
    legacy = read_object(out/"v020/beta.json")
    require(legacy["ok"] and legacy["simulatedOnly"] and legacy["version"] == "0.2.0", "Old feedback failed")
    for project in legacy["games"].values():
        for host in PLATFORMS:
            player = project["platforms"][host]
            require(player["revisionCheck"]["ok"] and len(player["originalReplays"]) == 3
                    and all(r["comparison"]["ok"] for r in player["originalReplays"]), "Old opinion drifted")
    samples, compiled = {}, {}
    for name in GAMES:
        game = Project.load(str(args.projects / name))
        scripts = sorted((game.path/"tests").glob("*.json"))
        require(scripts, f"Missing {name} inputs")
        samples[name] = {"id": game.id, "identity": fingerprint(identify(game)),
                         "inputs": {file.name: sha256(file) for file in scripts}}
        for platform in PLATFORMS:
            row = temp/"pairs"/name/platform
            stem = game.id + "-" + platform
            print(name, platform, flush=True)
            for label, root, dist in (("before", old, args.previous), ("after", ROOT, args.hosts)):
                if name in ("ash", "ashold"):
                    execute(root, env if label == "before" else os.environ,
                            "ifscape.py", "test", game.path, "-p", platform,
                            "--build-dir", temp/"build"/label/name/platform, "-j", args.jobs,
                            "--report", row/(label + ".json"), "--out", row/(label + "-captures"), "--json")
                else:
                    directory = row / label
                    archive = extract(dist, stem, directory)
                    compiled.setdefault(stem, {})[label] = archive["sha256"]
                    if label == "after":
                        manifest = read_object(dist/(stem+".manifest.json"))
                        require(manifest["profile"] == "test" and manifest["identity"] == samples[name]["identity"],
                                f"Wrong copy in {stem}")
                    for file in scripts:
                        doc = run(game, platform, directory, read_object(file), row/(label+"-captures")/file.stem)
                        write_json(row/(label+"-cases")/file.name, doc)
    result = batch(temp/"pairs", GAMES)
    require(result["pairs"] == 2 * sum(len(r["inputs"]) for r in samples.values()),
            "Reports do not cover the full script list")
    result.update(originalSource=ORIGINAL, devkit=sha256(args.kit), projects=samples,
                  packages=compiled, finishedUtc=now())
    write_json(out/"parity.json", result)
    print(VERSION, result["pairs"], "before and after pairs", result["values"], "values", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("hosts", "previous", "projects", "reports", "kit"):
        parser.add_argument("--"+name, required=True, type=lambda value: Path(value).resolve())
    parser.add_argument("-j", "--jobs", type=int, default=8)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(dir=scratch_dir(), prefix="previous-") as folder:
        exercise(args, Path(folder))
