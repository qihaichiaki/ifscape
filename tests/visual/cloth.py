"""Compare the cloth solver, camera silhouette and DXR shadow in world units."""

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
from toolchain.assets import Mesh, BinaryScene
import numpy as np
from PIL import Image

W, H, NX, NY = 1024, 576, 18, 24
SCRIPT = """
return {
  update=function(c)
    local f=c.frame
    if f==1 or f==61 or f==121 or f==124 or f==140 then
      local s=c.cloth3D("banner")
      local data={}
      for i=0,s.points-1 do
        local p=c.cloth3D("banner",i)
        data[i+1]={p.rest,p.position,p.fixed}
      end
      c.state.nodes=data
    end
    if f<=120 then
      c.set("banner",{position={.95+.14*math.sin(f*.075),0,0}})
    end
    if f==120 then c.freeze(true) end
    if f==124 then c.freeze(false) end
    if f==139 then c.set("banner",{position={-3,0,0}}) end
  end
}
"""


def panel(nx, ny):
    fabric = Mesh("fold")
    for j in range(ny):
        for i in range(nx):
            ring = min(i, nx - i - 1, j, ny - j - 1)
            fabric.mat = "brass" if ring == 1 else "clay"
            corners = [(i / nx, j / ny), ((i + 1) / nx, j / ny), ((i + 1) / nx, (j + 1) / ny), (i / nx, (j + 1) / ny)]
            fabric.face(
                [(1.5 * (u - 0.5), 2 * (v - 0.5), 0) for u, v in corners],
                "ff801d" if ring == 1 else "e81b47",
                uv=corners,
            )
    glb = BinaryScene(fabric)
    glb.doc["nodes"][0]["translation"] = [0, 0.125, 0]
    return glb.bytes()


