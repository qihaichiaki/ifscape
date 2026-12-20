"""Bound selected placement streams without allocating a scene object per instance."""

from math import inf, isfinite

from toolchain.assets.instances import HEADER, RECORD, array_backend
from .transforms import rotation

BLOCK = 16384


def blocks(file, count):
    # inspect_instances already checked every field. Read only as far as
    # the checked count, even if an external author is replacing the file.
    with file.open("rb") as stream:
        stream.seek(HEADER.size)
        while count:
            n = min(BLOCK, count)
            data = stream.read(n * RECORD.size)
            if len(data) != n * RECORD.size:
                raise ValueError("Truncated .instances records")
            yield data
            count -= n


def scalar(file, count, low, high):
    lo, hi = [inf] * 3, [-inf] * 3
    for data in blocks(file, count):
        for row in RECORD.iter_unpack(data):
            axes = rotation(row[3:6])
            for k in range(3):
                a = b = row[k]
                for j in range(3):
                    f = axes[j][k] * row[6 + j]
                    x, y = low[j] * f, high[j] * f
                    a += min(x, y)
                    b += max(x, y)
                lo[k], hi[k] = min(lo[k], a), max(hi[k], b)
    return [lo, hi]


def vectorized(np, file, count, low, high):
    # One Euler column per local axis. A transformed box has centre
    # t + M c and half-extents |M| h; no per-corner Python loop.
    lo, hi = np.full(3, inf), np.full(3, -inf)
    center = (np.asarray(low) + high) * 0.5
    half = (np.asarray(high) - low) * 0.5
    for block in blocks(file, count):
        rows = np.frombuffer(block, dtype="<f4").reshape((-1, RECORD.size // 4))[:, :9].astype(np.float64)
        angles = np.deg2rad(rows[:, 3:6].T)
        i, j, k = np.sin(angles)
        a, b, c = np.cos(angles)
        matrix = np.array(
            [
                [c * b, k * b, -j],
                [c * j * i - k * a, k * j * i + c * a, b * i],
                [c * j * a + k * i, k * j * a - c * i, b * a],
            ]
        )
        matrix *= rows[:, 6:].T[:, None, :]
        point = rows[:, :3].T + np.einsum("ijk,i->jk", matrix, center)
        radius = np.einsum("ijk,i->jk", np.abs(matrix), half)
        lo = np.minimum(lo, (point - radius).min(axis=1))
        hi = np.maximum(hi, (point + radius).max(axis=1))
    return [lo.tolist(), hi.tolist()]


def bound(file, count, box):
    np = array_backend(count, cold=32768)
    result = vectorized(np, file, count, *box) if np is not None else scalar(file, count, *box)
    if not all(isfinite(v) for row in result for v in row):
        raise ValueError("Invalid placement bounds")
    return result
