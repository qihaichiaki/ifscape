"""Solar attenuation, single and multiple scattering and camera-independent sky tables."""

import argparse
from pathlib import Path
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tests.support.host import require
from toolchain.paths import TOOLS
from toolchain.inspection.surfaces import _read
from toolchain.projects.project import Project, build, write_json, read_object
from toolchain.sessions.runner import execute

sys.path.insert(0, str(TOOLS / "python"))
import numpy as np
from PIL import Image

W, H = 768, 432
SUN = np.array([0.34, 0.24, -0.91])
SUN = SUN / np.linalg.norm(SUN)
R = 6360.0
SCRIPT = """
return {
 update=function(c)
   local f=c.frame
   if not c.held("T") then return end
   if f==3 then c.environment({direction={-.34,.24,-.91}}) end
   if f==4 then c.environment({direction={.34,.24,-.91},intensity=1.6}) end
   if f==5 then c.environment({intensity=3.2,atmosphere={multipleScattering=1}}) end
   if f==6 then c.environment({direction={.3,.035,-1}}) end
   if f==7 then c.environment({atmosphere={scale=20,mie=4}}) end
   if f==8 then c.environment({direction={0,-.4,-1}}) end
   if f==9 then c.environment({atmosphere=false}) end
   if f==10 then c.environment({direction={.34,.24,-.91},atmosphere={multipleScattering=0,scale=20}}) end
 end,
 draw=function(c) end
}
"""


def fixture(root):
    script = root / "assets/scripts/main.lua"
    script.parent.mkdir(parents=True, exist_ok=True)
    script.write_text(SCRIPT, encoding="utf8")
    write_json(
        root / "game.json",
        dict(id="airtest", title="Sky", width=W, height=H, scene="scenes/sky.json", script="assets/scripts/main.lua"),
    )
    camera = dict(eye=[0, 2, 0], target=[0, 2, -1], near=0.1, far=2500, fov=70)
    settings = dict(
        intensity=3.2,
        ground="#505050",
        sun="#ffffff",
        direction=[0.34, 0.24, -0.91],
        shadows=False,
        bloom=0,
        fxaa=False,
        vignette=0,
        ambientOcclusion=0,
        samples=1,
    )
    for name, depth, tone, air in [
        ("sky", 0, 0, {}),
        ("high", 0, 0, dict(seaLevel=-1000)),
        ("dust", 0, 0, dict(mie=6)),
        ("bare", 0, 0, dict(mie=0, ozone=0)),
        ("empty", 0, 0, dict(mie=0, ozone=0, rayleigh=0)),
        ("card", 300, 0, {}),
        ("white", 300, 255, {}),
        ("near", 5, 255, {}),
        ("far", 1100, 0, {}),
    ]:
        objects = []
        if depth:
            objects.append(
                dict(
                    id="screen",
                    position=[0, 2, -depth - 0.5],
                    scale=[depth * 4, depth * 3, 1],
                    mesh=dict(model="@cube", unlit=True, color="#" + ("%02x" % tone) * 3),
                )
            )
        env = dict(settings, atmosphere=dict(multipleScattering=0, scale=20, **air))
        write_json(root / f"scenes/{name}.json", dict(name=name, camera3d=camera, environment=env, entities=objects))
    panel = [
        dict(
            id="tile", position=[0, 2, -2.5], scale=[7, 5, 1], mesh=dict(model="@cube", roughness=0.8, color="#ffffff")
        )
    ]
    for name, sun, air in [
        ("lit", 0.14, {}),
        ("dim", 0.14, dict(skyLight=0)),
        ("vacuum", 0.14, dict(rayleigh=0, mie=0, ozone=0)),
        ("rim", 0.011, {}),
        ("control", 0.011, dict(rayleigh=0, mie=0, ozone=0)),
    ]:
        env = dict(settings, atmosphere=air, direction=[0, sun, np.sqrt(1 - sun * sun)])
        write_json(root / f"scenes/{name}.json", dict(name=name, camera3d=camera, environment=env, entities=panel))
    for name, far in (("coast", 670), ("ocean", 6000)):
        camera = dict(eye=[0, 100, 0], target=[0, 100, -1], near=0.2, far=far, fov=48)
        env = dict(
            settings, atmosphere=dict(scale=17), intensity=6, direction=[0.76, 0.5, 0.15], ground="#160901", samples=4
        )
        sea = dict(waveHeight=0, reflection=1, deep="#0c3950", shallow="#125270")
        write_json(
            root / f"scenes/{name}.json", dict(name=name, camera3d=camera, ocean=sea, environment=env, entities=[])
        )
    return Project.load(str(root))


