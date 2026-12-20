"""Native diffuse fields illuminate moving surfaces without bleeding through a thin partition."""

import argparse
from pathlib import Path
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tests.support.cli import cli
from tests.support.host import require
from toolchain.assets.irradiance import HEADER, SH, STRIDE, inspect_field
from toolchain.paths import TOOLS
from toolchain.projects.project import Project, build, write_json
from toolchain.sessions.runner import execute

sys.path.insert(0, str(TOOLS / "python"))
import numpy as np
from PIL import Image

SCRIPT = """
return {
  update=function(c)
    if c.frame==1 then c.environment({irradiance="assets/one.irradiance"}) end
    if c.frame==2 then c.environment({irradiance="assets/two.irradiance"}) end
    if c.frame==3 then c.environment({irradiance="assets/open.irradiance"}) end
    if c.frame==4 then c.environment({irradiance="assets/two.irradiance",irradianceBlend=0}) end
    if c.frame==5 then c.environment({irradianceBlend=1,irradianceIntensity=.25}) end
    if c.frame==6 then
        c.environment({irradianceIntensity=1})
        c.set("marble",{position={1.45,1.4,0}})
    end
    if c.frame==7 then c.environment({samples=4,temporalAA=true,horizonOcclusion=true}) end
    if c.frame==24 then
        c.environment({samples=1,temporalAA=false,horizonOcclusion=false})
        c.camera3D({eye={0,1.4,9},target={0,1.4,0},height=2.7})
    end
    if c.frame==25 then c.camera3D({eye={0,8,0},up={0,0,-1}}) end
    if c.frame==26 then c.camera3D({eye={0,7,8},up={0,1,0},height=6.6}) end
    if c.frame==27 then c.environment({ambient="#bababf",ground="#717f8d"}) end
    if c.frame==28 then c.environment({irradianceBlend=0}) end
  end
}
"""


def rooms(root):
    entry = root / "assets/scripts/main.lua"
    entry.parent.mkdir(parents=True, exist_ok=True)
    entry.write_text(SCRIPT, encoding="utf-8")
    write_json(
        root / "game.json",
        dict(
            id="bounce",
            title="Bounce",
            width=768,
            height=336,
            scene="scenes/pair.json",
            script="assets/scripts/main.lua",
        ),
    )
    env = dict(
        intensity=0,
        shadows=False,
        ambientOcclusion=0,
        fxaa=False,
        bloom=0,
        samples=1,
        vignette=0,
        ambient="#000000",
        ground="#000000",
        sky="#000000",
        horizon="#000000",
        fogStart=50,
        fogEnd=100,
    )
    camera = dict(eye=[0, 1.4, 2.67], target=[0, 1.4, 0], ortho=True, height=2.8, near=0.01, far=40)

    def box(name, pos, scale, color="#dedede", **kw):
        return dict(id=name, position=pos, scale=scale, mesh=dict(model="@cube", color=color, **kw))

    items = [
        box("floor", [0, -0.1, 0], [7, 0.2, 6]),
        box("ceiling", [0, 2.9, 0], [7, 0.2, 6]),
        box("partition", [0, 1.4, 0], [0.04, 2.8, 5.6]),
        box("back", [0, 1.4, -2.9], [7, 2.8, 0.2]),
        box("door", [0, 1.4, 2.9], [7, 2.8, 0.2]),
        box("red", [-3.3, 1.4, 0], [0.2, 2.8, 5.6], "#ff0000", unlit=True, emissive=3),
        box("blue", [3.3, 1.4, 0], [0.2, 2.8, 5.6], "#0000ff", unlit=True, emissive=3),
        dict(
            id="marble",
            position=[-1.45, 1.4, 0],
            scale=[1.85] * 3,
            mesh=dict(model="@sphere", color="#eeeeee", roughness=0.95),
        ),
    ]
    write_json(root / "scenes/pair.json", dict(name="pair", camera3d=camera, environment=env, entities=items))
    return Project.load(str(root))


