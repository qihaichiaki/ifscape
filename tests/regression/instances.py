"""Native static placements versus independently authored meshes, LOD shadows and cell retirement."""

from __future__ import annotations

import argparse
import math
from pathlib import Path
import random
import statistics
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tests.support.host import require
from toolchain.paths import TOOLS
from toolchain.assets.instances import compile_instances
from toolchain.projects.project import Project, build, write_json
from toolchain.projects.validate import validate
from toolchain.sessions.runner import execute

sys.path.insert(0, str(TOOLS / "python"))
from toolchain.assets import Mesh, BinaryScene
from PIL import Image
import numpy as np


SCRIPT = """
return {
  update=function(c)
    if c.entity("fade") then
      local z=4.5+math.min(c.frame,8)*.375
      if c.frame>8 then z=7.125-math.max(0,c.frame-40)*.039 end
      c.camera3D({eye={0,0,z},target={0,0,0}})
      return
    end
    if c.entity("route") then
      c.stream3D({{(c.frame>=3 and c.frame<6) and 100 or 0,0,0}})
      return
    end
    local k=c.frame*0.025
    local x=math.sin(k)*4
    c.camera3D({eye={x,7,19-k*2},target={-x,2,-8}})
    if c.entity("moving") then
      c.set("root",{position={2*x,0,.25},rotation={0,k*10,0}})
      if c.frame>=23 then c.environment({wind={.67,-.31}}) end
    end
  end
}
"""


