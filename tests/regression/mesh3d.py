"""Validate a glTF ramp, its collision proxy and controller across both packaged players."""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import struct
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.support.host import require
from toolchain.projects.project import Project, build, write_json
from toolchain.projects.validate import validate
from toolchain.sessions.runner import execute

SCRIPT = """local function start(c)
    c.navBake3D("terrain", {mask=2})
    local p=c.navPath3D("terrain",{-6,0,0},{6,1.5,0})
    assert(p.status=="ready",p.status)
    c.state.path=p.length
    c.state.actor={feet={-5,0,0}}
end
local function afterPhysics(c)
    local s=c.state
    if c.frame==1 then
        local a=c.raycast({-3,10,0},{0,-1,0},20)
        assert(a and a.material=="Slate" and a.normal[2]>.999, "flat floor")
        local b=c.raycast({4,10,0},{0,-1,0},20)
        assert(b and b.material=="青铜" and math.abs(b.point[2]-1)<.0001, "nested glTF transform")
        local proxy=c.raycast({4,10,20},{0,-1,0},20)
        assert(proxy and proxy.material=="青铜" and math.abs(proxy.point[2]-1)<.0001, "GLB proxy")
        local shape={center={4,4,0},radius=.2}
        local hit=c.sweep3D(shape,{0,-200,0},{mask=2})
        local trace=c.trace3D(shape,{center={4,-40,0},radius=.3})
        -- The vertical ray is exactly on the seam. The sphere touches
        -- uphill of it. Compare their triangles at the actual contact.
        local aligned=c.raycast({hit.point[1],10,0},{0,-1,0},20)
        assert(hit.point[1]>4 and hit.material==b.material and hit.triangle==aligned.triangle)
        assert(trace.triangle==aligned.triangle and trace.material==b.material)
        assert(c.sweep3D(shape,{0,-100,0},{mask=4})==nil)
        assert(#c.sweepAll3D(shape,{0,-100,0})==1)
        s.material=b.material
        s.hit=hit
    end
    local a=c.character3D(s.actor,{move={1,0}})
    assert(a.grounded and not a.stuck and a.floorId=="road", "unsteady step "..c.frame)
    c.set("hero",{position={a.feet[1],a.feet[2]+.35,0}})
    s.actor=a
end
return {start=start,update=function() end,afterPhysics=afterPhysics}
"""


def terrain(assets):
    # Separate surface materials and duplicate seam vertices. The negative
    # scale in the child cancels the entity reflection. An inactive scene
    # must not supply the same ramp ten metres higher.
    parts = [((-8, 0, -3), (-8, 0, 3), (0, 0, 3), (0, 0, -3)), ((0, 0, -3), (0, 0, 3), (8, 2, 3), (8, 2, -3))]
    points = b"".join(struct.pack("<3f", *v) for part in parts for v in part)
    binary = points + struct.pack("<6H", 0, 1, 2, 2, 3, 0)
    data = {
        "asset": {"version": "2.0"},
        "scene": 1,
        "scenes": [{"nodes": [0]}, {"nodes": [1]}],
        "nodes": [
            {"mesh": 0, "translation": [0, 10, 0]},
            {"children": [2], "translation": [0, 2, 0]},
            {"mesh": 0, "translation": [0, -2, 0], "scale": [-1, 1, 1]},
        ],
        "buffers": [{"byteLength": len(binary)}],
        "bufferViews": [
            {"buffer": 0, "byteLength": len(points)},
            {"buffer": 0, "byteLength": 12, "byteOffset": len(points)},
        ],
        "accessors": [
            {"bufferView": 0, "componentType": 5126, "count": 4, "type": "VEC3", "min": [-8, 0, -3], "max": [0, 0, 3]},
            {
                "bufferView": 0,
                "componentType": 5126,
                "count": 4,
                "type": "VEC3",
                "min": [0, 0, -3],
                "max": [8, 2, 3],
                "byteOffset": 48,
            },
            {"bufferView": 1, "componentType": 5123, "count": 6, "type": "SCALAR"},
        ],
        "meshes": [{"primitives": [{"indices": 2, "attributes": {"POSITION": i}, "material": i} for i in range(2)]}],
        "materials": [
            {"name": label, "pbrMetallicRoughness": {"baseColorFactor": color, "metallicFactor": 0.2}}
            for label, color in (("Slate", [0.03, 0.17, 0.25, 1]), ("青铜", [0.8, 0.26, 0.06, 1]))
        ],
    }
    text = json.dumps(data).encode()
    text += b" " * (-len(text) % 4)
    (assets / "proxy.glb").write_bytes(
        struct.pack("<4s4I", b"glTF", 2, 28 + len(text) + len(binary), len(text), 0x4E4F534A)
        + text
        + struct.pack("<II", len(binary), 0x004E4942)
        + binary
    )
    data["buffers"][0]["uri"] = "stone%20road.bin"
    (assets / "stone road.bin").write_bytes(binary)
    write_json(assets / "road.gltf", data)


