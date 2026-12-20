"""Retire unique region resources without invalidating shared textures, rig data or GPU handles."""

from __future__ import annotations

import argparse
from io import BytesIO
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
from toolchain.assets import BinaryScene, SurfaceMesh


SCRIPT = """
return {
  update=function(c)
    local f=c.frame
    if f==1 then c.stream3D(nil,{"block1"}) return end
    local x=(f<=c.config.units and f-1 or 0)*12
    c.stream3D({{x,0,0}})
    c.camera3D({eye={x,0,6},target={x,0,0}})
  end
}
"""


def fixture(root, count, side):
    assets = root / "assets"
    (assets / "scripts").mkdir(parents=True, exist_ok=True)
    (assets / "scripts/main.lua").write_text(SCRIPT, encoding="utf-8")
    write_json(
        root / "game.json",
        dict(
            id="residency",
            title="Residency",
            width=416,
            height=224,
            scene="scenes/base.json",
            script="assets/scripts/main.lua",
            config=dict(units=count),
            player=dict(windowsTextures="bc7"),
            preload=["assets/permanent.png"],
        ),
    )
    y, x = np.mgrid[:side, :side]

    def image(i):
        stream = BytesIO()
        rgb = np.stack([32 + x * 116 // side, 45 + y * 95 // side, x * 0 + (i * 13) % 225 + 20], -1).astype("u1")
        Image.fromarray(rgb).save(stream, format="PNG")
        return stream.getvalue()

    (assets / "permanent.png").write_bytes(image(2 * count))
    shared = image(count + count // 3)
    mesh = SurfaceMesh("panel")
    mesh.mat = "sample"
    mesh.face([(-0.8, -1, 0), (0.8, -1, 0), (0.8, 1, 0), (-0.8, 1, 0)], "ffffff", uv=[(0, 0), (1, 0), (1, 1), (0, 1)])

    def panel(data):
        return BinaryScene(mesh, materials={"sample": dict(texture=data, unlit=True)})

    cells = []
    for i in range(count):
        where = assets / f"tile{i}"
        where.mkdir(exist_ok=True)
        base = f"assets/tile{i}/"
        # Identical sidecars have different logical names. The first owner
        # leaves while the other model still has a live pointer to its map.
        (where / "shared.png").write_bytes(shared)
        external = panel(shared)
        external.doc["images"] = [{"uri": "shared.png"}]
        external.doc["buffers"][0]["uri"] = "panel.bin"
        (where / "panel.bin").write_bytes(external.data)
        write_json(where / "panel.gltf", external.doc)
        (where / "detail.glb").write_bytes(panel(image(i)).bytes())
        (where / "tile.png").write_bytes(image(i + count))
        objects = [
            dict(id="left", position=[-2, 0, 0], mesh=dict(model=base + "panel.gltf"), body3d=dict(shape="mesh")),
            dict(id="middle", mesh=dict(model=base + "detail.glb")),
            dict(
                id="right",
                position=[2, 0, 0],
                scale=[1.6, 2, 0.1],
                mesh=dict(model="@cube", texture=base + "tile.png", unlit=True),
            ),
        ]
        path = f"scenes/tile{i}.json"
        write_json(root / path, dict(name=f"tile{i}", entities=objects))
        cells.append(dict(id=f"block{i}", origin=[12 * i, 0, 0], scene=path))
    write_json(
        root / "scenes/base.json",
        dict(
            name="base",
            entities=[],
            camera3d=dict(eye=[0, 0, 6], target=[0, 0, 0], height=3.5, ortho=True),
            environment=dict(
                ambientOcclusion=0, shadows=False, bloom=0, vignette=0, fxaa=False, fogStart=20, fogEnd=45
            ),
            partition=dict(loadDistance=6, keepDistance=7, prepareDistance=9, cells=cells),
        ),
    )
    return Project.load(str(root))


def run(work, reports, jobs, count, side, platforms, renderer):
    project = fixture(work / "project", count, side)
    validation = validate(project)
    require(validation["ok"], validation["issues"][:4])
    steps = []
    for f in range(count + 2):
        if f:
            steps.append(dict(op="advance", frames=1))
        steps.extend([dict(op="capture", name=f"f{f}", gameOnly=True), dict(op="snapshot", name=str(f))])
    for platform in platforms:
        binary = build(project, platform, work / platform, clean=False, no_build=False, quiet=True, jobs=jobs)
        paths = [renderer] if renderer else ("d3d12", "gl43")
        for path in paths if platform == "windows" else ("webgl2",):
            target = reports / path
            plan = dict(steps=steps)
            if platform == "windows":
                plan["windowsRenderer"] = path
            report = execute(project, platform, binary, plan, target, render=True, timeout=180)
            write_json(target / "run.json", report)
            require(report["ok"] and not any(report["released"].values()), report.get("errors"))
            rows = [shot["state"]["resources"] for shot in report["snapshots"]]
            gpu0 = rows[0]["gpu"]
            bc = bool(gpu0.get("cookedTextures", {}).get("textures"))
            require(bc == (platform == "windows" and gpu0["device"]["compute"]), gpu0.get("cookedTextures"))
            for frame, r in enumerate(rows):
                gpu = r["gpu"]
                stage = gpu["stage"]
                require("assets/permanent.png" in r["files"], r["files"])
                require(
                    stage["modelCount"] == (5 if frame == 1 else 3),
                    (frame, stage),
                )
                if gpu["device"]["path"] == "d3d12":
                    # Distinct GLB and external glTF panels have identical
                    # geometry even when their material images differ.
                    require(stage["geometryPages"] == 2 and stage["geometryBytesSaved"] > 0, stage)
                    require(stage["geometryBytes"] == gpu0["stage"]["geometryBytes"], stage)
                if frame != 1:
                    i = frame - 1 if 2 <= frame <= count else 0
                    require(
                        all(
                            name.startswith(f"assets/tile{i}/") for name in r["files"] if name.startswith("assets/tile")
                        ),
                        r["files"],
                    )
                    duplicate = i == count // 3
                    require(
                        gpu["textures"] + int(duplicate) == gpu0["textures"]
                        and gpu["textureAliases"] == int(duplicate),
                        gpu,
                    )
                    require(gpu["textureBytesEstimate"] + gpu["textureBytesSaved"] == gpu0["textureBytesEstimate"], gpu)
                    if bc:
                        cooked = gpu["cookedTextures"]
                        require(cooked["textures"] == 3 - int(duplicate) and len(cooked["sources"]) == 3, cooked)
                        require(len(set(cooked["sources"].values())) == cooked["textures"], cooked)
                        require(
                            cooked["mipLevels"] * 3 == gpu0["cookedTextures"]["mipLevels"] * cooked["textures"], cooked
                        )
                with Image.open(target / f"f{frame}.png") as im:
                    pixel = im.getpixel((80, 112))
                    if frame == 0:
                        shared = pixel
                    require(pixel == shared and pixel[1] > 45, (frame, pixel, shared))
            require(report["captures"][0]["sha256"] == report["captures"][-1]["sha256"], "return mismatch")
            require(rows[-1]["partition"]["retiredFiles"] >= 3 * count, rows[-1]["partition"])
            print(
                path,
                "tiles",
                count,
                "gpu bytes",
                gpu0["textureBytesEstimate"],
                "max",
                max(r["gpu"]["textureBytesEstimate"] for r in rows),
                "retired",
                rows[-1]["partition"],
                flush=True,
            )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--work", type=Path, required=True)
    p.add_argument("--reports", type=Path, required=True)
    p.add_argument("--jobs", type=int, default=3)
    p.add_argument("--tiles", type=int, default=10)
    p.add_argument("--side", type=int, default=128)
    p.add_argument("--platform", choices=("windows", "web"))
    p.add_argument("--renderer", choices=("auto", "gl43", "d3d12"))
    args = p.parse_args()
    run(
        args.work.resolve(),
        args.reports.resolve(),
        args.jobs,
        args.tiles,
        args.side,
        [args.platform] if args.platform else ("windows", "web"),
        args.renderer,
    )
