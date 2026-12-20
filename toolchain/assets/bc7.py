"""Block-compress RGBA8 mips into native DDS (DXGI_FORMAT_BC7_UNORM).

A single line in RGBA space suits many material blocks. Try an independent
scalar channel when that model loses detail. Use only integer operations to
keep endpoint decisions independent of thread count and CPU math libraries.
"""

from __future__ import annotations

import struct

import numpy as np
from PIL import Image

_U64 = np.dtype("<u8")
_W4 = np.array([0, 4, 9, 13, 17, 21, 26, 30, 34, 38, 43, 47, 51, 55, 60, 64], dtype=np.int32)
_W2 = np.array([0, 21, 43, 64], dtype=np.int32)


def _dot(x, y):
    return np.einsum("...c,...c->...", x, y, dtype=np.int32, optimize=False)


def _indices(p, a, b, steps):
    d = b - a
    extent = np.maximum(_dot(d, d), 1)[:, None]
    distance = _dot(p - a[:, None, :], d[:, None, :])
    return ((distance * steps + extent // 2) // extent).clip(0, steps)


def _fit(p, weights):
    """Initialize from a covariance axis and refit both endpoints by least squares."""
    row = np.arange(len(p))
    centered = p - ((p.sum(1, dtype=np.int32) + 8) // 16)[:, None, :]
    channel = np.ptp(p, axis=1).argmax(1)
    axis = np.einsum("bn,bnc->bc", centered[row, :, channel], centered, dtype=np.int32, optimize=False)
    t = _dot(centered, axis[:, None, :])
    a = p[row, t.argmin(1)]
    b = p[row, t.argmax(1)]
    w = weights[_indices(p, a, b, len(weights) - 1)]
    s = w.sum(1, dtype=np.int32)[:, None]
    ss = _dot(w, w)[:, None]
    x = p.sum(1, dtype=np.int32)
    wx = np.einsum("bn,bnc->bc", w, p, dtype=np.int32, optimize=False)
    den = 16 * ss - s * s
    low = x * ss - wx * s
    high = low + 64 * (16 * wx - s * x)
    scale = np.maximum(den, 1)
    return (
        np.where(den > 0, (low + scale // 2) // scale, a).clip(0, 255),
        np.where(den > 0, (high + scale // 2) // scale, b).clip(0, 255),
    )


def _quantize(v):
    # Mode 6 shares the low bit across RGBA for each endpoint. Keep solid
    # opacity exact even when red, green and blue disagree on parity.
    odd = (v & 1).sum(1, dtype=np.int32) >= 2
    parity = np.where((v[:, 3] == 255) | (v[:, 3] == 0), v[:, 3] & 1, odd).astype(np.int32)
    return (v & 254) | parity[:, None]


def _error(p, a, b, w):
    color = (a[:, None, :] * (64 - w[:, :, None]) + b[:, None, :] * w[:, :, None] + 32) >> 6
    d = color - p
    return (d * d).sum(1, dtype=np.int32)


def _ordered(a, b, i, maximum):
    flip = i[:, 0] > maximum // 2
    return (np.where(flip[:, None], b, a), np.where(flip[:, None], a, b), np.where(flip[:, None], maximum - i, i))


def _fields(a, b, shift, bits):
    """Interleave corresponding endpoint components. Bit zero is the mode prefix."""
    result = np.zeros(len(a), dtype=_U64)
    for component in range(a.shape[1]):
        result |= a[:, component].astype(_U64) << shift
        shift += bits
        result |= b[:, component].astype(_U64) << shift
        shift += bits
    return result


def _pack(i, bits):
    return np.bitwise_or.reduce(i.astype(_U64) << (np.arange(16, dtype=_U64) * bits), axis=1)


def _mode6(p):
    a, b = _fit(p, _W4)
    a, b = _quantize(a), _quantize(b)
    a, b, i = _ordered(a, b, _indices(p, a, b, 15), 15)
    lo = _fields(a >> 1, b >> 1, 7, 7) | 64 | ((a[:, 0] & 1).astype(_U64) << 63)
    # Anchor index 0 is at most 7. P1 fits in the spare bit preceding it.
    hi = _pack(i, 4)
    hi = (hi & np.uint64(0xFFFFFFFFFFFFFFF0)) | (i[:, 0].astype(_U64) << 1) | (b[:, 0] & 1).astype(_U64)
    return lo, hi, _error(p, a, b, _W4[i])


def _mode5(p, channel):
    # A rotation can isolate a weakly correlated component of an ORM map,
    # a cutout's alpha or one component of a normal map.
    row = np.arange(len(p))
    scalar = p[row, :, channel].copy()
    p[row, :, channel] = p[:, :, 3]
    rgb = p[:, :, :3]
    a, b = _fit(rgb, _W2)
    a, b = (a & 254) | (a >> 7), (b & 254) | (b >> 7)
    a, b, i = _ordered(a, b, _indices(rgb, a, b, 3), 3)
    u, v = scalar.min(1)[:, None], scalar.max(1)[:, None]
    s = scalar[:, :, None]
    u, v, j = _ordered(u, v, _indices(s, u, v, 3), 3)
    error = np.concatenate((_error(rgb, a, b, _W2[i]), _error(s, u, v, _W2[j])), axis=1)
    error[row, channel], error[:, 3] = error[:, 3].copy(), error[row, channel]
    lo = _fields(a >> 1, b >> 1, 8, 7) | 32 | (((channel.astype(_U64) + 1) % 4) << 6)
    lo |= (u[:, 0].astype(_U64) << 50) | (v[:, 0].astype(_U64) << 58)
    # Both 2-bit index streams have a one-bit anchor. Pack 31 bits each.
    rgb_bits = (_pack(i, 2) & np.uint64(0xFFFFFFFC)) | (i[:, 0].astype(_U64) << 1)
    alpha_bits = (_pack(j, 2) & np.uint64(0xFFFFFFFC)) | (j[:, 0].astype(_U64) << 1)
    hi = (v[:, 0].astype(_U64) >> 6) | (rgb_bits << 1) | (alpha_bits << 32)
    return lo, hi, error


def _blocks(p):
    lo, hi, channels = _mode6(p)
    error = channels.sum(1, dtype=np.int32)
    retry = np.flatnonzero(error > 16 * 4 * 9)
    if len(retry):
        a, b, score = _mode5(p[retry], channels[retry].argmax(1))
        use = score.sum(1, dtype=np.int32) < error[retry]
        channels[retry[use]] = score[use]
        lo[retry[use]] = a[use]
        hi[retry[use]] = b[use]
    data = np.empty((len(p), 2), dtype=_U64)
    data[:, 0] = lo
    data[:, 1] = hi
    return data.tobytes(), channels


def _level(im):
    # Work in horizontal bands. Last blocks replicate edge texels for
    # non-power-of-two textures, including the 2x2 and 1x1 mip tail.
    block_width = (im.width + 3) // 4
    band = 4 * max(1, 8192 // block_width)
    for y in range(0, im.height, band):
        part = im.crop((0, y, im.width, min(y + band, im.height)))
        texels = np.asarray(part, dtype=np.uint8)
        if im.width % 4 or part.height % 4:
            texels = np.pad(texels, ((0, -part.height % 4), (0, -im.width % 4), (0, 0)), mode="edge")
        rows = texels.reshape(-1, 4, block_width, 4, 4).transpose(0, 2, 1, 3, 4)
        yield _blocks(rows.reshape(-1, 16, 4).astype(np.int32))


def dds(image, *, guard_quality=False):
    width, height = image.size
    levels = max(width, height).bit_length()
    top = ((width + 3) // 4) * ((height + 3) // 4) * 16
    header = struct.pack(
        "<4s7I44xII4s20xI16x5I",
        b"DDS ",
        124,
        0xA1007,
        height,
        width,
        top,
        0,
        levels,
        32,
        4,
        b"DX10",
        0x401008,
        98,
        3,
        0,
        1,
        1,
    )
    payload = bytearray(header)
    squared = np.zeros(4, dtype=np.int64)
    outliers = 0
    im = image.convert("RGBA")
    for level in range(levels):
        for band, errors in _level(im):
            payload.extend(band)
            if guard_quality and level == 0:
                # Limit channel-wise RMSE to 6/255 for RGB and 3/255 for
                # opacity. Averages alone can hide a tiny high-contrast mask.
                squared += errors.sum(0, dtype=np.int64)
                outliers += int(np.count_nonzero((errors[:, :3].max(1) > 16 * 18**2) | (errors[:, 3] > 16 * 10**2)))
                if squared[:3].max() > top * 36 or squared[3] > top * 9 or outliers * 1600 > top:
                    return None
        if level + 1 == levels:
            break
        size = tuple(max(1, n // 2) for n in im.size)
        # Match GL_RGBA8 storage. Packed material channels are independent,
        # so a zero alpha must never erase their other values during scaling.
        im = Image.merge("RGBA", [c.resize(size, Image.Resampling.BOX) for c in im.split()])
    return bytes(payload)