def render(project, work, reports, jobs, renderer):
    # Control group with identical diffuse coefficients and no visibility test.
    assets = project.path / "assets"
    data = bytearray((assets / "two.irradiance").read_bytes())
    for i in range(HEADER.size, len(data), STRIDE):
        data[i + SH.size : i + STRIDE] = b"\xff" * (STRIDE - SH.size)
    (assets / "open.irradiance").write_bytes(data)
    binary = build(project, "windows", work / "build", clean=False, no_build=False, quiet=True, jobs=jobs)

    def run(name, renderer, frames):
        steps = []
        tick = 0
        for f in frames:
            if f > tick:
                steps.append(dict(op="advance", frames=f - tick))
            steps.extend((dict(op="capture", name=f"f{f}", gameOnly=True), dict(op="snapshot", name=str(f))))
            tick = f
        report = execute(
            project,
            "windows",
            binary,
            dict(steps=steps, windowsRenderer=renderer, renderHistory=16),
            reports / name,
            render=True,
            timeout=120,
        )
        write_json(reports / name / "run.json", report)
        require(report["ok"] and not any(report["released"].values()), report.get("errors"))
        return {s["frame"]: s["state"]["resources"]["gpu"]["stage"]["irradiance"] for s in report["snapshots"]}

    def image(f, name="native"):
        with Image.open(reports / name / f"f{f}.png") as im:
            return np.asarray(im.convert("RGB"), dtype=np.int16)

    stages = run("native", renderer, [0, 1, 2, 3, 4, 5, 6, 23, 24, 25, 26, 27, 28])
    require(not np.any(image(0)), "room should have no direct illumination")
    require(np.array_equal(image(0), image(4)), "blend zero still changes indirect light")
    require(
        stages[2]["samples"] == 168 and stages[2]["enabled"] and stages[2]["gpuBytes"] == 2 * 168 * STRIDE, stages[2]
    )
    require(not stages[4]["enabled"] and stages[4]["requested"], stages[4])
    left, right = slice(350, 380), slice(388, 418)

    def leak(f):
        a = image(f)[25:-25]
        return float((a[:, left, 2] - a[:, left, 1]).mean() + (a[:, right, 0] - a[:, right, 1]).mean()) * 0.5

    blocked, unblocked = leak(2), leak(3)
    require(unblocked > 60 and blocked < 0.18 * unblocked, (blocked, unblocked))
    # Normals and position both matter. The white sphere moves between rooms.
    red = image(1)[168, 118:302, 0]
    blue = image(6)[168, 466:650, 2]
    require(red[0] - red[-1] > 120 and blue[-1] - blue[0] > 25, (red[0], red[-1], blue[0], blue[-1]))
    require(
        image(2)[168, 210, 0] > image(1)[168, 210, 0] + 25 and image(2)[168, 210, 0] > image(5)[168, 210, 0] + 45,
        "second diffuse pass or intensity response missing",
    )
    require(np.abs(image(6) - image(23)).mean() < 1 and stages[23]["enabled"], "temporal combination")
    for f in (24, 25, 26):
        exterior = image(f)
        require(exterior.max() <= 2, (f, exterior.max(), exterior.mean(), "inside light leaked through exterior"))
    require(image(27).mean() > 15 and np.array_equal(image(27), image(28)), "exterior lost its local environment")
    return {"leak": blocked, "unoccluded": unblocked, "runtime": stages[2], "renderer": renderer}


def white_furnace(project, work, reports, jobs, renderer):
    # Unit unlit white plus one unit of emission. Neither the sun, bloom,
    # screen exposure, nor repeated bounces should change the result.
    panels = []
    for i in range(6):
        p, size = [0, 0, 0], [4, 4, 4]
        p[i // 2] = 1.5 if i % 2 else -1.5
        size[i // 2] = 0.1
        panels.append(
            dict(
                id=f"wall{i}", position=p, scale=size, mesh=dict(model="@cube", color="#ffffff", unlit=True, emissive=1)
            )
        )
    write_json(
        project.path / "scenes/white.json",
        dict(
            name="white", entities=panels, environment=dict(bloom=0.9, exposure=3, intensity=2, samples=4, shadows=True)
        ),
    )
    command = (
        "bake",
        project.path,
        "--renderer",
        renderer,
        "--scene",
        "white",
        "--at",
        0,
        0,
        0,
        "--size",
        32,
        "--build-dir",
        work / "build",
        "-j",
        jobs,
    )
    field = cli(
        *command, "--grid", 1, 1, 1, "--spacing", 2, 2, 2, "--exposure", -1, "--bounces", 3, "--out", "white.irradiance"
    )
    raw = Path(field["file"]).read_bytes()
    coeff = np.array(SH.unpack_from(raw, HEADER.size))
    np.testing.assert_allclose(coeff[:3], 1, atol=0.0001)
    np.testing.assert_allclose(coeff[3:], 0, atol=0.0001)
    single = cli(*command, "--out", "white.ibl", "--samples", 16, "--preview", reports / "white.png")
    require(single["capture"]["size"] == 64, single)
    return field["capture"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--reports", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--renderer", choices=["d3d12", "gl43"], default="gl43")
    args = parser.parse_args()
    work, reports = args.work.absolute(), args.reports.absolute()
    project = rooms(work / "rooms")
    evidence = {}
    for name, passes in (("one", 1), ("two", 2)):
        path = project.path / "assets" / (name + ".irradiance")
        record = cli(
            "bake",
            project.path,
            "--renderer",
            args.renderer,
            "--grid",
            8,
            3,
            7,
            "--at",
            -2.8,
            0.5,
            -2.4,
            "--spacing",
            0.8,
            0.9,
            0.8,
            "--exclude",
            "marble",
            "--bounces",
            passes,
            "--out",
            path,
            "--preview",
            reports / (name + ".png"),
            "--build-dir",
            work / "build",
            "-j",
            args.jobs,
        )
        check = inspect_field(path, detail=True)
        require(
            check["points"] == 168
            and check["bytes"] == 48 + 168 * 1168
            and (
                record["capture"]["rays"] == 1008 * 256 * passes
                if args.renderer == "d3d12"
                else record["capture"]["faces"] == 1008 * passes
            ),
            record,
        )
        # Test face orientation, reach and exclusion at the probe nearest the white sphere.
        sample = check["samples"][3 * 24 + 8 + 2]
        require(sample["near"] > 1.17 and sample["rgb"][0] > 0.15 and sample["rgb"][2] < 0.01, sample)
        evidence[name] = record["capture"]
    evidence.update(render(project, work, reports, args.jobs, args.renderer))
    evidence["white"] = white_furnace(project, work, reports, args.jobs, args.renderer)
    if args.renderer == "d3d12":
        from tests.visual.live_field import verify_live

        evidence["dynamic"] = verify_live(project, work, reports, args.jobs)
    write_json(reports / "irradiance.json", evidence)
    print(evidence)


if __name__ == "__main__":
    main()
