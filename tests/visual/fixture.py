"""Create a disposable standalone game from the lamps template, without patching its C++."""
from __future__ import annotations
import argparse
from copy import deepcopy
from pathlib import Path
import shutil
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from toolchain.paths import TOOLS
sys.path.insert(0, str(TOOLS / "python"))
from toolchain.assets.art import atlas, unpack
from toolchain.projects.project import Project, build, new_project, read_object, write_json
from toolchain.projects.validate import validate

MODES = ("glb", "external", "embedded", "ortho", "unshadowed", "pose", "material", "sprite", "layer")


def setup(work: Path):
    game = work / "showroom"
    new_project(str(game), "3d", "showroom", "材质与动画验证")
    # This fixture compares GLSL across desktop and Web, including
    # reloading edited shader text. Native DXIL is compiled at build time.
    manifest = read_object(game / "game.json")
    manifest.setdefault("player", {})["windowsRenderer"] = "gl43"
    write_json(game / "game.json", manifest)
    root = game / "assets"
    for stem in ("courier", "tower_maple"):
        file = ROOT / f"tests/fixtures/media/models/{stem}.glb"
        shutil.copyfile(file, root / file.name)
        for kind in ("external", "embedded"):
            unpack(file, root / kind / stem, kind == "embedded")
    icons = ROOT / "tests/fixtures/media/ui"
    sprite = atlas([icons / f"{n}.png" for n in ("heart", "gem", "time", "dash")],
                   root / "icons.png", 2, 0)["sprite"]
    base = read_object(game / "scenes/main.json")
    base["camera3d"] = {"eye": [0, 3.2, 7.5], "target": [0, 1.32, 0], "fov": 31, "height": 4.2}
    base["entities"] = [
        {"id": "floor", "scale": [8, 0.3, 5], "position": [0, -0.15, 0],
         "mesh": {"model": "@cube", "color": "#4a7771"}},
        {"id": "actor", "position": [-1.3, 0, 0.4], "rotation": [0, 153, 0], "scale": [1.3] * 3,
         "mesh": {"model": "assets/courier.glb", "animation": "run", "time": 0.05}},
        {"id": "offscreen", "position": [-500, 0, -15], "scale": [2, .5, 1],
         "mesh": {"model": "assets/courier.glb", "animation": "run", "time": 0.38}},
        {"id": "tower", "position": [1.1, 0, 0], "rotation": [0, -23, 0], "scale": [0.55] * 3,
         "mesh": {"model": "assets/tower_maple.glb"}},
        {"id": "under", "position": [140, 554, 0], "sprite": {**sprite, "size": [116, 116], "layer": 1}},
        {"id": "over", "position": [140, 554, 0], "sprite": {**sprite, "size": [116, 116], "frame": 1, "layer": 2}},
        *({"id": f"lamp{i}", "prefab": "lamp", "visible": False} for i in range(1, 4)),
    ]
    for mode in MODES:
        scene = deepcopy(base)
        scene["name"] = mode
        objects = {o["id"]: o for o in scene["entities"]}
        if mode in ("external", "embedded"):
            for entity in ("actor", "tower", "offscreen"):
                mesh = objects[entity]["mesh"]
                stem = Path(mesh["model"]).stem
                mesh["model"] = f"assets/{mode}/{stem}/{stem}.gltf"
        elif mode == "ortho":
            scene["camera3d"]["ortho"] = True
        elif mode == "unshadowed":
            scene["environment"]["shadows"] = False
        elif mode == "pose":
            objects["actor"]["mesh"]["time"] = 0.33
        elif mode == "material":
            objects["floor"]["mesh"].update(color="#db7b57", roughness=0.2, metallic=0.8)
        elif mode == "sprite":
            objects["over"]["sprite"]["frame"] = 3
        elif mode == "layer":
            objects["under"]["sprite"]["layer"] = 3
        write_json(game / f"scenes/{mode}.json", scene)
    # The development startup file also serves as the target of hot reload tests.
    write_json(game / "scenes/main.json", read_object(game / "scenes/glb.json"))
    script = {"seed": 971, "steps": []}
    for mode in MODES:
        script["steps"] += [
            {"op": "scene", "path": f"scenes/{mode}.json"},
            {"op": "assert", "path": "/frame", "eq": 0},
            {"op": "capture", "name": mode},
            {"op": "assert", "path": "/resources/gpu/stage/skinnedRigs", "eq": 1},
            {"op": "assert", "path": "/resources/gpu/stage/frustumCulled", "gt": 0},
            {"op": "assert", "path": "/resources/gpu/stage/shadowMapSize",
             "eq": 0 if mode == "unshadowed" else 2048},
        ]
    write_json(game / "tests/render.json", script)
    result = validate(Project.load(str(game)))
    if not result["ok"]:
        raise RuntimeError(result["issues"])
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("work", type=Path, help="dedicated temporary folder")
    parser.add_argument("--jobs", type=int, default=8)
    parser.add_argument("--reuse", action="store_true")
    args = parser.parse_args()
    folder = args.work.resolve()
    if not args.reuse:
        print(setup(folder), flush=True)
    project = Project.load(str(folder / "showroom"))
    for host in ("windows", "web"):
        print(build(project, host, folder / host, clean=False, no_build=False, quiet=True, jobs=args.jobs), flush=True)
