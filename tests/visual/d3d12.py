"""DXR off-screen casters, cutout materials, transforms and acceleration-structure lifetime."""

import argparse
from io import BytesIO
from pathlib import Path
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tests.support.host import require
from toolchain.paths import TOOLS
from toolchain.projects.project import Project, build, write_json
from toolchain.sessions.runner import execute
from toolchain.assets.instances import compile_instances

sys.path.insert(0, str(TOOLS / "python"))
from toolchain.assets import BinaryScene, Mesh
import numpy as np
from PIL import Image

SCRIPT = """
return {
    update=function(c)
        if c.frame==2 then c.set("gates",{position={.25,0,2}}) end
        if c.frame==3 then c.set("gates",{visible=false}) end
        if c.frame==4 then c.set("gates",{position={0,0,2},visible=true}) end
        if c.frame==5 then c.set("curtain",{visible=true}) end
        if c.frame==6 then c.set("curtain",{visible=false}) end
        if c.frame==7 then c.set("lamp",{visible=true}) c.environment({intensity=0}) end
        if c.frame==8 then c.light3D("lamp",{shadows=false}) end
        if c.frame==9 then c.light3D("lamp",{shadows=true,cone=55}) end
        if c.frame==10 then c.light3D("lamp",{sourceRadius=.10}) end
        if c.frame==11 then c.light3D("lamp",{sourceRadius=.30}) end
        if c.frame==12 then c.set("gates",{position={0,0,.2}}) end
        if c.frame==13 then c.light3D("lamp",{sourceRadius=0}) end
    end
}
"""


def scattering_scene(root, camera, env):
    # A six-degree beam runs across the image at a right angle to the eye.
    # One stop is near the eye. The other is actually inside the beam.
    gel = np.zeros((128, 128, 3), dtype=np.uint8)
    gel[:64, :, 0] = gel[64:, :, 2] = 255
    Image.fromarray(gel).save(root / "assets/gel.png")
    black = dict(model="@cube", unlit=True, color="#000000")
    lights = [dict(id=f"aux{i}", position=[0, 0, 2], light=dict(intensity=1, range=0.2)) for i in range(37)]
    lights.extend(
        [
            dict(
                id="filter",
                position=[-2.75, 0, -4],
                rotation=[0, -90, 0],
                light=dict(
                    range=8, intensity=240, cone=6, softness=0.08, cookie="assets/gel.png", shadows=True, scatter=0.18
                ),
            ),
            dict(id="iris", position=[0.335, 0, -1], scale=[0.21, 2, 0.05], mesh=black),
            dict(id="stop", position=[-1.5, 0.5, -4], scale=[0.02, 1, 2], mesh=black),
            dict(id="green", position=[-1, 1, -3], light=dict(color="#00ff00", intensity=3, range=0.72, scatter=0.18)),
        ]
    )
    write_json(
        root / "scenes/beams.json",
        dict(name="beams", camera3d=camera, environment=dict(env, intensity=0), entities=lights),
    )


def mirror_scene(root, camera, env):
    # Look away from both copies of a culled, non-shadow-casting mask.
    # Their only path to the eye is the mirror, which is not on the ground.
    copies = [
        dict(position=[-0.88, 0, 0], color="#ff1515"),
        dict(position=[0.88, 0, 0], color="#15ff15"),
    ]
    (root / "assets/paint.instances").write_bytes(compile_instances(copies))
    items = [
        dict(
            id="mirror",
            position=[0, 0, -1.1],
            scale=[7, 6, 0.2],
            mesh=dict(model="@cube", metallic=1, roughness=0.075, materials={"*": dict(mirror=1)}),
        ),
        dict(
            id="gates",
            position=[0, 0, 2],
            rotation=[0, 180, 0],
            mesh=dict(model="assets/gate.glb", instances="assets/paint.instances", castShadow=False, unlit=True),
        ),
        dict(
            id="tile", position=[0, 1, 2], scale=[1, 0.7, 0.1], mesh=dict(model="@cube", roughness=1, castShadow=False)
        ),
        dict(id="blue", position=[0, 1, 1.4], light=dict(color="#1445ff", intensity=0.75, range=1.1)),
    ]
    for x, yaw, scale, back, wind in (
        (-2, 0, 1, False, 0),
        (-1, 0, 1, True, 0),
        (1, 180, -1, False, 0),
        (2, 180, -1, False, 0.0001),
    ):
        items.append(
            dict(
                id=f"card{x}",
                position=[x, -1.1, 2],
                rotation=[0, yaw, 0],
                scale=[scale * 0.6, 0.6, 0.6],
                mesh=dict(
                    model="assets/gate.glb",
                    unlit=True,
                    castShadow=False,
                    doubleSided=back,
                    materials={"*": dict(sway=wind)},
                ),
            )
        )
    # Push the off-camera blue light out of the first 32-bit mask.
    items.extend(dict(id=f"a{i}", position=[20 + i, 0, 3], light=dict(intensity=100, range=2)) for i in range(37))
    write_json(
        root / "scenes/mirror.json",
        dict(
            name="mirror",
            camera3d=camera,
            environment=dict(env, intensity=0, shadows=False, reflections=0, mirrorScale=0),
            entities=items,
        ),
    )


