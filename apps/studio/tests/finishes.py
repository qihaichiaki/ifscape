"""A small glazed vessel, with a separate gold lip and a brushed, textured undercoat."""

from io import BytesIO
import math

from browser import write_json, require, shot
from editing import command, inspect, point

SCENE = "scenes/vessels.json"
MODEL = "assets/silks/壶.glb"


def fixture(game, bone):
    import numpy as np
    from PIL import Image
    from toolchain.assets import BinaryScene, SurfaceMesh, Rig
    from toolchain.assets.ibl import bake

    def image(rgb):
        out = BytesIO()
        Image.fromarray(np.clip(rgb, 0, 255).astype("uint8")).save(out, format="PNG")
        return out.getvalue()

    # Revolve a Bezier profile with continuous normals and a split U seam.
    curve = [
        [(0.52, 0), (0.52, 0.12), (1.01, 0.43), (1.01, 1.14)],
        [(1.01, 1.14), (1.01, 1.80), (0.33, 1.98), (0.33, 2.38)],
        [(0.33, 2.38), (0.33, 2.62), (0.35, 2.75), (0.44, 2.86)],
        [(0.44, 2.86), (0.26, 2.86), (0.26, 2.81), (0.26, 2.68)],
        [(0.26, 2.68), (0.26, 2.30), (0.85, 2.00), (0.85, 1.12)],
    ]
    t = np.linspace(0, 1, 32, endpoint=False)
    weights = np.stack([(1 - t) ** 3, 3 * t * (1 - t) ** 2, 3 * t * t * (1 - t), t**3], axis=1)
    radius, height = np.concatenate([weights @ row for row in curve]).T[:, :, None]
    a = np.linspace(0, math.tau, 129)
    dr, dh = np.gradient(radius[:, 0])[:, None], np.gradient(height[:, 0])[:, None]

    def lathe(r, y):
        return np.stack([r * np.sin(a), np.broadcast_to(y, (len(y), len(a))), r * np.cos(a)], axis=2)

    mesh = SurfaceMesh("moon-flask")
    mesh.mat = "glaze"
    mesh.grid(lathe(radius, height), "ffffff", uv_scale=(1, 1), normals=lathe(dh, -dr))
    mesh.mat = "brass"
    for y, r, scale in ((2.84, 0.43, 0.035), (2.4, 0.329, 0.018), (0.036, 0.531, 0.036), (0.125, 0.575, 0.012)):
        mesh.sweep([(r * math.sin(x), y, r * math.cos(x)) for x in a], scale, "ffc277", sides=12)
    rig = Rig()
    rig.bone(bone, (0, 0, 0))
    v, u = np.mgrid[:512, :768] / np.array([512, 768])[:, None, None]
    theta = u * math.tau * 8
    wave = v + 0.002 * np.sin(theta) + 0.005 * np.sin(theta * 2 + v * 30)
    band = (wave > 0.17) & (wave < 0.232)
    # Repeated half-circles, offset by half a period between rows.
    foil = np.zeros_like(u, dtype=bool)
    for i in range(4):
        x = ((u * 30 + i * 0.5) % 1) - 0.5
        y = (wave - (0.167 + i * 0.018)) * 20
        foil |= (np.abs((np.hypot(x, y) + 0.036) % 0.094 - 0.047) < 0.02) & (y > 0) & (y < np.sqrt(0.5**2 - x**2))
    gilt = (foil & band) | (np.minimum(np.abs(wave - 0.165), np.abs(wave - 0.237)) < 0.002)
    grain = 0.98 + 0.018 * np.cos(480 * v + np.sin(theta)) + 0.012 * np.cos(29 * theta)
    glaze = (0.84 + 0.13 * np.cos((v - 0.18) * 13) + 0.02 * np.sin(theta + 17 * v)) * grain
    tone = np.where(gilt, 254, np.where(band, 130, 239 * glaze))
    texture = image(np.stack([tone, tone, tone], axis=2))
    coat = image(np.stack([np.where(band, 70, 245), v * 0, v * 0], axis=2))
    brush = image(np.stack([255 - 5 * v, 127 + 30 * np.sin(theta), np.where(band | gilt, 255, 158)], axis=2))
    material = dict(
        texture=texture,
        metallic=0.36,
        roughness=0.32,
        clearcoat=0.23,
        clearcoatRoughness=0.33,
        clearcoatMap=coat,
        anisotropy=0.1,
        anisotropyMap=brush,
        anisotropyRotation=math.pi / 8,
        ior=1.53,
    )
    model = BinaryScene(mesh, materials={"glaze": material}, rig=rig)
    (game.path / MODEL).write_bytes(model.bytes())
    y, x = np.mgrid[:64, :128]
    rgb = np.broadcast_to([0.11, 0.13, 0.2], (64, 128, 3)).copy()
    for loc, color in ((0.17, [4, 7, 9]), (0.54, [2, 4, 6]), (0.68, [12, 8, 4]), (0.88, [5, 3, 2])):
        rgb[(abs(x / 128 - loc) < 0.019) & (abs(y / 64 - 0.4) < 0.105)] = color
    (game.path / "assets/silks/art.ibl").write_bytes(bake(rgb, 64, samples=64))
    env = dict(
        ibl="assets/silks/art.ibl",
        iblIntensity=0.8,
        iblBackground=0,
        direction=[-0.8, 1, 0.5],
        intensity=1.8,
        shadows=True,
        ambientOcclusion=0.8,
        horizon="#182437",
        sky="#071021",
        ground="#10171f",
        haze=0,
        bloom=0.06,
        filmic=True,
    )
    rows = [
        dict(
            id="stand",
            position=[0, -0.2, 0],
            scale=[17, 0.4, 8],
            mesh=dict(model="@cube", color="#28313c", metallic=0.3, roughness=0.29),
        ),
        dict(
            id="wall",
            position=[0, 3, -3],
            scale=[17, 6, 0.2],
            mesh=dict(model="@cube", color="#243345", roughness=0.86),
        ),
        dict(id="key", position=[-2, 4, 3], light=dict(range=8, intensity=40, color="#ffeac2")),
        dict(id="rim", position=[2.5, 3, -1], light=dict(range=6, intensity=31, color="#86ccee")),
    ]
    for name, x, color, settings in (
        ("main", 0, "#64c3ae", {}),
        ("red", -2.65, "#da4c46", {"clearcoat": 1, "clearcoatRoughness": 0.15}),
        ("blue", 2.65, "#5d95c5", {"metallic": 0.66, "anisotropy": 0.9}),
    ):
        z = -1.1 if x else 0
        rows.append(
            dict(id=name, position=[x, 0, z], mesh=dict(model=MODEL, materials={"glaze": {"color": color, **settings}}))
        )
    write_json(
        game.path / SCENE,
        dict(name="窑色", camera3d=dict(eye=[0, 2.3, 8], target=[0, 1.35, 0], fov=27), environment=env, entities=rows),
    )


