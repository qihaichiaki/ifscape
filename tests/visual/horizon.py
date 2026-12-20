"""Native horizon visibility stays local to indirect light, opaque depth and cutout silhouettes."""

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
from toolchain.sessions.runner import execute

sys.path.insert(0, str(TOOLS / "python"))
import numpy as np
from PIL import Image
from toolchain.assets import BinaryScene, SurfaceMesh


SCRIPT = """
return {
  update=function(c)
    local f=c.frame
    if f==1 then c.environment({ambientOcclusion=1}) end
    if f==2 then c.environment({horizonOcclusion=false}) end
    if f==3 then c.environment({horizonOcclusion=true,ambientOcclusion=0,
          ambient="#000000",ground="#000000",horizon="#000000",intensity=2}) end
    if f==4 then c.environment({ambientOcclusion=1}) end
    if f==5 then
       c.camera3D({ortho=false, fov=33})
       c.environment({ambientOcclusion=0, ambient="#c0c0c0",ground="#c0c0c0",horizon="#c0c0c0",intensity=0})
    end
    if f==6 then c.environment({ambientOcclusion=1}) end
    if f==7 then c.environment({samples=4}) end
    if f==8 then c.environment({temporalAA=true}) end
    if f==24 then c.environment({ambientOcclusion=0}) end
  end,
  draw=function(c) c.rect(15,4,18,5,"#ffaa00",0) end
}
"""


