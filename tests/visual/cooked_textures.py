"""BC7 independent decoder, glTF and Windows sampler parity, including damaged mips."""

from __future__ import annotations

import argparse
import base64
import hashlib
from io import BytesIO
from pathlib import Path
import struct
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tests.support.host import require
from toolchain.paths import TOOLS
from toolchain.projects.project import Project, build, write_json
from toolchain.sessions.runner import execute

sys.path.insert(0, str(TOOLS / "python"))
import numpy as np
from PIL import Image
from toolchain.assets import BinaryScene, SurfaceMesh, cooked
from toolchain.assets.bc7 import dds


def png(pixels):
    target = BytesIO()
    Image.fromarray(pixels.astype(np.uint8)).save(target, format="PNG")
    return target.getvalue()


def plate(image):
    mesh = SurfaceMesh("plate")
    mesh.mat = "sample"
    mesh.face([(-1, -1, 0), (1, -1, 0), (1, 1, 0), (-1, 1, 0)], "ffffff", uv=[(0, 0), (1, 0), (1, 1), (0, 1)])
    return BinaryScene(mesh, materials={"sample": {"texture": image, "unlit": True}}).bytes()


def fixture(root):
    art = root / "assets/tiles"
    art.mkdir(parents=True, exist_ok=True)
    y, x = np.mgrid[:189, :257]
    image = png(np.stack([23 + x // 2, 200 - y // 2, 55 + y // 2, 255 + 0 * x], axis=-1))
    (art / "瓦.png").write_bytes(image)
    (art / "copy.png").write_bytes(image)
    noise = np.random.default_rng(2026).integers(0, 256, (128, 128, 3), dtype="u1")
    (art / "raw.png").write_bytes(png(noise))
    (art / "tiny.png").write_bytes(png(noise[:32, :32]))
    (art / "plate.glb").write_bytes(plate(image))
    write_json(
        art / "embedded.gltf",
        {
            "asset": {"version": "2.0"},
            "images": [{"uri": "data:image/png;base64," + base64.b64encode(image).decode("ascii")}],
        },
    )
    write_json(
        root / "game.json",
        dict(
            id="tiles",
            title="Image upload",
            width=512,
            height=224,
            scene="scenes/test.json",
            script="assets/scripts/main.lua",
        ),
    )
    (root / "assets/scripts").mkdir(exist_ok=True)
    (root / "assets/scripts/main.lua").write_text("return {update=function(c) end}\n", encoding="utf-8")
    env = dict(shadows=False, ambientOcclusion=0, fxaa=False, bloom=0, vignette=0, fogStart=30, fogEnd=60)
    camera = dict(eye=[0, 0, 8], target=[0, 0, 0], height=4, ortho=True)
    objects = [dict(id="embed", position=[-3.3, 0, 0], mesh=dict(model="assets/tiles/plate.glb"))]
    for index, name in enumerate(("瓦", "copy", "raw")):
        objects.append(
            dict(
                id=f"plate{index}",
                position=[index * 2.2 - 1.1, 0, 0],
                scale=[2, 2, 0.2],
                mesh=dict(model="@cube", unlit=True, texture=f"assets/tiles/{name}.png"),
            )
        )
    write_json(root / "scenes/test.json", dict(name="test", environment=env, camera3d=camera, entities=objects))
    return Project.load(str(root))


def prepare(project):
    assets = project.path / "assets"
    hashes = {
        p.relative_to(project.path).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in (assets / "tiles").iterdir()
    }
    images = cooked.plan(project, hashes)
    require(len(images) == 5 and len(set(images.values())) == 2, images)
    samples = {name: cooked.encode(project, name, digest) for name, digest in images.items()}
    require(samples["assets/tiles/raw.png"] is None, "independent high-frequency channels must fall back")
    value = samples["assets/tiles/瓦.png"]
    require(
        value and all(encoded == value for encoded in samples.values() if encoded is not None), "different containers"
    )
    with Image.open(BytesIO(value)) as decoded:
        require(decoded.size == (257, 189), decoded.size)
        error = np.abs(
            np.array(decoded.convert("RGBA"), dtype=np.int16)
            - np.array(Image.open(assets / "tiles/瓦.png"), dtype=np.int16)
        )
        require(error.max() <= 4, ("bad BC7 decode", error.max()))
    w, h, offset = 257, 189, 148
    while True:
        offset += ((w + 3) // 4) * ((h + 3) // 4) * 16
        if w == 1 and h == 1:
            break
        w, h = max(w // 2, 1), max(h // 2, 1)
    require(len(value) == offset and struct.unpack_from("<I", value, 28)[0] == 9, "bad mip sizes")
    # Force the independent scalar mode, including the two shortened anchor
    # indices, and cross-check with Pillow's separate DDS implementation.
    y, x = np.mgrid[:64, :80]
    rgba = np.stack([(x % 2) * 255, (y % 2) * 255, x * 0, x * 0 + 255], axis=-1).astype("u1")
    scalar = dds(Image.fromarray(rgba))
    require((scalar[148] & 63) == 32, "fixture did not use BC7 mode 5")
    require(np.abs(np.array(Image.open(BytesIO(scalar)), dtype=np.int16) - rgba).max() <= 1, "bad rotation or index")
    return images, value


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--reports", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=4)
    args = parser.parse_args()
    work, reports = args.work.absolute(), args.reports.absolute()
    project = fixture(work / "fixture")
    images, payload = prepare(project)
    binary = build(project, "windows", work / "build", clean=False, no_build=False, quiet=True, jobs=args.jobs)

    def frame(name, backend="auto"):
        record = execute(
            project,
            "windows",
            binary,
            dict(windowsRenderer=backend, steps=[dict(op="capture", name="scene")]),
            reports / name,
            timeout=90,
            render=True,
        )
        require(record["ok"] and not any(record["released"].values()), record.get("errors"))
        write_json(reports / name / "result.json", record)
        with Image.open(reports / name / "scene.png") as im:
            return record["final"]["resources"], np.array(im.convert("RGB"), dtype=np.float32)

    original, reference = frame("source")
    gpu = original["gpu"]
    require(gpu["textureAliases"] == 1 and original["residentBytes"] < original["bytes"], "duplicate upload")
    # Exercise the 8K axis on embedded PNGs without requiring a 341 MiB
    # allocation on every test GPU. Keep the BC7 fixture unchanged.
    model = binary / "data/assets/tiles/plate.glb"
    initial = model.read_bytes()
    try:
        model.write_bytes(plate(png(np.full((64, 8192, 3), [12, 96, 220], dtype="u1"))))
        wide, _ = frame("wide")
        largest = wide["gpu"]["largestTexture"]
        require(largest == {"width": 8192, "height": 64, "count": 1}, largest)
    finally:
        model.write_bytes(initial)
    if not gpu["device"]["compute"]:
        print("Validated source path without BC7 support.")
        return
    store = binary / "data/engine/cooked/textures"
    write_json(
        store / "index.json",
        {
            "format": "ifscape.textures/1",
            "recipe": cooked.recipe(),
            "images": images,
            "fallback": [images["assets/tiles/raw.png"]],
        },
    )
    dds_file = store / (images["assets/tiles/瓦.png"] + ".dds")
    dds_file.write_bytes(payload)
    cooked_state, output = frame("cooked")
    cooked_gpu = cooked_state["gpu"]
    stats = cooked_gpu["cookedTextures"]
    require(stats["textures"] == 1 and stats["mipLevels"] == 9 and len(stats["sources"]) == 3, stats)
    require(not stats["failed"] and stats["qualityFallbacks"] == 1 and cooked_gpu["textureAliases"] == 2, stats)
    require(
        "assets/tiles/raw.png" in cooked_state["files"] and "assets/tiles/瓦.png" not in cooked_state["files"],
        "source used for a compressed image",
    )
    require(cooked_gpu["textureBytesEstimate"] < gpu["textureBytesEstimate"], "no VRAM saving")
    delta = np.abs(reference - output)
    require(delta.mean() < 1.5 and np.array_equal(output[:, 392:], reference[:, 392:]), ("degradation", delta.mean()))
    for key, bad in (
        ("truncated", payload[:-8]),
        ("invalid", payload[:16] + bytes([255]) * 4 + payload[20:]),
        ("mode", payload[:148] + bytes([0]) + payload[149:]),
    ):
        dds_file.write_bytes(bad)
        state, recovered = frame(key)
        require(state["gpu"]["cookedTextures"]["failed"] == 1 and np.array_equal(reference, recovered), key)
    dds_file.write_bytes(payload)
    print("BC7", stats["bytes"], "bytes, screen MAE", float(delta.mean()), "recovered 3 invalid chains")


if __name__ == "__main__":
    main()
