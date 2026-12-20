"""One-sided surface samples in mesh space. No global Hausdorff claim."""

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


def _morton(values):
    # 10 bits per axis only affect box grouping; all distance tests retain
    # full precision and tied cells stay in original face order.
    scale = np.ptp(values, axis=0)
    normalized = (values - values.min(axis=0)) / np.where(scale > 0, scale, 1.0)
    x = np.minimum(1023.0, 1024 * normalized).astype(np.uint32)
    x = (x | x << 16) & 0x030000FF
    x = (x | x << 8) & 0x0300F00F
    x = (x | x << 4) & 0x030C30C3
    x = (x | x << 2) & 0x09249249
    return x[:, 0] | x[:, 1] << 1 | x[:, 2] << 2


def _tree(positions, faces):
    points = positions[faces]
    order = np.argsort(_morton(points.mean(axis=1)), kind="stable")
    low, high = points.min(axis=1)[order], points.max(axis=1)[order]
    layers = [(low, high)]
    while len(low) > 1:
        starts = np.arange(0, len(low), 2)
        low = np.minimum.reduceat(low, starts, axis=0)
        high = np.maximum.reduceat(high, starts, axis=0)
        layers.append((low, high))
    faces = faces[order]
    seed = np.full(len(positions), len(faces), dtype=np.int64)
    np.minimum.at(seed, faces.ravel(), np.repeat(np.arange(len(faces)), 3))
    return layers, faces, seed


def _nearest(points, anchors, positions, tree):
    layers, faces, seed = tree
    # Retained anchors are on the surface and provide an upper bound.
    ids = seed[anchors]
    if (ids == len(faces)).any():
        raise Problem("lod_topology", "A retained vertex no longer has an incident triangle.")
    best = np.full(len(points), np.inf)
    for candidates in ids.T:
        best = np.minimum(best, _distance(points, *(positions[k] for k in faces[candidates].T)))

    def visit(index, nodes, level):
        while len(nodes):
            low, high = layers[level]
            # A level with an odd number of nodes has one single-child parent.
            if len(low) % 2:
                index, nodes = index[nodes < len(low)], nodes[nodes < len(low)]
            # Bound temporary storage even for overlapping or long faces.
            if len(nodes) > 32768:
                for i in range(0, len(nodes), 32768):
                    visit(index[i : i + 32768], nodes[i : i + 32768], level)
                return
            q = points[index]
            error = np.maximum(np.maximum(0.0, low[nodes] - q), q - high[nodes])
            mask = _dot(error, error) < best[index]
            index, nodes = index[mask], nodes[mask]
            if not level:
                batch = faces[nodes]
                d = _distance(points[index], *(positions[k] for k in batch.T))
                np.minimum.at(best, index, d)
                return
            index = np.repeat(index, 2)
            nodes = (2 * nodes[:, None] + [0, 1]).ravel()
            level -= 1

    visit(np.arange(len(points)), np.zeros(len(points), dtype=np.int64), len(layers) - 1)
    if not np.isfinite(best).all():
        raise Problem("lod_pose", "Surface distances are outside the numeric range. Check transforms.")
    return best


def measure(positions, source, faces, mapping):
    """All used vertices and source triangle centroids. Unchanged samples have zero error."""
    p = positions.astype(np.float64, copy=False)
    if not np.isfinite(p).all():
        raise Problem("lod_pose", "Cannot measure a non-finite surface. Check animated transforms.")
    used = np.unique(source)
    displaced = used[used != mapping[used], None]
    changed = source[(mapping[source] != source).any(axis=1)]
    tree = _tree(p, faces) if len(displaced) else None
    samples = len(used) + len(source)
    total = 0.0
    peaks = {}
    for key, rows in (("vertexPeak", displaced), ("centroidPeak", changed)):
        peak = 0.0
        for i in range(0, len(rows), 4096):
            batch = rows[i : i + 4096]
            points = p[batch].mean(axis=1)
            distances = _nearest(points, mapping[batch], p, tree)
            peak = max(peak, float(distances.max()))
            total += float(distances.sum())
        peaks[key] = peak**0.5
    return dict(**peaks, sampleCount=samples, samplePeak=max(peaks.values()), sampleRms=(total / samples) ** 0.5)
