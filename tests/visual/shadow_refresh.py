"""Compare cached and uncached native shadows across movement, deletion and reallocation."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tests.support.host import require
from toolchain.projects.project import Project, build, write_json
from toolchain.sessions.runner import execute


SCRIPT = """
local enabled
return {
  start=function(c) enabled=c.environment().shadowCache end,
  update=function(c)
    local f=c.frame
    if f==2 then c.set("z",{position={-1.2,0,2}}) end
    if f==4 then c.set("z",{visible=false}) end
    if f==6 then c.set("z",{visible=true}) end
    if f==7 then c.light3D("second",{shadows=true}) end
    if f==8 then c.set("lamp",{rotation={0,-12,0}}) end
    if f==9 then c.set("z",{scale={-.7,1.6,1}}) end
    if f==10 then c.environment({wind={1.3,.6}}) end
    if f==13 then c.environment({wind={0,0}}) end
    if f==14 then c.environment({shadowCache=false}) end
    if f==15 then c.environment({shadowCache=enabled}) end
    if f==16 then c.camera3D({eye={1,0,8},target={1,0,0}}) end
    if f==17 then c.light3D("second",{shadows=false}) end
    if f==18 then c.destroy("z") end
    if f==19 then c.destroy("sail") end
    if f>=21 and f<=30 then
        c.set("screen",{visible=true, position={f%2==0 and -1.75 or 1.75,0,1.6}})
    end
    if f==27 then c.set("bar4",{position={1.5,1.15,0.8}}) end
    if f==28 then c.destroy("bar5") end
    if f==31 then c.destroy("screen") end
    if f==33 then c.light3D("second",{shadows=true,priority=-1}) end
    if f==35 then c.light3D("second",{priority=50}) end
  end
}
"""


def fixture(root):
    script = root / "assets/scripts/main.lua"
    script.parent.mkdir(parents=True, exist_ok=True)
    script.write_text(SCRIPT, encoding="utf-8")
    write_json(
        root / "game.json",
        dict(
            id="shadow",
            title="Shadows",
            width=704,
            height=440,
            scene="scenes/cached.json",
            script="assets/scripts/main.lua",
        ),
    )
    camera = dict(eye=[0, 0, 8], target=[0, 0, 0], ortho=True, height=6, near=0.1, far=40)
    env = dict(
        ambient="#121212",
        ground="#141414",
        sky="#000000",
        intensity=0.55,
        shadows=True,
        direction=[0.4, 0.12, 1],
        wind=[0, 0],
        shadowSize=12,
        shadowCascades=2,
        bloom=0,
        ambientOcclusion=0,
        fxaa=False,
        vignette=0,
        samples=1,
        fogStart=30,
        fogEnd=55,
    )
    entities = [
        dict(id="wall", position=[0, 0, -0.1], scale=[14, 8, 0.2], mesh=dict(model="@cube", castShadow=False)),
        dict(id="lamp", position=[-1.6, 1, 5], light=dict(range=9, cone=51, softness=0.09, shadows=True, intensity=60)),
        dict(
            id="second", position=[2, -1, 4], light=dict(range=7, cone=48, shadows=False, intensity=15, color="#37adca")
        ),
        dict(id="z", position=[1, 0, 2], mesh=dict(model="@sphere")),
        dict(id="screen", visible=False, scale=[2, 2.8, 0.2], mesh=dict(model="@cube")),
        dict(
            id="sail",
            position=[-2, -1, 1.5],
            scale=[0.9, 1, 0.1],
            mesh=dict(model="@cube", materials={"*": dict(sway=0.9)}),
        ),
    ]
    entities.extend(
        dict(id=f"bar{i}", position=[-3.5 + i * 0.3, 1.3, 0.7], scale=[0.13, 0.5, 0.2], mesh=dict(model="@cube"))
        for i in range(22)
    )
    for name, enabled in (("cached", True), ("reference", False)):
        write_json(
            root / f"scenes/{name}.json",
            dict(name=name, camera3d=camera, environment=dict(env, shadowCache=enabled), entities=entities),
        )
    return Project.load(str(root))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--reports", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=4)
    args = parser.parse_args()
    work, reports = args.work.absolute(), args.reports.absolute()
    project = fixture(work / "map")
    binary = build(project, "windows", work / "build", clean=False, no_build=False, quiet=True, jobs=args.jobs)
    steps = []
    for i in range(36):
        if i:
            steps.append(dict(op="advance", frames=1))
        steps.extend([dict(op="capture", name=f"f{i}"), dict(op="snapshot", name=f"s{i}")])
    runs = {}
    for scene in ("cached", "reference"):
        record = execute(
            project,
            "windows",
            binary,
            dict(scene=f"scenes/{scene}.json", steps=steps, windowsRenderer="gl43"),
            reports / scene,
            render=True,
            timeout=90,
        )
        write_json(reports / scene / "frames.json", record)
        require(record["ok"] and not any(record["released"].values()), record.get("errors"))
        runs[scene] = record

    def stats(scene):
        return [row["state"]["resources"]["gpu"]["stage"]["shadowCache"] for row in runs[scene]["snapshots"]]

    cached = stats("cached")
    require(
        all(r["updatedTexels"] == r["totalTexels"] and not r["enabled"] for r in stats("reference")), "bad baseline"
    )
    hashes = [row["sha256"] for row in runs["cached"]["captures"]]
    for i, row in enumerate(runs["reference"]["captures"]):
        require(row["sha256"] == hashes[i], (i, cached[i], "stale depth"))
    require(hashes[0] != hashes[2] != hashes[4] and hashes[10] != hashes[11], "motion missing")
    if not cached[0]["enabled"]:
        print("Validated fallback renderer without native caching.")
        return
    require(cached[0]["fullLayers"] == 3 and cached[1]["reusedLayers"] == 3, cached[:2])
    for i in (2, 4, 6, 9, 11, 18, 19):
        require(cached[i]["partialLayers"] >= 1, (i, cached[i]))
    require(cached[7]["fullLayers"] >= 2, cached[7])
    require(cached[8]["fullLayers"] >= 1, cached[8])
    require(not cached[14]["enabled"] and cached[15]["fullLayers"] == 4, cached[14:16])
    require(cached[16]["fullLayers"] >= 1, cached[16])
    require(not cached[-1]["updatedTexels"], cached[-1])
    require(cached[35]["reusedLayers"] == 4, "brightness priority shuffled unchanged shadow layers")
    require(any(row["baseBuilds"] for row in cached), "no static depth captured")
    require(any(row["baseRestores"] for row in cached[21:]), "no static depth restored")
    require(all(row["gpuBytes"] <= 8 * 1024 * 1024 for row in cached), "excess projector cache")
    print(
        len(hashes),
        "identical frames, updated",
        sum(v["updatedTexels"] for v in cached),
        "of",
        sum(v["totalTexels"] for v in cached),
        "shadow texels",
    )


if __name__ == "__main__":
    main()
