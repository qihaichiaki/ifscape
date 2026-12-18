"""Complete the Lua and mixed games from four test hosts and four deliverable development ZIPs."""
from __future__ import annotations

import argparse
from pathlib import Path
import tempfile
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.integration.acceptance import compare, states
from tests.support.host import require
from tests.support.package_support import PLATFORMS, VERSION, entrypoints, extract, game, now, run
from toolchain.inspection.compare import pixels
from toolchain.build.package import sha256
from toolchain.projects.project import read_object, scratch_dir, write_json
from toolchain.inspection.replay import validate_replay


def exercise(dist, tmp, out, project, host, dev):
    stem = project.id + ("-dev-" if dev else "-") + host
    folder = tmp / stem
    entry = extract(dist, stem, folder)
    manifest = read_object(dist / (stem + ".manifest.json"))
    require((manifest["project"], manifest["platform"]) == (project.id, host), stem)
    require((folder / "PLAYTEST.md").is_file() == dev and (folder / "README.md").is_file(), stem)
    if host == "windows":
        entry["directDLLs"] = entrypoints(folder / (project.id + ".exe"))
    entry.update(dev=dev, cases={})
    simulations = {}
    for file in sorted((project.path / "tests").glob("*.json")):
        script = read_object(file)
        if file.stem == "win":
            script["steps"].append({"op": "capture", "name": "victory"})
        validate_replay(project, script, file.name)
        data = run(project, host, folder, script, out / stem, render=True)
        final = data["final"]
        require(data["version"] == final["version"] == VERSION, stem)
        require(data["assertions"] and all(c["ok"] for c in data["assertions"]), (stem, file.stem))
        require(final["script"]["files"], "Missing Lua modules")
        item = entry["cases"][file.stem] = {
            "sourceSha256": sha256(file), "assertions": len(data["assertions"]),
            "frame": final["frame"], "seed": final["seed"], "phase": final["state"]["phase"],
            "host": data["host"], "checkpoints": len(data["snapshots"]) + 1, "released": data["released"]}
        simulations[file.stem] = states(data)
        if file.stem == "win":
            require(item["phase"] == {"tidal": "won", "skyway": "complete"}[project.id], stem)
            shot, = data["captures"]
            path = out / stem / "victory.png"
            require((shot["width"], shot["height"]) == (1280, 720) and sha256(path) == shot["sha256"], stem)
            entry["victory"] = {"file": path.relative_to(out).as_posix(), "sha256": shot["sha256"],
                                "frame": shot["frame"], "state": final["state"]}
    require("victory" in entry, stem)
    print(stem, len(simulations), "replays", sum(c["assertions"] for c in entry["cases"].values()),
          "assertions", entry["cases"]["win"]["phase"], flush=True)
    return stem, entry, simulations


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dist", type=Path, required=True)
    parser.add_argument("--reports", type=Path, required=True)
    args = parser.parse_args()
    out = args.reports.resolve()
    require(not out.is_relative_to(args.dist.resolve()), "Keep the archives separate from test output")
    result = {"version": VERSION, "startedUtc": now(), "packages": {}, "comparisons": {}}
    with tempfile.TemporaryDirectory(prefix="script-packages-", dir=scratch_dir()) as root:
        for name in ("skyway", "tidal"):
            project = game(name)
            baseline = {}
            for dev in (False, True):
                for platform in PLATFORMS:
                    key, entry, actual = exercise(args.dist, Path(root), out, project, platform, dev)
                    result["packages"][key] = entry
                    ordinary = f"{name}-{platform}"
                    if dev:
                        origin, tolerance, limit = ordinary, 0, .001
                    elif platform == "web":
                        origin, tolerance, limit = name + "-windows", .0001, 3
                    else:
                        baseline[key] = actual
                        continue
                    state = compare(baseline[origin], actual, tolerance)
                    delta = pixels(out / origin / "victory.png", out / key / "victory.png", limit)
                    require(delta["ok"], (key, delta))
                    result["comparisons"][key] = {"reference": origin, "state": state, "tolerance": tolerance,
                                                  "image": delta}
                    if not dev:
                        baseline[key] = actual
    cases = [c for p in result["packages"].values() for c in p["cases"].values()]
    result.update(ok=True, finishedUtc=now(), replays=len(cases), assertions=sum(c["assertions"] for c in cases))
    write_json(out / "packages.json", result)
    print("Final examples:", result["replays"], "replays", result["assertions"], "assertions")


if __name__ == "__main__":
    main()