def fixture(root):
    assets = root / "assets"
    (assets / "scripts").mkdir(parents=True, exist_ok=True)
    (assets / "scripts/main.lua").write_text(SCRIPT, encoding="utf-8")
    write_json(
        root / "game.json",
        dict(
            id="sunprint",
            title="Sunprint",
            width=600,
            height=400,
            scene="scenes/wall.json",
            script="assets/scripts/main.lua",
        ),
    )
    # Only the right half of each panel is opaque. A nontrivial placement
    # transform, node translation and shared mesh exercise all three spaces.
    image = np.full((16, 16, 4), 255, dtype=np.uint8)
    image[:, :8, 3] = 0
    png = BytesIO()
    Image.fromarray(image).save(png, format="PNG")
    panel = Mesh("panel")
    panel.quad(
        (-0.5, -0.5, 0), (0.5, -0.5, 0), (0.5, 0.5, 0), (-0.5, 0.5, 0), "ffffff", uv=[(0, 0), (1, 0), (1, 1), (0, 1)]
    )
    model = BinaryScene(panel, materials={"clay": dict(alpha="MASK", texture=png.getvalue())})
    model.doc["nodes"][0]["translation"] = [-0.25, 0, 0]
    (assets / "gate.glb").write_bytes(model.bytes())
    (assets / "gate.instances").write_bytes(compile_instances([dict(position=[x, 0, 0]) for x in (-0.88, 0.88)]))
    # The eye lies between the wall and all casters. Raster visibility
    # must not leak into the ray scene. Exactly 100 pixels per world unit.
    entities = [
        dict(id="wall", position=[0, 0, -1.1], scale=[7, 6, 0.2], mesh=dict(model="@cube", roughness=1)),
        dict(id="gates", position=[0, 0, 2], mesh=dict(model="assets/gate.glb", instances="assets/gate.instances")),
        dict(
            id="curtain",
            position=[0, 0, 2],
            scale=[0.5, 2, 0.01],
            visible=False,
            mesh=dict(model="@cube", materials={"*": dict(sway=0.02)}),
        ),
        dict(id="lamp", position=[0, 0, 5], visible=False, light=dict(shadows=True, intensity=165, range=14)),
    ]
    camera = dict(eye=[0, 0, 0], target=[0, 0, -1], ortho=True, height=4, near=0.05, far=30)
    env = dict(
        ambient="#000000",
        ground="#000000",
        sky="#000000",
        horizon="#000000",
        direction=[0, 0, 1],
        sun="#ffffff",
        intensity=2,
        shadows=True,
        shadowSoftness=0,
        bloom=0,
        fxaa=False,
        temporalAA=False,
        vignette=0,
        ambientOcclusion=0,
        samples=1,
        wind=[1, 0],
    )
    write_json(root / "scenes/wall.json", dict(name="wall", camera3d=camera, environment=env, entities=entities))
    scattering_scene(root, camera, env)
    mirror_scene(root, camera, env)
    # Split each lamp across multiple mask words. Radiance is unchanged
    # even when all the copies affect the same pixel. The near-camera and
    # deep perspective views would catch taking a reciprocal of SV_Position.w.
    for ortho in (False, True):
        view = dict(camera, ortho=ortho, eye=[0, 0, 5], fov=39)
        for copies in (1, 65):
            lights = []
            for i in range(7):
                for j in range(copies):
                    lamp = dict(
                        intensity=3.0 / copies,
                        color=["#9a66fa", "#ff562a", "#60deaf"][i % 3],
                        range=1.42,
                        cone=0 if i % 2 else 48,
                    )
                    lights.append(
                        dict(id=f"bulb{i}_{j}", position=[0.89 * (i - 3), 0.48 * (-1) ** i, -0.25], light=lamp)
                    )
            name = f"grid{int(ortho)}_{copies}"
            write_json(
                root / f"scenes/{name}.json",
                dict(
                    name=name,
                    camera3d=view,
                    environment=dict(env, intensity=0, shadows=False),
                    entities=[entities[0], *lights],
                ),
            )
    return Project.load(str(root))