def integrate_rays(scene, points):
    # Independent, dense midpoint integration in Cartesian coordinates.
    # No sky or transmittance tables, fully double precision.
    pixel = np.array(points) + 0.5
    xy = (pixel - [W / 2, H / 2]) * [1, -1] * np.tan(np.deg2rad(35)) / (H * 0.5)
    rays = np.column_stack((xy, -np.ones(len(xy))))
    rays /= np.linalg.norm(rays, axis=1, keepdims=True)
    options = scene["environment"]["atmosphere"]
    km = options["scale"] * 0.001
    height = (2 - options.get("seaLevel", 0)) * km
    eye = np.array([0, R + height, 0])

    def exit_length(p, d):
        b = p @ d if d.ndim == 1 else d @ p
        return np.sqrt(b * b + (R + 100) ** 2 - np.sum(p * p, axis=-1)) - b

    white = False
    if scene["entities"]:
        screen = scene["entities"][0]
        lengths = (screen["position"][2] + 0.5) / rays[:, 2]
        white = screen["mesh"]["color"] == "#ffffff"
        lengths *= km
    else:
        lengths = exit_length(eye, rays)

    def coefficients(y):
        molecules = np.exp(-y[..., None] / 8) * [0.005802, 0.013558, 0.0331] * options.get("rayleigh", 1)
        aerosol = np.exp(-y[..., None] / 1.2) * 0.003996 * options.get("mie", 1)
        ozone = (
            np.maximum(0, 1 - np.abs(y[..., None] - 25) / 15) * [0.00065, 0.001881, 0.000085] * options.get("ozone", 1)
        )
        return molecules, aerosol, molecules + aerosol / 0.9 + ozone

    values = []
    for ray, depth in zip(rays, lengths):
        steps = 4096 if depth > 200 else 1024
        ds = depth / steps
        pos = eye + np.outer((np.arange(steps) + 0.5) * ds, ray)
        rayleigh, mie, total = coefficients(np.linalg.norm(pos, axis=-1) - R)
        # Integrate the incident beam for every viewing sample.
        reach = exit_length(pos, SUN)
        stride = reach / 256
        u = stride[:, None] * (np.arange(256) + 0.5)
        elevation = np.sqrt(np.sum(pos * pos, axis=-1)[:, None] + u * (2 * (pos @ SUN)[:, None] + u)) - R
        extinction = coefficients(elevation)[2]
        solar = np.exp(-extinction.sum(axis=1) * stride[:, None])
        nu = ray @ SUN
        g = 0.8
        phase = 3 * (1 + nu**2) / (16 * np.pi)
        source = phase * (rayleigh + mie * 2 * (1 - g * g) / ((2 + g * g) * (1 + g * g - 2 * g * nu) ** 1.5))
        optical = (np.cumsum(total, axis=0) - total * 0.5) * ds
        light = (source * solar * np.exp(-optical)).sum(axis=0) * ds * 3.2
        if white:
            light += np.exp(-total.sum(axis=0) * ds)
        values.append(light)
    x = np.array(values)
    peak = np.maximum(0.63, x.max(axis=1, keepdims=True))
    h = peak - 0.63
    level = 0.63 + 0.37 * h / (0.37 + h)
    mapped = level * (x / peak * 4 + h) / (4 + h)
    return np.where(mapped > 0.0031308, 1.055 * mapped ** (1 / 2.4) - 0.055, 12.92 * mapped) * 255


POINTS = [(49, 35), (188, 105), (370, 208), (712, 152), (384, 64), (460, 146), (539, 127), (628, 213)]


def reference(root):
    return {
        name: integrate_rays(read_object(root / f"scenes/{name}.json"), POINTS)
        for name in ("sky", "high", "dust", "bare", "empty", "card", "white", "near", "far")
    }


