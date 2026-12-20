"""A small glazed vessel, with a separate gold lip and a brushed, textured undercoat."""

from io import BytesIO
import json
import math

from browser import cli, write_json, require, shot
from editing import command, inspect, point

SCENE = "scenes/vessels.json"
MODEL = "assets/silks/壶.glb"


def fixture(game, bone):
    import numpy as np
    from PIL import Image
    from toolchain.assets import BinaryScene, SurfaceMesh, Rig
    from toolchain.assets.ibl import bake

    finishes = {
        "青瓷": {"color": "#74cbbf", "clearcoat": 0.75, "roughness": 0.14},
        "鎏金": {"color": "#f5bb6a", "metallic": 1, "roughness": 0.23, "anisotropy": 0.62},
        "百褶银": {"color": "#ddddff", "metallic": 1, "roughness": 0.57, "anisotropy": 0.88},
        "赤铜": {"color": "#db643f", "metallic": 0.86, "roughness": 0.28},
        "绛紫": {"color": "#964580", "roughness": 0.54, "clearcoat": 0.35},
        "石蓝": {"color": "#2a5c8f", "roughness": 0.82},
    }
    for name, material in finishes.items():
        write_json(game.path / "assets" / "釉料" / (name + ".material.json"), material)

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
    fibers = image(np.stack([tone, tone, tone, np.where(gilt, 0, 201)], axis=2))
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
        sheenColor=[0.09, 0.12, 0.27],
        sheenRoughness=0.51,
        sheenColorMap=fibers,
        sheenRoughnessMap=fibers,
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
    import glass

    glass.fixture(game, bone, env, rows)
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


def exercise(page, run, game, reports, build):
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
    page.wait_for_selector('[data-open-map="sheenColorMap"] img')

    def field(key):
        return page.locator(f'[data-mat="{key}"]')

    require(field("ior").input_value() == "1.53", "lost glTF IOR")
    require(
        field("fiber").last.input_value() == "0.27" and field("sheenRoughness").input_value() == "0.51",
        "lost glTF sheen",
    )
    field("sheenColor").fill("#ffffff")
    require(float(field("fiber").first.input_value()) == 1, "picker did not write linear RGB")
    page.click('[data-inherit-color="sheenColor"]')
    require(field("fiber").first.input_value() == "0.09", "cannot restore sheen")
    field("fiber").first.fill("0.73")
    field("sheenRoughness").fill("0.63")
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
    require(
        record["factors"]["sheenColor"]["value"] == [0.73, 0.12, 0.27]
        and record["factors"]["sheenRoughness"]["value"] == 0.63,
        record,
    )
    a, b = record["maps"]["sheenColorMap"], record["maps"]["sheenRoughnessMap"]
    require(
        a["current"] == b["current"] and a["space"] == "srgb" and b["space"] == "linear" and b["channels"] == "a",
        record,
    )
    require(abs(record["factors"]["anisotropyRotation"]["value"] + 3 * math.pi / 8) < 1e-6, record)
    require(abs(record["settings"]["anisotropyRotation"] + math.pi / 2) < 1e-6, record)
    require(record["maps"]["anisotropyMap"]["current"]["file"] == MODEL, record)
    command(page, run, "undo")
    require(not inspect(run)["dirty"], "coating undo failed")
    compare(page, run, game, reports, build)
    if stage.get("shadowMethod") == "dxr":
        import pixel_probe

        pixel_probe.parity(run, game, reports, build, SCENE)
    shared(page, run, game, reports)
    import glass

    switch(page, glass.SCENE)
    glass.exercise(page, run, game, reports)
    switch(page, game.game["scene"])