def fixture(root):
    assets = root / "assets"
    (assets / "scripts").mkdir(parents=True, exist_ok=True)
    (assets / "scripts/main.lua").write_text(SCRIPT, encoding="utf8")
    (assets / "silk.glb").write_bytes(panel(NX, NY))
    write_json(
        root / "game.json",
        dict(
            id="cloth", title="Cloth", width=W, height=H, scene="scenes/banner.json", script="assets/scripts/main.lua"
        ),
    )
    camera = dict(eye=[0, 0, 4], target=[0, 0, 0], ortho=True, height=3.375, near=0.05, far=25)
    env = dict(
        ambient="#000000",
        ground="#000000",
        sky="#000000",
        horizon="#000000",
        direction=[1.15, 0, 1],
        sun="#ffffff",
        intensity=2.8,
        shadows=True,
        shadowSoftness=0,
        bloom=0,
        fxaa=False,
        temporalAA=False,
        vignette=0,
        ambientOcclusion=0,
        samples=1,
        wind=[0.4, 2.8],
    )
    cloth = dict(capsules=[dict(a=[0, -0.25, -0.1], b=[0, 0.74, -0.1], radius=0.26)], floor=-0.84)
    panel_mesh = dict(model="assets/silk.glb", cloth=cloth, doubleSided=True, unlit=True)
    entities = [
        dict(id="wall", position=[0, 0, -1.8], scale=[9, 6, 0.2], mesh=dict(model="@cube", roughness=1)),
        dict(id="banner", position=[0.95, 0, 0], mesh=panel_mesh),
    ]
    write_json(root / "scenes/banner.json", dict(name="banner", camera3d=camera, environment=env, entities=entities))
    cloth["proxy"] = "assets/silk.glb"
    panel_mesh["model"] = "assets/brocade.glb"
    (assets / "brocade.glb").write_bytes(panel(NX * 4, NY * 4))
    write_json(root / "scenes/proxy.json", dict(name="proxy", camera3d=camera, environment=env, entities=entities))
    env["temporalAA"] = True
    write_json(root / "scenes/motion.json", dict(name="motion", camera3d=camera, environment=env, entities=entities))
    # A real glTF parent intersects both cloth surfaces along a rectangle of
    # known perimeter. Offset the edges to avoid exact grid coincidences.
    gauge = Mesh("gauge")
    gauge.box([0.971, 0.121, -0.023], [0.581, 0.527, 0.16], "ffffff")
    (assets / "gauge.glb").write_bytes(BinaryScene(gauge).bytes())
    stand = dict(id="stand", position=[4, 1, 7], scale=[1.2, 1.4, 1], mesh=dict(model="assets/gauge.glb"))
    entities[1]["parent"] = "stand"
    panel_mesh["cloth"] = dict(proxy="assets/silk.glb", gravity=0, windScale=0)
    write_json(root / "scenes/gauge.json", dict(name="gauge", entities=[stand, entities[1]]))
    # The sensor and the wrong collision layer are in front of the wall.
    # Both the rotated box and the indexed, scaled surface must arrest the
    # cloth at the same plane. The parent itself also belongs to layer 2.
    wall = Mesh("backstop")
    wall.face([(-1, -1, 0), (-1, 1, 0), (1, 1, 0), (1, -1, 0)], "ffaaaa")
    (assets / "stop.glb").write_bytes(BinaryScene(wall).bytes())
    panel_mesh["cloth"] = dict(
        gravity=0, wind=[0, 0, 14], windScale=0, gust=0, thickness=0.008, worldMask=2, substeps=4, iterations=4
    )
    panel_mesh["model"] = "assets/silk.glb"
    normal = [float(np.sin(np.deg2rad(8))), 0, float(np.cos(np.deg2rad(8)))]
    for shape in ("mesh", "box"):
        plane = [0.95 + 0.02 * normal[0], 0, 0.22 + 0.02 * normal[2]]
        barrier = (
            dict(
                position=[0.95, 0, 0.22],
                scale=[3, 3, 1],
                body3d=dict(shape="mesh", model="assets/stop.glb", category=2),
            )
            if shape == "mesh"
            else dict(position=plane, body3d=dict(size=[6, 6, 0.04], category=2))
        )
        probes = [
            dict(id="stand", body3d=dict(size=[5, 5, 0.08], category=2)),
            dict(id="sensor", position=[0, 0, 0.05], body3d=dict(size=[6, 6, 0.01], category=2, sensor=True)),
            dict(id="decoy", position=[0, 0, 0.075], body3d=dict(size=[6, 6, 0.01], category=1)),
            dict(id="stop", rotation=[0, 8, 0], **barrier),
            entities[1],
        ]
        write_json(root / f"scenes/{shape}.json", dict(name=shape, entities=probes))
    return Project.load(str(root))


