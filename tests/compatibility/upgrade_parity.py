"""Run identical scripts against the old and new extracted ZIPs, independently per host."""
from __future__ import annotations

import argparse
from pathlib import Path
import tempfile
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.integration.acceptance import scripts
from tests.support.host import ROOT, require
from tests.support.package_support import DIST, VERSION, GAMES, PLATFORMS, extract, game, now, run
from toolchain.inspection.compare import OBSERVATIONS, differences, pixels
from toolchain.projects.project import Project, scratch_dir, read_object, write_json


def simulation(report):
    checkpoints = [(s["name"], s["state"]) for s in report["snapshots"]] + [("final", report["final"])]
    return {str(i) + "." + key: {k: v for k, v in data.items() if k not in (*OBSERVATIONS, "version", "generation")}
            for i, (key, data) in enumerate(checkpoints)}


def programs(project, reference):
    if project.id in GAMES:
        yield from scripts(project)
        yield "double", read_object(reference / "release" / (project.id + "-double.json"))
        return
    for path in sorted((project.path / "tests").glob("*.json")):
        yield path.stem, read_object(path)
    for name in ("visual", "native-input"):
        yield name, read_object(reference / "lumen" / (name + ".json"))


def compare_run(project, platform, bins, script, tmp, threshold, previous):
    old, new = [run(project, platform, path, script, tmp / name) for name, path in bins.items()]
    require(old["version"] == previous and new["version"] == VERSION, "Incorrect comparison versions")
    a, b = simulation(old), simulation(new)
    result = differences(a, b, 0, 5)
    require(result["ok"], result)
    require(old["assertions"] == new["assertions"], "Assertion results changed")
    require(len(old["captures"]) == len(new["captures"]), "Capture count changed")
    images = {}
    for first, last in zip(old["captures"], new["captures"]):
        require((first["name"], first["frame"]) == (last["name"], last["frame"]), "Capture order changed")
        distances = pixels(Path(first["file"]), Path(last["file"]), threshold)
        require(distances["ok"], (first["name"], distances))
        images[first["name"]] = {"old": first["sha256"], "new": last["sha256"],
                                 "frame": last["frame"], **distances}
    return {"checkpoints": len(a), "assertions": len(new["assertions"]), "captures": images,
            "state": result, "previousReleased": old["released"], "currentReleased": new["released"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--old", type=Path, required=True, help="Original sample ZIPs and manifests")
    parser.add_argument("--dist", type=Path, default=DIST)
    parser.add_argument("--lumen", type=Path, required=True, help="Read-only LumenRelay source")
    parser.add_argument("--lumen-old", type=Path, required=True, help="Original LumenRelay ZIPs and manifests")
    parser.add_argument("--review", type=Path, required=True)
    parser.add_argument("--reports", type=Path, default=ROOT / ".local/reports/local/upgrade")
    parser.add_argument("--mean-rgb", type=float, default=.001)
    parser.add_argument("--previous", choices=("0.1.0", "0.1.1", "0.2.0"), default="0.2.0")
    args = parser.parse_args()
    results = {"version": VERSION, "previous": args.previous, "startedUtc": now(), "players": {},
               "ignored": [*OBSERVATIONS, "generation", "version"], "sameHostMeanRGBLimit": args.mean_rgb}
    with tempfile.TemporaryDirectory(prefix="upgrade-", dir=scratch_dir()) as raw:
        tmp = Path(raw)
        external = Project.load(str(args.lumen))
        require(external.id == "lumenrelay", "Expected LumenRelay")
        for project in [*(game(name) for name in GAMES), external]:
            before = args.lumen_old if project.id == "lumenrelay" else args.old
            for platform in PLATFORMS:
                player = project.id + "-" + platform
                bins = {"previous": tmp / "old" / player, "current": tmp / "new" / player}
                info = results["players"][player] = {"previous": extract(before, player, bins["previous"]),
                    "current": extract(args.dist, player, bins["current"]), "cases": {}}
                for label, script in programs(project, args.review):
                    info["cases"][label] = compare_run(project, platform, bins, script, tmp / "screens",
                                                       args.mean_rgb, args.previous)
                print(player, len(info["cases"]), "paired routes passed", flush=True)
    results["finishedUtc"] = now()
    write_json(args.reports / "upgrade-parity.json", results)


if __name__ == "__main__":
    main()
