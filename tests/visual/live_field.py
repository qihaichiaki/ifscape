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
        local gi=c.environment().diffuseGI
        if gi and gi.grid[1]==12 then
            local f=c.frame
            local x=(f==13 or f==15) and .8 or (f==14 and -.8 or 0)
            local y=1.4+(f==15 and .9 or 0)
            local z=f==18 and -12 or (f==14 and -.8 or 0)
            c.camera3D({eye={x,y,2.67},target={x,y,z}})
            return
        end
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
    for mode, period in (("fixed", 1), ("xz", 1), ("xyz", 4)):
        grid = dict(at=[-4.4, 0.5, -3.2], grid=[12, 3, 9], spacing=[0.8, 0.9, 0.8], scroll=mode, period=period)
        write_json(
            root / f"scenes/{mode}.json", dict(scene, name=mode, environment=dict(scene["environment"], diffuseGI=grid))
        )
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
    return dict(
        before=before,
        after=after,
        staticPeakDifference=flicker,
        openSpill=spill(62),
        closedSpill=spill(77),
        scroll=verify_scroll(replay),
    )


def verify_scroll(replay):
    # The two sides of the wall are lit by different emitters. Indexing
    # history in window space instead of world space moves light across it.
    frames = (1, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20)
    fixed, _ = replay("fixed", frames)
    walk, stats = replay("xz", frames)
    require(stats[13]["shift"] == [1, 0, 0] and stats[13]["retained"] == 11 * 3 * 9, stats[13])
    require(stats[14]["shift"] == [-2, 0, -1] and stats[14]["retained"] == 10 * 3 * 8, stats[14])
    require(stats[15]["offset"] == [1, 0, 0] and stats[15]["shift"] == [2, 0, 1], stats[15])
    for f in (18, 19):
        require(stats[f]["history"] == 1 and not stats[f]["retained"] and stats[f]["rays"] == 324 * 512, stats[f])
    require(not np.any(walk[18]) and walk[19][100:210, 100:280, 0].mean() > 150, "teleport left history or dark probes")
    error = max(float(np.abs(walk[f] - fixed[f]).mean()) for f in range(12, 18))
    require(error < 1.0, error)
    slow, stats = replay("xyz", frames)
    for f in (8, 9, 10, 11, 12):
        require(stats[f]["updated"] == 81 and stats[f]["rays"] == 81 * 256, stats[f])
    for f in (13, 14, 15, 16):
        field = stats[f]
        dx, dy, dz = field["offset"]
        sx, sy, sz = field["shift"]
        updated = sum(
            not (0 <= x + sx < 12 and 0 <= y + sy < 3 and 0 <= z + sz < 9)
            or (x + dx + 11 * (y + dy) + 13 * (z + dz)) % 4 == (field["history"] - 2) % 4
            for x in range(12)
            for y in range(3)
            for z in range(9)
        )
        require(field["updated"] == updated and field["rays"] == updated * 256, field)
    require(stats[15]["offset"] == [1, 1, 0] and stats[15]["retained"] == 10 * 2 * 8, stats[15])
    require(not np.any(slow[18]) and slow[19][100:210, 100:280, 0].mean() > 150, "staggered teleport")
    coarse = max(float(np.abs(slow[f] - fixed[f]).mean()) for f in (12, 13, 14))
    require(coarse < 5.0, coarse)
    return dict(peakDifference=error, staggeredDifference=coarse, diagonal=stats[15])
