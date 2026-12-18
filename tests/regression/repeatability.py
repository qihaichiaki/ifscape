"""Quantify repeated final-frame draws and exact gameplay state in the same released player."""
from __future__ import annotations

import argparse
from itertools import combinations
from pathlib import Path
import tempfile
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.integration.acceptance import STATE_FIELDS, compare, states
from tests.support.host import ROOT, require
from tests.support.package_support import DIST, PLATFORMS, VERSION, extract, game, now, read_object, run, write_json
from toolchain.inspection.compare import pixels
from toolchain.build.package import sha256
from toolchain.projects.project import scratch_dir

ROUTES = {"tide": "win.json", "vale": "feathers.json"}


def variation(images, threshold):
    # Identical PNG hashes are a single variant. Every unequal pair is compared as decoded RGB.
    metrics = {"changedPixels": 0, "maxChannel": 0, "meanRGB": 0.0}
    worst = None
    for a, b in combinations(images, 2):
        result = pixels(images[a], images[b], threshold)
        if result["meanRGB"] > metrics["meanRGB"]:
            worst = {"first": a, "second": b, "difference": result}
        for field in metrics:
            metrics[field] = max(metrics[field], result[field])
    return {"maxima": metrics, "largestMeanDifference": worst,
            "variants": len(images), "ok": metrics["meanRGB"] <= threshold}


def exercise(name, platform, work, args):
    key = name + "-" + platform
    package = work / key
    summary = extract(args.dist, key, package)
    project = game(name)
    path = project.path / "tests" / ROUTES[name]
    script = read_object(path)
    script["steps"].extend({"op": "capture", "name": "finish" + str(i)} for i in range(3))
    reference = None
    images, series = {}, []
    for index in range(args.runs):
        folder = work / "frames" / key / str(index)
        result = run(project, platform, package, script, folder)
        final = result["final"]
        require(result["assertions"] and all(a["ok"] for a in result["assertions"]), key)
        require(final["state"]["phase"] == "won" and len(result["captures"]) == 3, key)
        current = states(result)
        if reference is None:
            reference = current
            summary.update(host=result["host"], frame=final["frame"], seed=final["seed"],
                           script=path.name, inputSha256=sha256(path), assertionsPerRun=len(result["assertions"]))
            if "browser" in result:
                summary["browser"] = result["browser"]["version"]
        parity = compare(reference, current, 0)
        frame_hashes = []
        for capture in result["captures"]:
            require(capture["frame"] == final["frame"] and
                    (capture["width"], capture["height"]) == (1280, 720), "Unexpected capture")
            screen = Path(capture["file"])
            digest = sha256(screen)
            require(capture["sha256"] == digest, "Capture changed")
            images.setdefault(digest, screen)
            frame_hashes.append(digest)
        series.append(frame_hashes)
    summary.update(checkedStateValuesPerRun=parity["scalarValues"], identicalSimulation=True,
                   framesByRun=series, **variation(images, args.mean_rgb))
    print(key, "variants", len(images), "same-host maxima", summary["maxima"], flush=True)
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dist", type=Path, default=DIST)
    parser.add_argument("--reports", type=Path, default=ROOT / ".local/reports/local/release")
    parser.add_argument("--runs", type=int, default=10)
    parser.add_argument("--mean-rgb", type=float, default=0.001)
    args = parser.parse_args()
    if args.runs < 2 or not 0 <= args.mean_rgb <= 255:
        parser.error("Use at least two runs and a mean RGB limit between 0 and 255.")
    data = {"version": VERSION, "startedUtc": now(), "runsPerPlayer": args.runs,
            "capturesPerRun": 3, "allowedMeanRGB": args.mean_rgb, "stateTolerance": 0,
            "fieldsCompared": list(STATE_FIELDS), "packages": {}}
    with tempfile.TemporaryDirectory(prefix="repeat-", dir=scratch_dir()) as where:
        for name in ROUTES:
            for platform in PLATFORMS:
                data["packages"][name + "-" + platform] = exercise(name, platform, Path(where), args)
    data.update(finishedUtc=now(), ok=all(s["ok"] for s in data["packages"].values()))
    write_json(args.reports / "repeatability.json", data)
    require(data["ok"], "Repeated draw mean RGB error exceeds the configured threshold")


if __name__ == "__main__":
    main()
