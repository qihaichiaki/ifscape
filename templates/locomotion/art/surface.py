"""Create a seamless 1.75 m floor panel and a small facade tile for the skyline."""

import argparse
from pathlib import Path

import numpy as np
from PIL import Image


def panel():
    count = 256
    y, x = np.indices((count, count), dtype=float) + 0.5
    rng = np.random.default_rng(809)
    grit = rng.normal(size=x.shape)
    # Seam and fasteners meet their neighbours at both texture boundaries.
    u = np.minimum(x, count - x)
    v = np.minimum(y, count - y)
    edge = np.minimum(u, v)
    seam = np.exp(-((edge / 1.15) ** 2))
    bolt = np.hypot(u - 9, v - 9)
    rim = np.exp(-(((bolt - 2.15) / 0.85) ** 2))
    wear = 0.45 * np.cos(x * 4 * np.pi / count) + 0.55 * np.sin((2 * x + y) * 2 * np.pi / count)
    pores = np.maximum(grit - 1.9, 0)
    value = 0.87 + 0.016 * wear + 0.021 * grit - 0.44 * seam - 0.34 * rim - 0.09 * pores
    height = 0.00013 * grit - 0.006 * seam - 0.0024 * rim - 0.00056 * pores
    dx, dy = [(np.roll(height, -1, axis=i) - np.roll(height, 1, axis=i)) * count / 3.5 for i in (1, 0)]
    normal = np.stack([-dx, dy, np.ones_like(dx)], axis=-1)
    normal = 0.5 + 0.5 * normal / np.linalg.norm(normal, axis=-1, keepdims=True)
    # Distant architectural detail without extra draw calls or shadow casters.
    window = ((x % 32) > 2) & (y % 64 > 14) & (y % 64 < 53)
    pane = 0.42 + (y % 64) * 0.004 + rng.uniform(-0.06, 0.06, (4, 8))[y.astype(int) // 64, x.astype(int) // 32]
    facade = np.where(window, pane, np.where(y % 64 > 61, 0.71, 0.99))
    return {"panel": value, "panel_normal": normal, "facade": facade}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="New directory")
    args = parser.parse_args()
    args.output.mkdir()
    for name, data in panel().items():
        values = np.rint(np.clip(data, 0, 1) * 255).astype(np.uint8)
        Image.fromarray(values).save(args.output / (name + ".png"))
