"""A 16-bit mountain pass with a winding stream and rock ledges."""

from math import cos, pi, sin
import sys

from apps.studio.tests.scatter_fixture import model
from toolchain.paths import TOOLS
from toolchain.projects.project import Project, write_json

RECIPE = "art/青峡/terrain.json"
HEIGHT = "art/青峡/海拔.png"
SMALL = "assets/山坡.png"
MAIN = "scenes/base.json"


def fir(file):
    # A small layered evergreen. Alternate long drooping tips with shorter
    # raised branches, leaving a few glimpses of bark between the skirts.
    bark = []
    crowns = [[], [], []]
    for i in range(7):
        a, b = 2 * pi * i / 7, 2 * pi * (i + 1) / 7
        p, q = (0.088 * cos(a), 0, 0.088 * sin(a)), (0.088 * cos(b), 0, 0.088 * sin(b))
        r, s = (p[0] * 0.5, 1.3, p[2] * 0.5), (q[0] * 0.5, 1.3, q[2] * 0.5)
        bark.extend([(p, r, s), (p, s, q)])
    for tier in range(5):
        y = 0.48 + 0.37 * tier
        radius = 0.75 - 0.108 * tier
        ring = []
        for i in range(14):
            angle = pi * i / 7 + 0.71 * tier
            r = radius * (0.78 + 0.15 * (-1) ** i + 0.1 * sin(i * 11 + tier))
            ring.append((r * cos(angle), y + 0.15 * (i % 2) + 0.055 * cos(i * 3 + tier), r * sin(angle)))
        for i, p in enumerate(ring):
            q = ring[i - 1]
            faces = crowns[2 if tier == 4 else 1 if (i + tier) % 3 else 0]
            faces.append(((0.06 * sin(tier), y + 0.92, 0.04 * cos(tier)), p, q))
            crowns[0].append(((0, y + 0.02, 0), q, p))
    model(file, ["4c3029", "184134", "276448", "5b8a52"], [bark, *crowns])


def fixture(work):
    if str(TOOLS / "python") not in sys.path:
        sys.path.insert(0, str(TOOLS / "python"))
    import numpy as np
    from PIL import Image

    root = work / "game"
    (root / "assets/scripts").mkdir(parents=True)
    (root / "assets/scripts/main.lua").write_text("return {update=function() end}", encoding="utf-8")
    write_json(
        root / "game.json",
        dict(id="valley", title="青峡", width=1024, height=576, scene=MAIN, script="assets/scripts/main.lua"),
    )
    z, x = np.mgrid[-32:32:129j, -64:64:257j]
    rng = np.random.default_rng(410)

    def detail(n):
        values = rng.uniform(-1, 1, (n, n * 2)).astype("f")
        return np.asarray(Image.fromarray(values).resize((257, 129), Image.Resampling.BICUBIC))

    stream = z - 5 * np.sin(0.14 * x) - 2.6 * np.cos(0.29 * x)
    width = 2.15 + 0.43 * np.cos(0.43 * x) + 0.14 * detail(12)
    bank = np.maximum(0, abs(stream) - width)
    warp = x + 3.5 * detail(6) + 1.7 * detail(15)
    ridge = 0.72 + 0.15 * np.sin(0.21 * warp + 0.18 * z) + 0.13 * np.cos(0.12 * x - 0.24 * z) + 0.13 * detail(9)
    ridge += 0.097 * detail(18) + 0.052 * detail(41) + 0.02 * detail(92)
    relief = 0.022 + 0.075 * np.tanh(bank * 0.75) + (1 - np.exp(-((bank / 15) ** 2))) * ridge
    terrain = np.where(relief > 0.78, 0.78 + 0.22 * np.tanh((relief - 0.78) / 0.22), relief)
    pine = "assets/pine.gltf"
    fir(root / pine)
    write_json(
        root / MAIN,
        dict(
            name="青峡",
            camera3d=dict(eye=[28, 21, 17], target=[-7, 3, -1], near=0.1, far=240, fov=40),
            environment=dict(
                sky="#497bad",
                horizon="#ffd5a0",
                ground="#796461",
                sun="#ffe3ae",
                direction=[-0.67, 0.57, 0.61],
                intensity=3.2,
                ambient="#94b4de",
                fogStart=32,
                fogEnd=98,
                shadowCascades=2,
                shadowSize=42,
                filmic=True,
                exposure=0.4,
                samples=4,
                ambientOcclusion=0.69,
                horizonOcclusion=True,
            ),
            entities=[dict(id="marker", position=[8, float(terrain[94, 144]) * 18, 15], mesh=dict(model=pine))],
        ),
    )
    folder = root / "art/青峡"
    folder.mkdir(parents=True)
    Image.fromarray(np.rint(65535 * terrain).astype(np.uint16)).save(root / HEIGHT)
    Image.fromarray(np.rint(255 * terrain[::2, ::2]).astype(np.uint8)).save(root / SMALL)
    Image.fromarray(np.rint(255 * np.exp(-((bank / 0.42) ** 2))).astype(np.uint8)).save(folder / "河道.png")
    freq = np.fft.fftfreq(128)
    wave = np.hypot(freq[:, None], freq)
    grain = np.fft.ifft2(np.fft.fft2(rng.normal(size=(128, 128))) / (1 + 36 * wave)).real
    tone = np.clip(np.rint(grain * 16 / grain.std()), -40, 40)
    Image.fromarray((tone[:, :, None] + [125, 119, 115]).astype(np.uint8)).save(folder / "岩层.png")
    Image.fromarray((tone + 128).astype(np.uint8)).save(folder / "碎石.png")
    recipe = {
        "height": "海拔.png",
        "size": [128, 18, 64],
        "origin": [-64, 0, -32],
        "tile": 64,
        "atlas": 128,
        "collision": True,
        "lod": {"distance": 52, "fade": 6, "error": 0.35, "step": 4},
        "layers": [
            {"name": "草坡", "albedo": "#88a655", "repeat": 5, "roughness": 0.84},
            {"name": "岩壁", "albedo": "岩层.png", "repeat": 9, "slope": [32, 90, 7], "relief": "碎石.png"},
            {"name": "河床", "albedo": "#218da6", "repeat": 2, "mask": "河道.png", "roughness": 0.18},
            {"name": "峰顶", "albedo": "#e8e3d9", "repeat": 4, "elevation": [14, 23, 1.8]},
        ],
    }
    write_json(root / RECIPE, recipe)
    return Project.load(str(root))