def compare(page, run, game, reports, build):
    initial = inspect(run)
    page.click('[data-action="materials"]')
    page.click('[data-light-tab="library"]')
    page.fill("#matSearch", "釉料")
    page.wait_for_selector('[data-bind$="赤铜.material.json"] img')
    page.click('[data-bind$="赤铜.material.json"]')
    # Switching the tab immediately must not drop the new reference.
    page.click('[data-light-tab="surface"]')
    page.fill("[data-mat=roughness]", "0.185")
    page.wait_for_selector("#lightApply:not(:disabled)")
    page.wait_for_selector("#lightFrame[aria-busy=false]")
    page.click("#matDelta")
    page.wait_for_selector("#matDeltaLayer:visible")
    shot(page, reports / "material-difference.png")
    with page.expect_download() as event:
        page.click("#matPair")
    pair = reports / "material-pair.png"
    event.value.save_as(pair)
    page.fill("[data-mat=roughness]", "0.2")
    page.wait_for_selector("#matDeltaLayer[hidden]", state="attached")
    page.keyboard.press("Escape")
    page.wait_for_selector("#modal", state="hidden")
    args = dict(view="game", point=[640, 360], material=dict(source="assets/釉料/赤铜.material.json", roughness=0.185))
    compare = ["--op", "material.compare", "--args", json.dumps(args, ensure_ascii=False)]
    agent = reports / "material-agent.png"
    reply = run.cli("op", *compare, "--out", str(agent))
    require(
        reply["pick"]["surface"]["material"] == "glaze"
        and reply["changes"] == [{"path": "/entities/main/mesh/materials/glaze", "value": args["material"]}],
        reply,
    )
    require(reply["difference"]["pixels"] > 1000 and pair.read_bytes() == agent.read_bytes(), "Studio/CLI mismatch")
    conflict = run.cli("op", *compare, "--out", str(agent), code=1)
    require(conflict["error"]["code"] == "bad_output", "overwrote an existing capture")
    same = run.op("material.compare", dict(changes=reply["changes"], view="game"))
    require(
        same["beforeSha256"] == reply["beforeSha256"] and same["afterSha256"] == reply["afterSha256"], "batch mismatch"
    )
    control = run.op("material.compare", dict(id="main", slot="glaze", patch={"color": "#64c3ae"}))
    require(not control["difference"]["pixels"] and "png" not in control, "spurious material difference")
    patch = run.op("material.compare", dict(point=[640, 360], patch={"roughness": 0.4}))
    require(patch["changes"][0]["value"] == {"color": "#64c3ae", "roughness": 0.4}, "patch lost existing tint")
    stale = run.op("material.compare", {**args, "ticks": 1}, code=1)
    require(stale["error"]["code"] == "stale_frame", stale)
    unchanged = inspect(run)
    for field in ("revision", "ticks", "frame", "content", "stamp", "dirty", "selection"):
        require(unchanged[field] == initial[field], ("trial mutated scene", field))
    require(unchanged["runtime"]["entities"] == initial["runtime"]["entities"], "trial altered live entities")
    # No Studio tab, no browser process or collaboration grant for the second player.
    target = reports / "material-headless.png"
    record = dict(**args, scene=SCENE, ticks=19, recording={"steps": [{"op": "advance", "frames": 19}]})
    offline = cli(
        "studio",
        "project",
        game.path,
        "--op",
        "material.compare",
        "--args",
        json.dumps(record, ensure_ascii=False),
        "--out",
        target,
        "--no-build",
        "--build-dir",
        build,
        env=run.env,
        entry=run.entry,
    )
    require(
        offline["ticks"] == 19 and target.read_bytes() == pair.read_bytes(),
        "headless compare changed the same static scene",
    )