def run(work, reports, jobs):
    project = fixture(work / "game")
    binary = build(project, "windows", work / "windows", clean=False, no_build=False, quiet=True, jobs=jobs, dev=True)
    steps = []
    last = 0
    for tick in (0, 1, 60, 61, 120, 121, 123, 124, 139, 140):
        if tick > last:
            steps.append(dict(op="advance", frames=tick - last))
        if tick in (0, 60, 120, 123, 139):
            steps.append(dict(op="capture", name=f"f{tick}", gameOnly=True))
        steps.append(dict(op="snapshot", name=str(tick)))
        last = tick
    report = execute(
        project, "windows", binary, dict(windowsRenderer="d3d12", steps=steps), reports, render=True, timeout=90
    )
    write_json(reports / "run.json", report)
    require(report["ok"] and not any(report["released"].values()), report.get("errors"))
    states = {int(k["name"]): k["state"] for k in report["snapshots"]}
    for frame in (0, 60, 120, 123, 139):
        now = states[frame]
        stats = now["cloth3d"]["banner"]
        print(frame, stats, flush=True)
        data = states[frame + 1]["state"]["nodes"]
        check(frame, now, data, reports)
    require(states[121]["state"]["nodes"] == states[124]["state"]["nodes"], "frozen movement")
    require((reports / "f120.png").read_bytes() == (reports / "f123.png").read_bytes(), "frozen shape changed")
    proxy = reports / "proxy"
    check_steps = steps[:7]
    report = execute(
        project,
        "windows",
        binary,
        dict(scene="scenes/proxy.json", windowsRenderer="d3d12", steps=check_steps),
        proxy,
        render=True,
        timeout=90,
    )
    write_json(proxy / "run.json", report)
    require(report["ok"], report["errors"])
    for item in report["snapshots"]:
        frame = int(item["name"])
        if frame == 1:
            continue
        row = item["state"]["cloth3d"]["banner"]
        require(row["maxBindDistance"] < 1e-5 and row["visualPoints"] == (NX * 4 + 1) * (NY * 4 + 1), row)
        require(
            row["points"] == (NX + 1) * (NY + 1) and row["stretch"] == states[frame]["cloth3d"]["banner"]["stretch"],
            row,
        )
        a = np.asarray(Image.open(reports / f"f{frame}.png").convert("RGB"))
        b = np.asarray(Image.open(proxy / f"f{frame}.png").convert("RGB"))
        for mask in (lambda x: x.max(axis=2) < 40, lambda x: x[..., 0].astype(float) - x[..., 2] > 50):
            score = np.sum(mask(a) & mask(b)) / np.sum(mask(a) | mask(b))
            print("proxy", frame, round(score, 6), flush=True)
            require(score > 0.97, "proxy silhouette or shadow diverged")
    steps = [
        dict(op="advance", frames=26),
        dict(op="capture", name="flight", gameOnly=True),
        dict(op="snapshot", name="pose"),
    ]
    script = dict(scene="scenes/motion.json", windowsRenderer="d3d12", steps=steps, renderHistory=8)
    report = execute(project, "windows", binary, script, reports / "motion", render=True, timeout=90)
    write_json(reports / "motion" / "run.json", report)
    require(report["ok"], report["errors"])
    stage = report["snapshots"][0]["state"]["resources"]["gpu"]["stage"]
    print("history", stage["temporal"], flush=True)
    require(stage["temporal"]["morphs"] == 2, "both fabric sections need previous positions")
    from toolchain.inspection.cloth_fit import summarize

    script = dict(scene="scenes/gauge.json", steps=[dict(op="advance", frames=3)], trace={"clothFit": "banner"})
    report = execute(project, "windows", binary, script, reports / "gauge", render=False, timeout=30)
    require(report["ok"], report["errors"])
    measured = summarize(report["trace"])
    write_json(reports / "gauge" / "run.json", report)
    require(measured["measured"] == 3 and not measured["truncated"], measured)
    perimeter = 2 * (0.581 * 1.2 + 0.527 * 1.4)
    for layer in ("display", "proxy"):
        require(measured[layer]["crossingFrames"] == 3, measured)
        for row in report["trace"]["rows"]:
            length = row["clothFit"][layer]["length"]
            require(abs(length - perimeter) < 0.0001, (layer, length, perimeter))
        print(layer, "intersection", round(length, 6), flush=True)
    check_walls(project, binary, reports)


def check_walls(project, binary, reports):
    n = np.array([np.sin(np.deg2rad(8)), 0, np.cos(np.deg2rad(8))])
    for name in ("box", "mesh"):
        steps = [dict(op="advance", frames=61)]
        script = dict(
            scene=f"scenes/{name}.json", steps=steps, trace=dict(paths=["/cloth3d/banner/worldContacts"], changes=False)
        )
        data = execute(project, "windows", binary, script, reports / name, render=False, timeout=30)
        require(data["ok"], data["errors"])
        write_json(reports / name / "run.json", data)
        points = np.array([p[1] for p in data["final"]["state"]["nodes"]])
        gap = ([0.95, 0, 0.22] - points) @ n
        hits = sum(r["values"]["/cloth3d/banner/worldContacts"] for r in data["trace"]["rows"])
        print(name, "gap", gap.min(), "points", int((gap < 0.0081).sum()), "contacts", hits, flush=True)
        require(abs(gap.min() - 0.008) < 0.0001 and (gap < 0.0081).sum() > 25 and hits > 0, (name, gap.min(), hits))


