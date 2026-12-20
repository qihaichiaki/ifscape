"""Rebuild the native sheen lookup. Linear RGBA16F, two 64x64 planes, no image codecs."""

import argparse
from pathlib import Path
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from toolchain.paths import ROOT, TOOLS

sys.path.insert(0, str(TOOLS / "python"))
import numpy as np


def quadrature(n):
    x, w = np.polynomial.legendre.leggauss(n)
    return (x + 1) * 0.5, w * 0.5


def area(c, p, n=128):
    """Positive projected area of the complete, unmasked microsurface."""
    z, w = quadrature(n)
    a = c[..., None] * z
    b = np.sqrt((1 - c[..., None] ** 2) * (1 - z**2))
    arc = np.arccos(-np.minimum(a / np.maximum(1e-30, b), 1))
    azimuth = (arc * a + np.sqrt(np.maximum(b * b - a * a, 0))) / np.pi
    return np.sum(w * (p + 2) * (1 - z**2) ** (0.5 * p) * azimuth, axis=-1)


def row(c, r, n=96):
    """A(N.V), directional albedo and unnormalized first and second moments."""
    p = 1 / max(r, 0.075) ** 2
    # https://jcgt.org/published/0003/02/03/paper.pdf
    # Smith Lambda(c) = A(c)/c - 1. Keep A to avoid a singularity at grazing.
    av = area(c, p)
    light, w = quadrature(n)
    angle = light * np.pi
    y = light[None, :, None]
    x = np.sqrt(1 - y * y) * np.cos(angle)
    al = area(light, p)[None, :, None]
    v = c[:, None, None]
    dot = y * v + np.sqrt(1 - v * v) * x
    cos2 = (y + v) ** 2 / np.maximum(2 + 2 * dot, 1e-30)
    # D integrated over azimuth, combined with height-correlated Smith.
    d = (p + 2) * np.maximum(1 - cos2, 0) ** (0.5 * p)
    brdf = d * y / (4 * (av[:, None, None] * y + v * (al - y)))
    energy = brdf * w[None, :, None] * w
    return np.stack(
        [
            av,
            energy.sum((1, 2)),
            (energy * x).sum((1, 2)),
            (energy * y).sum((1, 2)),
            (energy * x * x).sum((1, 2)),
            (energy * y * y).sum((1, 2)),
            (energy * x * y).sum((1, 2)),
            (energy * (1 - x * x - y * y)).sum((1, 2)),
        ],
        axis=-1,
    )


def table(side=64):
    t = np.linspace(0, 1, side)
    c = t * t / (t * t + (1 - t) ** 2)
    rows = (np.sqrt(0.075) + (1 - np.sqrt(0.075)) * t) ** 2
    return np.stack([row(c, r) for r in rows])


def estimate(lut, c, r):
    side = len(lut)
    s = np.sqrt(c) / (np.sqrt(c) + np.sqrt(1 - c))
    ix = (side - 1) * s
    iy = (side - 1) * (np.sqrt(np.maximum(r, 0.075)) - np.sqrt(0.075)) / (1 - np.sqrt(0.075))
    x = np.clip(ix.astype(int), 0, side - 2)
    y = np.clip(iy.astype(int), 0, side - 2)
    wx = (ix - x)[:, None]
    wy = (iy - y)[:, None]
    return ((1 - wx) * lut[y, x] + wx * lut[y, x + 1]) * (1 - wy) + (
        (1 - wx) * lut[y + 1, x] + wx * lut[y + 1, x + 1]
    ) * wy


def verify(data):
    # Compare bilinear filtering of the half-float payload to a denser
    # integration, especially near the narrow rim and the normal axis.
    values = (
        np.frombuffer(data, dtype="<f2").reshape(2, 64, 64, 4).transpose(1, 2, 0, 3).reshape(64, 64, 8).astype(float)
    )
    c = np.sort(np.r_[np.linspace(0, 1, 65), 10 ** np.linspace(-5, -1, 24), 1 - 10 ** np.linspace(-5, -1, 24)])
    worst = np.zeros(8)
    for r in (0.075, 0.078, 0.102, 0.26, 0.353, 0.5, 0.61, 0.7, 0.92, 1.0):
        model = estimate(values, c, np.full_like(c, r))
        reference = row(c, r, 144)
        worst = np.maximum(worst, np.abs(model - reference).max(axis=0))
    if not np.all(worst < [0.01, 0.0035, 0.0005, 0.0003, 0.002, 0.001, 0.001, 0.002]):
        raise ValueError(f"Sheen interpolation error: {worst}")
    return worst


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, help="Write a new table. Omit to check the installed one.")
    args = parser.parse_args()
    if args.out:
        payload = table().reshape(64, 64, 2, 4).transpose(2, 0, 1, 3).astype("<f2").tobytes()
        error = verify(payload)
        with args.out.open("xb") as out:
            out.write(payload)
    else:
        error = verify((ROOT / "engine/src/rendering/dx12/sheen.bin").read_bytes())
    print("Peak absolute errors", error)
