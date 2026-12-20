"""Check color-volume axes, transfer functions, retained HDR highlights and the lens resolve on real players."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tests.support.host import require
from toolchain.assets.look import compile_cube
from toolchain.paths import TOOLS
from toolchain.projects.project import Project, build, write_json
from toolchain.projects.validate import validate
from toolchain.sessions.runner import execute

sys.path.insert(0, str(TOOLS / "python"))
import numpy as np
from PIL import Image

SCRIPT = """
local frames={
    {look="assets/identity.look"},
    {look="assets/rotate.look"},
    {lookStrength=.5},
    {lookStrength=0},
    {look="assets/mid.look",lookStrength=1},
    {look="assets/flat.look"},
    {look="",filmic=true},
    {filmic=false,warmth=.75},
    {warmth=0,tint=.8},
    {tint=0,contrast=1.6},
    {contrast=1},
    {look="assets/rotate.look"},
    {look=""},
    {look="assets/domain.look"},
}
return {
    update=function(c)
        if frames[c.frame] then c.environment(frames[c.frame]) end
        if c.frame==11 then c.camera3D({ortho=false, aperture=4,focus=4}) end
        if c.frame==13 then c.camera3D({ortho=true, aperture=0}) end
    end
}
"""


def fixture(root):
    assets = root / "assets"
    (assets / "scripts").mkdir(parents=True, exist_ok=True)
    (assets / "scripts/main.lua").write_text(SCRIPT, encoding="utf-8")
    write_json(
        root / "game.json",
        dict(
            id="colortest",
            title="Chart",
            width=480,
            height=240,
            script="assets/scripts/main.lua",
            scene="scenes/main.json",
        ),
    )
    for name, fn, edge, space in (
        ("identity", lambda a, b, c: (a, b, c), 17, "srgb"),
        ("rotate", lambda a, b, c: (c, a, b), 2, "srgb"),
        ("mid", lambda a, b, c: (0.18, 0.18, 0.18), 3, "linear"),
        ("flat", lambda a, b, c: (0.18, 0.18, 0.18), 3, "srgb"),
        ("domain", lambda a, b, c: (a, b, c), 2, "srgb"),
    ):
        file = root / (name + ".cube")
        rows = [f"LUT_3D_SIZE {edge}"]
        if name == "domain":
            rows.extend(["DOMAIN_MIN -1 -1 -1", "DOMAIN_MAX 1 1 1"])
        for b in range(edge):
            for g in range(edge):
                for r in range(edge):
                    rows.append(" ".join(str(v) for v in fn(r / (edge - 1), g / (edge - 1), b / (edge - 1))))
        file.write_text("\n".join(rows), encoding="ascii")
        (assets / (name + ".look")).write_bytes(compile_cube(file, space))
    entities = []
    for i, color in enumerate(
        (
            "973312",
            "328649",
            "495dc1",
            "767676",
            "121212",
            "bfbfbf",
            "000000",
            "424242",
            "999999",
            "ffffff",
            "ffffff",
            "ffffff",
        )
    ):
        entities.append(
            dict(
                id=f"tile{i}",
                position=[i % 6 - 2.5, 0.5 - i // 6, 0],
                scale=[0.95, 0.95, 0.05],
                mesh=dict(model="@cube", color="#" + color, unlit=True, emissive={10: 2, 11: 15}.get(i, 0)),
            )
        )
    write_json(
        root / "scenes/main.json",
        dict(
            name="chart",
            entities=entities,
            camera3d=dict(eye=[0, 0, 5], target=[0, 0, 0], height=3, ortho=True),
            environment=dict(shadows=False, ambientOcclusion=0, bloom=0, fxaa=False, vignette=0),
        ),
    )
    return Project.load(str(root))


def run(project, platform, binary, folder, renderer):
    steps = []
    for frame in range(15):
        if frame:
            steps.append(dict(op="advance", frames=1))
        steps.extend([dict(op="capture", name=f"f{frame}", gameOnly=True), dict(op="snapshot", name=str(frame))])
    plan = dict(steps=steps)
    if platform == "windows":
        plan["windowsRenderer"] = renderer
    report = execute(project, platform, binary, plan, folder, render=True, timeout=120)
    write_json(folder / "run.json", report)
    require(report["ok"] and not any(report["released"].values()), report.get("errors"))
    states = [shot["state"]["resources"]["gpu"]["stage"] for shot in report["snapshots"]]
    require(states[1]["color"]["edge"] == 17 and states[5]["color"]["space"] == "linear", states[5]["color"])
    require(states[7]["color"]["filmic"] and states[14]["color"]["volumes"] == 5, states[14]["color"])

    def image(i):
        with Image.open(folder / f"f{i}.png") as source:
            return np.asarray(source.convert("RGB"), dtype="f")

    def tiles(i):
        pixels = image(i)
        return np.array(
            [pixels[y - 7 : y + 7, x - 7 : x + 7].mean(axis=(0, 1)) for y in (80, 160) for x in range(40, 480, 80)]
        )

    original = tiles(0)
    require(np.ptp(original[:3]) > 110, original)

    def close(expected, actual, note, limit=1.1):
        error = float(np.max(np.abs(expected - actual)))
        require(error <= limit, (note, error, expected, actual))

    close(original, tiles(1), "identity")
    close(original[:, [2, 0, 1]], tiles(2), "red-fastest ordering")
    close((original + tiles(2)) * 0.5, tiles(3), "strength")
    close(image(0), image(4), "zero strength", 0)
    close(117.65, tiles(5), "scene-linear table before transfer")
    close(45.9, tiles(6), "display table after transfer")
    film = tiles(7)
    close(original[3], film[3], "18% anchor", 1.5)
    if states[7]["hdr"]:
        require(film[9, 0] < film[10, 0] < film[11, 0], film[-3:])
    require(film[7, 0] < original[7, 0] and film[8, 0] > original[8, 0], film)
    warm = tiles(8)[3]
    tint = tiles(9)[3]
    require(warm[0] > warm[1] > warm[2] and min(tint[0], tint[2]) > tint[1], (warm, tint))
    require(tiles(10)[4, 0] < original[4, 0] and tiles(10)[5, 0] > original[5, 0], tiles(10))
    close(image(11)[:, :, [2, 0, 1]], image(12), "lens grades once", 1)
    close(original, tiles(13), "reset")
    close((original + 255) * 0.5, tiles(14), "non-unit domain")
    print(renderer, "filmic gray ramp", film[-6:, 0].round(2).tolist(), states[14]["color"], flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--reports", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=3)
    parser.add_argument("--platform", choices=("windows", "web"))
    parser.add_argument("--renderer", choices=("auto", "gl43", "gl33", "d3d12"))
    args = parser.parse_args()
    work = args.work.resolve()
    project = fixture(work / "project")
    check = validate(project)
    require(check["ok"], check["issues"][:4])
    for platform in [args.platform] if args.platform else ["windows", "web"]:
        binary = build(project, platform, work / platform, clean=False, no_build=False, quiet=True, jobs=args.jobs)
        targets = [args.renderer] if args.renderer else ["auto", "gl33"]
        for renderer in targets if platform == "windows" else ["webgl2"]:
            run(project, platform, binary, args.reports.resolve() / renderer, renderer)