def placements(side):
    rng = random.Random(30645)
    for i in range(side**2):
        x = (i % side - side * 0.5 + rng.uniform(0.08, 0.92)) * 3
        z = (i // side - side * 0.5 + rng.uniform(0.08, 0.92)) * 3
        x += math.copysign(3.3, x) + math.sin(z * 0.078) * 2.7
        y = math.sin(x * 0.13) * 0.67 + math.sin(z * 0.1) * 0.8 - 1.34 + abs(x) * 0.075
        h = rng.uniform(0.67, 1.37)
        yield dict(
            position=[x, y, z],
            scale=[h, h * rng.uniform(0.7, 1.4), h],
            rotation=[rng.uniform(-5, 5), rng.uniform(0, 360), rng.uniform(-5, 5)],
            color=rng.choice(["#fbdb79", "#fdac78", "#f9bb72", "#d09c99", "#ffdbad", "#fffefd"]),
        )


def fixture(root, side):
    assets = root / "assets"
    (assets / "scripts").mkdir(parents=True, exist_ok=True)
    (assets / "scripts/main.lua").write_text(SCRIPT, encoding="utf8")
    write_json(
        root / "game.json",
        dict(
            id="wood",
            title="Woodland",
            width=768,
            height=432,
            script="assets/scripts/main.lua",
            scene="scenes/field.json",
        ),
    )
    mesh = Mesh("fir")
    mesh.post((0, -1, 0), (0, 2.9, 0), 0.2, "766061", 0.11, 5)
    for i, color in enumerate(["538483", "669b8a", "8fbb96"]):
        mesh.post((0, 1 + i * 0.99, 0), (0, 3.1 + i * 1.08, 0), 1.19 - 0.19 * i, color, 0, 6, phase=i * 0.53)
    model = BinaryScene(mesh, materials={"clay": {"roughness": 0.78}})
    model.doc["nodes"][0]["translation"] = [0.13, 0.24, -0.05]
    (assets / "fir.glb").write_bytes(model.bytes())
    distant = Mesh("distant")
    distant.post((0, -0.35, 0), (0, 5, 0), 1.24, "73aa88", 0, 4)
    (assets / "far.glb").write_bytes(BinaryScene(distant).bytes())
    for tag, color in (("nearRed", "ff1010"), ("farBlue", "1010ff")):
        card = Mesh("panel")
        card.box((0, 0, 0), (5, 5, 0.1), color)
        (assets / f"{tag}.glb").write_bytes(BinaryScene(card).bytes())
    (assets / "one.instances").write_bytes(compile_instances([{}]))
    panel = dict(model="assets/nearRed.glb", lodModel="assets/farBlue.glb", lodDistance=7.5, fadeDistance=3, unlit=True)
    for samples in (1, 2, 4):
        write_json(
            root / f"scenes/fade{samples}.json",
            dict(
                name="fade",
                camera3d=dict(eye=[0, 0, 4.5], target=[0, 0, 0], ortho=True, height=3.7),
                entities=[
                    dict(id="fade", mesh=dict(panel, instances="assets/one.instances")),
                    dict(
                        id="background",
                        position=[0, 0, -0.15],
                        scale=[12, 8, 0.1],
                        mesh=dict(model="@cube", unlit=True, color="#00ff00"),
                    ),
                ],
                environment=dict(
                    ambientOcclusion=0,
                    shadows=False,
                    bloom=0,
                    vignette=0,
                    fxaa=False,
                    fogStart=30,
                    fogEnd=50,
                    samples=samples,
                    temporalAA=True,
                    temporalSharpness=0,
                ),
            ),
        )
    camera = dict(eye=[0, 7, 19], target=[0, 2, -8], fov=51, far=180)
    env = dict(
        sky="#517eb4",
        horizon="#fedab7",
        ambient="#a7bcd6",
        ground="#586381",
        sun="#ffdf99",
        direction=[0.56, 0.61, -0.37],
        intensity=4.1,
        shadows=False,
        fogStart=10,
        fogEnd=97,
        mistDensity=0.009,
        mistHalfHeight=7,
        mistColor="#e59374",
        ambientOcclusion=0,
        bloom=0.035,
        fxaa=False,
    )
    tree = dict(model="assets/fir.glb")
    floor = dict(id="ground", scale=[900, 0.1, 900], position=[0, -0.5, 0], mesh=dict(model="@cube", color="#8d7154"))
    for moving in (False, True):
        rows = list(placements(24 if moving else side))
        suffix = "move" if moving else ""
        settings = tree.copy()
        light = env.copy()
        root_node = dict(id="root")
        if moving:
            # A nonuniform mirrored parent, independent LOD per tree and a short final cluster.
            rows = rows[:-15]
            root_node.update(scale=[-1.09, 1, 0.83])
            settings.update(
                lodModel="assets/far.glb",
                lodDistance=22,
                cullDistance=43,
                fadeDistance=8,
                materials={"*": dict(sway=0.21)},
            )
            light.update(
                wind=[0, 0],
                shadows=True,
                shadowSize=38,
                shadowCascades=2,
                horizonOcclusion=True,
                temporalAA=True,
                ambientOcclusion=0.7,
                samples=4,
            )
        filename = f"fir{suffix}.instances"
        (assets / filename).write_bytes(compile_instances(rows, 16 if moving else 64))
        for grouped in (False, True):
            entities = [root_node, floor]
            if moving:
                entities.append(dict(id="moving"))
            # Adjacent regular meshes share the same geometry in the sorted queue.
            for label, x in (("apple", -3), ("zinc", 5)):
                entities.append(dict(id=label, position=[x, 0, 10], mesh=tree))
            if grouped:
                entities.append(dict(id="pines", parent="root", mesh=dict(settings, instances=f"assets/{filename}")))
            else:
                for i, row in enumerate(rows):
                    entities.append(
                        dict(
                            id=f"t{i:08}",
                            parent="root",
                            mesh=dict(settings, color=row["color"]),
                            **{k: v for k, v in row.items() if k != "color"},
                        )
                    )
            key = ("field" if grouped else "raw") + suffix
            write_json(
                root / f"scenes/{key}.json", dict(name=key, camera3d=camera, environment=light, entities=entities)
            )
    write_json(
        root / "scenes/lot.json",
        dict(name="lot", entities=[dict(id="pines", mesh=dict(tree, instances="assets/fir.instances"))]),
    )
    write_json(
        root / "scenes/road.json",
        dict(
            name="road",
            camera3d=camera,
            environment=env,
            entities=[dict(id="route"), floor, dict(id="marker", position=[0, 0, -3], mesh=tree)],
            partition=dict(
                loadDistance=3, keepDistance=6, prepareDistance=9, cells=[dict(id="lot", scene="scenes/lot.json")]
            ),
        ),
    )
    return Project.load(str(root))


def run(work, reports, jobs, side, backend="d3d12"):
    project = fixture(work / "project", side)
    check = validate(project)
    require(check["ok"], check["issues"][:3])
    binary = build(project, "windows", work / "windows", clean=False, no_build=False, quiet=True, jobs=jobs)
    summary = {}

    def visit(key, steps, history=0):
        folder = reports / f"{backend}-{key}"
        plan = dict(scene=f"scenes/{key}.json", windowsRenderer=backend, steps=steps)
        if history:
            plan["renderHistory"] = history
        result = execute(project, "windows", binary, plan, folder, render=True, timeout=240)
        require(result["ok"] and not any(result["released"].values()), result.get("errors"))
        gpu = result["final"]["resources"]["gpu"]
        evidence = dict(stage=gpu["stage"], device=gpu["device"], captures=result["captures"])
        if "frameProfile" in result:
            rows = result["frameProfile"]["rows"]
            evidence.update(profile=result["frameProfile"])
            summary[key] = dict(
                frameMs=statistics.median(row["elapsedMs"] for row in rows),
                updateMs=statistics.median(row["updateMs"] for row in rows),
                gatherMs=statistics.median(row["phases"]["gather"][0] for row in rows),
                opaqueMs=statistics.median(row["phases"]["opaque"][1] for row in rows),
                **(
                    gpu["stage"].get("placements", {})
                    if backend == "gl43"
                    else {k: gpu["stage"][k] for k in ("placements", "visibleDraws", "placementStreams")}
                ),
            )
        write_json(folder / "run.json", evidence)
        return result

    def compare(backend, suffix, frame):
        def image(key):
            with Image.open(reports / f"{backend}-{key}{suffix}" / f"{frame}.png") as im:
                return np.asarray(im.convert("RGB"), dtype="f")

        control = image("raw")
        require(np.std(control) > 15, "empty control")
        error = np.abs(control - image("field"))
        metrics = dict(mean=float(error.mean()), peak=int(error.max()), bad=int((error.max(-1) > 4).sum()))
        summary[f"{backend}-{suffix or 'static'}-{frame}"] = metrics
        require(metrics["mean"] < (0.012 if suffix else 0.002), (backend, frame, metrics))
        require(metrics["bad"] < (240 if suffix else 40), (backend, frame, metrics))

    def capture(frame):
        return dict(op="capture", name=f"f{frame}", gameOnly=True)

    bench = [dict(op="benchmark", frames=42, warmup=6, profile=True, render=True), capture(48)]
    visit("raw", bench)
    grouped = visit("field", bench)
    require(len(grouped["final"]["entities"]) == 5, "placements expanded into simulation entities")
    if backend == "gl43":
        require(summary["field"]["gpuBytes"] == side * side * 64, summary)
        require(0 < summary["field"]["draws"] <= summary["field"]["clusters"], summary)
    else:
        require(summary["field"]["placementStreams"] == 1 and 0 < summary["field"]["placements"] <= side**2, summary)
        require(0 < summary["field"]["visibleDraws"] < summary["raw"]["visibleDraws"], summary)
    compare(backend, "", "f48")
    frames = (0, 4, 14, 22, 23, 25, 36)
    steps = []
    last = 0
    for frame in frames:
        if frame > last:
            steps.append(dict(op="advance", frames=frame - last))
        steps.append(capture(frame))
        last = frame
    visit("rawmove", steps, 8)
    motion = visit("fieldmove", steps, 8)
    stage = motion["final"]["resources"]["gpu"]["stage"]
    if backend == "gl43":
        require(stage["shadowDraws"] > 0 and stage["reducedDetails"] > 0, stage)
    else:
        trace = stage["dxr"]
        require(stage["placementStreams"] and trace["deformedWindInstances"] > 0, stage)
        require(trace["deformedVertices"] <= 524288 and trace["deformedMeshes"] < 64, trace)
        require(trace["deformedWindInstances"] + trace["rigidWindInstances"] == stage["placementCandidates"], trace)
    if stage["temporal"]["supported"]:
        require(stage["temporal"]["moving"] > 0, stage["temporal"])
    for frame in frames:
        compare(backend, "move", f"f{frame}")
    steps = []
    for frame in (2, 4, 6):
        steps.extend([dict(op="advance", frames=2), capture(frame), dict(op="snapshot", name=f"s{frame}")])
    road = visit("road", steps)
    before, away, after = (snap["state"]["resources"] for snap in road["snapshots"])
    resident = "placements" if backend == "gl43" else "placementStreams"
    require(before["gpu"]["stage"][resident] and not away["gpu"]["stage"].get(resident), "retained buffer")
    require("assets/fir.instances" not in away["files"], "retained CPU placements")
    require(before["gpu"]["stage"]["placements"] == after["gpu"]["stage"]["placements"], "placement reentry")
    shots = [item["sha256"] for item in road["captures"]]
    require(shots[0] == shots[-1] != shots[1], "incorrect cell visual lifetime")
    steps = [capture(0)]
    for frame in range(1, 9):
        steps.extend([dict(op="advance", frames=1), capture(frame)])
    for samples in (1, 2, 4):
        tag = f"fade{samples}"
        fade = visit(tag, steps)["final"]["resources"]["gpu"]
        variation = []
        red = []
        for frame in range(9):
            with Image.open(reports / f"{backend}-{tag}" / f"f{frame}.png") as im:
                section = np.asarray(im.convert("RGB"), dtype="f")[152:280, 320:448]
            require(section[:, :, 1].max() < 110, "crack between LODs")
            variation.append(round(float(section[:, :, 0].std()), 3))
            red.append(round(float(section[:, :, 0].mean()), 3))
        summary[tag] = dict(red=red, variation=variation)
        require(all(a > b for a, b in zip(red, red[1:])), red)
        require(fade["stage"]["samples"] == samples, "coverage mismatch")
        if samples > 1:
            require(
                max(variation[i] for i in range(8 // samples, 8, 8 // samples)) < 2,
                "whole-pixel pattern remains at exact MSAA ratios",
            )
            require(
                max(variation) < max(summary["fade1"]["variation"]) * (0.8 if samples == 2 else 0.6),
                "no subpixel fade improvement",
            )
        print(tag, summary[tag], flush=True)
    # Hold 1/8 coverage (half of one MSAA tap) before a slow dolly.
    steps = [dict(op="advance", frames=23)]
    for frame in range(24, 65):
        steps.extend([dict(op="advance", frames=1), capture(frame)])
    visit("fade4", steps, history=23)
    regions = []
    for frame in range(24, 65):
        with Image.open(reports / f"{backend}-fade4" / f"f{frame}.png") as im:
            regions.append(np.asarray(im.crop((320, 152, 448, 280)), dtype="f")[:, :, 0])
    hold, dolly = np.asarray(regions[:17]), np.asarray(regions[17:])
    stats = dict(
        still=float(hold.std((1, 2)).mean()),
        flicker=float(np.abs(np.diff(hold, axis=0)).mean()),
        moving=float(dolly.std((1, 2)).mean()),
        change=float(dolly[-1].mean() - dolly[0].mean()),
    )
    require(stats["still"] < 2 and stats["flicker"] < 0.6, stats)
    require(stats["moving"] < 6 and stats["change"] > 35, stats)
    summary["fractional"] = stats
    print(summary, flush=True)
    write_json(reports / "summary.json", summary)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--reports", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--side", type=int, default=64)
    parser.add_argument("--renderer", choices=("d3d12", "gl43"), default="d3d12")
    args = parser.parse_args()
    if not 16 <= args.side <= 256:
        parser.error("--side expects 16..256")
    run(args.work.absolute(), args.reports.absolute(), args.jobs, args.side, args.renderer)
