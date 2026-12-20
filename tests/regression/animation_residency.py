"""Share skinned clip data between sockets and rendering across repeated cell transfers."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import struct
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tests.support.host import require
from toolchain.paths import ROOT
from toolchain.projects.project import Project, build, write_json
from toolchain.projects.validate import validate
from toolchain.sessions.runner import execute

SCRIPT = """
return {
  update=function(c)
    local phase=(c.frame-1)%6
    local x=({0,0,12,24,60,0})[phase+1]
    c.stream3D({{x,0,0}},phase==1 and {"south","copy"} or nil)
    c.camera3D({eye={x+4,1.3,3},target={x,1,0}})
    local active=c.cells3D().active
    assert(#active==({1,3,1,1,0,1})[phase+1])
    for _,cell in ipairs(active) do
      local z=c.socket(cell.."/actor","root").position[3]
      local target=cell=="south" and -0.4875 or 0.4875
      assert(math.abs(z-target)<0.0001,cell.." used the wrong sidecar: "..z)
    end
  end
}
"""


def models(assets):
    # Three byte-identical headers, two equal sidecars and one distinct motion.
    data = (ROOT / "templates/locomotion/assets/models/actor.glb").read_bytes()
    size = struct.unpack_from("<I", data, 12)[0]
    doc = json.loads(data[20 : 20 + size])
    buffer = doc["buffers"][0]
    buffer["uri"] = "motion.bin"
    payload = bytearray(data[28 + size : 28 + size + buffer["byteLength"]])
    clip = next(item for item in doc["animations"] if item["name"] == "Walk_Loop")
    sampler = next(
        item["sampler"]
        for item in clip["channels"]
        if item["target"]["path"] == "translation" and doc["nodes"][item["target"]["node"]]["name"] == "root"
    )
    values = doc["accessors"][clip["samplers"][sampler]["output"]]
    require(values["type"] == "VEC3" and values["componentType"] == 5126, values)
    values.pop("min", None)
    values.pop("max", None)
    view = doc["bufferViews"][values["bufferView"]]
    for name in ("north", "copy", "south"):
        if name == "south":
            for i in range(values["count"]):
                offset = view.get("byteOffset", 0) + values.get("byteOffset", 0) + i * view.get("byteStride", 12) + 8
                z = struct.unpack_from("<f", payload, offset)[0]
                struct.pack_into("<f", payload, offset, -z)
        write_json(assets / name / "actor.gltf", doc)
        (assets / name / "motion.bin").write_bytes(payload)


def fixture(root):
    script = root / "assets/scripts/main.lua"
    script.parent.mkdir(parents=True, exist_ok=True)
    script.write_text(SCRIPT, encoding="utf-8")
    models(root / "assets")
    write_json(
        root / "game.json",
        dict(
            id="clipresidency",
            title="Skinned cells",
            width=320,
            height=240,
            scene="scenes/base.json",
            script="assets/scripts/main.lua",
        ),
    )
    cells = []
    for i, name in enumerate(("north", "south", "copy")):
        path = f"scenes/{name}.json"
        mesh = dict(model=f"assets/{name}/actor.gltf", animation="Walk_Loop", speed=0, time=0.5)
        write_json(root / path, dict(name=name, entities=[dict(id="actor", mesh=mesh)]))
        cells.append(dict(id=name, origin=[12 * i, 0, 0], scene=path))
    for scene, budget in (("base", 16), ("cold", 0)):
        write_json(
            root / f"scenes/{scene}.json",
            dict(
                name=scene,
                entities=[],
                camera3d=dict(eye=[4, 1.3, 3], target=[0, 1, 0], height=2.5, ortho=True),
                environment=dict(ambientOcclusion=0, shadows=False, bloom=0, vignette=0, fxaa=False),
                partition=dict(loadDistance=6, keepDistance=7, prepareDistance=25, prefetchMiB=budget, cells=cells),
            ),
        )
    return Project.load(str(root))


def verify(project, platform, binary, target, render, cycles, scene="base"):
    steps = []
    for frame in range(cycles * 6):
        steps.append(dict(op="advance", frames=1))
        if render:
            steps.append(dict(op="capture", name=f"f{frame}", gameOnly=True))
        steps.append(dict(op="snapshot", name=str(frame)))
    report = execute(
        project, platform, binary, dict(steps=steps, scene=f"scenes/{scene}.json"), target, render=render, timeout=180
    )
    write_json(target / "run.json", report)
    require(report["ok"] and not any(report["released"].values()), report.get("errors"))
    rows = [shot["state"]["resources"] for shot in report["snapshots"]]
    require(len(rows) == cycles * 6, len(rows))
    for frame, row in enumerate(rows):
        phase = frame % 6
        owners = ("north", "north south copy", "south", "copy", "", "north")[phase].split()
        expected = {f"assets/{name}/{file}" for name in owners for file in ("actor.gltf", "motion.bin")}
        actual = {file for file in row["files"] if file.endswith(("/actor.gltf", "/motion.bin"))}
        require(actual == expected, (frame, actual, expected))
        n = len(owners)
        status = row.get("animationLibraries")
        # A Web host prepares initial GPU resources even without draw calls.
        # Later regions load a render model only when a frame is drawn.
        models = row.get("gpu", {}).get("stage", {}).get("modelCount", 0)
        if render:
            require(models == n, (frame, models, n))
        elif platform == "windows":
            require(models == 0, (frame, models))
        else:
            require(models <= n, (frame, models, n))
        expected = dict(indexed=n, live=n, owners=n + models) if n else None
        require(status == expected, (frame, status, expected))
        tracks = row.get("animationTracks")
        if n:
            tables = min(n, 2)
            size = tracks["logicalBytes"] // n
            require(
                size > 0
                and tracks
                == dict(sets=tables, logicalBytes=n * size, keyBytes=tables * size, sharedBytes=(n - tables) * size),
                (frame, tracks),
            )
        else:
            require(tracks is None, (frame, tracks))
    frames = []
    if render:
        frames = [shot["sha256"] for shot in report["captures"]]
        require(len({frames[0], frames[2], frames[4]}) == 3, "forward, reverse and empty views should differ")
        require(all(sha == frames[i % 6] for i, sha in enumerate(frames)), "poses changed after a reload")
        require(frames[0] == frames[5], "first return mismatch")
    require(rows[-1]["partition"]["retiredFiles"] >= cycles * 6, rows[-1]["partition"])
    cache = rows[-1].get("prefetch")
    if platform == "windows" and render:
        if scene == "base":
            require(cache and cache["reads"] + cache["misses"] > 0 and not cache["failed"], cache)
        else:
            require(not cache, cache)
    print(platform, "render" if render else "no draw", scene, rows[1]["animationTracks"], cache, flush=True)
    return frames


def run(work, reports, jobs, platforms):
    project = fixture(work / "project")
    validation = validate(project)
    require(validation["ok"], validation["issues"][:4])
    for platform in platforms:
        binary = build(project, platform, work / platform, clean=False, no_build=False, quiet=True, jobs=jobs)
        for render in (False, True):
            frames = verify(project, platform, binary, reports / platform / ("gpu" if render else "cpu"), render, 3)
            if platform == "windows" and render:
                cold = verify(project, platform, binary, reports / platform / "cold", True, 3, "cold")
                require(cold == frames, "prefetch changed a pose after cell retirement")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--work", type=Path, required=True)
    p.add_argument("--reports", type=Path, required=True)
    p.add_argument("--jobs", type=int, default=3)
    p.add_argument("--platform", choices=("windows", "web"))
    args = p.parse_args()
    run(
        args.work.resolve(), args.reports.resolve(), args.jobs, [args.platform] if args.platform else ("windows", "web")
    )
