"""Project onto real surfaces, compare with a CPU painter and trace an offscreen wall."""

from __future__ import annotations
import argparse
from pathlib import Path
from random import Random
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tests.support.host import require
from toolchain.inspection.surfaces import _read
from toolchain.paths import TOOLS
from toolchain.projects.project import Project, build, write_json
from toolchain.sessions.runner import execute

sys.path.insert(0, str(TOOLS / "python"))
from toolchain.assets import BinaryScene, Mesh
import numpy as np
from PIL import Image

WIDTH, HEIGHT = 800, 400
PAPER = [0.125, 0.25, 0.5, 1]


def mosaic(count):
    """Integer pixel edges, both priorities and tie-breaking, no sampling ambiguity."""
    rng = Random(81)
    paints = ("#ff000080", "#00ff0080", "#0000ff80")
    reference = np.zeros((HEIGHT, WIDTH, 3), dtype="f4")
    reference[:] = PAPER[:3]
    marks = []
    blocks = []
    for i in range(count):
        w, h = rng.randint(3, 24), rng.randint(3, 21)
        x, y = rng.randrange(WIDTH - w), rng.randrange(HEIGHT - h)
        channel = i % 3
        priority = rng.randint(-4, 4)
        key = f"stamp{i}"
        blocks.append((priority, key, y, x, w, h, channel))
        marks.append(
            dict(
                id=key,
                position=[(x + w / 2 - 400) / 100, (200 - y - h / 2) / 100, 0],
                scale=[w / 100, h / 100, 0.2],
                decal=dict(color=paints[channel], priority=priority),
            )
        )
    for _, _, y, x, w, h, channel in sorted(blocks):
        area = reference[y : y + h, x : x + w]
        area *= 127 / 255
        area[:, :, channel] += 128 / 255
    return marks, reference


def fixture(root, count=4096):
    assets = root / "assets"
    (assets / "scripts").mkdir(parents=True, exist_ok=True)
    (assets / "scripts/main.lua").write_text(
        """
return { update=function(c)
    if not c.entity("carrier") then return end
    if c.frame==2 then
        c.set("carrier",{position={1,0,0}})
        c.decal3D("label",{color="#ff0000"})
    elseif c.frame==4 then c.decal3D("label",false) end
end }
""",
        encoding="utf8",
    )
    write_json(
        root / "game.json",
        dict(
            id="intaglio",
            title="Intaglio",
            width=WIDTH,
            height=HEIGHT,
            scene="scenes/plates.json",
            script="assets/scripts/main.lua",
        ),
    )
    plate = Mesh("paper")
    plate.mat = "paper"
    plate.quad((-4, -2, 0), (4, -2, 0), (4, 2, 0), (-4, 2, 0), "ffffff")
    for name, factor, metal, rough in (("paper", PAPER, 0, 0.75), ("silver", [1] * 4, 1, 0.075)):
        (assets / (name + ".glb")).write_bytes(
            BinaryScene(plate, materials={"paper": dict(factor=factor, metallic=metal, roughness=rough)}).bytes()
        )
    Image.new("RGB", (16, 16), (96, 64, 192)).save(assets / "orm.png")
    Image.new("RGB", (16, 16), (204, 128, 230)).save(assets / "normal.png")
    stamp = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    stamp.paste((255, 0, 0, 255), (0, 0, 32, 32))
    stamp.paste((0, 255, 0, 128), (32, 32, 64, 64))
    stamp.save(assets / "seal.png")
    camera = dict(eye=[0, 0, 4], target=[0, 0, 0], ortho=True, height=4, near=0.1, far=30)
    environment = dict(
        direction=[0, 0, 1],
        intensity=1,
        sun="#ffffff",
        ambient="#000000",
        horizon="#000000",
        ground="#000000",
        sky="#000000",
        shadows=False,
        samples=1,
        ambientOcclusion=0,
        haze=0,
        bloom=0,
        vignette=0,
        fxaa=False,
        temporalAA=False,
    )
    paper = dict(id="page", mesh=dict(model="assets/paper.glb", decalMask=32769))

    def store(name, items, **updates):
        write_json(
            root / f"scenes/{name}.json",
            dict(name=name, camera3d=camera, environment=dict(environment, **updates), entities=items),
        )

    def mark(name, x, y, z=0, turn=0, **settings):
        return dict(id=name, position=[x, y, z], rotation=[0, turn, 0], scale=[1.6, 1.6, 1], decal=settings)

    store(
        "plates",
        [
            paper,
            mark("texture", -3, 1, texture="assets/seal.png"),
            mark("finish", -1, 1, paint=0, orm="assets/orm.png", normalMap="assets/normal.png"),
            mark("blocked", 1, 1, color="#ff0000", mask=2),
            mark("accepted", 3, 1, color="#00ff00", mask=32768, emissive=2),
            mark("rejected", -3, -1, turn=180, color="#ff0000"),
            mark("rear", -1, -1, turn=180, angle=180, color="#ff0000"),
            mark("feather", 1, -1, 0.375, color="#ffffff", fade=0.25),
            mark("miss", 3, -1, 0.51, color="#ffffff"),
        ],
    )
    store(
        "move",
        [
            paper,
            dict(id="carrier", position=[-1, 0, 0]),
            dict(id="label", parent="carrier", decal=dict(color="#00ff00")),
        ],
    )
    marks, expected = mosaic(count)
    store("mosaic", [paper, *marks])
    mirror = dict(id="mirror", mesh=dict(model="assets/silver.glb", decalMask=0))
    back = dict(id="back", position=[0, 0, 7], rotation=[0, 180, 0], mesh=dict(model="assets/paper.glb", unlit=True))
    store(
        "mirror",
        [mirror, back, mark("reflected", 0, 0, 7, 180, color="#ff0000", emissive=3)],
        reflections=1,
        reflectionDistance=16,
        intensity=0,
    )
    return Project.load(str(root)), expected


