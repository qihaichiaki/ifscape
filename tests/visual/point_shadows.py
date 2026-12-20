"""Look through the six cube directions, across seams and through a moving blocker."""

from pathlib import Path
import argparse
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


SCRIPT = """
local dirs={{0,0},{0,90},{0,-90},{0,180},{90,0},{-90,0},{0,45},{45,0},{-45,180},
            {35.26439,-45},{-35.26439,135},{0,0}}
local function look(c,x,y)
  local a,b=math.rad(x),math.rad(y)
  local sa,ca,sb,cb=math.sin(a),math.cos(a),math.sin(b),math.cos(b)
  local function axis(d) return {-sb*ca*d,sa*d,-cb*ca*d} end
  c.camera3D({eye=axis(2.65),target=axis(4),up={sb*sa,ca,cb*sa}})
  c.set("rig",{rotation={x,y,0}})
end
return {
  update=function(c)
    local i=c.frame
    if i<=#dirs then look(c,dirs[i][1],dirs[i][2]) end
    if i==13 then c.set("bar",{position={-.3,.1,-1.6}}) end
    if i==14 then c.set("bar",{visible=false}) end
    if i==15 then c.set("bar",{visible=true}) c.environment({pointShadowLimit=0}) end
    if i==16 then
      c.environment({pointShadowLimit=4})
      for j=1,8 do c.set("aux"..j,{visible=true}) end
    end
    if i==17 then c.set("spot",{visible=true}) end
    if i==18 then c.set("spot",{visible=false}) end
    if i==19 then c.environment({pointShadowLimit=8}) end
    if i==20 then c.environment({pointShadowLimit=1}) end
    if i==21 then c.light3D("main",{priority=-20}) end
    if i==22 then c.light3D("main",{priority=20}) end
    if i==23 then c.set("main",{position={.37,0,0}}) end
    if i==24 then
      for j=1,8 do c.set("aux"..j,{visible=false}) end
      c.set("main",{position={0,0,0}})
      c.light3D("main",{scatter=.25})
    end
    if i==25 then c.light3D("main",{shadows=false}) end
    if i==26 then
       c.light3D("main",{shadows=true,scatter=0})
       c.set("bar",{position={0,0,-1.6},scale={1.4,1.28,.22}})
       for j=1,16 do c.set("b"..j,{visible=true}) end
    end
    if i>=27 and i<=34 then c.set("bar",{position={i%2==0 and -.3 or .3,0,-1.6}}) end
    if i==35 then c.destroy("bar") end
  end
}
"""


