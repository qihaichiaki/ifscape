"""HDR sprite ordering, sheet timing, soft intersections and breaks in trail geometry."""

import argparse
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

SCRIPT = """
return {
  start=function(c)
    local function spark(x,y,z,color,glow,soft)
        c.emit({in3D=true,position={x,y,z},size=.58,endSize=.58,life=2,glow=glow,
                color=color,endColor=color,softDistance=soft})
    end
    -- In the left pair the cyan light is behind an opaque red cloud.
    -- On the right it is in front. Emit both pairs in the same order.
    for _,x in ipairs({-1,1}) do
        spark(x,1,1,"#ff0000",0,0)
        spark(x,1,1+.5*x,"#00ffff",.33,0)
    end
    for i,z in ipairs({-.08,.025,.1,.4}) do spark(i-2.5,0,z,"#eeeeee",.33,.2) end
    for i,x in ipairs({-2,2}) do
        c.emit({in3D=true,position={x,1,1},size=.48,endSize=.48,life=2,endColor="#ffffff",
                texture="assets/phases.png",columns=2,rows=2,frames=3,frameRate=i==1 and 10 or 0})
    end
    c.emit({in3D=true,position={0,1,1},velocity={6,0,0},stretch=.12,glow=.4,life=.1,size=.12,endSize=.12})
  end,
  update=function(c)
    local f=c.frame
    if f==124 then
        c.camera3D({ortho=false,fov=42,aperture=180,focus=2})
        c.emit({in3D=true,position={0,0,3},size=.5,endSize=.5,life=1,endColor="#ffffff",
                texture="assets/phases.png",columns=2,rows=2,frames=1})
    end
    if f==125 then c.camera3D({focus=5}) end
    if f==126 then c.camera3D({aperture=0}) end
    if f==180 then
        c.camera3D({ortho=true,height=4})
        for _,x in ipairs({-1,1}) do
            c.emit({in3D=true,position={x,1,1},size=.58,endSize=.58,life=1,
                    color="#ff0000",endColor="#ff0000"})
        end
    end
    if (f<=3 or (f>=7 and f<=9)) then
        local x=(f-5)*.5
        c.trail("a",{x,-.8,1},"#08faff",.24,1,1)
        c.ribbon("b",{x,-1.6,1},{x,-1.25,1},"#ff3015","#ff9010",1,1)
    end
  end
}
"""