def fixture(folder):
    scripts = folder / "assets/scripts"
    scripts.mkdir(parents=True)
    terrain(folder / "assets")
    (scripts / "main.lua").write_text(SCRIPT, encoding="utf-8")
    write_json(
        folder / "game.json",
        {
            "id": "ramp",
            "title": "Terrain",
            "width": 960,
            "height": 540,
            "scene": "scenes/main.json",
            "script": "assets/scripts/main.lua",
        },
    )
    write_json(
        folder / "scenes/main.json",
        {
            "name": "quarry",
            "camera3d": {"eye": [0, 6, 12], "target": [0, 0, 0]},
            "prefabs": {
                "tile": {
                    "body3d": {"shape": "mesh", "category": 2},
                    "scale": [-1, 1, 1],
                    "mesh": {"model": "assets/road.gltf"},
                }
            },
            "entities": [
                {"id": "road", "prefab": "tile"},
                {"id": "copy", "prefab": "tile", "position": [0, 0, -20], "visible": False},
                {
                    "id": "remote",
                    "scale": [-1, 1, 1],
                    "position": [0, 0, 20],
                    "body3d": {"shape": "mesh", "model": "assets/proxy.glb", "category": 4},
                },
                {"id": "hero", "mesh": {"model": "@sphere", "color": "#ffd36e"}, "scale": [0.7] * 3},
            ],
        },
    )
    return Project.load(str(folder))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--reports", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=4)
    args = parser.parse_args()
    work, reports = args.work.absolute(), args.reports.absolute()
    project = fixture(work / "game")
    check = validate(project)
    require(check["ok"], check["issues"])
    replay = {
        "steps": [{"op": "advance", "frames": 110}, {"op": "capture", "name": "ramp"}],
        "trace": {"paths": ["/state/actor/feet"], "changes": False, "limit": 110},
    }
    positions = []
    for platform in ("windows", "web"):
        binary = build(project, platform, work / platform, clean=False, no_build=False, quiet=True, jobs=args.jobs)
        report = execute(project, platform, binary, replay, reports / platform, render=True, timeout=90)
        require(report["ok"], report.get("errors"))
        final = report["final"]
        require(final["state"]["material"] == "青铜" and final["state"]["actor"]["feet"][0] > 5, final["state"])
        stats = final["resources"]["collision"]
        ground = stats["models"]["assets/road.gltf"]
        require(stats["instances"] == 3 and stats["trees"] == stats["shapes"] == 2, stats)
        require(ground["triangles"] == 4 and ground["vertices"] == 6 and ground["instances"] == 2, stats)
        require(ground["materials"] == ["Slate", "青铜"] and not any(report["released"].values()), stats)
        positions.append([v["values"]["/state/actor/feet"] for v in report["trace"]["rows"]])
        write_json(reports / platform / "ramp.json", report)
        print(platform, stats, flush=True)
    delta = max(math.dist(a, b) for a, b in zip(*positions, strict=True))
    require(len(positions[0]) == 110 and delta < 0.0002, delta)
    print("Ramp traversal maximum delta (m)", delta)


if __name__ == "__main__":
    main()
