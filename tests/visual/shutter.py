"""Linear-light exposure, depth ordering, camera cuts and temporal histories."""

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

W, H = 768, 384
SCRIPT = """
return {
 start=function(c)
    c.sequence3D("edit",{
        {at=0,camera3d={eye={0,0,6},target={0,0,0}}},
        {at=10,cutFrom={eye={0,0,6}},camera3d={eye={.02,0,6},target={.02,0,0}}},
        {at=14,camera3d={eye={.02,0,6}}}
    })
 end,
 update=function(c)
    local frame=c.frame
    local dx=(frame-8)*.32
    if c.held("P") then
        c.camera3D({eye={-dx,0,6},target={-dx,0,0}})
        c.set("gate",{position={-dx,-.8,2}})
        return
    end
    if c.held("C") then
        c.sample3D("edit",frame)
        if c.held("N") then
            c.environment({temporalAA=frame>=10})
            if frame<10 then c.camera3D({shutter=0}) end
        end
    else
        if frame==10 then c.camera3D({eye={4,0,6},target={4,0,0}}) end
        if frame>=10 then dx=4+(frame-10)*.32 end
    end
    for _,id in ipairs({"rod","cart","wire"}) do
        local y=id=="rod" and .96 or (id=="cart" and -.8 or 0)
        c.set(id,{position={dx,y,1}})
    end
 end,
 draw=function(c)
    c.rect(345,254,10,36,"#008ac9")
 end
}
"""


def block(name, x, y, z, w, h, color):
    return dict(id=name, position=[x, y, z], scale=[w, h, 0.04], mesh=dict(model="@cube", unlit=True, color=color))


def fixture(root):
    path = root / "assets/scripts/main.lua"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(SCRIPT, encoding="utf8")
    write_json(
        root / "game.json",
        dict(
            id="shutter", title="Shutter", width=W, height=H, scene="scenes/half.json", script="assets/scripts/main.lua"
        ),
    )
    camera = dict(eye=[0, 0, 6], target=[0, 0, 0], ortho=True, height=3.84, near=0.05, far=50)
    entities = [
        block("wall", 0, 0, -1, 24, 8, "#000000"),
        block("rod", 0, 0.96, 1, 0.72, 0.6, "#a80000"),
        block("cart", 0, -0.8, 1, 1.25, 0.6, "#a80000"),
        block("gate", 0, -0.8, 2, 0.1, 0.7, "#00b000"),
        block("wire", 0, 0, 1, 0.04, 0.45, "#a80000"),
    ]
    env = dict(
        ambient="#000000",
        sky="#000000",
        ground="#000000",
        horizon="#000000",
        intensity=0,
        shadows=False,
        bloom=0,
        fxaa=False,
        vignette=0,
        ambientOcclusion=0,
        samples=1,
        fogStart=40,
        fogEnd=50,
    )
    for name, angle, filters in [
        ("off", 0, {}),
        ("quarter", 90, {}),
        ("half", 180, {}),
        ("full", 360, {}),
        ("mixed", 180, dict(samples=4, temporalAA=True)),
        ("scaled", 180, dict(samples=4, renderScale=0.67)),
    ]:
        write_json(
            root / f"scenes/{name}.json",
            dict(name=name, camera3d=dict(camera, shutter=angle), entities=entities, environment=dict(env, **filters)),
        )
    return Project.load(str(root))


def decode(path):
    im = np.asarray(Image.open(path).convert("RGB"), float) / 255.0
    return np.where(im <= 0.04045, im / 12.92, ((im + 0.055) / 1.055) ** 2.4)


def run(work, reports, jobs):
    project = fixture(work / "game")
    binary = build(project, "windows", work / "windows", clean=False, no_build=False, quiet=True, jobs=jobs, dev=True)
    for mode in ("off", "half", "quarter", "full", "pan", "mixed", "scaled"):
        out = reports / mode
        steps = []
        if mode == "pan":
            steps.append(dict(op="key", key="P", down=True))
        steps.append(dict(op="advance", frames=8))
        for i in (8, 9, 10, 11):
            if i > 8:
                steps.append(dict(op="advance", frames=1))
            steps.extend([dict(op="capture", name=f"f{i}", gameOnly=True), dict(op="snapshot", name=str(i))])
            if i == 8:
                steps.append(dict(op="capture", name="duplicate", gameOnly=True))
        scene = "half" if mode == "pan" else mode
        script = dict(windowsRenderer="d3d12", scene=f"scenes/{scene}.json", renderHistory=6, steps=steps)
        report = execute(project, "windows", binary, script, out, render=True, timeout=90)
        write_json(out / "run.json", report)
        require(report["ok"] and not any(report["released"].values()), report["errors"])
        measure(mode, out, report)
    near_cut(project, binary, reports / "edit")


