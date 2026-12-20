"""Dynamic diffuse transport, isolated from direct illumination, fog and post effects."""

import json
from pathlib import Path
import sys

from tests.support.host import require
from toolchain.paths import TOOLS
from toolchain.projects.project import build, write_json
from toolchain.sessions.runner import execute

sys.path.insert(0, str(TOOLS / "python"))
import numpy as np
from PIL import Image


SCRIPT = """
return {
    update = function(c)
        if c.light3D("lamp").intensity>0 then
            if c.frame==37 then c.set("lamp",{position={2.48,1.4,0}}) end
            if c.frame==60 then c.environment({diffuseGI=false}) end
            return
        end
        if c.frame==20 then c.set("red",{visible=false}) end
        if c.frame==35 then c.set("red",{visible=true}) end
        if c.frame==50 then c.set("partition",{visible=false}) end
        if c.frame==65 then c.set("partition",{visible=true}) end
        if c.frame==80 then c.set("marble",{visible=true}) end
        if c.frame==95 then c.environment({irradianceBlend=0}) end
        if c.frame==100 then c.environment({irradianceBlend=1}) end
        if c.frame==104 then
            c.environment({diffuseGI={at={-2.8,.6,-2.4},grid={8,2,7},spacing={.8,1.6,.8}}})
        end
    end
}
"""


def create(root: Path):
    scene = json.loads((root / "scenes/pair.json").read_bytes())
    scene["environment"].update(diffuseGI=dict(at=[-2.8, 0.5, -2.4], grid=[8, 3, 7], spacing=[0.8, 0.9, 0.8]))
    items = scene["entities"]
    next(item for item in items if item["id"] == "marble")["visible"] = False
    lamp = dict(id="lamp", position=[-2.48, 1.4, 0], light=dict(intensity=0, range=1.48, color="#ff8e39", shadows=True))
    items.append(lamp)
    scene["name"] = "live"
    write_json(root / "scenes/live.json", scene)
    # The back wall is outside the lamp's range. Its only source of
    # radiance is light reflected from the side walls, ceiling and floor.
    lamp["light"]["intensity"] = 36
    for item in items:
        if item["id"] in ("red", "blue"):
            item["mesh"] = dict(model="@cube", color="#dedede")
    items.extend(dict(id=f"outside{i}", position=[30, 12, i], light=dict(intensity=200, range=3)) for i in range(33))
    scene["name"] = "moving"
    write_json(root / "scenes/moving.json", scene)
    (root / "assets/scripts/main.lua").write_text(SCRIPT, encoding="utf-8")


def verify_live(project, work, reports, jobs):
    create(project.path)
    binary = build(project, "windows", work / "build", clean=False, no_build=False, quiet=True, jobs=jobs)

    def replay(scene, frames):
        path = reports / scene
        steps = []
        tick = 0
        for f in frames:
            if f > tick:
                steps.append(dict(op="advance", frames=f - tick))
            steps.extend((dict(op="capture", name=f"f{f}", gameOnly=True), dict(op="snapshot", name=str(f))))
            tick = f
        spec = dict(steps=steps, scene=f"scenes/{scene}.json", windowsRenderer="d3d12", renderHistory=16)
        result = execute(project, "windows", binary, spec, path, render=True, timeout=120)
        require(result["ok"] and not any(result["released"].values()), result.get("errors"))
        stats = {s["frame"]: s["state"]["resources"]["gpu"]["stage"]["irradiance"] for s in result["snapshots"]}
        images = {}
        for f in frames:
            with Image.open(path / f"f{f}.png") as im:
                images[f] = np.asarray(im.convert("RGB"), dtype=np.int16)
        return images, stats

    light, stats = replay("live", (1, 19, 20, 29, 45, 62, 66, 77, 91, 95, 100, 104))

    def spill(f):
        blue = light[f][40:280, 349:380, 2] - light[f][40:280, 349:380, 1]
        return float(blue.mean())

    require(spill(19) < 5 and spill(62) > 110 and spill(77) < 6, [spill(f) for f in (19, 62, 77)])
    require(light[29][80:250, 100:285].mean() < 4 and light[45][80:250, 100:285, 0].mean() > 180, "emitter response")
    require(abs(float(light[91][168, 135, 0]) - float(light[91][168, 280, 0])) > 7, "moving white receiver")
    require(not np.any(light[95]) and stats[95]["gpuBytes"] == 0 and not stats[95]["live"], stats[95])
    require(stats[100]["live"] and stats[100]["history"] == 1, stats[100])
    require(stats[104]["samples"] == 112 and stats[104]["history"] == 1, stats[104])
    require(stats[19]["rays"] == 168 * 256 and stats[19]["history"] > 6, stats[19])
    moving, stats = replay("moving", (1, 17, 25, 26, 27, 28, 29, 30, 36, 37, 40, 46, 51, 59, 60))

    def energy(f):
        rgb = moving[f][40:280, :, 0]
        return [float(rgb[:, 36:339].mean()), float(rgb[:, 429:738].mean())]

    before, after = energy(36), energy(46)
    flicker = max(float(np.abs(moving[f] - moving[f - 1]).mean()) for f in range(26, 31))
    require(before[0] > 130 and before[1] < 5 and after[0] < 15 and after[1] > 140, (before, after))
    require(flicker < 1.4, flicker)
    require(not np.any(moving[60]) and not stats[60]["enabled"], "direct light reached the receiver")
    return dict(before=before, after=after, staticPeakDifference=flicker, openSpill=spill(62), closedSpill=spill(77))