def scattering_check(project, binary, path):
    cfg = dict(scene="scenes/beams.json", windowsRenderer="d3d12", steps=[dict(op="capture", name="view")])
    report = execute(project, "windows", binary, cfg, path, render=True, timeout=60)
    require(report["ok"] and not any(report["released"].values()), report.get("errors"))
    with Image.open(path / "view.png") as image:
        rgb = np.asarray(image.convert("RGB"), dtype=np.int16)
    # Red dies immediately at the occluder. Blue stays continuous on both
    # sides of the 21px foreground blade, up to its exact integer edges.
    require(rgb[196, 75, 0] > 80 and rgb[185, 400, 0] < 4, "projector shadow")
    require(rgb[164, 400].max() < 4 and rgb[250, 400].max() < 4, "beam width")
    require(rgb[210, 158:323, 2].min() > 40 and rgb[210, 344:570, 2].min() > 28, "broken beam")
    require(rgb[205:220, 323:344].max() <= 1, "bilateral leak")
    require(rgb[100, 200, 1] > 100 and rgb[100, 275, 1] <= 1, "local light bounds")


def mirror_check(project, binary, path):
    steps = [
        dict(op="capture", name="still"),
        dict(op="advance", frames=2),
        dict(op="capture", name="moved"),
        dict(op="advance", frames=1),
        dict(op="capture", name="empty"),
    ]
    cfg = dict(scene="scenes/mirror.json", windowsRenderer="d3d12", steps=steps)
    report = execute(project, "windows", binary, cfg, path, render=True, timeout=60)
    require(report["ok"] and not any(report["released"].values()), report.get("errors"))
    stage = report["final"]["resources"]["gpu"]["stage"]
    stats = stage["reflections"]
    require(stats["enabled"] and stats["materialMirrors"] == 1, stats)
    require(stage["clusters"]["reflectedBands"] > 0, stage["clusters"])
    y, x = np.mgrid[0:400, 0:600] + 0.5
    for name, offset in (("still", 0), ("moved", 25), ("empty", None)):
        with Image.open(path / (name + ".png")) as image:
            rgb = np.asarray(image.convert("RGB"), dtype=np.int16)
        require(rgb[100, 300, 2] > 170 and rgb[100, 300, 0] < 40, "missing off-camera lighting")
        require(rgb[310, 100, :].max() < 1, "single-sided back face visible")
        require(rgb[310, [200, 400, 500], :].min() > 190, "double-sided or mirrored panel missing")
        for ch, cx in enumerate((388, 212)):
            mask = (rgb[:, :, ch] > 165) & (np.abs(y - 200) < 60)
            if offset is None:
                require(not mask.any(), "stale ray instance")
            else:
                target = (np.abs(x - cx - offset) < 25) & (np.abs(y - 200) < 50)
                overlap = (mask & target).sum() / (mask | target).sum()
                require(overlap > 0.995, (name, ch, overlap, mask.sum()))