def observe(project, binary, out, scene, frames=1):
    steps = []
    for i in range(frames):
        name = f"{scene}{i + 1}"
        steps.extend(
            [dict(op="advance", frames=1), dict(op="capture", gameOnly=True, name=name), dict(op="snapshot", name=name)]
        )
    plan = dict(windowsRenderer="d3d12", scene=f"scenes/{scene}.json", steps=steps)

    def load(item, temp):
        meta, planes = _read(item, temp, 0)
        require(all(np.isfinite(plane).all() for plane in planes), "nonfinite projection")
        if scene == "plates":
            decals = meta["decals"]
            keys = planes[1][:, :, 1]
            require(meta["draws"][0]["decalMask"] == 32769, "receiver mask")
            require(decals[str(int(keys[60, 60]))]["texture"] == "assets/seal.png", "seal source")
            require(decals[str(int(keys[100, 300]))]["normalMap"] == "assets/normal.png", "relief source")
            require(keys[140, 60] == keys[100, 500] == keys[300, 700] == 0, "alpha, receiver and depth rejection")
        if scene == "mirror":
            require(not meta.get("decals"), "offscreen mark should only affect the ray")
        write_json(out / (item["name"] + ".json"), meta)
        return planes

    result = execute(project, "windows", binary, plan, out, timeout=120, render=True, surface_sink=load)
    require(result["ok"] and not any(result["released"].values()), result.get("errors"))
    stats = [m["state"]["resources"]["gpu"]["stage"]["decals"] for m in result["snapshots"]]
    print(scene, stats, flush=True)
    return [entry["surfaces"] for entry in result["captures"]], stats


def verify(project, binary, out, expected):
    def check(found, target):
        require(np.allclose(found, target, atol=0.0015), (found, target))

    panels, _ = observe(project, binary, out, "plates")
    _, _, base, normal, _, ambient, emission, _ = panels[0]
    check(base[60, 60, :3], [1, 0, 0])
    check(base[140, 140, :3], np.array(PAPER[:3]) * (127 / 255) + np.array([0, 128 / 255, 0]))
    check(base[140, 60, :3], PAPER[:3])
    check(base[100, 300], [*PAPER[:3], 192 / 255])
    bump = np.array([204, 128, 230]) / 127.5 - 1
    check(normal[100, 300], [*(bump / np.linalg.norm(bump)), 64 / 255])
    check(ambient[100, 300, 3], 96 / 255)
    check(base[100, 500, :3], PAPER[:3])
    check(base[100, 700, :3], [0, 1, 0])
    check(emission[100, 700, :3], [0, 2, 0])
    check(base[300, 100, :3], PAPER[:3])
    check(base[300, 300, :3], [1, 0, 0])
    check(base[300, 500, :3], np.array(PAPER[:3]) * 0.5 + 0.5)
    check(base[300, 700, :3], PAPER[:3])
    motion, stats = observe(project, binary, out, "move", 4)
    check(motion[0][2][200, 300, :3], [0, 1, 0])
    check(motion[1][2][200, 500, :3], [1, 0, 0])
    check(motion[1][2][200, 300, :3], PAPER[:3])
    check(motion[-1][2][200, 500, :3], PAPER[:3])
    require(stats[2]["reused"] and stats[3]["bytes"] == 0, stats)
    frames, stats = observe(project, binary, out, "mosaic")
    error = np.abs(frames[0][2][:, :, :3].astype(float) - expected)
    print("painter peak", error.max(), "mismatched pixels", (error.max(axis=-1) > 0.001).sum(), flush=True)
    require(error.max() < 0.001, np.unravel_index(error.argmax(), error.shape))
    require(stats[0]["maxCandidates"] < 64 and stats[0]["references"] <= 4 * stats[0]["active"], stats)
    frames, _ = observe(project, binary, out, "mirror")
    indirect = frames[0][5]
    print("mirror centre and edge", indirect[200, 400], indirect[200, 200], flush=True)
    require(
        indirect[200, 400, 0] > 2.5 and indirect[200, 400, 2] < 0.02 and indirect[200, 200, 2] > 0.3, "reflected layer"
    )


def run(args):
    project, expected = fixture(args.work.resolve() / "project")
    binary = build(
        project,
        "windows",
        project.build_dir("windows", None, dev=True),
        dev=True,
        clean=False,
        no_build=False,
        quiet=True,
        jobs=args.jobs,
    )
    verify(project, binary, args.reports.resolve(), expected)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--work", type=Path, required=True)
    p.add_argument("--reports", type=Path, required=True)
    p.add_argument("--jobs", type=int, default=4)
    run(p.parse_args())
