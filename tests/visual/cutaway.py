"""Check occlusion coverage with the supplied Windows test player and no project assets."""

import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tests.support.host import require
from toolchain.paths import TOOLS
from toolchain.projects.project import write_json

sys.path.insert(0, str(TOOLS / "python"))
from PIL import Image

SCRIPT = """
return {update=function(c)
    local f=c.frame
    local aperture
    if f>=5 and f<17 then
        aperture={center={f<9 and 0 or 1.42,0,0},height=1.2,radius=.42,feather=.25}
    end
    c.camera3D({eye={0,0,6},target={0,0,0},fov=53.13,ortho=f>=13 and f<17,height=6},nil,aperture)
end}
"""


def fixture(root, samples):
    script = root / "assets/scripts/main.lua"
    script.parent.mkdir(parents=True, exist_ok=True)
    script.write_text(SCRIPT, encoding="utf8")
    write_json(
        root / "game.json",
        dict(id="screen", title="Screen", width=640, height=400, scene="scenes/main.json",
             script="assets/scripts/main.lua"),
    )

    def box(name, rgb, z, width, x=0, window=True):
        return dict(id=name, position=[x, 0, z], scale=[width, 12, 0.1],
                    mesh=dict(model="@cube", color=rgb, unlit=True, cutaway=window))

    # Both walls opt in. The blue one behind the subject must stay visible.
    # The thin white bar never opts in and crosses the same view rays.
    things = [
        box("back", "#1845ed", -2, 22),
        box("subject", "#15dc23", 0, 0.3, window=False),
        box("wall", "#ee1716", 2, 16),
        box("bar", "#f6f6f6", 3, 0.05, x=-0.17, window=False),
    ]
    env = dict(shadows=False, fxaa=False, bloom=0, ambientOcclusion=0, fogStart=30, fogEnd=55,
               samples=samples, vignette=0, temporalAA=samples > 1, occlusionCulling=True)
    write_json(root / "scenes/main.json", dict(name="screen", environment=env, entities=things))


def run(player, renderer, out):
    with tempfile.TemporaryDirectory() as path:
        root = Path(path)
        steps = []
        for key in ("plain", "open", "shift", "ortho", "reset"):
            steps += [dict(op="advance", frames=4), dict(op="capture", name=key, gameOnly=True)]
        write_json(root / "input.json", dict(renderHistory=4, steps=steps))
        for samples in (1, 4):
            fixture(root, samples)
            folder = out / f"{renderer}-{samples}"
            folder.mkdir(exist_ok=True, parents=True)
            report = folder / "result.json"
            result = subprocess.run([player, "--project", root, "--renderer", renderer,
                                     "--script", root / "input.json", "--out", folder, "--report", report],
                                    capture_output=True, timeout=90)
            require(result.returncode == 0, (result.returncode, result.stderr[-600:], report))
            data = json.loads(report.read_bytes())
            require(data["ok"] and not any(data["released"].values()), data["errors"])
            for key, expected in {
                "plain": "RRR",
                "open": "GBR",
                "shift": "RRB",
                "ortho": "RRR",
                "reset": "RRR",
            }.items():
                with Image.open(folder / (key + ".png")) as image:
                    def rgb(x, y=200):
                        return image.getpixel((320 + x, y))[:3]

                    def check(x, channel, y=200):
                        i = "RGB".index(channel)
                        p = rgb(x, y)
                        require(p[i] > 90 + max(p[i-1], p[i-2]), (samples, key, x, y, p, channel))

                    for x, channel in zip((0, 23, 94), expected, strict=True):
                        check(x, channel)
                    if key == "open":
                        check(0, "G", 142)
                        check(0, "R", 45)
                        require(min(rgb(-23)) > 165, (samples, key, "unflagged foreground", rgb(-23)))
            print(renderer, samples, "samples passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--player", type=Path, required=True)
    parser.add_argument("--reports", type=Path, required=True)
    parser.add_argument("--renderer", choices=("d3d12", "gl43"), default="d3d12")
    args = parser.parse_args()
    run(args.player.resolve(), args.renderer, args.reports.resolve())
