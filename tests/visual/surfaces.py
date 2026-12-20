"""Verify physical surface observations at known instance, alpha, shadow and HUD pixels."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from apps.cli.app import parser
from tests.support.host import require
from tests.visual.d3d12 import fixture
from toolchain.inspection import study
from toolchain.projects.project import Project, build, read_object, write_json

POINTS = ((210, 200), (391, 201), (170, 200), (300, 200), (0, 0), (599, 399))


def prepare(root):
    project = fixture(root)
    scene = read_object(root / "scenes/wall.json")
    scene["camera3d"]["eye"] = [0, 0, 5]
    scene["environment"].update(shadows=False, samples=4)
    scene["camera2d"] = {"center": [300, 200]}
    scene["entities"][1]["mesh"].update(unlit=True, color="#48d9af")
    scene["entities"].append(dict(id="marker", position=[300, 200, 0], sprite=dict(size=[40, 30], color="#ff00ff")))
    write_json(root / "scenes/plates.json", dict(scene, name="plates"))
    write_json(root / "scenes/empty.json", dict(name="empty", entities=[]))
    return project


def verify(project, binary, folder, scene, mode):
    options = [
        "study",
        str(project.path),
        "--scene",
        f"scenes/{scene}.json",
        "--out",
        str(folder),
        "--at",
        "1",
        "--renderer",
        "d3d12",
        "--dev",
        "--no-build",
        "--json",
    ]
    if mode == "full":
        options.append("--surfaces")
        if scene != "empty":
            options.extend(["--entity", "wall"])
    if mode != "base":
        for x, y in POINTS:
            options.extend(["--pixel", str(x), str(y)])
    args = parser().parse_args(options)
    plan = study.plan(args, project)
    result = study.measure(args, project, binary, plan)
    require(result["ok"], result.get("errors"))
    m = read_object(folder / "index.json")["moments"][0]
    return (folder / m["image"]).read_bytes(), m.get("surfaces")


def run(args):
    work = args.work.resolve()
    project = prepare(work / "project")
    binary = build(
        project,
        "windows",
        project.build_dir("windows", None, dev=True),
        dev=True,
        clean=False,
        no_build=False,
        quiet=True,
        jobs=args.jobs,
    )
    for scene in ("plates", "wall", "empty"):
        folder = args.reports.resolve() / scene
        baseline, _ = verify(project, binary, folder / "base", scene, "base")
        full, frame = verify(project, binary, folder / "full", scene, "full")
        sparse, query = verify(project, binary, folder / "points", scene, "points")
        require(baseline == full == sparse, "diagnostic changed final pixels")
        require(query["readbackBytes"] <= 4096 and frame["nonFinite"] == 0, query)
        for a, b in zip(frame["samples"], query["samples"]):
            require(a["hit"] == b["hit"] and a["finalRGB"] == b["finalRGB"], (a, b))
            if not a["hit"]:
                continue
            require(a["surface"]["id"] == b["surface"]["id"] and a.get("instance") == b.get("instance"), (a, b))
            for k in ("normal", "uv", "position", "direct", "indirect", "emission", "beforeFog"):
                require(max(abs(x - y) for x, y in zip(a[k], b[k])) < 0.001, (k, a, b))
        left, right, gap, center, *_ = frame["samples"]
        if scene == "plates":
            for p, number in ((left, 0), (right, 1)):
                src = p["surface"]
                require(src["entity"] == "gates" and p["instance"] == number, p)
                require(src["material"] == "clay" and src["maps"]["albedo"] == "assets/gate.glb#0", src)
                require(src["instances"] == "assets/gate.instances" and abs(p["position"][2] - 2) < 0.0001, p)
                require(p["direct"] == p["indirect"] == [0, 0, 0] and p["emission"] == p["albedo"], p)
            require(gap["surface"]["entity"] == "wall", gap)
            require(center["surface"]["entity"] == "wall" and center["finalRGB"] == [255, 0, 255], center)
            require(max(abs(a - b) for a, b in zip(center["position"], [0.005, -0.005, -1])) < 0.0001, center)
            require(
                frame["entities"][0]["entity"] == "wall" and frame["entities"][0]["bounds"] == [0, 0, 600, 400],
                frame["entities"],
            )
        elif scene == "wall":
            require(
                left["sunVisibility"] == 0 and gap["sunVisibility"] == 1 and center["sunVisibility"] == 1,
                (left, gap, center),
            )
            require(left["surface"]["entity"] == "wall" and max(left["direct"]) < 0.001, left)
        else:
            require(not left["hit"] and not frame["covered"] and not frame["layers"], frame)
        print(scene, frame["draws"], frame["covered"], frame["readbackBytes"], query["readbackBytes"], flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--work", type=Path, required=True)
    p.add_argument("--reports", type=Path, required=True)
    p.add_argument("--jobs", type=int, default=4)
    run(p.parse_args())
