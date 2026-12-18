"""Measure gameplay updates separately from rendered frame throughput in each extracted ZIP."""
from __future__ import annotations
import argparse
from pathlib import Path
from statistics import median
import tempfile
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.support.host import require, ROOT
from tests.support.package_support import DIST, VERSION, GAMES, PLATFORMS, game, extract, now, run
from toolchain.projects.project import Project, scratch_dir, read_object, write_json


def route(project):
    if project.id == "tide":
        return read_object(project.path / "tests/visual/reef.json")
    if project.id == "lumenrelay":
        return {"steps": [{"op": "tap", "key": "H"}, {"op": "tap", "key": "SPACE"}]}
    # Idle at the island junction after a short walk. Keep the current camera and world live.
    return {"seed": 81427, "steps": [
        {"op": "tap", "key": "ENTER"},
        {"op": "key", "key": "W", "down": True}, {"op": "advance", "frames": 85},
        {"op": "key", "key": "W", "down": False}, {"op": "advance", "frames": 15},
    ]}


def measure(project, platform, folder, render, runs):
    data = route(project)
    start_playing = {"op": "assert", "path": "/state/phase", "eq": "playing"}
    puzzle = project.id == "lumenrelay"
    if puzzle:
        start_playing = {"op": "assert", "path": "/state/lit", "eq": 3}
    data["steps"].extend([start_playing, {"op": "benchmark", "frames": 900 if render else 6000,
                                         "warmup": 120, "render": render}, start_playing])
    samples = []
    for _ in range(runs):
        report = run(project, platform, folder, data, folder.parent / "benchmark", render)
        final = report["final"]
        stats = report["benchmark"]
        active = final["state"]["turns"] == 1 if puzzle else final["performance"]["bodies"] > 0
        require(stats["meanMs"] > 0 and final["particles"] >= 0 and active,
                "No measured gameplay")
        if render:
            require(final["performance"]["renderedFrames"] == stats["frames"] + stats["warmup"]
                    and final["performance"]["drawCalls"] > 0, "Missing draw commands")
        stats["memoryBytes"] = final["performance"]["memoryBytes"]
        if "peakBytes" in final["performance"]:
            stats["peakBytes"] = final["performance"]["peakBytes"]
        samples.append(stats)
    gpu = final["resources"].get("gpu")
    return {
        "host": report["host"], "medianMs": median(s["meanMs"] for s in samples),
        "medianP95Ms": median(s["p95Ms"] for s in samples), "memoryKind": final["performance"]["memoryKind"],
        "medianBytes": median(s["memoryBytes"] for s in samples), "samples": samples,
        "final": {"memory": final["performance"], "gpu": gpu, "files": final["resources"]["count"],
                  "assetBytes": final["resources"]["bytes"], "audioBytes": final["audio"]["decodedBytes"],
                  "entities": len(final["entities"]), "particles": final["particles"],
                  "frame": final["frame"], **({"level": final["state"]["level"]} if puzzle else
                                              {"phase": final["state"]["phase"]})}, "released": report["released"],
        "browser": report.get("browser", {}).get("version"),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dist", type=Path, default=DIST)
    parser.add_argument("--reports", type=Path, default=ROOT / ".local/reports/local/release")
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--lumen", type=Path, help="also benchmark the external LumenRelay game")
    args = parser.parse_args()
    require(args.runs > 0, "Need at least one measurement")
    evidence = {"version": VERSION, "startedUtc": now(), "runs": args.runs, "players": {},
                "viewport": [1280, 720], "rendererScope": "fixed tick + draw + glFinish, no swap or RAF"}
    with tempfile.TemporaryDirectory(prefix="benchmark-", dir=scratch_dir()) as tmp:
        projects = [game(name) for name in GAMES]
        if args.lumen:
            projects.append(Project.load(str(args.lumen)))
            require(projects[-1].id == "lumenrelay", "Expected LumenRelay")
        for project in projects:
            name = project.id
            for platform in PLATFORMS:
                key = name + "-" + platform
                folder = Path(tmp) / key
                current = evidence["players"][key] = extract(args.dist, key, folder)
                for render in (False, True):
                    label = "render" if render else "logic"
                    result = current[label] = measure(project, platform, folder, render, args.runs)
                    print(key, label, round(result["medianMs"], 5), "ms, p95",
                          round(result["medianP95Ms"], 5), "ms", flush=True)
    evidence.update(ok=True, finishedUtc=now())
    write_json(args.reports / "benchmark.json", evidence)


if __name__ == "__main__":
    main()
