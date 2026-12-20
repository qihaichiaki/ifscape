"""Compare atlas continuity, LOD transitions, collision and navigation on native players."""

import argparse
from copy import deepcopy
from pathlib import Path
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tests.support.host import require
from toolchain.assets.terrain import plan, publish
from toolchain.projects.project import Project, build, read_object, write_json
from toolchain.projects.validate import validate
from toolchain.sessions.runner import execute

import numpy as np
from PIL import Image


SCRIPT = """
local function start(c)
    c.navBake3D("plateau",{mask=2})
    local path=c.navPath3D("plateau",{-6,0,0},{6,0,0})
    assert(path.status=="ready",path.status)
    c.state.path=path.length
    c.state.actor={feet=c.config.feet}
    c.state.error=0
    c.state.mixError=0
    c.state.footprints={}
end
local function afterPhysics(c)
    local s=c.state
    if c.frame==1 then
        for _,p in ipairs(c.config.probes) do
            local hit=c.raycast({p[1],10,p[3]},{0,-1,0},20,"",2)
            assert(hit and hit.material=="terrain","missing terrain hit "..p[1]..","..p[3])
            s.error=math.max(s.error,math.abs(hit.point[2]-p[2]))
            local dominant=-1
            for k=0,3 do
                local v=hit.layers["rock"..k]
                dominant=math.max(dominant,v)
                s.mixError=math.max(s.mixError, math.abs(v-p[k+4]))
            end
            assert(hit.layers[hit.surface]==dominant and s.mixError<.00005,"terrain layer error "..s.mixError)
        end
        assert(s.error<.00002,"terrain probe error "..s.error)
        assert(not c.raycast({0,10,0},{0,-1,0},20,"",1))
        local shape={center={5.6,6,-2}, radius=.18}
        local hit=c.sweep3D(shape,{0,-20,0},{mask=2})
        local trace=c.trace3D(shape,{center={5.6,-4,-2},radius=.24},{mask=2})
        assert(hit.surface=="rock3" and trace.layers.rock3>.999)
        local copy=c.raycast({24,3,-6.6},{0,-1,0},12,"",4)
        if copy then
            assert(copy.id=="copy" and copy.surface=="rock0" and copy.layers.rock0==1)
            s.copy=true
        end
    end
    local a=c.character3D(s.actor,{move={1,0}},{mask=2})
    assert(a.grounded and not a.stuck, "bad floor at "..c.frame)
    assert(a.floorMaterial=="terrain" and a.floorLayers[a.floorSurface]>=.49)
    s.footprints[a.floorSurface]=true
    s.actor=a
end
return {start=start,update=function() end,afterPhysics=afterPhysics}
"""