def run(work, reports, jobs):
    project = fixture(work / "game")
    binary = build(project, "windows", work / "windows", clean=False, no_build=False, quiet=True, jobs=jobs)
    steps = []
    for i in range(14):
        if i:
            steps.append(dict(op="advance", frames=1))
        steps.extend([dict(op="capture", name=f"f{i}", gameOnly=True), dict(op="snapshot", name=str(i))])
    report = execute(
        project, "windows", binary, dict(windowsRenderer="d3d12", steps=steps), reports, render=True, timeout=90
    )
    write_json(reports / "run.json", report)
    require(report["ok"] and not any(report["released"].values()), report.get("errors"))
    data = [s["state"]["resources"]["gpu"]["stage"] for s in report["snapshots"]]
    stats = [d.get("dxr", {}) for d in data]
    for i, item in enumerate(stats):
        print(i, item, flush=True)

    def mask(i):
        with Image.open(reports / f"f{i}.png") as image:
            return np.asarray(image.convert("RGB"), dtype=np.float32).mean(axis=2) < 20

    y, x = np.mgrid[0:400, 0:600] + 0.5

    def check(i, k=1, offset=0):
        panel = (np.abs(np.abs(x - 300 - offset) - 88 * k) < 25 * k) & (np.abs(y - 200) < 50 * k)
        actual = mask(i)
        score = (actual & panel).sum() / (actual | panel).sum()
        print("panel", i, "iou", round(score, 5))
        require(score > 0.99, (i, score, actual.sum(), panel.sum()))

    check(0)
    check(1)
    check(2, offset=25)
    require(not mask(3).any(), "hidden panels still occlude")
    check(4)
    require(mask(5)[120:280, 285:315].all(), "moving caster missing")
    check(6)
    check(7, 2)
    require(not mask(8).any(), "local shadows still enabled")
    check(9, 2)

    def linear(i):
        with Image.open(reports / f"f{i}.png") as image:
            return np.power((np.asarray(image.convert("RGB"), dtype=np.float32) / 255 + 0.055) / 1.055, 2.4).mean(
                axis=2
            )

    lit = linear(8)

    def transition(i, mid):
        # Full light and full shadow have known endpoints. The interval
        # between 10% and 90% illumination estimates penumbra size.
        band = (linear(i) / np.maximum(lit, 0.0001))[50:190, mid - 4 : mid + 4]
        profile = band.mean(axis=1)
        return int(((profile > 0.1) & (profile < 0.9)).sum())

    widths = [transition(10, 124), transition(11, 124), transition(12, 190)]
    print("penumbra", widths)
    require(9 <= widths[0] <= 19 and 32 <= widths[1] <= 51 and 5 <= widths[2] <= 16, widths)
    check(13, 1.25)
    require(stats[1]["tlasReused"] and stats[1]["cached"] == 2, stats[1])
    require(stats[2]["staticBuilds"] == 0 and not stats[2]["tlasReused"], stats[2])
    require(stats[5]["deformedVertices"] > 0 and not stats[6]["tlasReused"], stats[5:7])
    require(not stats[8], stats[8])
    for ortho in (False, True):
        maps = []
        for copies in (1, 65):
            name = f"grid{int(ortho)}_{copies}"
            path = reports / name
            config = dict(scene=f"scenes/{name}.json", windowsRenderer="d3d12", steps=[dict(op="capture", name="view")])
            run = execute(project, "windows", binary, config, path, render=True, timeout=60)
            require(run["ok"] and not any(run["released"].values()), run.get("errors"))
            grid = run["final"]["resources"]["gpu"]["stage"]["clusters"]
            require(grid["method"] == ("direct" if copies == 1 else "axes"), grid)
            with Image.open(path / "view.png") as image:
                maps.append(np.asarray(image.convert("RGB"), dtype=np.int16))
        error = np.abs(maps[0] - maps[1])
        require(maps[0].max() > 120 and error.max() <= 1 and error.mean() < 0.001, (ortho, error.max(), error.mean()))
    scattering_check(project, binary, reports / "beams")
    mirror_check(project, binary, reports / "mirror")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--work", type=Path, required=True)
    p.add_argument("--reports", type=Path, required=True)
    p.add_argument("--jobs", type=int, default=3)
    args = p.parse_args()
    run(args.work.resolve(), args.reports.resolve(), args.jobs)
