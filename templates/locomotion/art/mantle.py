"""Generate the rig accessory and a separate simulation surface in the same space."""

import argparse
from io import BytesIO
import math
from pathlib import Path
import sys


def cut(u, v, visual):
    # The top edge lies on the pin line. Curvature clears the upper arms.
    t = 2 * u - 1
    x = t * (0.149 + 0.218 * v**0.78)
    y = -0.96 * v + 0.083 * t * t * v**4
    z = -0.15 * v - 0.03 * math.sin(v * math.pi) - 0.015 * math.sin(t * math.pi * 3.5) * (0.15 + v) + 0.008 * t * t
    if visual:
        z += 0.007 * math.cos(12 * math.pi * u) * math.sin(v * math.pi)
    return (x, y, z)


def brocade():
    import numpy as np
    from PIL import Image

    height, width = 768, 512
    v, u = np.indices((height, width), dtype=float) + 0.5
    x = np.abs(2 * u / width - 1)
    y = v / height
    band = np.minimum(1 - x, (1 - y) * 2.9)
    seam = (band < 0.042) | ((band > 0.081) & (band < 0.10)) | (y < 0.018)
    # A two-tone eight-point star with a recessed thread and a split hem.
    b = y - 0.337
    ring = np.abs(x + np.abs(b * 2.42) - 0.51)
    star = np.sqrt(x / 0.34) + np.sqrt(np.abs(b) / 0.204) < 1.01
    rays = (x < 0.039) & (b > -0.235) & (b < 0.424)
    feathers = (x > 0.16) & (x < 0.69) & (np.abs((x - 2.94 * b) - 0.887) < 0.053)
    trim = (np.abs(0.968 - y - 0.158 * x) < 0.012) & (band > 0.115)
    small = np.abs(x + np.abs(y - 0.778) * 2.18 - 0.117) < 0.019
    gold = seam | star | rays | feathers | trim | small | (ring < 0.039)
    dark = (band < 0.12) | (x > 0.8) | ((ring < 0.107) & (ring > 0.07)) | (np.abs(0.975 - y - 0.158 * x) < 0.035)
    weave = 0.5 + 0.5 * np.cos(2 * math.pi * (u / 5 + v / 6))
    albedo = np.where(gold[..., None], [255, 190, 70], np.where(dark[..., None], [91, 9, 38], [157, 13, 42]))
    albedo = albedo * (0.967 + 0.055 * weave[..., None])
    orm = np.stack([np.full_like(u, 255), np.where(gold, 84, 171), np.where(gold, 194, 0)], axis=-1)
    dz = gold.astype(float) * 0.24 + 0.053 * weave
    dv, du = np.gradient(dz)
    n = np.stack([-du, dv, np.ones_like(u)], axis=-1)
    n = (n / np.linalg.norm(n, axis=-1, keepdims=True) + 1) * 127.5

    def encode(field):
        out = BytesIO()
        Image.fromarray(np.clip(np.rint(field), 0, 255).astype("uint8")).save(out, format="PNG")
        return out.getvalue()

    # One glTF texture serves two independent channels. Keep the gold
    # embroidery metallic while the pile on the red twill catches the rim.
    fiber = np.where(
        gold[..., None], [0, 0, 0, 0], np.where(dark[..., None], [192, 171, 207, 128], [255, 235, 223, 198])
    )
    mask = encode(fiber)
    return dict(
        texture=encode(albedo),
        orm=encode(orm),
        normal=encode(n),
        metallic=1,
        roughness=1,
        doubleSided=True,
        sheenColor=[0.68, 0.084, 0.134],
        sheenRoughness=0.74,
        sheenColorMap=mask,
        sheenRoughnessMap=mask,
    )


def tailor():
    from toolchain.assets import Mesh, SurfaceMesh, BinaryScene

    low = Mesh("Panel")
    nx, ny = 10, 16
    for j in range(ny):
        for i in range(nx):
            # Preserve a consistent winding across all material and UV splits.
            low.mat = "brass" if min(i, nx - i - 1, j, ny - j - 1) == 1 else "clay"
            corners = [(i / nx, j / ny), ((i + 1) / nx, j / ny), ((i + 1) / nx, (j + 1) / ny), (i / nx, (j + 1) / ny)]
            low.face([cut(*uv, False) for uv in corners], "ffffff")
    high = SurfaceMesh("Mantle")
    high.mat = "Twill"
    high.grid([[cut(i / 52, j / 72, True) for i in range(53)] for j in range(73)], "ffffff", uv_scale=(1, 1))
    return {
        "mantle_proxy.glb": BinaryScene(low).bytes(),
        "mantle.glb": BinaryScene(high, materials={"Twill": brocade()}).bytes(),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", type=Path, required=True, help="Ifscape source root")
    parser.add_argument("--out", type=Path, required=True, help="New folder")
    args = parser.parse_args()
    sys.path.insert(0, str(args.engine.resolve()))
    from toolchain.paths import TOOLS

    sys.path.insert(0, str(TOOLS / "python"))
    files = tailor()
    args.out.mkdir(parents=True)
    for name, data in files.items():
        (args.out / name).write_bytes(data)
