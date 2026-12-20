"""A closed glass flacon with a patterned transmission map in a nonuniform light field."""

from io import BytesIO
import base64
import json
from browser import write_json, require, shot
from editing import command, inspect, point, save

SCENE = "scenes/flacons.json"
MODEL = "assets/silks/晶瓶.glb"


def fixture(game, bone, room, lights):
    import numpy as np
    from PIL import Image
    from toolchain.assets import BinaryScene, SurfaceMesh, Rig

    def shape(v, power):
        return np.sign(v) * np.abs(v) ** power

    # Capped superellipsoid. The two meridians on the UV seam coincide.
    angle = np.linspace(-np.pi, np.pi, 129)[None, :]
    latitude = np.linspace(-np.pi / 2, np.pi / 2, 65)[:, None]
    r = np.cos(latitude) ** 0.87
    r[[0, -1]] = 0
    a = shape(np.sin(angle), 0.94)
    b = shape(np.cos(angle), 0.94)
    a[:, [0, -1]] = 0
    ridges = 0.009 * np.sin(34 * angle) * np.sin(angle) ** 4
    xyz = np.stack(
        [
            0.99 * r * a * (1 + ridges),
            1.07 + 1.07 * shape(np.sin(latitude), 0.82) + angle * 0,
            0.74 * r * b * (1 + ridges),
        ],
        axis=2,
    )
    dy, dx = np.gradient(xyz, axis=(0, 1))
    dx[:, [0, -1]] = (xyz[:, 1:2] - xyz[:, -2:-1]) * 0.5
    normals = np.cross(dx, dy)
    normals[0] = [0, -1, 0]
    normals[-1] = [0, 1, 0]
    mesh = SurfaceMesh("flacon")
    mesh.mat = "crystal"
    mesh.grid(xyz, "ffffff", uv_scale=(1, 1), normals=normals)
    mesh.mat = "brass"
    for y1, y2, r1, r2 in [
        (2.105, 2.18, 0.29, 0.33),
        (2.18, 2.26, 0.26, 0.23),
        (2.26, 2.45, 0.23, 0.32),
        (2.45, 2.5, 0.34, 0.34),
        (2.5, 2.52, 0.32, 0.27),
    ]:
        mesh.sweep([(0, y1, 0), (0, y2, 0)], [r1, r2], "eec17e", sides=48, caps=True, reference=(1, 0, 0))
    mesh.mat = "jade"
    mesh.ellipsoid((0, 2.585, 0), (0.43, 0.155, 0.26), "226373", sides=36, layers=12)
    v, u = np.mgrid[:256, :512] / np.array([256, 512])[:, None, None]
    wave = v - 0.017 * np.sin(24 * np.pi * u)
    band = (np.abs(wave - 0.294) < 0.004) | (np.abs(wave - 0.314) < 0.005) | (np.abs(v - 0.735) < 0.011)
    mask = BytesIO()
    Image.fromarray(np.stack([np.where(band, 58, 255), v * 0, u * 0], axis=2).astype("uint8")).save(mask, format="PNG")
    material = dict(
        refraction=0.98,
        thickness=1.48,
        roughness=0.065,
        ior=1.47,
        metallic=0,
        attenuationColor=[0.19, 0.69, 0.73],
        attenuationDistance=1.85,
        refractionMap=mask.getvalue(),
    )
    mesh.mat = "brass"
    for y1, y2, r1, r2 in [(-0.035, 0.055, 0.63, 0.67), (0.055, 0.124, 0.67, 0.59), (0.124, 0.143, 0.62, 0.62)]:
        mesh.sweep([(0, y1, 0), (0, y2, 0)], [r1, r2], "6c4b35", sides=72, caps=True, reference=(1, 0, 0))
    rig = Rig()
    rig.bone(bone, (0, 0, 0))
    (game.path / MODEL).write_bytes(
        BinaryScene(
            mesh,
            materials={
                "crystal": material,
                "brass": dict(metallic=0.89, roughness=0.21),
                "jade": dict(roughness=0.14, clearcoat=1),
            },
            rig=rig,
        ).bytes()
    )
    rows = [
        dict(row, mesh=dict(row["mesh"], roughness=0.16, metallic=0.56, color="#354459"))
        if row["id"] == "stand"
        else row
        for row in lights
    ]
    for i in range(-20, 21):
        color = ["#725735", "#546271", "#6d808e", "#23546a", "#4b4d52"][i % 5]
        accent = [1.92, 1.15, 0.46] if i % 7 == 1 else [0, 0, 0]
        rows.append(
            dict(
                id=f"screen{i}",
                position=[i * 0.246, 2, -2.35],
                scale=[0.206, 5, 0.063],
                rotation=[0, 22, 0],
                mesh=dict(
                    model="@cube", color=color, roughness=0.53, metallic=0.48, materials={"*": dict(emission=accent)}
                ),
            )
        )
    for key, x, z, scale, yaw, attenuation in [
        ("main", 0, 0, 1, -7, None),
        ("oxblood", -2.04, -1, 0.86, 28, [0.88, 0.09, 0.035]),
        ("citrine", 2.05, -0.63, 0.74, -34, [1, 0.65, 0.16]),
    ]:
        material = {} if attenuation is None else {"crystal": dict(attenuationColor=attenuation)}
        rows.append(
            dict(
                id=key,
                position=[x, 0, z],
                rotation=[0, yaw, 0],
                scale=[scale] * 3,
                mesh=dict(model=MODEL, materials=material),
            )
        )
    write_json(
        game.path / SCENE,
        dict(
            name="晶瓶",
            camera3d=dict(eye=[0, 2.19, 7], target=[0, 1.24, 0], fov=28),
            environment=dict(room, shadows=True, reflections=0.88),
            entities=rows,
        ),
    )


