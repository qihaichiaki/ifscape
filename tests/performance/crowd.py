"""Build a small reproducible crowd project from the engine's own CC0 actor."""

import argparse
import math
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tests.support.cli import cli
from toolchain.paths import ROOT
from toolchain.projects.project import read_object, write_json

SAMPLE = ROOT / "templates/locomotion"


def actor(index, *, sync, distance):
    row, col = divmod(index - 1, 16)
    mesh = dict(
        model="assets/models/actor.glb",
        animation="Jog",
        time=0 if sync else (index * 0.6180339887 % 1) * 0.5,
        loop=True,
        speed=1 if sync else 0.7 + (index * 97 % 151) * 0.005,
        color=("#ffebba", "#b9f4ff", "#fad4ff", "#cfebff")[index % 4],
    )
    if distance is not None:
        mesh.update(lodModel="assets/models/far.glb", lodDistance=distance)
    return dict(id=f"actor{index}", position=[(col - 7.5) * 1.6, 0, 15 - row * 2.1], rotation=[0, 180, 0], mesh=mesh)


def scene(root, name, count, *, distance=None):
    camera = dict(eye=[0, 10, 34], target=[0, 1, 0], fov=45)
    environment = read_object(SAMPLE / "scenes/main.json")["environment"]
    environment.update(shadowCascades=1, shadowSize=13, temporalSharpness=0, fxaa=False, samples=1, temporalAA=False)
    ground = dict(
        id="floor",
        position=[0, -0.1, 0],
        scale=[70, 0.2, 95],
        body3d=dict(size=[70, 0.2, 95]),
        mesh=dict(model="@cube", color="#718489"),
    )
    actors = [actor(i + 1, sync=name == "sync", distance=distance) for i in range(count)]
    write_json(
        root / f"scenes/{name}.json",
        dict(name=name, camera3d=camera, environment=environment, entities=[*actors, ground]),
    )


def fixture(root: Path, count: int, distance: float | None = None):
    if not 1 <= count <= 256:
        raise ValueError("Use 1..256 agents per navigation map")
    if distance is not None and (not math.isfinite(distance) or distance <= 0):
        raise ValueError("Expected a positive LOD distance")
    root.mkdir(parents=True, exist_ok=False)
    (root / "assets/scripts").mkdir(parents=True)
    (root / "assets/models").mkdir()
    for name in ("assets/models/actor.glb", "assets/gait.motion.json", "assets/actor.graph.json", "NOTICE.txt"):
        shutil.copyfile(SAMPLE / name, root / name)
    shutil.copyfile(Path(__file__).with_suffix(".lua"), root / "assets/scripts/main.lua")
    write_json(
        root / "game.json",
        dict(
            id="crowd",
            title="Formation",
            scene="scenes/field.json",
            script="assets/scripts/main.lua",
            width=640,
            height=360,
            config=dict(
                count=count,
                idle=False,
                nav=True,
                group=False,
                neighbors=True,
                character=True,
                set=True,
                graph=True,
                socket=False,
            ),
        ),
    )
    scene(root, "field", count)
    scene(root, "sync", count)
    if distance is not None:
        result = cli(
            "asset",
            "lod",
            root / "assets/models/actor.glb",
            "--out",
            root / "assets/models/far.glb",
            "--clip",
            "Walk",
            "--clip",
            "Jog",
            "--clip",
            "Sprint",
            "--clip",
            "Sword_Attack",
            "--samples",
            9,
            "--max-pose-deviation",
            0.021,
        )
        scene(root, "lod", count, distance=distance)
        print(f"LOD triangles {result['triangles']} / {result['sourceTriangles']}")
    write_json(
        root / "tests/route.json",
        dict(
            steps=[
                {"op": "advance", "frames": 90},
                {"op": "assert", "path": "/state/grounded", "eq": count},
                {"op": "assert", "path": "/entities/actor1/position/2", "lt": 13.5},
                {"op": "assert", "path": "/entities/actor1/mesh/animation", "eq": "Walk"},
                {"op": "assert", "path": "/entities/actor1/mesh/blendAnimation", "eq": "Jog"},
            ]
        ),
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path, help="New disposable project directory")
    parser.add_argument("--actors", type=int, default=256)
    parser.add_argument(
        "--lod", type=float, metavar="METRES", help="Also generate a 50 percent mesh for distant actors"
    )
    args = parser.parse_args()
    try:
        fixture(args.out.resolve(), args.actors, args.lod)
    except (FileExistsError, ValueError) as error:
        parser.error(str(error))
    print(args.out.resolve())


if __name__ == "__main__":
    main()
