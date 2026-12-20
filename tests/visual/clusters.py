"""Static GLB hierarchy, silhouette, directional shadow error and GPU counters."""

import argparse
import json
from pathlib import Path
import struct
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.support.host import require
from toolchain.assets import Mesh, BinaryScene, clusters, preflight
from toolchain.assets.mesh import Part
from toolchain.paths import TOOLS
from toolchain.projects.project import Project, Problem, build, write_json
from toolchain.sessions.runner import execute

sys.path.insert(0, str(TOOLS / "python"))
import numpy as np
from PIL import Image, ImageFilter

SCRIPT = """
return {
 update=function(c)
   local poses={{0,5,10},{3.4,1.4,3},{0,9,20},{0,40,80},{0,128,320}}
   local i=math.ceil(c.frame/5)
   if i<=5 then c.camera3D({eye=poses[math.max(1,i)]})
   else c.camera3D({eye={0,4,11},ortho=true,height=7}) end
 end
}
"""


def ring():
    # A closed surface with continuous normals, no open edges or UV seams.
    n, m = 768, 192
    u, v = np.meshgrid(np.arange(n) * (2 * np.pi / n), np.arange(m) * (2 * np.pi / m))
    r = 1 + 0.22 * np.sin(u * 12 + v * 3) + 0.08 * np.sin(55 * u + v * 8) + 0.024 * np.cos(u * 124 + 23 * v)
    a = 3.1 + np.cos(v) * r
    p = np.stack((a * np.cos(u), np.sin(v) * r, a * np.sin(u)), axis=2)

    def tangent(k):
        return np.roll(p, -1, k) - np.roll(p, 1, k)

    normal = np.cross(tangent(0), tangent(1))
    normal /= np.linalg.norm(normal, axis=-1, keepdims=True)
    a = np.arange(n * m, dtype="<u4").reshape(m, n)
    b = np.roll(a, -1, 0)
    c = np.roll(a, -1, 1)
    d = np.roll(c, -1, 0)
    mesh = Mesh("Volute")
    mesh.parts["brass"] = Part(
        position=p.reshape(-1, 3),
        normal=normal.reshape(-1, 3),
        indices=np.stack((a, b, c, c, b, d), axis=-1).ravel(),
        color=np.full((n * m, 4), [214, 110, 22, 255], dtype="u1"),
    )
    return BinaryScene(mesh, materials={"brass": {"roughness": 0.33, "metallic": 0.65}}).bytes()


def cook(src, out):
    original = ring()
    src.write_bytes(original)
    args = argparse.Namespace(source=src, out=out, min_triangles=1024, replace=None)
    result = clusters.dispatch(args)
    require(src.read_bytes() == original and result["triangles"] == 294912, result)
    require(result["primitives"][0]["levels"] > 4, result)
    data = bytearray(out.read_bytes())
    size = struct.unpack_from("<I", data, 12)[0]
    doc = json.loads(data[20 : 20 + size])
    slot = doc["meshes"][0]["primitives"][0]["extras"]["ifscapeClusters"]
    start = 28 + size + doc["bufferViews"][slot]["byteOffset"]
    data[start : start + 4] = b"oops"
    bad = src.with_name("broken.glb")
    bad.write_bytes(data)
    try:
        preflight.inspect(bad)
    except Problem as exc:
        require("Cluster data" in str(exc), str(exc))
    else:
        raise AssertionError("Bad cluster signature accepted")
    return result["clusters"]


def fixture(root):
    a = root / "assets"
    (a / "scripts").mkdir(parents=True)
    (a / "scripts/main.lua").write_text(SCRIPT, encoding="utf8")
    write_json(
        root / "game.json",
        dict(
            id="volute",
            title="Volute",
            width=1280,
            height=720,
            script="assets/scripts/main.lua",
            scene="scenes/gold.json",
        ),
    )
    count = cook(a / "source.glb", a / "cooked.glb")
    camera = dict(eye=[0, 5, 10], target=[0, 0, 0], near=0.03, far=800, fov=56)
    for mode in ("mask", "gold", "polish"):
        mask = mode == "mask"
        env = dict(
            ambient="#adbfdf",
            sky="#243154",
            horizon="#151831",
            ground="#673d46",
            sun="#fff2d5",
            intensity=3.4,
            direction=[-0.7, 0.69, 0.32],
            shadowSoftness=0,
            shadows=not mask,
            bloom=0,
            fxaa=False,
            vignette=0,
            ambientOcclusion=0,
            samples=1,
            fogStart=700,
            fogEnd=800,
        )
        if mask:
            env.update(sky="#000000", horizon="#000000", ground="#000000", intensity=0)
        if mode == "polish":
            env.update(
                samples=4,
                horizonOcclusion=True,
                ambientOcclusion=0.75,
                reflections=1,
                reflectionRoughness=0.65,
                reflectionDistance=20,
            )
        for suffix in ("", "-off", "-raw"):
            if suffix == "-raw" and not mask:
                continue
            name = mode + suffix
            source = "assets/source.glb" if suffix == "-raw" else "assets/cooked.glb"
            entity = dict(id="volute", mesh=dict(model=source, unlit=mask))
            if mode == "polish":
                entity["scale"] = [1.25, 0.47, 0.9]
            settings = env if suffix != "-off" else dict(env, clusterPixels=0)
            write_json(
                root / f"scenes/{name}.json", dict(name=name, camera3d=camera, environment=settings, entities=[entity])
            )
    return Project.load(str(root)), count


