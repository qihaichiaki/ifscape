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
        if c.entity("detour") and c.frame >= c.config.arrival//2 and c.frame < c.config.arrival//2+16 then
            x=-48
        end
        if c.entity("rush") and c.frame>=3 then x=24 end
        c.set("viewer",{position={x,0,0}})
        c.camera3D({eye={x,0,6},target={x,0,0}})
    end
}
"""


def fixture(root, side, arrival, textures):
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
            player=dict(windowsTextures=textures),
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
    for mode, budget in (("full", 96), ("off", 0), ("small", 1), ("detour", 96), ("rush", 96)):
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
                entities=[
                    dict(id="viewer"),
                    dict(id=mode),
                    dict(id="wall", scale=[6, 3, 0.1], mesh=dict(model="@cube", unlit=True)),
                ],
            ),
        )
    return Project.load(str(root))


def run(work, reports, jobs, side, arrival, pairs, renderer, textures):
    project = fixture(work / "project", side, arrival, textures)
    check = validate(project)
    require(check["ok"], check["issues"][:4])
    binary = build(project, "windows", work / "windows", clean=False, no_build=False, quiet=True, jobs=jobs)
    for backend in [renderer] if renderer else ("d3d12", "gl43"):
        match = None
        modes = ["off", "full"] * pairs + ["small", "detour", "rush"]
        for idx, mode in enumerate(modes):
            folder = reports / (backend + str(idx) + "-" + mode)
            target = 3 if mode == "rush" else arrival
            plan = dict(
                scene=f"scenes/{mode}.json",
                windowsRenderer=backend,
                steps=[
                    dict(op="benchmark", frames=target + 6, warmup=2, profile=True, render=True),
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
            require(compressed == (textures == "bc7" and gpu["device"]["compute"]), gpu.get("cookedTextures"))
            rows = result["frameProfile"]["rows"]
            row = next(item for item in rows if item["frame"] == target)
            worst = max(rows, key=lambda item: item["elapsedMs"])
            stream = gpu.get("stream")
            print(
                backend,
                mode,
                round(row["elapsedMs"], 4),
                "ms, max",
                round(worst["elapsedMs"], 4),
                "at",
                worst["frame"],
                cache,
                stream,
                flush=True,
            )
            if mode == "off":
                require(cache is None and stream is None, (cache, stream))
                continue
            if mode == "rush" and stream is None:
                # The blueprint can become ready only after all four active
                # images have already been consumed on the rendering thread.
                continue
            require(cache is not None and stream is not None, (backend, mode, cache, stream))
            require(cache["peakBytes"] <= cache["budgetBytes"] and cache["failed"] == 0, cache)
            require(
                stream["budgetBytes"] == cache["budgetBytes"] and stream["peakBytes"] <= stream["budgetBytes"], stream
            )
            require(stream["failed"] == stream["bytes"] == stream["staged"] == 0, stream)
            if mode == "rush":
                continue
            if mode in ("full", "detour"):
                require(cache["hits"] > 0, cache)
                require(stream["hits"] > 0 and stream["frames"] >= stream["hits"], stream)
                require(stream["hits"] + stream["partial"] <= 4 and stream["pending"] == 0, stream)
                if mode == "detour":
                    require(stream["retired"] > 0, stream)
                if side >= 768:
                    require(any("streamUpload" in frame["phases"] for frame in rows), stream)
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
    p.add_argument("--renderer", choices=("auto", "gl43", "d3d12"))
    p.add_argument("--textures", choices=("source", "bc7"), default="bc7")
    args = p.parse_args()
    run(
        args.work.resolve(),
        args.reports.resolve(),
        args.jobs,
        args.side,
        args.arrival,
        args.pairs,
        args.renderer,
        args.textures,
    )
