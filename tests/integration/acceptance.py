"""Play both games from the extracted test hosts. tests/e2e/retail.py checks shipping games."""
from __future__ import annotations
import argparse
import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.support.package_support import DIST, GAMES, PLATFORMS, ROOT, VERSION, entrypoints, extract, game, now, run
from tests.support.host import require
from toolchain.projects.project import read_object, scratch_dir, write_json
from toolchain.inspection.replay import validate_replay
from PIL import Image
import numpy as np

STATE_FIELDS = ("scene", "name", "frame", "time", "seed", "paused", "frozen", "running",
                "state", "config", "entities", "environment", "camera2d", "camera3d",
                "particles", "events", "properties", "contacts", "input")


def scripts(project):
    for file in sorted((project.path / "tests").glob("*.json")):
        yield file.stem, read_object(file)
    album = "gallery" if project.id == "tide" else "album"
    yield album, read_object(project.path / "tests/visual" / (album + ".json"))
    if project.id == "tide":
        # Capture the live loss and victory screens on the already verified input routes.
        for source, label in (("win", "victory"), ("defeat", "defeat")):
            script = read_object(project.path / "tests" / (source + ".json"))
            index = next(i for i, s in enumerate(script["steps"])
                         if s["op"] == "snapshot" and s["name"] == label)
            script["steps"][index] = {"op": "capture", "name": "tide_" + label}
            yield "visual_" + label, script
    stress = subprocess.check_output([sys.executable, str(project.path / "tests/stress.py")], cwd=ROOT)
    yield "stress", json.loads(stress)


def steps(script):
    return sum(2 if s["op"] == "tap" else s["frames"] if s["op"] in ("advance", "step") else 0
               for s in script["steps"])


def states(report):
    frames = [(s["name"], s["state"]) for s in report["snapshots"]] + [("final", report["final"])]
    return {f"{index}.{name}": {key: state[key] for key in STATE_FIELDS}
            for index, (name, state) in enumerate(frames)}


def compare(left, right, tolerance):
    stats = {"checkpoints": len(left), "scalarValues": 0, "maxAbsoluteDelta": 0, "maxPath": None}

    def visit(a, b, path):
        if isinstance(a, dict):
            require(isinstance(b, dict) and a.keys() == b.keys(), f"Keys differ at {path}")
            for key, value in a.items():
                visit(value, b[key], f"{path}/{key}")
        elif isinstance(a, list):
            require(isinstance(b, list) and len(a) == len(b), f"Array length differs at {path}")
            for index, value in enumerate(a):
                visit(value, b[index], f"{path}/{index}")
        else:
            stats["scalarValues"] += 1
            if type(a) in (float, int) and type(b) in (float, int):
                delta = abs(a - b)
                if delta > stats["maxAbsoluteDelta"]:
                    stats.update(maxAbsoluteDelta=delta, maxPath=path)
                require(math.isfinite(delta) and delta <= tolerance, f"{path}: {a} versus {b}")
            else:
                require(a == b and type(a) is type(b), f"{path}: {a} versus {b}")
    visit(left, right, "")
    return stats


def compare_images(folder, names):
    results = {}
    for name in names:
        images = []
        for host in PLATFORMS:
            with Image.open(folder / host / (name + ".png")) as image:
                require(image.size == (1280, 720), f"{name} dimensions")
                images.append(np.array(image.convert("RGB"), dtype=np.int16))
            require(images[-1].std() > 8, f"Flat image {name}")
        difference = np.abs(images[0] - images[1])
        mean = float(difference.mean())
        require(mean < 3, f"{name} cross-platform RGB difference {mean}")
        results[name] = {"meanRGB": round(mean, 6), "p99Channel": float(np.percentile(difference, 99)),
                         "maxChannel": int(difference.max())}
    return results


def exercise(project, platform, folder, output, reference, comparisons):
    summary = {"cases": {}, "captures": {}, "assertions": 0, "failed": 0}
    if platform == "windows":
        summary["directDLLs"] = entrypoints(folder / (project.id + ".exe"))
    for name, script in scripts(project):
        validate_replay(project, script, name)
        result = run(project, platform, folder, script, output / platform)
        final = result["final"]
        count = len(result["assertions"])
        failures = sum(not x["ok"] for x in result["assertions"])
        summary["failed"] += failures
        require(count > 0 and not failures, name)
        summary["assertions"] += count
        case = {"assertions": count, "host": result["host"], "elapsedMs": result["elapsedMs"],
                "frame": final["frame"], "phase": final["state"]["phase"], "seed": final["seed"],
                "released": result["released"], "snapshots": [s["name"] for s in result["snapshots"]]}
        if name == "stress":
            case.update(requestedTicks=steps(script), finalState=final["state"])
        if "browser" in result:
            summary["browser"] = result["browser"]["version"]
        if result["captures"]:
            case.update(lastCaptureResources=final["resources"]["gpu"], finalMemory=final["performance"]["memoryBytes"])
        if name in ("win", "feathers", "album"):
            require(final["state"]["phase"] == "won", "No victory")
        summary["cases"][name] = case
        for item in result["captures"]:
            summary["captures"][item["name"]] = {k: item[k] for k in ("sha256", "bytes", "width", "height", "frame")}
        snapshots = states(result)
        if platform == "windows":
            reference[name] = snapshots
        else:
            comparisons[name] = compare(reference[name], snapshots, 0.0001)
        print(project.id, platform, name, count, "assertions", len(result["captures"]), "captures", flush=True)
    require(len(set(i["sha256"] for i in summary["captures"].values())) == len(summary["captures"]),
            "Repeated image in album")
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dist", type=Path, default=DIST)
    parser.add_argument("--reports", type=Path, default=ROOT / ".local/reports/local/release")
    args = parser.parse_args()
    reports = args.reports.resolve()
    builds = read_object(reports / "build.json")
    require(builds["version"] == VERSION, "Expected a matching build")
    images = reports / "screenshots"
    result = {"version": VERSION, "startedUtc": now(), "packages": {}, "stateParity": {},
              "fieldsCompared": list(STATE_FIELDS), "imageParity": {}}
    with tempfile.TemporaryDirectory(prefix="release-", dir=scratch_dir()) as temp:
        for name in GAMES:
            project = game(name)
            reference = {}
            parity = result["stateParity"][name] = {}
            for platform in PLATFORMS:
                stem = f"{name}-{platform}"
                folder = Path(temp) / "自动化 宿主" / stem
                require(read_object(args.dist / (stem + ".manifest.json")).get("profile") == "test",
                        "Use --dist with matching test hosts. Standalone games use tests/e2e/retail.py.")
                info = extract(args.dist, stem, folder)
                expected = next(x for x in builds["builds"] if x["project"] == name and x["platform"] == platform)
                require(info["sha256"] == expected["sha256"], "Archive differs from build")
                info.update(exercise(project, platform, folder, images, reference, parity))
                result["packages"][stem] = info
            shots = result["packages"][name + "-windows"]["captures"]
            require(shots.keys() == result["packages"][name + "-web"]["captures"].keys(), "Capture mismatch")
            result["imageParity"].update(compare_images(images, shots))
    result.update(ok=True, finishedUtc=now())
    write_json(reports / "games.json", result)
    print("All archive, state, screenshot and release checks passed.")


if __name__ == "__main__":
    main()