def create(root):
    src = root / "art/range"
    src.mkdir(parents=True)
    script = root / "assets/scripts/main.lua"
    script.parent.mkdir(parents=True)
    script.write_text(SCRIPT, encoding="utf-8")
    game = dict(
        id="ridges",
        title="Ridges",
        width=512,
        height=512,
        scene="scenes/reference.json",
        script="assets/scripts/main.lua",
    )
    write_json(root / "game.json", game)
    z, x = np.mgrid[-8:8:65j, -8:8:65j]
    height = 0.5 + 0.09 * np.sin(x * 0.81 + z * 0.64) + 0.05 * np.cos(x * 1.5 - z * 0.44)
    Image.fromarray(np.uint16(height * 65535)).save(src / "height.png")
    # Strata run right through all horizontal and vertical seams. The periods
    # are deliberately incommensurate with the 4 m tile width.
    i, j = np.mgrid[0:112, 0:112]
    texture = 0.86 + 0.11 * np.sin(2 * np.pi * j / 112) * np.cos(4 * np.pi * i / 112)
    layers = []
    for k, rgb in enumerate(((234, 43, 25), (29, 205, 49), (23, 36, 227), (242, 206, 19))):
        Image.fromarray(np.uint8(texture[:, :, None] * np.array(rgb))).save(src / f"a{k}.png")
        Image.fromarray(np.uint8(np.full_like(texture, k * 85))).save(src / f"b{k}.png")
        layer = dict(name=f"rock{k}", albedo=f"a{k}.png", relief=f"b{k}.png", repeat=1.47 + 0.32 * k)
        if k:
            mask = np.clip(0.5 + (x + 0.23 * np.sin(z * 1.35) + 8 - 4 * k) / 1.15, 0, 1)
            Image.fromarray(np.uint8(mask * 255)).save(src / f"m{k}.png")
            layer.update(mask=f"m{k}.png")
        layers.append(layer)
    common = dict(
        height="height.png",
        size=[16, 2, 16],
        origin=[-8, -1, -8],
        atlas=128,
        category=2,
        layers=layers,
        heightBlend=0.75,
    )
    scene = dict(
        name="ridge",
        entities=[],
        camera3d=dict(eye=[0, 20, 0], target=[0, 0, 0], up=[0, 0, -1], ortho=True, height=16, near=0.1, far=100),
        environment=dict(
            sky="#000000",
            horizon="#000000",
            fogStart=90,
            fogEnd=100,
            shadows=False,
            ambientOcclusion=0,
            samples=1,
            bloom=0,
            fxaa=False,
            vignette=0,
        ),
    )
    write_json(root / "scenes/base.json", scene)
    project = Project.load(str(root))
    probes = [(x, z) for x in (-7.5, -4, -0.173, 0, 4, 5.24) for z in (-5.177, -4, 0, 4, 6.911)]
    for name, tile in (("single", 64), ("pieces", 16), ("level", 16)):
        value = dict(common, tile=tile)
        if name == "pieces":
            value.update(lod=dict(distance=20, fade=3, error=0.08, step=8))
        if name == "level":
            value.update(heightBlend=0)
        draft = plan(project, f"art/range/{name}.json", value, scene="scenes/base.json", out="scenes/" + name)
        result = publish(draft, write_recipe=True)
        if name == "single":
            feet = draft.sample(-5.5, 0)["position"]
            samples = (draft.sample(x, z) for x, z in probes)
            check = [s["position"] + s["layers"] for s in samples]
            game["config"] = dict(feet=feet, probes=check)
            write_json(root / "game.json", game)
        doc = read_object(root / result["entry"])
        for row in doc["entities"]:
            row["mesh"]["unlit"] = True
        if name == "single":
            proxy = dict(shape="mesh", model=doc["entities"][0]["mesh"]["model"], category=4)
            doc["entities"].append(
                dict(id="copy", position=[24, -3, 0], rotation=[0, 90, 0], scale=[-1.2, 1, 1.3], body3d=proxy)
            )
        if name == "pieces":
            for view, camera in (("near", 10), ("blend", 18), ("far", 32)):
                copy = deepcopy(doc)
                copy["camera3d"]["eye"][1] = camera
                write_json(root / f"scenes/{view}.json", copy)
        else:
            write_json(root / ("scenes/reference.json" if name == "single" else "scenes/flat.json"), doc)
    return Project.load(str(root))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--reports", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=4)
    args = parser.parse_args()
    work, reports = args.work.absolute(), args.reports.absolute()
    project = create(work / "world")
    audit = validate(project)
    require(audit["ok"], audit["issues"][:5])
    binary = build(project, "windows", work / "build", clean=False, no_build=False, quiet=True, jobs=args.jobs)

    def run(scene, renderer="auto"):
        folder = reports / (renderer + "-" + scene)
        steps = [dict(op="advance", frames=100), dict(op="capture", name="floor", gameOnly=True)]
        trial = dict(scene=f"scenes/{scene}.json", windowsRenderer=renderer, steps=steps)
        data = execute(project, "windows", binary, trial, folder, render=True, timeout=90)
        write_json(folder / "result.json", data)
        require(data["ok"] and not any(data["released"].values()), data.get("errors"))
        final = data["final"]
        state = final["state"]
        require(state["actor"]["feet"][0] > 3 and state["path"] > 11, state)
        require(set(state["footprints"]) >= {"rock0", "rock1", "rock2"}, state["footprints"])
        require(state.get("copy", False) == (scene == "reference"), state)
        collision = final["resources"]["collision"]
        require(sum(m["triangles"] for m in collision["models"].values()) == 8192, collision)
        with Image.open(folder / "floor.png") as image:
            pixels = np.array(image.convert("RGB"), dtype=np.int16)
        require(pixels.max(axis=2).min() > 70, (scene, "uncovered pixels"))
        return pixels, final["resources"]["gpu"]["stage"], state["error"]

    first, _, error = run("reference")
    for x, channels in ((64, [0]), (192, [1]), (320, [2]), (448, [0, 1])):
        mean = first[:, x - 12 : x + 12].mean(axis=(0, 1))
        require(all((v > 115) == (i in channels) for i, v in enumerate(mean)), (x, mean))
    results = {}
    for name, renderer in (("near", "auto"), ("blend", "auto"), ("far", "auto"), ("blend", "gl33")):
        image, stage, delta = run(name, renderer)
        diff = np.abs(first - image)
        label = renderer + "-" + name
        results[label] = dict(
            mae=float(diff.mean()),
            maximum=int(diff.max()),
            reduced=stage["reducedDetails"],
            draws=stage["visibleDraws"],
        )
        require(diff.mean() < 0.12 and diff.max() <= 4, (label, results[label]))
        error = max(error, delta)
    require(results["auto-near"]["reduced"] == 0 and results["auto-far"]["reduced"] == 16, results)
    require(results["auto-blend"]["draws"] == 16, results)
    level, _, _ = run("flat")
    relief = float(np.abs(level - first).mean())
    require(relief > 1, relief)
    results.update(maxProbeError=error, reliefChange=relief)
    write_json(reports / "terrain.json", results)
    print(results)


if __name__ == "__main__":
    main()