def shared(page, run, game, reports):
    original = (game.path / SCENE).read_bytes()
    target = "assets/釉料/青瓷.material.json"
    prior = (game.path / target).read_bytes()
    tests = {
        "items": [
            {"file": target},
            {"material": {"source": target}},
            {"material": {"source": target, "roughness": 0.9}},
        ]
    }
    sheet = run.op("material.swatches", tests)
    require(
        sheet["items"][0]["image"] == sheet["items"][1]["image"] != sheet["items"][2]["image"], "material contact sheet"
    )
    repeat = run.op("material.swatches", tests)
    require(repeat["stats"]["hits"] == 2, repeat["stats"])
    name = "汝窑/" + run.sid[:8]
    file = "assets/materials/" + name + ".material.json"
    path = game.path / file

    def open_library():
        page.click('[data-light-tab="library"]')
        page.fill("#matSearch", "釉料")
        page.wait_for_selector(".mat-swatches img")

    def confirm():
        page.click("[data-confirm]:not(:disabled)")
        page.wait_for_selector("#modal", state="hidden", timeout=30000)
        page.wait_for_selector("#busy", state="hidden")

    def trial():
        page.click('[data-action="materials"]')
        page.wait_for_selector("[data-mat=roughness]")

    def linked():
        return run.op("material.read", dict(file=file))

    trial()
    open_library()
    require(page.locator(".mat-swatches img").count() == 6, "incomplete shelf")
    shot(page, reports / "surface-library.png")
    page.click('[data-bind$="青瓷.material.json"]')
    page.wait_for_selector("[data-unlink]")
    page.click('[data-light-tab="surface"]')
    page.fill("[data-mat=roughness]", "0.156")
    open_library()
    page.wait_for_selector("[data-inherit=roughness]")
    page.click("[data-shape]")
    page.click("[data-turn]")
    page.wait_for_selector(".mat-swatches img")
    shot(page, reports / "surface-tile.png")
    page.fill("#matDestination", name)
    page.click("[data-save-as]")
    page.wait_for_selector("[data-confirm]:not(:disabled)")
    require(not path.exists(), "unconfirmed file reached disk")
    confirm()
    initial = path.read_bytes()
    require(linked()["total"] == 1, "new material has no scene usage")
    require(
        run.op("materials", {"id": "main", "slot": "glaze"})["detail"]["settings"] == {"source": file},
        "flattened binding",
    )
    trial()
    require(page.input_value("[data-mat=roughness]") == "0.156", "trial ignored shared roughness")
    page.fill("[data-mat=roughness]", "0.87")
    page.click('[data-light-tab="library"]')
    page.click("[data-update]")
    page.wait_for_selector("[data-confirm]:not(:disabled)")
    page.click("[data-cancel]")
    require(path.read_bytes() == initial, "cancelled update reached disk")
    page.click("[data-update]")
    confirm()
    require(linked()["material"]["roughness"] == 0.87, "shared update not applied")
    trial()
    page.click('[data-light-tab="library"]')
    page.click("[data-backup]")
    confirm()
    require(path.read_bytes() == initial, "restore was not byte-exact")
    command(page, run, "undo")
    require(linked()["total"] == 0 and path.is_file(), "undo removed the independent asset")
    command(page, run, "redo")
    require(linked()["total"] == 1, "redo lost shared reference")
    command(page, run, "undo")
    command(page, run, "select", {"ids": ["red", "blue", "main"]})

    def slots():
        entities = inspect(run)["document"]["values"]["entities"]
        return {k: entities[k]["mesh"]["materials"]["glaze"] for k in ("red", "blue", "main")}

    def batch():
        trial()
        page.check("#matBatch")
        open_library()

    def apply():
        page.click("#lightApply:not(:disabled)")
        page.wait_for_selector("#modal", state="hidden")

    before = slots()
    batch()
    page.check("[data-keep]")
    page.click('[data-bind$="青瓷.material.json"]')
    page.wait_for_selector("[data-unlink]")
    apply()
    require(slots() == {name: {**row, "source": target} for name, row in before.items()}, "batch lost local slots")
    batch()
    page.click("[data-unlink]")
    apply()
    base = run.op("material.read", {"file": target})["material"]
    require(slots() == {name: {**base, **row} for name, row in before.items()}, "unlink lost individual tints")
    command(page, run, "undo")
    command(page, run, "undo")
    require(slots() == before and not inspect(run)["dirty"], "batch undo changed scene")
    require(
        (game.path / SCENE).read_bytes() == original and (game.path / target).read_bytes() == prior,
        "library edited sources",
    )
