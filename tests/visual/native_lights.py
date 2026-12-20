"""Compare real Windows graphics paths and stress clustered light capacities."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.support.cli import cli
from toolchain.paths import TOOLS
from toolchain.projects.project import read_object, write_json

sys.path.insert(0, str(TOOLS / "python"))
import numpy as np
from PIL import Image


def fixture(project):
    game = dict(
        id="cells", title="Grid", width=512, height=320, scene="scenes/plain.json", script="assets/scripts/main.lua"
    )
    script = project / game["script"]
    script.parent.mkdir(parents=True, exist_ok=True)
    script.write_text("return {update=function(c, dt) end}\n", encoding="utf-8")
    write_json(project / "game.json", game)
    env = dict(
        sky="#000000",
        horizon="#000000",
        ground="#000000",
        ambient="#000000",
        intensity=0,
        shadows=False,
        bloom=0,
        ambientOcclusion=0,
        fxaa=False,
        vignette=0,
        samples=1,
        fogStart=32,
        fogEnd=64,
    )
    card = dict(id="card", position=[0, 0, -0.1], scale=[15, 10, 0.2], mesh=dict(model="@cube", roughness=0.8))

    def scene(name, lamps, ortho=False):
        camera = dict(eye=[0, 0, 8], target=[0, 0, 0], near=0.1, far=80, fov=45, ortho=ortho, height=6.6)
        write_json(
            project / f"scenes/{name}.json", dict(name=name, environment=env, camera3d=camera, entities=[card, *lamps])
        )

    def cluster(count):
        return [
            dict(
                id=f"red{i}", position=[0, 0, 3], light=dict(intensity=18 / count, range=7, color="#ff2000", priority=1)
            )
            for i in range(count)
        ]

    scene("plain", cluster(1))
    scene("dense", cluster(64))
    # A brighter, lower priority lamp must lose every intersection. More than
    # 2048 visible sources should never write beyond the assigned buffer.
    spare = [
        dict(id=f"blue{i}", position=[0, 0, 3], light=dict(intensity=200, range=7, color="#0020ff", priority=-1))
        for i in range(1991)
    ]
    scene("overflow", cluster(64) + spare)
    spots = []
    for i in range(10):
        spots.append(
            dict(
                id=f"spot{i}",
                position=[i - 4.5, (-1) ** i, 2.7],
                rotation=[0, 11 * (-1) ** i, 0],
                light=dict(intensity=12, range=6, cone=22, color="#57d0ff" if i % 2 else "#ff5200"),
            )
        )
    scene("perspective", spots)
    scene("parallel", spots, True)
    scene("away", [dict(id="left", position=[-50, 0, 3], light=dict(intensity=10, range=1))])


def run(work, reports, jobs):
    reports.mkdir(parents=True, exist_ok=True)
    project = work / "cells"
    fixture(project)
    evidence = {}

    def shot(scene, renderer):
        key = f"{scene}-{renderer}"
        path = reports / f"{key}.png"
        record = path.with_suffix(".json")
        cli(
            "screenshot",
            project,
            "--scene",
            scene,
            "--renderer",
            renderer,
            "--frames",
            2,
            "-o",
            path,
            "--report",
            record,
            *(("--no-build",) if evidence else ("-j", jobs)),
        )
        data = read_object(record)
        assert not data["errors"] and data["released"]["gpuObjects"] == 0
        gpu = data["final"]["resources"]["gpu"]
        device, stage = gpu["device"], gpu["stage"]
        assert device["requested"] == renderer and (renderer == "auto" or device["path"] == renderer)
        assert (stage["clusters"]["method"] == "compute") == device["compute"]
        evidence[key] = dict(device=device, clusters=stage["clusters"], upload=stage["lightUploadBytes"])
        return np.asarray(Image.open(path).convert("RGB"), dtype=float), stage

    ref, _ = shot("plain", "auto")
    assert ref[160, 256, 0] > 120
    legacy, old = shot("dense", "gl33")
    assert old["lightOverflow"] > 0 and old["clusters"]["lightsPerCell"] == 16
    assert ref[160, 256, 0] > legacy[160, 256, 0] + 35
    if evidence["plain-auto"]["device"]["compute"]:
        full, grid = shot("dense", "gl43")
        assert grid["clusters"]["peakLights"] == 64 and grid["lightOverflow"] == 0
        assert grid["gridLights"] == 64 and abs(full - ref).max() <= 1
        stress, grid = shot("overflow", "gl43")
        stats = grid["clusters"]
        assert stats["peakLights"] == 2048 and stats["droppedSources"] == 7
        assert stats["droppedLightLinks"] > 0 and grid["gridLights"] == 2048
        assert abs(stress - full).max() <= 1
        empty, grid = shot("away", "gl43")
        assert not grid["lightUploadBytes"] and not grid["gridLights"] and not grid["clusters"]["peakLights"]
        assert empty.max() < 5
        for scene in ("perspective", "parallel"):
            a, _ = shot(scene, "gl33")
            b, _ = shot(scene, "gl43")
            assert (a.max(axis=2) > 100).mean() > 0.05
            assert abs(a - b).mean() < 0.15 and (abs(a - b).max(axis=2) > 2).mean() < 0.001
    else:
        print("GL 4.3 unavailable, validated automatic fallback and the GL 3.3 path only.")
    write_json(reports / "comparison.json", evidence)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--reports", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=4)
    args = parser.parse_args()
    run(args.work.resolve(), args.reports.resolve(), args.jobs)
