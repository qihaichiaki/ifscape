"""Drive D3D12 through changing GLB cells while a static backdrop stays resident."""

from __future__ import annotations

import argparse
from io import BytesIO
from pathlib import Path
import sys
from types import SimpleNamespace

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tests.support.host import require
from toolchain.paths import TOOLS
from toolchain.projects.project import Project, build, write_json
from toolchain.sessions.runner import execute

sys.path.insert(0, str(TOOLS / "python"))
import numpy as np
from PIL import Image
from toolchain.assets import BinaryScene


SCRIPT = """
return {
    update=function(c)
        local f=c.frame-c.config.arrive
        local x=f<0 and 0 or f<3 and 24 or f<6 and 0 or f<9 and 48 or f<12 and 24 or 0
        if c.config.turnBack then
            x=f<0 and 0 or -40
            c.set("keep",{position={x,c.frame%9/50,-1}})
        end
        c.set("viewer",{position={x,0,0}})
        c.camera3D({eye={x,0,6},target={x,0,0}})
    end,
    afterPhysics=function(c)
        if c.entity("block0/pilot") then
            c.state.hand=c.socket("block0/pilot","hand_r").position
        end
    end
}
"""


def relief(index, size, side):
    y, x = np.mgrid[: size + 1, : size + 1].reshape(2, -1) / size
    r = np.hypot(x - 0.5, y - 0.5) * 48 + index
    z = 0.046 * np.cos(r)
    p = np.stack([(x - 0.5) * 1.3, (y - 0.5) * 2.1, z], 1)
    n = np.stack([np.sin(r) * (x - 0.5), np.sin(r) * (y - 0.5), np.full_like(r, 0.41)], 1)
    n /= np.linalg.norm(n, axis=1)[:, None]
    b = np.arange(len(p)).reshape(size + 1, size + 1)[:-1, :-1].reshape(-1, 1)
    indices = (b + [0, 1, size + 2, 0, size + 2, size + 1]).ravel()
    part = SimpleNamespace(position=p, normal=n, color=np.full((len(p), 4), 255), uvs=list(zip(x, y)), indices=indices)
    tile = SimpleNamespace(name="relief", triangles=len(indices) // 3, parts={"enamel": part})
    mat = dict(roughness=0.48, metallic=0.22)
    if side:
        v, u = np.mgrid[:side, :side]
        pixels = np.stack(
            [16 + u * 200 // side, 31 + v * 205 // side, (u // 97 + v // 113 + index * 31) % 190 + 54], -1
        )
        stream = BytesIO()
        Image.fromarray(pixels.astype("u1")).save(stream, format="PNG")
        mat["texture"] = stream.getvalue()
        # Embedded detail textures must survive the worker-to-GPU transfer.
        coat = BytesIO()
        Image.fromarray(pixels[::16, ::16].astype("u1")).save(coat, format="PNG")
        mat.update(clearcoat=1, clearcoatRoughness=.2, clearcoatMap=coat.getvalue())
    return BinaryScene(tile, materials={"enamel": mat}).bytes()


def fixture(root, arrive, grid, side, textures):
    assets = root / "assets"
    (assets / "scripts").mkdir(parents=True, exist_ok=True)
    (assets / "scripts/main.lua").write_text(SCRIPT, encoding="utf8")
    write_json(
        root / "game.json",
        dict(
            id="reliefs",
            title="Reliefs",
            width=640,
            height=384,
            script="assets/scripts/main.lua",
            scene="scenes/full.json",
            config=dict(arrive=arrive),
            player=dict(windowsTextures=textures),
        ),
    )
    cells = []
    actor = Path(__file__).resolve().parents[2] / "templates/locomotion/assets/models/actor.glb"
    (assets / "pilot.glb").write_bytes(actor.read_bytes())
    for i in range(2):
        entities = [
            dict(
                id="pilot",
                position=[0, -1.05, 1.2],
                rotation=[0, 180, 0],
                mesh=dict(model="assets/pilot.glb", animation="Jog_Fwd_Loop", time=0.17, speed=0),
            ),
            dict(
                id="mirror",
                position=[1.2, -1.05, 1.2],
                rotation=[0, 165, 0],
                scale=[-0.9, 1, 1],
                mesh=dict(
                    model="assets/pilot.glb",
                    animation="Jog_Fwd_Loop",
                    time=0.17 if i == 0 else 0.32,
                    color="#ffc9a6",
                    speed=0,
                ),
            ),
        ]
        for k in range(4):
            path = f"assets/channel{i}-{k}.glb"
            (root / path).write_bytes(relief(4 * i + k, grid, side))
            entities.append(dict(id=f"plate{k}", position=[(k - 1.5) * 1.4, 0, 0], mesh=dict(model=path)))
        scene = f"scenes/block{i}.json"
        write_json(root / scene, dict(name=f"block{i}", entities=entities))
        cells.append(dict(id=f"block{i}", scene=scene, origin=[24 * (i + 1), 0, 0]))
    # Permanent and streamed triangles share the same acceleration-structure arena.
    (assets / "keep.glb").write_bytes(relief(8, grid, 0))
    fixed = [
        dict(id="viewer"),
        dict(id="keep", position=[0, 0, -1], scale=[6, 3, 1], mesh=dict(model="assets/keep.glb")),
    ]
    for mode, budget in (("off", 0), ("full", 160)):
        partition = dict(
            follow="viewer", loadDistance=4, keepDistance=7, prepareDistance=29, prefetchMiB=budget, cells=cells
        )
        env = dict(shadows=True, shadowSoftness=0, ambientOcclusion=0, fxaa=False, bloom=0, samples=1)
        camera = dict(eye=[0, 0, 6], target=[0, 0, 0], height=4, ortho=True)
        write_json(
            root / f"scenes/{mode}.json",
            dict(name=mode, camera3d=camera, partition=partition, entities=fixed, environment=env),
        )
    return Project.load(str(root))


def run(args):
    work = args.work.resolve()
    project = fixture(work / "project", args.arrive, args.grid, args.side, args.textures)
    binary = build(project, "windows", work / "windows", clean=False, no_build=False, quiet=True, jobs=args.jobs)
    reference = None
    for mode in ("off", "full"):
        folder = args.reports.resolve() / mode
        steps = [dict(op="benchmark", frames=args.arrive - 2, warmup=2, profile=True, render=True)]
        for f in range(13):
            if f:
                steps.append(dict(op="advance", frames=1))
            if f == 1:
                steps.extend([dict(op="capture", name="refit", gameOnly=True), dict(op="snapshot", name="refit")])
            if f % 3 == 0:
                steps.extend([dict(op="capture", name=f"f{f}", gameOnly=True), dict(op="snapshot", name=str(f))])
        plan = dict(scene=f"scenes/{mode}.json", windowsRenderer="d3d12", steps=steps)
        result = execute(project, "windows", binary, plan, folder, render=True, timeout=180)
        write_json(folder / "result.json", result)
        require(result["ok"] and not any(result["released"].values()), result.get("errors"))
        images = [item["sha256"] for item in result["captures"]]
        require(images.pop(1) == images[0], "updating the same pose changed its silhouette or shadow")
        require(images[0] == images[3] and images[1] == images[4] and len(set(images)) == 3, images)
        hand = result["snapshots"][0]["state"]["state"]["hand"]
        require(len(hand) == 3 and 23 < hand[0] < 25, hand)
        if reference:
            require(reference == (images, hand), "preparation changed the rendered or gameplay pose")
        reference = (images, hand)
        samples = [s["state"]["resources"] for s in result["snapshots"]]
        stages = [r["gpu"]["stage"] for r in samples]
        update = stages.pop(1)["dxr"]
        samples.pop(1)
        require(update["refits"] > 0 and update["skinBytes"] > 0, update)
        require(not stages[1]["dxr"]["skinCapacity"] and not stages[-1]["dxr"]["skinCapacity"], stages[-1]["dxr"])
        rows = result["frameProfile"]["rows"]
        print(
            mode,
            "arrival",
            rows[-1]["elapsedMs"],
            "worst",
            max(r["elapsedMs"] for r in rows),
            "builds",
            [g["dxr"]["staticBuilds"] for g in stages],
            "uploads",
            [r["gpu"]["uploadBytes"] for r in samples],
            samples[0]["gpu"].get("stream"),
            flush=True,
        )
        require([g["modelCount"] for g in stages] == [6, 1, 6, 6, 1], stages[-1])
        if args.side:
            require([g["layeredDraws"] for g in stages] == [4, 0, 4, 4, 0], stages[-1])
            pipelines = stages[0]["materialPipelines"]
            require(not pipelines["failed"], pipelines)
            if mode == "full" and samples[0]["gpu"]["stream"]["hits"] == 5:
                require(pipelines["used"] == 1 and pipelines["built"] == 1, pipelines)
        require(stages[0]["dxr"]["deformedMeshes"] > 0, stages[0]["dxr"])
        # Equal poses may share an acceleration structure, even through
        # a mirrored root. A different sample must remain independent.
        require(stages[0]["dxr"]["sharedPoses"] > 0, stages[0]["dxr"])
        require(stages[2]["dxr"]["sharedPoses"] == 0, stages[2]["dxr"])
        if mode == "full":
            stream = samples[0]["gpu"]["stream"]
            cache = samples[0]["prefetch"]
            rays = stages[0]["dxr"]
            require(rays["prefetchHits"] == rays["prefetched"] and rays["prefetchPending"] == 0, rays)
            if stream["hits"] == 5 and args.grid <= 224 and args.side <= 1536:
                require(rays["prefetchHits"] == 4, rays)
            require(stream["failed"] == 0 and stream["peakBytes"] <= stream["budgetBytes"], stream)
            require(cache["failed"] == 0 and cache["peakBytes"] <= cache["budgetBytes"], cache)
            require(stream["models"] == 5 and cache["modelsUsed"] == 5, (stream, cache))
        require([g["dxr"]["cached"] for g in stages] == [5, 1, 5, 5, 1], stages[-1]["dxr"])
        require([g["dxr"]["totalBuilds"] for g in stages] == [5, 5, 9, 13, 13], [g["dxr"] for g in stages])
        require([g["dxr"]["released"] for g in stages] == [0, 4, 4, 8, 12], stages[-1]["dxr"])
        require(
            [g["dxr"]["staticBytes"] for g in stages] == [stages[1]["dxr"]["staticBytes"] * n for n in (5, 1, 5, 5, 1)],
            stages[-1]["dxr"],
        )
        require(stages[-1]["dxr"]["staticCapacity"] == stages[1]["dxr"]["staticCapacity"], stages[-1]["dxr"])

    # Keep the TLAS changing so the speculative build reuses scratch from
    # this draw. Turn away without activating a single prepared GLB.
    steps = [
        dict(op="set", path="/config/turnBack", value=True),
        dict(op="benchmark", frames=args.arrive - 1, render=True, profile=True),
        dict(op="snapshot", name="ready"),
        dict(op="benchmark", frames=10, render=True),
        dict(op="snapshot", name="away"),
    ]
    folder = args.reports.resolve() / "cancel"
    plan = dict(scene="scenes/full.json", windowsRenderer="d3d12", steps=steps)
    result = execute(project, "windows", binary, plan, folder, render=True, timeout=180)
    write_json(folder / "result.json", result)
    require(result["ok"] and not any(result["released"].values()), result.get("errors"))
    before, after = [s["state"]["resources"]["gpu"] for s in result["snapshots"]]
    require(before["stream"]["failed"] == 0 and after["stream"]["bytes"] == 0, after["stream"])
    pending = before["stage"]["dxr"]["prefetchPending"]
    cold = after["stage"]["dxr"]
    require(cold["prefetchDiscarded"] == pending and cold["prefetchHits"] == 0, cold)
    require(cold["cached"] == 1 and cold["prefetchPending"] == 0, cold)
    require(cold["staticCapacity"] == stages[-1]["dxr"]["staticCapacity"], cold)
    print("cancel", pending, "discarded", cold["prefetchDiscarded"], "resident", cold["cached"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--reports", type=Path, required=True)
    parser.add_argument("--grid", type=int, default=160)
    parser.add_argument("--side", type=int, default=1024)
    parser.add_argument("--arrive", type=int, default=570)
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--textures", choices=("source", "bc7"), default="source")
    run(parser.parse_args())
