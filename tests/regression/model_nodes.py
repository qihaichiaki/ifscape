"""Per-instance equipment filters on geometry, shadows, LOD, picking and static collision."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.regression.mesh3d import terrain
from tests.support.host import native, require
from toolchain.paths import TOOLS
from toolchain.projects.project import Project, build, read_object, write_json
from toolchain.projects.validate import validate
from toolchain.sessions.runner import execute

sys.path.insert(0, str(TOOLS / "python"))
from PIL import Image
import numpy as np


SCRIPT = """return {
    update=function(c)
        if c.frame==2 then c.nodes3D("deck",{Rack=false,Grass=true}) end
        if c.frame==3 then c.nodes3D("deck",{Rack=false}) end
        if c.frame==4 then c.nodes3D("deck",{Rack=false,Amber=true}) end
    end,
    afterPhysics=function(c)
        local expected=({2,3,0,2})[c.frame]
        if not expected then return end
        local hot=c.nodeVisible3D("deck","Amber")
        local green=c.nodeVisible3D("deck","Grass")
        assert(hot==(expected==2) and green==(expected==3))
        assert(not c.nodeVisible3D("deck","Rack"))
        local anchor=c.socket("deck","Grass")
        assert(math.abs(anchor.position[2]-3)<.001)
        assert(#anchor.x==3 and #anchor.y==3 and #anchor.z==3)
        assert(anchor.x[1]==1 and anchor.y[2]==1 and anchor.z[3]==1)
        local ray=c.raycast({-3,9,0},{0,-1,0},12)
        assert(ray and math.abs(ray.point[2]-expected)<.001,"inherited collider "..c.frame)
        local proxy=c.raycast({-3,9,21},{0,-1,0},12)
        assert(proxy and math.abs(proxy.point[2]-3)<.001,"explicit proxy")
        c.state.heights=(c.state.heights or "")..expected
    end
}"""


def fixture(folder):
    assets = folder / "assets"
    (assets / "scripts").mkdir(parents=True, exist_ok=True)
    terrain(assets)
    model = read_object(assets / "road.gltf")
    model["nodes"][0]["name"] = "OffScene"
    model["nodes"][1].update(name="Root", children=[2, 3])
    model["nodes"][2].update(name="Floor", scale=[1, 1, 1])
    model["nodes"].extend(
        [
            {"name": "Rack", "children": [4, 5]},
            {"name": "Amber", "mesh": 1},
            {"name": "Grass", "mesh": 2, "translation": [0, 1, 0]},
        ]
    )
    for i, (key, color) in enumerate((("Sun", [1.0, 0.12, 0.01, 1.0]), ("Moss", [0.01, 0.7, 0.04, 1.0]))):
        model["materials"].append(
            {"name": key, "pbrMetallicRoughness": {"baseColorFactor": color, "metallicFactor": 0}}
        )
        model["meshes"].append({"primitives": [{"attributes": {"POSITION": 0}, "indices": 2, "material": 2 + i}]})
    write_json(assets / "road.gltf", model)
    # The LOD uses the same labels but reversed indices for both variants.
    model["nodes"][4], model["nodes"][5] = model["nodes"][5], model["nodes"][4]
    write_json(assets / "far.gltf", model)
    (assets / "scripts/main.lua").write_text(SCRIPT, encoding="utf-8")
    write_json(
        folder / "game.json",
        {
            "id": "variants",
            "title": "Variants",
            "scene": "scenes/main.json",
            "script": "assets/scripts/main.lua",
            "width": 640,
            "height": 360,
        },
    )
    write_json(
        folder / "scenes/main.json",
        {
            "name": "variants",
            "camera3d": {"eye": [-3, 9, 4], "target": [-3, 1, 0], "fov": 52},
            "environment": {
                "shadows": True,
                "shadowSize": 17,
                "ambient": "#c5d7ee",
                "direction": [-1, 1, 0.5],
                "intensity": 3.2,
            },
            "entities": [
                {
                    "id": "deck",
                    "mesh": {
                        "model": "assets/road.gltf",
                        "lodModel": "assets/far.gltf",
                        "lodDistance": 2,
                        "nodes": {"Rack": False, "Amber": True},
                    },
                    "body3d": {"shape": "mesh"},
                },
                {
                    "id": "proxy",
                    "position": [0, 0, 21],
                    "mesh": {"model": "assets/road.gltf", "nodes": {"Rack": False}},
                    "body3d": {"shape": "mesh", "nodes": {"*": False, "Grass": True}},
                },
            ],
        },
    )
    return Project.load(str(folder))


def picking(exe):
    with native(exe) as preview:

        def pick():
            result = preview.command({"op": "session", "action": "observe", "query": {"point": [320, 180]}})
            require(result["ok"], result)
            return result["pick"]

        for name, index, material in (("Amber", 5, "Sun"), ("Grass", 4, "Moss"), ("Floor", 2, "Slate")):
            preview.send({"op": "step", "frames": 1})
            held = preview.command({"op": "session", "action": "hold"})
            require(held["ok"], held)
            hit = pick()
            surface = hit["surface"]
            require(hit["id"] == "deck" and surface["usedModel"] == "assets/far.gltf", hit)
            require((surface["node"], surface["nodeIndex"], surface["material"]) == (name, index, material), hit)
            require(hit["bounds"][2] > 10 and hit["bounds"][3] > 10, hit)


def run(work, reports, jobs):
    project = fixture(work / "game")
    check = validate(project)
    require(check["ok"], check["issues"])
    frames = ("sun", "moss", "slate", "restored")
    steps = []
    for label in frames:
        steps.extend([{"op": "advance", "frames": 1}, {"op": "capture", "name": label}])
    for platform in ("windows", "web"):
        target = reports / platform
        binary = build(
            project,
            platform,
            work / ("dev" if platform == "windows" else platform),
            clean=False,
            no_build=False,
            quiet=True,
            jobs=jobs,
            dev=platform == "windows",
        )
        report = execute(project, platform, binary, {"steps": steps}, target, render=True, timeout=90)
        require(report["ok"] and not any(report["released"].values()), report.get("errors"))
        final = report["final"]
        require(final["state"]["heights"] == "2302", final["state"])
        stats = final["resources"]["collision"]
        choices = stats["models"]["assets/road.gltf"]["variants"]
        require(sorted(m["triangles"] for m in choices) == [2, 4, 6, 6], stats)
        require(stats["instances"] == 2 and sum(m["instances"] for m in choices) == 2, stats)

        def read(name):
            with Image.open(target / (name + ".png")) as image:
                return np.asarray(image.convert("RGB"), dtype=float)

        sun, moss, slate, restored = map(read, frames)
        for frame, channel in ((sun, 0), (moss, 1), (slate, 2)):
            rgb = frame[180, 320]
            require(int(rgb.argmax()) == channel, rgb)
        # The original surface and its full shadow must return after the swap.
        delta = np.abs(sun - restored)
        require(delta.mean() < 0.02 and np.count_nonzero(delta > 5) < 10, delta.mean())
        require(
            np.mean(np.abs(sun - moss)) > 5 and np.mean(np.abs(slate - sun)) > 5, "selection did not change geometry"
        )
        write_json(target / "nodes.json", report)
        print(platform, final["state"], stats, flush=True)
        if platform == "windows":
            picking(binary / (project.id + ".exe"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--reports", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=3)
    args = parser.parse_args()
    run(args.work.resolve(), args.reports.resolve(), args.jobs)
