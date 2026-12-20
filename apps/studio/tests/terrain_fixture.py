"""A 16-bit mountain pass with a winding stream and rock ledges."""

from toolchain.projects.project import Project, write_json

RECIPE = "art/青峡/terrain.json"
HEIGHT = "art/青峡/海拔.png"
SMALL = "assets/山坡.png"
MAIN = "scenes/base.json"


def fixture(work):
    import numpy as np
    from PIL import Image

    root = work / "game"
    (root / "assets/scripts").mkdir(parents=True)
    (root / "assets/scripts/main.lua").write_text("return {update=function() end}", encoding="utf-8")
    write_json(
        root / "game.json",
        dict(id="valley", title="青峡", width=1024, height=576, scene=MAIN, script="assets/scripts/main.lua"),
    )
    write_json(
        root / MAIN,
        dict(
            name="Base",
            camera3d=dict(eye=[32, 38, 43], target=[0, 5, 0], near=0.1, far=240, fov=47),
            environment=dict(direction=[-0.67, -0.4, -0.57], intensity=2.7, ambient="#b1c8e5", fogStart=52, fogEnd=147),
            entities=[dict(id="marker", position=[0, 6.2, 0], mesh=dict(model="@sphere", color="#e1af6c"))],
        ),
    )
    z, x = np.mgrid[-32:32:129j, -64:64:257j]
    stream = z - 6 * np.sin(0.12 * x) - 2.6 * np.cos(0.29 * x)
    ridge = (1 - np.exp(-((stream / 15) ** 2))) * (
        0.6 + 0.2 * np.sin(0.24 * x + 0.11 * z) + 0.16 * np.cos(0.15 * x - 0.29 * z)
    )
    terrain = np.clip(
        0.02
        + ridge
        + 0.008 * np.sin(2 * z + x)
        + 0.035 * np.sin(0.59 * x) * np.cos(0.72 * z)
        + 0.06 * np.tanh((abs(stream) - 2) * 1.7),
        0,
        1,
    )
    folder = root / "art/青峡"
    folder.mkdir(parents=True)
    Image.fromarray(np.rint(65535 * terrain).astype(np.uint16)).save(root / HEIGHT)
    Image.fromarray(np.rint(255 * terrain[::2, ::2]).astype(np.uint8)).save(root / SMALL)
    Image.fromarray(np.rint(255 * np.exp(-((stream / 2.8) ** 4))).astype(np.uint8)).save(folder / "河道.png")
    u, v = np.mgrid[:128, :128] * (2 * np.pi / 128)
    grain = np.rint(7 * np.cos(6 * u + 5 * v) + 8 * np.cos(16 * u - 17 * v)).astype(np.int16)
    Image.fromarray((grain[:, :, None] + [127, 124, 102]).astype(np.uint8)).save(folder / "岩层.png")
    recipe = {
        "height": "海拔.png",
        "size": [128, 18, 64],
        "origin": [-64, 0, -32],
        "tile": 64,
        "atlas": 128,
        "collision": True,
        "lod": {"distance": 52, "fade": 6, "error": 0.35, "step": 4},
        "layers": [
            {"name": "草坡", "albedo": "#71914f", "repeat": 5, "roughness": 0.84},
            {"name": "岩壁", "albedo": "岩层.png", "repeat": 3, "slope": [32, 90, 7]},
            {"name": "河床", "albedo": "#916f4c", "repeat": 2, "mask": "河道.png", "roughness": 0.4},
            {"name": "峰顶", "albedo": "#e8e3d9", "repeat": 4, "elevation": [14, 23, 1.8]},
        ],
    }
    write_json(root / RECIPE, recipe)
    return Project.load(str(root))
