"""Build and test the review regressions with the two actual renderers."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import shutil
import tempfile
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.support.host import ROOT, browser, native, require
from tests.support.package_support import PLATFORMS, VERSION, now, run
from toolchain.inspection.compare import pixels
from toolchain.projects.project import Project, build, read_object, scratch_dir, write_json
from toolchain.projects.validate import validate

FIXTURE = ROOT / "tests/fixtures/runtime"


def live_memory(gpu):
    # The peaks span the session. Staging and screenshot arenas can be
    # reused by later frames and are independent of asset lifetime.
    memory = gpu.get("memory", {})
    return {
        "objects": gpu["objects"],
        "textures": gpu["textures"],
        "textureBytesEstimate": gpu["textureBytesEstimate"],
        "models": gpu.get("stage", {}).get("modelCount", 0),
        "allocated": memory.get("defaultBytes"),
        "targets": memory.get("targets"),
        "acceleration": memory.get("acceleration"),
    }


def exercise(host):
    def ask(*steps):
        reply = host.send(*steps)
        require(reply["ok"], reply.get("errors"))
        return reply["final"]

    reset = {"op": "reset"}
    draw = {"op": "capture", "name": "sample"}
    initial = ask({"op": "pause", "value": True}, reset, draw)
    # Fail after start() during GPU preflight. The player must retain the old scene.
    bad = {"name": "invalid", "entities": [{"id": "x", "mesh": {"model": "assets/missing.glb"}}]}
    rejected = host.patch("scenes/main.json", json.dumps(bad).encode("utf-8"))
    require(not rejected["ok"] and "missing.glb" in str(rejected["errors"]), rejected.get("errors"))
    retained = ask(draw)
    require(initial["generation"] == retained["generation"] and initial["name"] == retained["name"], retained["name"])
    for name in ("count", "bytes"):
        require(initial["resources"][name] == retained["resources"][name], f"Rollback leaked {name}")
    resident = live_memory(initial["resources"]["gpu"])
    require(resident == live_memory(retained["resources"]["gpu"]), "Rollback leaked GPU resources")
    baseline = None
    samples = []
    for index in range(20):
        mesh = ask({"op": "tap", "key": "C"}, draw)
        require(mesh["resources"]["gpu"]["stage"]["visibleDraws"] > 0, "mesh was not drawn")
        final = ask(reset, draw)
        stats = final["resources"]["gpu"]
        stage = stats.get("stage", {})
        require(stage.get("visibleDraws", 0) == 0 and not stage.get("shadowMapSize", 0) and not stage.get("dxr"), stats)
        sample = {key: final["resources"][key] for key in ("bytes", "count")}
        sample.update(live_memory(stats))
        if baseline is None:
            baseline = sample
        require(sample == baseline, ("unbounded cache", baseline, sample))
        samples.append(sample)
    fresh = ask({"op": "reload"}, draw)
    require(live_memory(fresh["resources"]["gpu"]) == resident, "fresh reload retained stale models")
    return {"cycles": len(samples), "first": samples[0], "last": samples[-1],
            "rejected": [e.split(":")[0] for e in rejected["errors"]], "retainedGeneration": retained["generation"],
            "initial": initial["resources"]["gpu"], "reloaded": fresh["resources"]["gpu"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, default=ROOT / ".local/build/runtime-edges")
    parser.add_argument("--reports", type=Path, default=ROOT / ".local/reports/local/runtime-edges")
    parser.add_argument("--jobs", type=int, default=8)
    parser.add_argument("--no-build", action="store_true")
    parser.add_argument("--platform", choices=PLATFORMS)
    args = parser.parse_args()
    project = Project.load(str(FIXTURE))
    review = validate(project)
    require(review["ok"], review)
    report = {"version": VERSION, "startedUtc": now(), "platforms": {}}
    for platform in [args.platform] if args.platform else PLATFORMS:
        binary = build(project, platform, args.work.resolve() / platform, clean=False,
                       no_build=args.no_build, quiet=False, jobs=args.jobs)
        folder = args.reports / "screenshots" / platform
        physics = run(project, platform, binary, read_object(project.script("physics.json")), folder)
        final = physics["final"]
        require(physics["version"] == VERSION and final["frame"] == 150, "Wrong runtime or tick")
        actors = final["entities"]
        require(actors["drop"]["position"][1] == actors["nudged"]["position"][1], "Sleeping control differs")
        frames = run(project, platform, binary, read_object(project.script("render.json")), folder)
        images = {}
        for shot in frames["captures"]:
            name = shot["name"]
            delta = pixels(folder / "empty.png", Path(shot["file"]), 0)
            if name in ("mesh", "meshAgain", "sky"):
                require(delta["meanRGB"] > 1, f"{name} is empty")
            else:
                require(delta["changedPixels"] == 0, f"Residual 3D pixels after {name}")
            images[name] = {k: shot[k] for k in ("frame", "sha256", "width", "height")}
            images[name].update(meanRGB=delta["meanRGB"], changedPixels=delta["changedPixels"])
        require(images["mesh"]["sha256"] == images["meshAgain"]["sha256"], "Recreated mesh changed")
        with tempfile.TemporaryDirectory(dir=scratch_dir(), prefix="runtime-") as root:
            tree = Path(root) / "player"
            shutil.copytree(binary, tree)
            with (native(tree / (project.id + ".exe")) if platform == "windows" else browser(tree)) as host:
                cycle = exercise(host)
            cycle["released"] = host.released
        report["platforms"][platform] = {"physics": physics["assertions"], "render": frames["assertions"],
            "captures": images, "cycle": cycle, "released": frames["released"], "physicsReleased": physics["released"],
            "graphics": frames["final"]["resources"]["gpu"]["version"]}
        print(platform, "physics, render, rollback and 20 resets passed", flush=True)
    report["finishedUtc"] = now()
    write_json(args.reports / "runtime.json", report)


if __name__ == "__main__":
    main()
