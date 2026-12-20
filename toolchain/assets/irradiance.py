"""Read the native diffuse field without a renderer or numerical packages."""

import math
from pathlib import Path
import struct

HEADER = struct.Struct("<8s3I6fI")
SH = struct.Struct("<36f")
MOMENTS = struct.Struct("<512H")
STRIDE = SH.size + MOMENTS.size
LIMIT = 8192


def check_grid(grid, origin, spacing):
    if len(grid) != 3 or any(type(n) is not int or not 1 <= n <= 128 for n in grid) or math.prod(grid) > LIMIT:
        raise ValueError("Use 1..128 points per axis and at most 8192 points in total.")
    if len(origin) != 3 or any(not abs(v) <= 100000 for v in origin):
        raise ValueError("Use a finite origin within +/-100000 metres for the first point.")
    if len(spacing) != 3 or any(not 0.025 <= v <= 100 for v in spacing):
        raise ValueError("Use positive spacing from 0.025 to 100 metres on each axis.")


def inspect_field(path: Path, *, detail=False):
    """Points are x-fastest, then y, then z. Distance is limited to 1.25 cell diagonals."""
    with path.open("rb") as stream:
        header = stream.read(HEADER.size)
        if len(header) != HEADER.size:
            raise ValueError("Truncated .irradiance header.")
        magic, *v, size = HEADER.unpack(header)
        if magic != b"IFSCIR01" or size != 16:
            raise ValueError("Unsupported .irradiance format.")
        grid, origin, spacing = v[:3], v[3:6], v[6:]
        check_grid(grid, origin, spacing)
        count = math.prod(grid)
        data = stream.read(count * STRIDE + 1)
        if len(data) != count * STRIDE:
            raise ValueError("Invalid .irradiance data length.")
    result = {
        "grid": grid,
        "origin": origin,
        "spacing": spacing,
        "points": count,
        "relocated": 0,
        "inactive": 0,
        "bytes": HEADER.size + len(data),
        "visibilitySize": size,
    }
    if detail:
        result["samples"] = []
        scale = 1.25 * math.hypot(*spacing) / 65535
    for i in range(count):
        sh = SH.unpack_from(data, i * STRIDE)
        if any(not abs(value) <= 65504 for value in sh):
            raise ValueError(f"Invalid irradiance coefficient at point {i}.")
        # Padded components of SH rows 3..6 carry the real capture
        # position relative to the nominal cell, and a rejection flag.
        offset = list(sh[15:24:4])
        if sh[27] not in (0, 1) or any(abs(d) > 0.46 * step for d, step in zip(offset, spacing)):
            raise ValueError(f"Invalid irradiance placement at point {i}.")
        inactive = sh[27] == 1
        result["relocated"] += int(not inactive and any(offset))
        result["inactive"] += int(inactive)
        if detail:
            depths = MOMENTS.unpack_from(data, i * STRIDE + SH.size)[::2]
            result["samples"].append(
                {
                    "rgb": list(sh[:3]),
                    "near": min(depths) * scale,
                    "distance": sum(depths) * scale / len(depths),
                    "offset": offset,
                    "inactive": inactive,
                }
            )
    return result


def preview_field(info):
    """Display mean incoming radiance in horizontal slices, low to high, +z down."""
    import numpy as np
    from PIL import Image

    width, layers, height = info["grid"]
    values = np.array([s["rgb"] for s in info["samples"]], dtype=np.float32)
    color = np.maximum(0, values.reshape(height, layers, width, 3))
    srgb = np.rint(np.power(color / (1 + color), 1 / 2.2) * 255).astype("u1")

    def cost(columns):
        rows = math.ceil(layers / columns)
        empty = (columns * rows - layers) / layers
        return abs(math.log(columns * width / (rows * height))) + 2 * empty

    columns = min(range(1, layers + 1), key=cost)
    rows = math.ceil(layers / columns)
    image = Image.new("RGB", (columns * (width + 1) - 1, rows * (height + 1) - 1), (20, 20, 20))
    for layer in range(layers):
        image.paste(Image.fromarray(srgb[:, layer]), (layer % columns * (width + 1), layer // columns * (height + 1)))
    scale = max(1, min(48, 1024 // max(image.size)))
    return image.resize((image.width * scale, image.height * scale), Image.Resampling.NEAREST)
