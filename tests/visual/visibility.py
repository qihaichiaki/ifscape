"""Current-frame occlusion with near geometry, thin gaps, MSAA and a camera cut."""

import argparse
import random
from pathlib import Path
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.support.host import require
from toolchain.assets import Mesh, BinaryScene
from toolchain.assets.instances import compile_instances
from toolchain.paths import TOOLS
from toolchain.projects.project import Project, build, write_json
from toolchain.sessions.runner import execute

sys.path.insert(0, str(TOOLS / "python"))
import numpy as np
from PIL import Image

SCRIPT = """
return {
 update=function(c)
    if not c.held("V") then return end
    local f=c.frame
    local gap= f<4 and 0 or f<8 and .015 or f<12 and 1.7 or f<16 and 10 or 0
    for i,id in ipairs({"left","right"}) do
       local s=i*2-3
       c.set(id,{position={s*(6+gap),1,0},rotation={0,(f>=8 and f<16) and s*31 or 0,0}})
    end
    if f==16 then c.camera3D({eye={-.14,2,-.18},target={0,1.75,-9}}) end
    if f==20 then c.camera3D({eye={3,2,9},target={-3,1,0}}) end
    if f==24 then c.camera3D({eye={0,2,10},target={0,2,0},ortho=true,height=11}) end
 end
}
"""


def fixture(root, side=100):
    a = root / "assets"
    (a / "scripts").mkdir(parents=True, exist_ok=True)
    (a / "scripts/main.lua").write_text(SCRIPT, encoding="utf8")
    write_json(
        root / "game.json",
        dict(
            id="rampart",
            title="Rampart",
            width=961,
            height=541,
            script="assets/scripts/main.lua",
            scene="scenes/main.json",
        ),
    )
    shape = Mesh("spire")
    for i in range(6):
        shape.post(
            (0, i * 0.5, 0), (0, (i + 1) * 0.5, 0), 0.37 - i * 0.035, "fff0b9", 0.31 - i * 0.042, 14, phase=i * 0.35
        )
    (a / "tower.glb").write_bytes(BinaryScene(shape).bytes())
    rng = random.Random(907)
    entries = []
    for i in range(side * side):
        x = (i % side + 0.5 - side / 2) * 1.12
        z = -2 - (i // side) * 1.23
        y = rng.uniform(-1, 0.8)
        entries.append(
            dict(
                position=[x, y, z],
                scale=[1, rng.uniform(0.7, 2.5), 1],
                color=rng.choice(("#ff5544", "#ffd920", "#00eef0")),
            )
        )
    entries += [dict(position=[x, 0, 3.25], color="#63e8b3") for x in (-3.1, 2.2)]
    entries.append(dict(position=[0, 0, -4], color="#ffffff"))
    (a / "city.instances").write_bytes(compile_instances(entries))
    camera = dict(eye=[0, 2, 10], target=[0, 2, 0], fov=54, near=0.05, far=260)
    base = dict(shadows=False, fxaa=False, bloom=0, ambientOcclusion=0, fogStart=220, fogEnd=256, vignette=0)
    city = dict(id="city", mesh=dict(model="assets/tower.glb", instances="assets/city.instances", unlit=True))

    def door(name, x):
        return dict(
            id=name, position=[x, 1, 0], scale=[12, 12, 0.4], mesh=dict(model="@cube", color="#562148", unlit=True)
        )

    both = [city, door("left", -6), door("right", 6)]
    for name, things, env in [
        ("main", both, {}),
        ("multi", both, dict(samples=4, temporalAA=True)),
        (
            "dissolve",
            [city] + [dict(d, mesh=dict(d["mesh"], nearFade=13)) for d in both[1:]],
            dict(samples=2, renderScale=0.67),
        ),
        ("open", [city], {}),
    ]:
        for flag in (False, True):
            filename = name if flag else name + "-off"
            write_json(
                root / f"scenes/{filename}.json",
                dict(
                    name=filename,
                    camera3d=camera,
                    entities=things,
                    environment=dict(base, **env, occlusionCulling=flag),
                ),
            )
    return Project.load(str(root))


def exercise(project, binary, root, name):
    stamps = (3, 4, 8, 12, 16, 20, 24)
    steps = [dict(op="key", key="V", down=True)]
    last = 0
    for frame in stamps:
        steps += [
            dict(op="advance", frames=frame - last),
            dict(op="capture", gameOnly=True, name=f"f{frame}"),
            dict(op="snapshot", name=str(frame)),
        ]
        last = frame
    data = dict(windowsRenderer="d3d12", scene=f"scenes/{name}.json", renderHistory=3, steps=steps)
    report = execute(project, "windows", binary, data, root / name, render=True, timeout=240)
    write_json(root / name / "run.json", report)
    require(report["ok"] and not any(report["released"].values()), report["errors"])
    return {t: s["state"]["resources"]["gpu"]["stage"] for t, s in zip(stamps, report["snapshots"], strict=True)}


def run(work, reports, jobs):
    project = fixture(work / "game")
    binary = build(project, "windows", work / "windows", clean=False, no_build=False, quiet=True, jobs=jobs, dev=True)
    for name in ("main", "multi", "dissolve"):
        old = exercise(project, binary, reports, name + "-off")
        new = exercise(project, binary, reports, name)
        for t, stage in new.items():
            a = np.asarray(Image.open(reports / (name + "-off") / f"f{t}.png").convert("RGB"))
            b = np.asarray(Image.open(reports / name / f"f{t}.png").convert("RGB"))
            delta = np.abs(a.astype(int) - b)
            print(
                name,
                t,
                old[t]["visible"],
                stage["visible"],
                stage["occluded"],
                "error",
                np.count_nonzero(delta),
                delta.max(),
                flush=True,
            )
            require(old[t]["occluded"] == 0 and not old[t]["occlusion"]["active"], (name, t, "off"))
            require(stage["visible"] + stage["occluded"] == old[t]["visible"], (name, t, "visibility counters"))
            require(
                stage["triangles"] + stage["occludedTriangles"] == old[t]["triangles"], (name, t, "triangle counters")
            )
            require(np.array_equal(a, b), (name, t, "pixel mismatch", np.count_nonzero(delta), delta.max()))
            if name == "main" and t == 4:
                closed = np.asarray(Image.open(reports / name / "f3.png").convert("RGB"))
                columns = np.nonzero(np.any(closed != b, axis=(0, 2)))[0]
                require(columns.tolist() == [b.shape[1] // 2] and b[270, 480, 0] > 180, ("one-pixel opening", columns))
        if name != "dissolve":
            require(new[3]["placements"] == 2 and new[3]["occluded"] > 8000, (name, "closed"))
            require(new[4]["placements"] > 2, (name, "slit"))
            require(new[12]["placements"] > 6500, (name, "opened"))
            require(new[16]["placements"] > 5500, (name, "teleport"))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--work", type=Path, required=True)
    p.add_argument("--reports", type=Path, required=True)
    p.add_argument("--jobs", "-j", type=int, default=4)
    args = p.parse_args()
    run(args.work.resolve(), args.reports.resolve(), args.jobs)