def create(root):
    entry = root / "assets/scripts/main.lua"
    entry.parent.mkdir(parents=True, exist_ok=True)
    entry.write_text(SCRIPT, encoding="utf-8")
    write_json(
        root / "game.json",
        dict(
            id="radiant",
            title="Radiant",
            width=480,
            height=360,
            scene="scenes/cached.json",
            script="assets/scripts/main.lua",
        ),
    )
    env = dict(
        ambient="#000000",
        ground="#000000",
        sky="#000000",
        horizon="#000000",
        intensity=0,
        shadows=False,
        bloom=0,
        fxaa=False,
        samples=1,
        vignette=0,
        ambientOcclusion=0,
    )
    camera = dict(eye=[0, 0, -2.65], target=[0, 0, -4], ortho=True, height=3.6, near=0.05, far=20)
    items = [
        dict(id="main", light=dict(intensity=50, range=10, shadows=True, priority=10)),
        dict(id="rig"),
        dict(
            id="wall",
            parent="rig",
            position=[0, 0, -4],
            scale=[8, 8, 0.2],
            mesh=dict(model="@cube", roughness=0.98, castShadow=False, color="#dadada"),
        ),
        dict(id="bar", parent="rig", position=[0.175, 0.1, -1.6], scale=[0.72, 0.78, 0.18], mesh=dict(model="@cube")),
        dict(
            id="spot",
            visible=False,
            position=[0.6, 0.1, 0],
            light=dict(intensity=0.001, range=8, cone=45, shadows=True),
        ),
    ]
    for i in range(8):
        items.append(
            dict(
                id=f"aux{i + 1}",
                visible=False,
                position=[-1 + i * 0.27, 0.7, 0],
                light=dict(intensity=0.03, range=8, shadows=True, priority=i),
            )
        )
    for i in range(16):
        items.append(
            dict(
                id=f"b{i + 1}",
                visible=False,
                position=[(i - 8) * 0.15, 0.54, -1.4],
                scale=[0.08, 0.08, 0.1],
                mesh=dict(model="@cube"),
            )
        )
    for name in ("cached", "full"):
        write_json(
            root / f"scenes/{name}.json",
            dict(name=name, camera3d=camera, environment=dict(env, shadowCache=name == "cached"), entities=items),
        )
    return Project.load(str(root))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--reports", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=4)
    args = parser.parse_args()
    work, reports = args.work.absolute(), args.reports.absolute()
    project = create(work / "world")
    binary = build(project, "windows", work / "build", clean=False, no_build=False, quiet=True, jobs=args.jobs)

    def run(scene, renderer, group, n):
        steps = []
        for f in range(n):
            if f:
                steps.append(dict(op="advance", frames=1))
            steps.extend((dict(op="capture", gameOnly=True, name=f"f{f}"), dict(op="snapshot", name=str(f))))
        data = execute(
            project,
            "windows",
            binary,
            dict(scene=f"scenes/{scene}.json", windowsRenderer=renderer, steps=steps),
            reports / group,
            render=True,
            timeout=120,
        )
        write_json(reports / group / "out.json", data)
        require(data["ok"] and not any(data["released"].values()), data.get("errors"))
        return [s["state"]["resources"]["gpu"]["stage"] for s in data["snapshots"]], [
            c["sha256"] for c in data["captures"]
        ]

    def image(i, group="cached"):
        with Image.open(reports / group / f"f{i}.png") as source:
            return np.asarray(source.convert("L"), dtype=np.int16)

    fallback, _ = run("cached", "gl33", "portable", 17)
    require(not fallback[1]["pointShadowSupported"] and fallback[1]["pointShadowOverflow"] == 1, fallback[1])
    require(np.array_equal(image(0, "portable"), image(14, "portable")), "fallback added a shadow")
    cached, hashes = run("cached", "auto", "cached", 36)
    if not cached[0]["pointShadowSupported"]:
        print("Validated native portable path.")
        return
    baseline, control = run("full", "gl43", "full", 36)
    for i, h in enumerate(hashes):
        require(h == control[i], (i, cached[i]["shadowCache"], "stale point depth"))
    cache = [stage["shadowCache"] for stage in cached]
    require(
        cache[0]["fullLayers"] == 6 and cache[1]["reusedLayers"] == 6 and cache[13]["partialLayers"] == 1, cache[:14]
    )
    require(all(not s["shadowCache"]["enabled"] for s in baseline), "control used cache")
    require(cached[0]["pointShadowSize"] == 512 and cached[0]["pointShadowLimit"] == 4, cached[0])
    # At a 45-degree seam or cube corner the texel footprint changes, but a
    # continuous blocker must still fully occlude all central samples.
    base = image(0)
    errors = []
    for i in range(1, 13):
        frame = image(i)
        diff = float(np.abs(frame - base).mean())
        require(
            frame[110:210, 230:290].max() < 4 and frame[220, 100] > 150 and diff < (1.2 if i > 6 else 0.05), (i, diff)
        )
        errors.append(diff)
    require(hashes[12] != hashes[13] and image(14)[175, 230] > 180 and hashes[14] == hashes[15], "movement or removal")
    for i, n, overflow in ((15, 0, 1), (16, 4, 5), (19, 8, 1), (20, 1, 8), (25, 0, 0)):
        require((cached[i]["pointShadows"], cached[i]["pointShadowOverflow"]) == (n, overflow), (i, cached[i]))
    require(cached[17]["spotShadows"] == 1 and hashes[16] == hashes[18], "relocated shadow atlas")
    require(image(20)[175, 230] < 20 and image(21)[175, 230] > 175 and hashes[20] == hashes[22], "priority selection")
    require(
        hashes[22] != hashes[23] and cached[24]["volumeLights"] == 1 and image(24)[175, 230] < 5,
        "point movement or volumetric visibility",
    )
    require(image(25)[175, 230] > 175, "lamp still occluded when shadows disabled")
    if any(s["baseBuilds"] for s in cache):
        require(any(s["baseRestores"] for s in cache), "static depth was not restored")
    require(hashes[27] == hashes[29] == hashes[31] and hashes[28] == hashes[30] == hashes[32], "split drawing")
    summary = {
        "compared": len(hashes),
        "axisMae": max(errors[:6]),
        "seamMae": max(errors[6:]),
        "tiles": sum(s["fullLayers"] + s["partialLayers"] + s["reusedLayers"] for s in cache),
        "reused": sum(s["reusedLayers"] for s in cache),
        "baseRestores": sum(s["baseRestores"] for s in cache),
    }
    write_json(reports / "point.json", summary)
    print(summary)


if __name__ == "__main__":
    main()