def near_cut(project, binary, out):
    # A two-pixel pan is too small for the camera jump heuristic. Fast
    # moving bars expose a stale shutter even with identical view directions.
    trigger = dict(op="key", key="C", down=True)
    steps = [trigger, dict(op="advance", frames=9)]
    for frame in (9, 10, 11):
        if frame > 9:
            steps.append(dict(op="advance", frames=1))
        steps.extend([dict(op="capture", name=f"f{frame}", gameOnly=True), dict(op="snapshot", name=str(frame))])
    scene = dict(windowsRenderer="d3d12", scene="scenes/mixed.json")
    spec = dict(scene, steps=steps, renderHistory=6)
    report = execute(project, "windows", binary, spec, out, render=True, timeout=90)
    write_json(out / "run.json", report)
    require(report["ok"] and not any(report["released"].values()), report["errors"])
    stages = [s["state"]["resources"]["gpu"]["stage"] for s in report["snapshots"]]
    ages = [s["temporal"]["samples"] for s in stages]
    shutters = [s["shutter"]["active"] for s in stages]
    require(ages[0] > 1 and ages[1:] == [1, 2] and stages[1]["temporal"]["reset"] == "camera", ages)
    require(shutters == [True, False, True], shutters)
    # Keep continuous rendering and its display filter, but allocate the
    # temporal buffers only on frame 10. A still capture skips this filter.
    first = dict(
        scene,
        renderHistory=1,
        steps=[
            trigger,
            dict(op="key", key="N", down=True),
            dict(op="advance", frames=10),
            dict(op="capture", name="first", gameOnly=True),
            dict(op="snapshot", name="cold"),
        ],
    )
    cold = execute(project, "windows", binary, first, out / "cold", render=True, timeout=90)
    require(cold["ok"] and not any(cold["released"].values()), cold["errors"])
    initial = cold["snapshots"][0]["state"]["resources"]["gpu"]["stage"]["temporal"]
    require(initial["samples"] == 1 and initial["reset"] == "scene", initial)
    require(np.array_equal(decode(out / "f10.png"), decode(out / "cold/first.png")), "First shot retained old pixels")
    print(f"Explicit 2px cut: history {ages}, shutter {shutters}; first frame identical to a cold start", flush=True)


def reference(width, radius):
    x = np.arange(W) + 0.5 - W / 2
    if not radius:
        return (abs(x) < width / 2).astype(float)
    return np.clip(np.minimum(x + radius, width / 2) - np.maximum(x - radius, -width / 2), 0, None) / (2 * radius)


def measure(mode, out, report):
    stages = [s["state"]["resources"]["gpu"]["stage"] for s in report["snapshots"]]
    angle = dict(off=0, quarter=90, full=360).get(mode, 180)
    radius = angle / 360 * 16
    filtered = mode in ("mixed", "scaled")
    for frame, stage in enumerate(stages, 8):
        info = stage["shutter"]
        enabled = angle > 0 and (frame != 10 or mode == "pan")
        require(
            info["active"] == enabled and info["angle"] == angle and (not enabled or info["interval"] == 1),
            (mode, frame, info),
        )
        require(stage["temporal"]["enabled"] == filtered, (mode, stage["temporal"]))
        if mode == "off":
            require(info["targetBytes"] == 0, info)
    image = decode(out / "f8.png")
    require(
        np.array_equal(image, decode(out / "duplicate.png")), (mode, "recapturing the same tick changed the exposure")
    )
    red = ((168 / 255 + 0.055) / 1.055) ** 2.4
    normalized = image[..., 0] / red
    rod = normalized[80:110].mean(axis=0)
    wire = normalized[184:200].mean(axis=0)
    errors = []
    for width, profile in [(72, rod), (4, wire)]:
        error = np.abs(profile - reference(width, radius))
        errors.append(round(float(error.max()), 4))
        require(abs(profile.sum() - width) < (0.55 if filtered else 0.35), (mode, width, "energy", profile.sum()))
        require(error.max() < (0.16 if filtered else 0.045), (mode, width, "profile", error.max()))
    # A narrow stationary rail occludes a cart and must not tint the wake.
    rail = image[272, 379:389]
    require(rail[:, 1].min() > 0.4 and rail[:, 0].max() < 0.035, (mode, "rail", rail))
    for x in (slice(362, 377), slice(391, 406)):
        require(normalized[272, x].min() > 0.88 and image[272, x, 1].max() < 0.035, (mode, "leak", image[272, x]))
    # Canvas drawing happens after exposure, even over a moving object.
    hud = image[272, 343:357, 2]
    require(hud[2:-2].min() > 0.54 and np.max(hud[[0, 1, -2, -1]]) < 0.01, (mode, "HUD", hud))
    if mode != "pan":
        if mode in ("quarter", "half", "full"):
            require(
                np.array_equal(decode(out / "f10.png"), decode(out.parent / "off" / "f10.png")),
                (mode, "cut changed static shading"),
            )
        cut = decode(out / "f10.png")[96, :, 0] / red
        require(
            abs(cut - reference(72, 0)).sum() < (2.5 if filtered else 0.35),
            (mode, "cut", abs(cut - reference(72, 0)).sum()),
        )
    print(f"{mode}: {angle} deg, energy {rod.sum():.2f} / {wire.sum():.2f}, peak error {errors}", flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--work", type=Path, required=True)
    p.add_argument("--reports", type=Path, required=True)
    p.add_argument("--jobs", "-j", type=int, default=4)
    args = p.parse_args()
    run(args.work.resolve(), args.reports.resolve(), args.jobs)
