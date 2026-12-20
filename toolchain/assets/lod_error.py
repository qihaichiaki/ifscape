"""One-sided local surface samples in mesh space. No global Hausdorff claim."""

from __future__ import annotations

import numpy as np

from toolchain.projects.project import Problem

from .lod_reduce import _dot


def _distance(p, a, b, c):
    # Squared distance to the orthogonal projection if inside the triangle,
    # otherwise to the nearest point on its three finite edges.
    n = np.cross(b - a, c - a)
    nn = _dot(n, n)
    best = np.full(len(p), np.inf)
    inside = nn > 0
    for start, end in ((a, b), (b, c), (c, a)):
        d = end - start
        q = p - start
        inside &= _dot(np.cross(d, q), n) >= 0
        length = _dot(d, d)
        projected = q - d * (_dot(q, d) / np.where(length > 0, length, 1.0)).clip(0, 1)[:, None]
        best = np.minimum(best, _dot(projected, projected))
    return np.where(inside, _dot(p - a, n) ** 2 / np.where(nn > 0, nn, 1.0), best)


def _nearest(points, anchors, positions, faces, ids, count, start):
    # Limit the search at extraordinary vertices. Selecting a subset of the
    # surface can overestimate the distance, never understate a sample.
    best = np.full(len(points), np.inf)
    for side in anchors.T:
        offset = start[side]
        length = np.minimum(count[side], 20)
        index = np.repeat(np.arange(len(side)), length)
        x = np.arange(len(index)) + np.repeat(offset - np.cumsum(length) + length, length)
        triangles = faces[ids[x]]
        distance = _distance(points[index], *(positions[k] for k in triangles.T))
        np.minimum.at(best, index, distance)
    if not np.isfinite(best).all():
        raise Problem("lod_topology", "A retained vertex no longer has an incident triangle.")
    return best


def measure(positions, source, faces, mapping):
    """All used vertices and source triangle centroids. Unchanged samples have zero error."""
    p = positions.astype(np.float64, copy=False)
    f = faces.ravel()
    ids = np.argsort(f, kind="stable") // 3
    count = np.bincount(f, minlength=len(p))
    start = np.cumsum(count) - count
    used = np.unique(source)
    displaced = used[used != mapping[used], None]
    changed = source[(mapping[source] != source).any(axis=1)]
    samples = len(used) + len(source)
    total = 0.0
    peaks = {}
    for key, rows in (("vertexPeak", displaced), ("centroidPeak", changed)):
        peak = 0.0
        for i in range(0, len(rows), 4096):
            batch = rows[i : i + 4096]
            points = p[batch].mean(axis=1)
            distances = _nearest(points, mapping[batch], p, faces, ids, count, start)
            peak = max(peak, float(distances.max()))
            total += float(distances.sum())
        peaks[key] = peak**0.5
    return dict(**peaks, sampleCount=samples, samplePeak=max(peaks.values()), sampleRms=(total / samples) ** 0.5)