def measure(project, binary, reports, expected):
    def read(path):
        return np.asarray(Image.open(path).convert("RGB"), dtype=float)

    for mode in expected:
        out = reports / mode
        times = range(1, 11) if mode == "sky" else [1]
        steps = [dict(op="key", key="T", down=True)] if mode == "sky" else []
        for tick in times:
            steps.extend(
                [
                    dict(op="advance", frames=1),
                    dict(op="capture", name=f"f{tick}", gameOnly=True),
                    dict(op="snapshot", name=str(tick)),
                ]
            )
        script = dict(windowsRenderer="d3d12", scene=f"scenes/{mode}.json", steps=steps, renderHistory=16)
        report = execute(project, "windows", binary, script, out, render=True, timeout=90)
        write_json(out / "run.json", report)
        require(report["ok"] and not any(report["released"].values()), report["errors"])
        image = read(out / "f1.png")
        values = np.array([image[y, x] for x, y in POINTS])
        error = np.abs(values - expected[mode])
        bad = np.unravel_index(error.argmax(), error.shape)
        print(
            mode,
            "RMS",
            round(float(np.sqrt((error**2).mean())), 3),
            "max",
            round(float(error.max()), 3),
            POINTS[bad[0]],
            "actual",
            values[bad[0]],
            "wanted",
            np.round(expected[mode][bad[0]], 2),
            flush=True,
        )
        require(error.max() < 2.5 and np.sqrt((error**2).mean()) < 0.85, (mode, error))
        if mode == "sky":
            frames = [read(out / f"f{tick}.png") for tick in times]
            states = [
                snap["state"]["resources"]["gpu"].get("stage", {}).get("atmosphere", {}) for snap in report["snapshots"]
            ]
            require(
                not states[2]["viewUpdated"] and not states[3]["viewUpdated"], "azimuth or intensity recomputed sky"
            )
            require(states[4]["viewUpdated"] and not states[4]["multipleScatteringUpdated"], "scattering gain update")
            require(states[5]["viewUpdated"] and not states[5]["transmittanceUpdated"], "solar elevation update")
            require(states[6]["transmittanceUpdated"] and states[6]["multipleScatteringUpdated"], "density update")
            require(abs(states[6]["altitudeKm"] - 0.04) < 1e-6, "sparse patch changed scale")
            require(not states[8].get("enabled", False) and states[9]["enabled"], "disable and restore")
            require(
                np.array_equal(frames[0], frames[1]) and np.array_equal(frames[0], frames[9]), "stale sky after reset"
            )
            require(np.abs(frames[0][:, ::-1] - frames[2]).mean() < 0.6, "sky didn't rotate with the sun")
            gain = float((frames[4] - frames[0])[: H // 2].mean())
            require(
                gain > 3 and frames[3].mean() < frames[0].mean() * 0.9 and frames[7].max() < 2, "sun and scattering"
            )
            print("Extra scattering", round(gain, 3), "codes", flush=True)


def check_lighting(project, binary, reports):
    # A white tile looking toward the sun. Dividing its linear direct
    # response by a vacuum cancels BRDF, solar power and geometry.
    def sample(name):
        out = reports / name
        script = dict(
            windowsRenderer="d3d12",
            scene=f"scenes/{name}.json",
            steps=[dict(op="advance", frames=1), dict(op="capture", name="tile", gameOnly=True)],
        )

        def read(item, temp):
            _, planes = _read(item, temp, 0)
            return np.array([p[H // 2, W // 2, :3] for p in planes[4:6]], dtype=float)

        report = execute(project, "windows", binary, script, out, render=True, timeout=90, surface_sink=read)
        require(report["ok"] and not any(report["released"].values()), report["errors"])
        return report["captures"][0]["surfaces"]

    for name, blank, cosine in [("lit", "vacuum", 0.14), ("rim", "control", 0.011)]:
        direct, indirect = sample(name)
        reference = sample(blank)[0]
        actual = direct / reference
        h = 0.002
        q = (R + h) * cosine
        d = np.sqrt(q * q + (R + 100) ** 2 - (R + h) ** 2) - q
        t = (np.arange(16384) + 0.5) * d / 16384
        y = np.sqrt((R + h) ** 2 + t * (t + 2 * q)) - R
        extinction = np.exp(-y[:, None] / 8) * [0.005802, 0.013558, 0.0331] + np.exp(-y[:, None] / 1.2) * 0.00444
        extinction += np.maximum(0, 1 - np.abs(y[:, None] - 25) / 15) * [0.00065, 0.001881, 0.000085]
        expected = np.exp(-extinction.mean(axis=0) * d)
        print(name, "sun", actual.round(5), "expected", expected.round(5), "ambient", indirect.round(5), flush=True)
        np.testing.assert_allclose(actual, expected, atol=0.002)
        if name == "lit":
            dim = sample("dim")
            np.testing.assert_allclose(dim[0], direct, atol=0.0001)
            require(min(indirect) > 0.02 and dim[1].max() < 0.0001, (indirect, dim))


def check_sea(project, binary, reports):
    # At 100 m over deep water, clipping scenery earlier must not uncover
    # a strip of planetary ground or introduce specks of shoreline foam.
    samples = []
    for name in ("coast", "ocean"):
        out = reports / name
        script = dict(
            scene=f"scenes/{name}.json",
            windowsRenderer="d3d12",
            steps=[dict(op="advance", frames=1), dict(op="capture", name=name, gameOnly=True)],
        )
        r = execute(project, "windows", binary, script, out, render=True, timeout=90)
        require(r["ok"], r["errors"])
        samples.append(np.asarray(Image.open(out / f"{name}.png").convert("RGB"), dtype=float))
    error = abs(samples[0] - samples[1])
    print("Sea with different clipping planes", error.mean(), error.max(), flush=True)
    require(error.mean() < 0.1 and (error.max(axis=2) > 4).sum() < 24, "ocean horizon or stray foam")
    require(samples[0][250, W // 2, 1] > 119, "missing distant water")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--work", type=Path, required=True)
    p.add_argument("--reports", type=Path, required=True)
    p.add_argument("--jobs", "-j", type=int, default=4)
    args = p.parse_args()
    work = args.work.resolve()
    project = fixture(work / "game")
    binary = build(
        project, "windows", work / "windows", clean=False, no_build=False, quiet=True, jobs=args.jobs, dev=True
    )
    out = args.reports.resolve()
    measure(project, binary, out, reference(project.path))
    check_lighting(project, binary, out)
    check_sea(project, binary, out)