def fixture(root):
    script = root / "assets/scripts/main.lua"
    script.parent.mkdir(parents=True, exist_ok=True)
    script.write_text(SCRIPT, encoding="utf-8")
    write_json(
        root / "game.json",
        dict(
            id="horizon",
            title="Horizon",
            width=576,
            height=288,
            scene="scenes/alcove.json",
            script="assets/scripts/main.lua",
        ),
    )
    pixels = np.full((64, 128, 4), 255, dtype="u1")
    pixels[:, 32:96, 3] = 0
    stream = BytesIO()
    Image.fromarray(pixels).save(stream, format="PNG")
    mesh = SurfaceMesh("door")
    mesh.mat = "pillars"
    mesh.face([(-1, 0, 0), (1, 0, 0), (1, 1.3, 0), (-1, 1.3, 0)], "ffffff", uv=[(0, 0), (1, 0), (1, 1), (0, 1)])
    model = BinaryScene(mesh, materials={"pillars": {"texture": stream.getvalue(), "alpha": "MASK"}})
    (root / "assets/door.glb").write_bytes(model.bytes())
    camera = dict(eye=[0, 3.6, 6.4], target=[0, 0.4, 0], ortho=True, height=4, near=0.1, far=40)
    env = dict(
        shadows=False,
        bloom=0,
        fxaa=False,
        vignette=0,
        samples=1,
        fogStart=30,
        fogEnd=55,
        ambientOcclusion=0,
        horizonOcclusion=True,
        occlusionRadius=0.7,
        ambient="#c0c0c0",
        ground="#c0c0c0",
        horizon="#c0c0c0",
        intensity=0,
    )

    def cube(name, position, scale, **kw):
        return dict(id=name, position=position, scale=scale, mesh=dict(model="@cube", color="#b0b0b0", **kw))

    items = [
        cube("wall", [0, 1.5, -1.4], [14, 3, 0.2]),
        cube("floor", [0, -0.1, 2], [14, 0.2, 9]),
        dict(id="screen", mesh=dict(model="assets/door.glb")),
        cube("lamp", [-2, 0.45, 0], [0.8, 0.9, 0.8], emissive=1),
        cube("sign", [2, 0.45, 0], [0.8, 0.9, 0.8], unlit=True),
    ]
    write_json(root / "scenes/alcove.json", dict(name="alcove", camera3d=camera, environment=env, entities=items))
    # The eye is between the screen and the receiving wall. None of the
    # screen's pixels reach the viewport. Its opaque strips must still
    # dim the wall, with a gap at the alpha cutout.
    offscreen = [
        cube("receiver", [0, 0, -0.28], [9, 6, 0.2]),
        dict(id="gate", position=[0, 0, 0.08], mesh=dict(model="assets/door.glb")),
    ]
    back = dict(camera, eye=[0, 0, 0], target=[0, 0, -1], near=0.025)
    write_json(root / "scenes/hidden.json", dict(name="hidden", camera3d=back, environment=env, entities=offscreen))
    return Project.load(str(root))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--reports", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--renderer", choices=("auto", "d3d12"), default="auto")
    args = parser.parse_args()
    work, reports = args.work.absolute(), args.reports.absolute()
    project = fixture(work / "map")
    binary = build(
        project, "windows", work / "build", clean=False, no_build=False, quiet=True, jobs=args.jobs, dev=True
    )

    def run(name, renderer, frames, scene=None):
        steps = []
        last = 0
        for f in frames:
            if f > last:
                steps.append(dict(op="advance", frames=f - last))
            steps.extend([dict(op="capture", name=f"f{f}", gameOnly=True), dict(op="snapshot", name=str(f))])
            last = f
        opts = dict(steps=steps, windowsRenderer=renderer, renderHistory=16)
        if scene:
            opts["scene"] = scene
        report = execute(project, "windows", binary, opts, reports / name, render=True, timeout=90)
        write_json(reports / name / "run.json", report)
        require(report["ok"] and not any(report["released"].values()), report.get("errors"))
        return {shot["frame"]: shot["state"]["resources"]["gpu"]["stage"] for shot in report["snapshots"]}

    def image(f, name="native"):
        with Image.open(reports / name / f"f{f}.png") as im:
            return np.asarray(im.convert("RGB"), dtype=np.int16)

    ray = args.renderer == "d3d12"
    if not ray:
        fallback = run("fallback", "gl33", [1, 2])
        require(not fallback[1]["horizonOcclusion"]["enabled"], fallback[1])
        require(np.array_equal(image(1, "fallback"), image(2, "fallback")), "portable path changed")
    stage = run("native", args.renderer, [*range(9), 23, 24])
    if not stage[1]["temporal"]["supported"]:
        print("Validated portable fallback.")
        return
    for f, record in stage.items():
        h = record["horizonOcclusion"]
        enabled = f in (1, 4, 6, 7, 8, 23)
        target_size = 576 * 288 * (6 if ray else 10)
        require(h["enabled"] == enabled and h["targetBytes"] == (target_size if enabled else 0), (f, h))
        require((h["surfaceDraws"] > 0) == enabled, (f, h))
    require(stage[7]["samples"] in (1, 2, 4) and stage[23]["temporal"]["samples"] == 16, stage[23])
    require(np.array_equal(image(3), image(4)), "Direct or emissive energy changed")
    ortho = image(0) - image(1)
    require(ortho.min() >= -1 and ortho[150:180, 409:456].max() <= 1, "occlusion leaked onto the unlit sign")
    if ray:
        require(np.array_equal(image(0), image(2)), "disabled ray occlusion changed the scene")
    else:
        require((image(0) - image(2))[150:180, 409:456].mean() > 3, "sign is not exposed to the legacy effect")
    rows = []
    for control, frame in ((0, 1), (5, 6), (5, 7), (5, 23)):
        d = image(control) - image(frame)
        seam = d[124:133, 20:100]
        pane = d[170:175, 220:245]
        door = d[161:181, 273:303]
        floor = d[200:275]
        row = {
            "frame": frame,
            "wallBase": float(seam.mean()),
            "solid": float(pane.mean()),
            "opening": float(door.mean()),
            "flat": float(np.abs(floor).mean()),
        }
        require(seam.mean() > 9 and pane.mean() > 4 and door.mean() < 1.4, row)
        require(np.abs(floor).mean() < 0.5 and np.abs(d[14:70, 30:96]).max() <= 2, row)
        require(not d[5:7, 15:30].any(), "HUD was shaded")
        rows.append(row)
    write_json(reports / "contacts.json", rows)
    if ray:
        run("hidden", args.renderer, [0, 1, 2], "scenes/hidden.json")
        d = image(0, "hidden") - image(1, "hidden")
        dark = d[68:122, 228:240].mean()
        gap = d[68:122, 280:296].mean()
        require(dark > 8 and gap < 1.7 and d[:, 50:150].max() <= 1, (dark, gap, d.max()))
        require(np.array_equal(image(0, "hidden"), image(2, "hidden")), "stale mask after disabling DXR")
    print(f"Validated contact, cutout, unlit, direct, emissive, flat planes and temporal resolve ({args.renderer}).")


if __name__ == "__main__":
    main()