def exercise(project, binary, reports, name, stamps):
    steps = []
    last = 0
    for frame in stamps:
        steps.extend(
            [
                dict(op="advance", frames=frame - last),
                dict(op="capture", gameOnly=True, name=f"f{frame}"),
                dict(op="snapshot", name=str(frame)),
            ]
        )
        last = frame
    data = dict(windowsRenderer="d3d12", scene=f"scenes/{name}.json", renderHistory=3, steps=steps)
    report = execute(project, "windows", binary, data, reports / name, render=True, timeout=240)
    write_json(reports / name / "run.json", report)
    require(report["ok"] and not any(report["released"].values()), report["errors"])
    return {t: s["state"]["resources"]["gpu"]["stage"] for t, s in zip(stamps, report["snapshots"], strict=True)}


def run(work, reports, jobs):
    project, count = fixture(reports / "game")
    binary = build(project, "windows", work / "windows", clean=False, no_build=False, quiet=True, jobs=jobs, dev=True)

    def read(name, t):
        return np.asarray(Image.open(reports / name / f"f{t}.png").convert("RGB"), dtype=np.int16)

    stamps = (5, 10, 15, 20, 25, 30)
    exercise(project, binary, reports, "mask-raw", stamps)
    for mode in ("mask", "gold", "polish"):
        times = stamps if mode != "polish" else (5, 15)
        full = exercise(project, binary, reports, mode + "-off", times)
        live = exercise(project, binary, reports, mode, times)
        for t, stage in live.items():
            a, b = read(mode + "-off", t), read(mode, t)
            delta = np.abs(a - b)
            print(
                mode,
                t,
                stage["clusterDraws"],
                stage["triangles"],
                delta.mean(),
                np.count_nonzero(delta.max(axis=-1) > 24),
                flush=True,
            )
            require(full[t]["triangles"] == 294912 and not full[t]["clusterDraws"], (mode, t, "reference"))
            require(
                stage["clusterCandidates"] == count and 0 < stage["clusterDraws"] <= stage["clusterCapacity"] < count,
                (mode, t, "cluster command bound"),
            )
            require(0 < stage["triangles"] == stage["clusterTriangles"] <= 294912, (mode, t, "triangle counters"))
            if t == 25:
                require(stage["triangles"] < 4000, (mode, t, "distant geometry"))
            if mode == "mask":
                require(np.array_equal(a, read("mask-raw", t)), (mode, t, "changed source"))
                old, new = a[:, :, 0] > 70, b[:, :, 0] > 70

                # Compare in pixels at both edges, not as a fraction of the
                # area. The most distant silhouette covers just 121 pixels.
                def interior(mask):
                    return np.asarray(Image.fromarray(mask.astype("u1")).filter(ImageFilter.MinFilter(3))) > 0

                inside = interior(old)
                require(not (inside & ~new).any(), (mode, t, "interior crack"))
                require(not (interior(new) & ~old).any(), (mode, t, "exterior spike"))
                require((old ^ new).sum() < 0.2 * (old & ~inside).sum(), (mode, t, "silhouette drift"))
            else:
                require(delta.mean() < (0.65 if mode == "gold" else 1.05), (mode, t, "lighting drift"))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--work", type=Path, required=True)
    p.add_argument("--reports", type=Path, required=True)
    p.add_argument("--jobs", "-j", type=int, default=4)
    args = p.parse_args()
    run(args.work.resolve(), args.reports.resolve(), args.jobs)