def switch(page, scene):
    page.click("#sceneChooser")
    page.click(f'.scene-item[data-path="{scene}"]')
    page.click("#switchScene")
    page.wait_for_selector("#modal", state="hidden")
    page.wait_for_selector("#busy", state="hidden")


def exercise(page, run, game, reports):
    switch(page, SCENE)
    base = inspect(run)
    stage = base["runtime"]["resources"]["gpu"]["stage"]
    require(stage.get("shadowMethod") != "dxr" or stage["layeredDraws"] >= 3, "missing layered surfaces")
    page.mouse.click(*point(page, 640, 360))
    page.wait_for_selector(".picked-surface img")
    page.click('[data-action="materials"]')
    page.click('[data-light-tab="layers"]')
    page.wait_for_selector('[data-open-map="clearcoatMap"] img')
    page.wait_for_selector('[data-open-map="anisotropyMap"] img')

    def field(key):
        return page.locator(f'[data-mat="{key}"]')

    require(field("ior").input_value() == "1.53", "lost glTF IOR")
    require("22.5°" in page.inner_text("#satinHint"), "missing model angle")
    field("ior").fill("0.2")
    page.wait_for_selector(".lighting-notice.error")
    field("ior").fill("1.64")
    field("clearcoat").fill("1")
    field("clearcoatRoughness").fill("0.09")
    field("anisotropy").fill("0.89")
    field("anisotropyRotation").fill("-90")
    page.click("#lightSplit")
    page.wait_for_selector("#lightFrame.paired")
    page.wait_for_selector("#lightApply:not(:disabled)")
    shot(page, reports / "lacquer.png")
    change = page.evaluate("""()=>{
      const pixels=name=>document.querySelector(name).getContext('2d').getImageData(470,150,340,450).data;
      const left=pixels('#lightBefore'),right=pixels('#lightAfter');
      return left.reduce((n,v,i)=>n+(Math.abs(v-right[i])>8),0);
    }""")
    if stage.get("shadowMethod") == "dxr":
        require(change > 1000, f"layer changes invisible {change}")
    page.click("#lightApply")
    page.wait_for_selector("#modal", state="hidden")
    record = run.op("materials", {"id": "main", "slot": "glaze"})["detail"]
    require(record["factors"]["clearcoat"]["value"] == 1, record)
    require(abs(record["factors"]["anisotropyRotation"]["value"] + 3 * math.pi / 8) < 1e-6, record)
    require(abs(record["settings"]["anisotropyRotation"] + math.pi / 2) < 1e-6, record)
    require(record["maps"]["anisotropyMap"]["current"]["file"] == MODEL, record)
    command(page, run, "undo")
    require(not inspect(run)["dirty"], "coating undo failed")
    switch(page, game.game["scene"])