def fixture(root):
    assets = root / "assets"
    (assets / "scripts").mkdir(parents=True, exist_ok=True)
    (assets / "scripts/main.lua").write_text(SCRIPT, encoding="utf-8")
    img = Image.new("RGB", (128, 128))
    for i, color in enumerate(("red", "lime", "blue", "yellow")):
        img.paste(color, (i % 2 * 64, i // 2 * 64, i % 2 * 64 + 64, i // 2 * 64 + 64))
    img.save(assets / "phases.png")
    write_json(
        root / "game.json",
        dict(
            id="sparks",
            title="Sparks",
            width=600,
            height=400,
            scene="scenes/stage.json",
            script="assets/scripts/main.lua",
        ),
    )
    stage = dict(
        name="stage",
        camera3d=dict(eye=[0, 0, 5], target=[0, 0, 0], near=0.1, far=25, height=4, ortho=True),
        # Stay below the tone curve shoulder so the tests can compare
        # linear transmittance and verify individual color channels.
        environment=dict(
            intensity=0, exposure=-1, shadows=False, bloom=0, fxaa=False, vignette=0, ambientOcclusion=0, samples=1
        ),
        entities=[
            dict(
                id="wall",
                position=[0, 0, -0.1],
                scale=[8, 5, 0.2],
                mesh=dict(model="@cube", unlit=True, color="#000000"),
            )
        ],
    )
    for side in (-1, 1):
        stage["entities"].append(
            dict(
                id=f"spark{side}",
                position=[side, 1, 1 + 0.5 * side],
                particles3d={
                    "flash": dict(
                        start=3,
                        burst=1,
                        life=1,
                        size=0.58,
                        endSize=0.58,
                        color="#00ffff",
                        endColor="#00ffff",
                        glow=0.33,
                    )
                },
            )
        )
    # Cross hundreds of radix blocks, with a partially filled final group.
    stage["entities"].append(
        dict(
            id="drizzle",
            position=[0, -1, 1],
            particles3d={
                "rain": dict(
                    start=3,
                    rate=65799,
                    prewarm=True,
                    life=1,
                    duration=0.25,
                    box=[4, 1, 0.7],
                    seed=91,
                    size=0.017,
                    endSize=0.02,
                    color="#ffa63888",
                    endColor="#50251111",
                )
            },
        )
    )
    write_json(root / "scenes/stage.json", stage)
    return Project.load(str(root))


def run(work, reports, jobs):
    project = fixture(work / "game")
    binary = build(project, "windows", work / "windows", clean=False, no_build=False, quiet=True, jobs=jobs, dev=True)
    steps = []
    last = 0
    for f in (0, 9, 15, 21, 53, 96, 122, 124, 125, 126, 180, 205, 255):
        if f > last:
            steps.append(dict(op="advance", frames=f - last))
        steps.extend([dict(op="capture", name=f"f{f}", gameOnly=True), dict(op="snapshot", name=str(f))])
        last = f
    cfg = dict(steps=steps, windowsRenderer="d3d12")
    report = execute(project, "windows", binary, cfg, reports, render=True, timeout=120)
    write_json(reports / "run.json", report)
    require(report["ok"] and not any(report["released"].values()), report.get("errors"))
    stats = {s["frame"]: s["state"]["resources"]["gpu"]["stage"]["effects"] for s in report["snapshots"]}
    require(stats[0]["billboards"] == 11 and stats[0]["soft"] == 4 and stats[0]["sheets"] == 2, stats)
    require(stats[9]["segments"] == 20 and stats[122]["uploadBytes"] == 0, stats)

    def pixels(f):
        with Image.open(reports / f"f{f}.png") as image:
            return np.asarray(image.convert("RGB"), np.float32)

    a = pixels(0)
    require(a[100, 200, 0] > 180 and a[100, 200, 1] < 3 and a[100, 400].min() > 170, "wrong blend order")
    require(a[100, 326].min() > 18 and a[110, 300].max() < 3, "velocity stretch")
    fade = a[200, 150:451:100, 0]
    linear = ((fade / 255 + 0.055) / 1.055) ** 2.4
    require(abs(linear / linear[-1] - [0, 0.125, 0.5, 1]).max() < 0.025, ("soft edge", fade))
    patch = pixels(9)
    for y, channel in ((280, 2), (342, 0)):
        # The first strip is six ticks older. At the middle of the
        # ribbon its .4 coverage ages by the square of remaining life.
        left = patch[y, 123:177, channel]
        right = patch[y, 425:477, channel]
        require(left.min() > 100 and right.min() > left.max(), (y, "missing or reversed strip"))
        require(patch[y, 225:375].max() < 2, "a gap was interpolated")
    for f, left, right in ((0, 0, 0), (9, 1, 0), (15, 2, 0), (21, 0, 0), (53, 2, 1), (96, 1, 2)):
        im = pixels(f)
        for x, channel in ((100, left), (500, right)):
            color = im[100, x, :]
            require(color[channel] > 180 and np.delete(color, channel).max() < 3, (f, x, channel, color))
    require(pixels(122).max() < 2, "stale particles")

    def edge(frame):
        return np.abs(np.diff(pixels(frame)[200, 205:300, 0])).max()

    steps = [edge(f) for f in (124, 125, 126)]
    require(steps[0] > 130 and steps[1] < 50 and steps[2] > 130, ("rack focus", steps))
    # The lens test's one-second sprite born at tick 124 is still present.
    require(stats[180]["fieldCandidates"] == 65801 and stats[180]["sortedVisible"] == 65804, stats[180])
    require(stats[205]["fieldCandidates"] < 65801 and stats[255]["particleBytes"] == 0, stats[255])
    b = pixels(180)
    require(np.array_equal(a[100, 200:401:200], b[100, 200:401:200]), "GPU and immediate depth ordering")
    require(b[280:320, 140:460, 0].mean() > 30, "missing rain")
    print("Validated blend order, velocity stretch, sheet timing, depth fade and both ribbon types.")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--work", type=Path, required=True)
    p.add_argument("--reports", type=Path, required=True)
    p.add_argument("--jobs", type=int, default=3)
    args = p.parse_args()
    run(args.work.resolve(), args.reports.resolve(), args.jobs)