def raster(v):
    # Independent pixel-centre oracle. A glTF quad is split along 0->2.
    xy = np.rint((np.array([W, H]) * 0.5 + v * [H / 3.375, -H / 3.375]) * 256) / 256
    out = np.zeros((H, W), bool)
    for row in range(NY):
        for col in range(NX):
            a, b = xy[row, col : col + 2]
            d, c = xy[row + 1, col : col + 2]
            for p, q, r in ((a, b, c), (a, c, d)):
                x0, y0 = np.maximum(0, np.floor(np.minimum(np.minimum(p, q), r)).astype(int))
                x1, y1 = np.minimum([W, H], np.ceil(np.maximum(np.maximum(p, q), r)).astype(int))
                if x0 >= x1 or y0 >= y1:
                    continue
                y, x = np.mgrid[y0:y1, x0:x1] + 0.5

                def side(m, n):
                    return (x - m[0]) * (n[1] - m[1]) - (y - m[1]) * (n[0] - m[0])

                u, vv, w = side(p, q), side(q, r), side(r, p)
                out[y0:y1, x0:x1] |= ((u >= 0) & (vv >= 0) & (w >= 0)) | ((u <= 0) & (vv <= 0) & (w <= 0))
    return out


def check(frame, state, data, reports):
    stats = state["cloth3d"]["banner"]
    require(stats["points"] == (NX + 1) * (NY + 1) and stats["pins"] == NX + 1, stats)
    require(stats["triangles"] == 2 * NX * NY and abs(stats["mass"] - 0.54) < 0.0001, stats)
    require(stats["resets"] == int(frame == 139), stats)
    origin = np.array(state["entities"]["banner"]["position"])
    points = np.zeros((NY + 1, NX + 1, 3))
    clearance = 100
    for rest, pos, pinned in data:
        x, y, _ = rest
        i, j = round((x / 1.5 + 0.5) * NX), round(((y - 0.125) / 2 + 0.5) * NY)
        points[j, i] = pos
        require(pinned == (j == NY), (rest, pos, pinned))
        if pinned:
            require(np.linalg.norm(pos - origin - rest) < 1e-5, (rest, pos, pinned))
        else:
            u, v, w = pos - origin
            radius = np.linalg.norm([u, v - np.clip(v, -0.25, 0.74), w + 0.1])
            clearance = min(clearance, radius - 0.268, pos[1] + 0.832)
    if frame in (0, 139):
        require(stats["peakSpeed"] == 0 and stats["contacts"] > 0, "initial intersections not relaxed")
    if frame == 139:
        return
    require(clearance >= -1e-5, clearance)
    actual = np.asarray(Image.open(reports / f"f{frame}.png").convert("RGB"))
    seen = raster(points[..., :2])
    shadow = raster(points[..., :2] - (points[..., 2:] + 1.7) * [1.15, 0]) & ~seen
    cloth_mask = (actual[..., 0].astype(float) - actual[..., 2]) > 50
    dark = actual.max(axis=2) < 40

    def iou(a, b):
        return np.sum(a & b) / np.sum(a | b)

    camera_score = iou(seen, cloth_mask)
    shadow_score = iou(shadow, dark)
    print(
        "IoU",
        frame,
        round(camera_score, 6),
        round(shadow_score, 6),
        "max z",
        round(points[..., 2].max(), 5),
        "clearance",
        round(clearance, 6),
        flush=True,
    )
    require(camera_score > 0.998 and shadow_score > 0.992, (frame, camera_score, shadow_score))
    if frame:
        require(points[..., 2].max() > 0.25, "missing wind response")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--work", type=Path, required=True)
    p.add_argument("--reports", type=Path, required=True)
    p.add_argument("--jobs", "-j", type=int, default=4)
    args = p.parse_args()
    run(args.work.resolve(), args.reports.resolve(), args.jobs)