def optical_samples(run, reports):
    """The same physical orientation under two different sets of neighboring radiances."""
    import numpy as np
    from PIL import Image

    def sheet(shape, angle):
        items = [
            {"material": dict(refraction=1 if angle else 0, emission=[0, 60 + i, 0] if angle else [80 + i, 0, 10])}
            for i in range(12)
        ]
        clear = dict(refraction=1, thickness=1, roughness=0.04, ior=1.5, metallic=0)
        items[5] = {"material": clear}
        items[6] = {"material": dict(clear, roughness=0.56)}
        items[9] = {"material": dict(roughness=0.21, metallic=0.33)}
        items[10] = {"material": dict(roughness=0.04, metallic=1, mirror=1)}
        rows = run.op("material.swatches", dict(items=items, shape=shape, angle=angle))["items"]
        return [base64.b64decode(rows[i]["image"].split(",")[-1]) for i in [5, 6, 9, 10]]

    for shape in ("sphere", "tile"):
        # Angle 360 uses a separate cache key and the same camera as 0.
        clear, rough, paint, mirror = sheet(shape, 0)
        require(sheet(shape, 360) == [clear, rough, paint, mirror], shape + " preview depends on its neighbors")
        values = []
        for title, data in (("clear", clear), ("frosted", rough)):
            (reports / ("glass-" + shape + "-" + title + ".png")).write_bytes(data)
            values.append(np.asarray(Image.open(BytesIO(data)).convert("RGB"), dtype=np.int16))
        require(
            np.count_nonzero(np.max(np.abs(values[0] - values[1]), axis=2) > 20) > 2000,
            shape + " cannot distinguish frosted glass",
        )


def exercise(page, run, game, reports):
    original = (game.path / MODEL).read_bytes()
    source = game.path / SCENE
    first = json.loads(source.read_bytes())
    stage = inspect(run)["runtime"]["resources"]["gpu"]["stage"]
    rays = stage.get("shadowMethod") == "dxr"
    if rays:
        import pixel_probe

        require(stage["refractions"]["enabled"] and stage["transmissiveDraws"] == 3, "missing optical geometry")
        optical_samples(run, reports)
        pixel_probe.trial(page, run, reports)
    page.mouse.click(*point(page, 640, 360))
    page.wait_for_selector(".picked-surface img")
    page.click('[data-action="materials"]')
    page.click('[data-light-tab="glass"]')
    page.wait_for_selector('[data-open-map="refractionMap"] img')
    require(page.input_value("#matSlot") == "crystal", "picked behind a refracting surface")
    require(page.input_value("[data-mat=refraction]") == "0.98", "lost KHR transmission")
    require(page.input_value("[data-mat=thickness]") == "1.48", "lost KHR volume")
    require(page.input_value("[data-mat=attenuationColor]") == "#79d8de", "linear color not converted to sRGB")

    def red():
        return page.locator("[data-mat=remaining]").first

    page.fill("[data-mat=attenuationColor]", "#8000ff")
    require(abs(float(red().input_value()) - 0.2158605) < 1e-6, "sRGB input treated as linear")
    red().fill("1.2")
    page.wait_for_selector(".lighting-notice.error")
    red().fill("0.52")
    page.click("[data-inherit-color]")
    require(red().input_value() == "0.19", "failed to recover model attenuation")
    page.wait_for_selector("#lightFrame[aria-busy=false]")
    require(page.is_disabled("#matReset") and page.is_disabled("#lightApply"), "clearing a tint left an empty slot")
    page.click('[data-glass="0"]')
    require(page.is_hidden("#glassSamples"), "thin sheet displayed volume absorption")
    page.click('[data-glass="3"]')
    page.fill("[data-mat=metallic]", "1")
    require(
        "纯金属" in page.inner_text("#glassHint") if rays else "D3D12" in page.inner_text("#glassHint"),
        "missing renderer warning",
    )
    page.fill("[data-mat=metallic]", "0")
    require(page.locator("#glassSamples i").count() == 3, "missing optical path lengths")
    page.click("#lightSplit")
    page.wait_for_selector("#lightFrame.paired")
    page.wait_for_selector("#lightApply:not(:disabled)")
    shot(page, reports / "glass.png")
    page.click('[data-open-map="refractionMap"]')
    page.click('[data-channel="r"]')
    page.wait_for_selector(".map-hero img")
    page.fill(".map-search input", "wave.png")
    page.click('[data-choose-map="assets/silks/wave.png"]')
    page.click("[data-back]")
    page.wait_for_selector("#lightApply:not(:disabled)")
    page.click("#lightApply")
    page.wait_for_selector("#modal", state="hidden")
    record = run.op("materials", dict(id="main", slot="crystal"))["detail"]
    material = record["settings"]
    require(material["attenuationColor"] == [0.92, 0.35, 0.04] and material["attenuationDistance"] == 1, material)
    require(
        record["maps"]["refractionMap"]["channels"] == "r"
        and record["maps"]["refractionMap"]["current"]["file"] == "assets/silks/wave.png",
        material,
    )
    require(material["refraction"] == 1 and material["ior"] == 1.54 and not material.get("transmission"), material)
    change = run.op("material.compare", dict(point=[640, 360], material=None))
    require(change["pick"]["surface"]["material"] == "crystal", change)
    if rays:
        require(change["difference"]["pixels"] > 20000, "real glass preview did not reach the draft")
    save(page, run)
    saved = next(row for row in json.loads(source.read_bytes())["entities"] if row["id"] == "main")
    require(saved["mesh"]["materials"]["crystal"] == material, "glass settings not persisted")
    command(page, run, "undo")
    save(page, run)
    require(
        json.loads(source.read_bytes()) == first and (game.path / MODEL).read_bytes() == original, "glass undo failed"
    )
