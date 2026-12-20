"""Check HDR radiance, face order and ambient-only material response on both hosts."""
import argparse
import json
from pathlib import Path
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.support.cli import cli
from toolchain.assets.iblfile import HEADER, LUT
from toolchain.paths import TOOLS
from toolchain.projects.project import write_json

sys.path.insert(0, str(TOOLS / "python"))
import numpy as np
from PIL import Image


def studio(project):
    write_json(project / "game.json", dict(id="opal", title="Opal", width=960, height=540,
               scene="scenes/booth.json", script="assets/scripts/main.lua"))
    entry = project / "assets/scripts/main.lua"
    entry.parent.mkdir(parents=True)
    entry.write_text("""
return {
    update = function(c, dt)
        if c.probe3D("booth") then
            local item = c.probe3D("booth", {intensity=0.85})
            c.state.intensity = item.intensity
        end
    end
}
""", encoding="utf-8")
    environment = dict(intensity=0, shadows=False, bloom=.7, vignette=.65, exposure=2, samples=4)
    lights = [dict(id="booth", position=[1,2,3], rotation=[0,60,0])]
    for i, color in enumerate(("ff0000","00ff00","0000ff","ffff00","00ffff","ff00ff")):
        axis = i//2
        p, s = [0,0,0], [3,3,3]
        p[axis] = 3 if i%2==0 else -3
        s[axis] = .2
        lights.append(dict(id=f"screen{i}", parent="booth", position=p, scale=s,
                           mesh=dict(model="@cube", unlit=True, color="#"+color, emissive=i+2)))
    lights.append(dict(id="blocker", parent="booth", position=[0,0,1], mesh=dict(model="@cube",unlit=True)))
    write_json(project/"scenes/booth.json", dict(name="booth", environment=environment, entities=lights))


def chart(project):
    env = dict(intensity=0, shadows=False, ambientOcclusion=0, bloom=.04, samples=4,
               ibl="assets/studio.ibl", iblBackground=.08, iblIntensity=.34)
    entities = [dict(id="booth", position=[-2.8,0,0], rotation=[0,145,0],
                     probe=dict(map=env["ibl"], size=[7,8,10], fade=2)),
                dict(id="right", position=[2.3,0,0], rotation=[0,-40,0],
                     probe=dict(map=env["ibl"], size=[5.5,7,9], fade=1.3))]
    for row, (color, metal) in enumerate((("#d9dddd",1),("#e79d48",1),("#4aa1a8",0))):
        for i, rough in enumerate((.075,.15,.24,.36,.53,.73,.98)):
            entities.append(dict(id=f"s{row}_{i}", position=[(i-3)*1.65, 1.6*(1-row), 0], scale=[1.42]*3,
                                 mesh=dict(model="@sphere", color=color, metallic=metal, roughness=rough)))
    camera = dict(eye=[0,0,15.4], target=[0,0,0], fov=26)
    write_json(project/"scenes/chart.json", dict(name="chart", camera3d=camera, environment=env, entities=entities))


def run(work, reports, jobs, renderer=None):
    project = work / "opal"
    studio(project)
    override = ["--renderer", renderer] if renderer else ["--renderer", "gl43"]
    baked = cli(
        "bake",
        project,
        "--anchor",
        "booth",
        "--frames",
        10,
        "--exclude",
        "blocker",
        "--size",
        64,
        "--out",
        "studio.ibl",
        "--preview",
        reports / "booth.png",
        "-j",
        jobs,
        *override,
    )
    assert baked["capture"]["frame"] == 10 and baked["capture"]["origin"] == [1,2,3], baked
    faces = np.fromfile(baked["file"], dtype="<f2", count=6*64*64*4,
                        offset=HEADER.size+LUT*LUT*4).reshape(6,64,64,4)
    centres = faces[:,32,32,:3]
    # 1 unit unlit plus a different HDR emissive term in each direction.
    np.testing.assert_allclose(centres, [[3,0,0],[0,4,0],[0,0,5],[6,6,0],[0,7,7],[8,0,8]], atol=.01)
    chart(project)
    evidence = {"capture":baked, "faces":centres.tolist()}
    images = []
    for host in ("windows",) if renderer else ("windows", "web"):
        path = reports/(host+".png")
        report = reports/(host+".json")
        cli(
            "screenshot",
            project,
            "--scene",
            "chart",
            "--frames",
            3,
            "--platform",
            host,
            "--out",
            path,
            "--report",
            report,
            "-j",
            jobs,
            *(override if host == "windows" else []),
        )
        data = json.loads(report.read_text(encoding="utf-8"))
        assert abs(data["final"]["state"]["intensity"]-.85) < .001
        stats = data["final"]["resources"]["gpu"]["stage"]
        if renderer == "d3d12":
            assert stats["probes"] == 1 and stats["probeVolumes"] == 2 and baked["capture"]["renderer"] == "d3d12"
        else:
            assert stats["probeCount"] == 1 and stats["probeVolumes"] == 2
        assert data["released"]["gpuObjects"] == 0 and not data["errors"]
        image = np.asarray(Image.open(path).convert("RGB"), dtype=float)
        assert image.std()>25 and np.std(image[100:170,60:130])>32
        images.append(image)
        evidence[host] = stats
    if len(images) == 2:
        delta = np.abs(images[0] - images[1])
        evidence["mae"] = float(delta.mean())
        assert delta.mean() < 1.5 and (delta.max(axis=2) > 24).mean() < 0.02
    write_json(reports/"lighting.json", dict(ok=True, **evidence))
    print(json.dumps(evidence))


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--reports", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--renderer", choices=["gl43", "d3d12"], help="exercise one Windows renderer")
    args = parser.parse_args()
    run(args.work.resolve(), args.reports.resolve(), args.jobs, args.renderer)
