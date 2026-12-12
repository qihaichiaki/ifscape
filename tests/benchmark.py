"""Measure gameplay updates separately from rendered frame throughput in each extracted ZIP."""
from __future__ import annotations
import argparse
from pathlib import Path
from statistics import median
import tempfile
from host import require, ROOT
from package_support import VERSION, GAMES, PLATFORMS, game, extract, now, run
from tools.cli.project import scratch_dir, read_object, write_json


def route(project):
    if project.id == "tide":
        return read_object(project.path / "tests/visual/reef.json")
    # Idle at the island junction after a short walk. Keep the current camera and world live.
    return {"seed": 81427, "steps": [
        {"op": "tap", "key": "ENTER"},
        {"op": "key", "key": "W", "down": True}, {"op": "advance", "frames": 85},
        {"op": "key", "key": "W", "down": False}, {"op": "advance", "frames": 15},
    ]}


def measure(project, platform, folder, render, runs):
    data = route(project)
    start_playing = {"op": "assert", "path": "/state/phase", "eq": "playing"}
    data["steps"].extend([start_playing, {"op": "benchmark", "frames": 900 if render else 6000,
                                         "warmup": 120, "render": render}, start_playing])
    samples = []
    for _ in range(runs):
        report = run(project, platform, folder, data, folder.parent / "benchmark", render)
        final = report["final"]
        stats = report["benchmark"]
        require(stats["meanMs"] > 0 and final["particles"] >= 0 and final["performance"]["bodies"] > 0,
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
                  "frame": final["frame"], "phase": final["state"]["phase"]}, "released": report["released"],
        "browser": report.get("browser", {}).get("version"),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dist", type=Path, default=ROOT / "dist")
    parser.add_argument("--reports", type=Path, default=ROOT / "reports/local/release")
    parser.add_argument("--runs", type=int, default=3)
    args = parser.parse_args()
    require(args.runs > 0, "Need at least one measurement")
    evidence = {"version": VERSION, "startedUtc": now(), "runs": args.runs, "players": {},
                "viewport": [1280, 720], "rendererScope": "fixed tick + draw + glFinish, no swap or RAF"}
    with tempfile.TemporaryDirectory(prefix="benchmark-", dir=scratch_dir()) as tmp:
        for name in GAMES:
            for platform in PLATFORMS:
                key = name + "-" + platform
                folder = Path(tmp) / key
                current = evidence["players"][key] = extract(args.dist, key, folder)
                for render in (False, True):
                    label = "render" if render else "logic"
                    result = current[label] = measure(game(name), platform, folder, render, args.runs)
                    print(key, label, round(result["medianMs"], 5), "ms, p95",
                          round(result["medianP95Ms"], 5), "ms", flush=True)
    evidence.update(ok=True, finishedUtc=now())
    write_json(args.reports / "benchmark.json", evidence)


if __name__ == "__main__":
    main()
