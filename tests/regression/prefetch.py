"""Measure native PNG/BC7 arrivals, check exact parity and the speculative byte budget."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tests.support.host import require
from toolchain.paths import TOOLS
from toolchain.projects.project import Project, build, write_json
from toolchain.projects.validate import validate
from toolchain.sessions.runner import execute

sys.path.insert(0, str(TOOLS / "python"))
import numpy as np
from PIL import Image


SCRIPT = """
return {
    update=function(c)
        local x=c.frame>=c.config.arrival and 24 or 0
        c.set("viewer",{position={x,0,0}})
        c.camera3D({eye={x,0,6},target={x,0,0}})
    end
}
"""


def fixture(root, side, arrival):
    assets = root / "assets"
    (assets / "scripts").mkdir(parents=True, exist_ok=True)
    (assets / "scripts/main.lua").write_text(SCRIPT, encoding="utf-8")
    write_json(
        root / "game.json",
        dict(
            id="warm",
            title="Transfer",
            width=640,
            height=384,
            script="assets/scripts/main.lua",
            scene="scenes/full.json",
            config=dict(arrival=arrival),
            player=dict(windowsTextures="bc7"),
        ),
    )
    y, x = np.mgrid[:side, :side]
    entities = []
    for i in range(4):
        file = f"panel{i}.png"
        pixels = np.stack([10 + x * 196 // side, 22 + y * 182 // side, x * 0 + 53 * i + 20], -1).astype("u1")
        Image.fromarray(pixels).save(assets / file, format="PNG")
        entities.append(
            dict(
                id=f"face{i}",
                position=[(i - 1.5) * 1.4, 0, 0],
                scale=[1.25, 2, 0.1],
                mesh=dict(model="@cube", unlit=True, texture="assets/" + file),
            )
        )
    write_json(root / "scenes/room.json", dict(name="room", entities=entities))
    for mode, budget in (("full", 96), ("off", 0), ("small", 1)):
        camera = dict(eye=[0, 0, 6], target=[0, 0, 0], height=4, ortho=True)
        partition = dict(
            follow="viewer",
            loadDistance=5,
            keepDistance=12,
            prepareDistance=28,
            prefetchMiB=budget,
            cells=[dict(id="hall", scene="scenes/room.json", origin=[24, 0, 0])],
        )
        write_json(
            root / f"scenes/{mode}.json",
            dict(
                name=mode,
                camera3d=camera,
                partition=partition,
                environment=dict(shadows=False, ambientOcclusion=0, bloom=0, fxaa=False),
                entities=[dict(id="viewer"), dict(id="wall", scale=[6, 3, 0.1], mesh=dict(model="@cube", unlit=True))],
            ),
        )
    return Project.load(str(root))


def run(work, reports, jobs, side, arrival, pairs):
    project = fixture(work / "project", side, arrival)
    check = validate(project)
    require(check["ok"], check["issues"][:4])
    binary = build(project, "windows", work / "windows", clean=False, no_build=False, quiet=True, jobs=jobs)
    for backend in ("gl33", "auto"):
        match = None
        modes = ["off", "full"] * pairs + ["small"]
        for idx, mode in enumerate(modes):
            folder = reports / (backend + str(idx) + "-" + mode)
            plan = dict(
                scene=f"scenes/{mode}.json",
                windowsRenderer=backend,
                steps=[
                    dict(op="benchmark", frames=16, warmup=arrival - 8, profile=True, render=True),
                    dict(op="capture", name="arrived", gameOnly=True),
                ],
            )
            result = execute(project, "windows", binary, plan, folder, render=True, timeout=180)
            write_json(folder / "result.json", result)
            require(result["ok"] and not any(result["released"].values()), result.get("errors"))
            sha = result["captures"][0]["sha256"]
            match = match or sha
            require(match == sha, "prefetch changed image")
            r = result["final"]["resources"]
            cache = r.get("prefetch")
            gpu = r["gpu"]
            compressed = bool(gpu.get("cookedTextures", {}).get("textures"))
            require(compressed == (backend == "auto" and gpu["device"]["compute"]), gpu.get("cookedTextures"))
            row = next(item for item in result["frameProfile"]["rows"] if item["frame"] == arrival)
            print(backend, mode, round(row["elapsedMs"], 4), "ms", cache, flush=True)
            if mode == "off":
                require(cache is None, cache)
                continue
            require(cache["peakBytes"] <= cache["budgetBytes"] and cache["failed"] == 0, cache)
            if mode == "full":
                require(cache["hits"] > 0, cache)
                if compressed:
                    require(cache["pixelsUsed"] == 0, cache)
                else:
                    require(cache["pixelsUsed"] > 0, cache)
            else:
                require(cache["budgetBytes"] == 1048576, cache)
                if not compressed:
                    require(cache["pixelsUsed"] == 0, cache)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--work", type=Path, required=True)
    p.add_argument("--reports", type=Path, required=True)
    p.add_argument("--jobs", type=int, default=3)
    p.add_argument("--side", type=int, default=768)
    p.add_argument("--arrival", type=int, default=720)
    p.add_argument("--pairs", type=int, default=1)
    args = p.parse_args()
    run(args.work.resolve(), args.reports.resolve(), args.jobs, args.side, args.arrival, args.pairs)
