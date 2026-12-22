"""Author virtual contacts on triangulated surfaces in bind space."""

import numpy as np


def closest_surface(positions, triangles, points):
    """Return vertex triples and barycentrics of the closest point to each query.

    For garment contact bands, pass only the participating patches. Work
    in bounded tiles. The closest of the three edges also covers collinear
    or collapsed triangles at normal and UV splits. Ties keep file order.
    """
    positions = np.asarray(positions, dtype=float)
    triangles = np.asarray(triangles)
    points = np.asarray(points, dtype=float)
    if any(v.ndim != 2 or v.shape[1] != 3 or not np.isfinite(v).all() for v in (positions, points)):
        raise ValueError("Expected finite XYZ positions")
    if (triangles.ndim != 2 or triangles.shape[1] != 3 or not triangles.size
            or triangles.dtype.kind not in "iu" or triangles.min() < 0 or triangles.max() >= len(positions)):
        raise ValueError("Expected triangles with valid vertex indices")

    def dot(a, b):
        return np.einsum("...i,...i->...", a, b)

    best = np.full(len(points), np.inf)
    face = np.zeros(len(points), dtype=np.intp)
    weights = np.zeros_like(points)
    for start in range(0, len(triangles), 4096):
        vertices = positions[triangles[start:start+4096]]
        a, b, c = np.moveaxis(vertices, 1, 0)
        e, f = b-a, c-a
        x, y, z = dot(e, e), dot(e, f), dot(f, f)
        det = x*z-y*y
        valid = det > 1.e-12*x*z
        det = np.where(valid, det, 1.)
        batch = max(1, 131072 // len(vertices))
        for offset in range(0, len(points), batch):
            q = points[offset:offset+batch, None]
            d = q-a
            u, v = dot(d, e), dot(d, f)
            m, n = (u*z-v*y)/det, (v*x-u*y)/det
            bary = np.stack((1-m-n, m, n), axis=-1)
            delta = d-e*m[..., None]-f*n[..., None]
            dist = np.where(valid & (bary.min(axis=-1) >= 0), dot(delta, delta), np.inf)
            for i in range(3):
                j = (i+1) % 3
                edge = vertices[:, j]-vertices[:, i]
                delta = q-vertices[:, i]
                length2 = dot(edge, edge)
                t = np.clip(dot(delta, edge)/np.where(length2 > 0, length2, 1.), 0, 1)
                delta -= t[..., None]*edge
                candidate = dot(delta, delta)
                update = candidate < dist
                dist[update] = candidate[update]
                bary[update] = 0
                bary[:, :, i][update] = 1-t[update]
                bary[:, :, j][update] = t[update]
            hit = dist.argmin(axis=1)
            rows = np.arange(len(hit))
            take = dist[rows, hit] < best[offset+rows]
            rows, hit = rows[take], hit[take]
            face[offset+rows] = start+hit
            best[offset+rows] = dist[rows, hit]
            weights[offset+rows] = bary[rows, hit]
    return triangles[face], weights


def strain_edges(positions, edges, joints, weights, *, spacing, min_gradient):
    """Choose one edge per spatial cell by skin weight change per unit length.

    Pass edges from one sheet at a time, in bind space. Zero weights on
    non-simulated nodes exclude them from the selection metric. The caller
    binds the returned indices with the full skin weights, including anchors.
    """
    p = np.asarray(positions, dtype=float)
    pairs = np.asarray(edges)
    bones = np.asarray(joints)
    w = np.asarray(weights, dtype=float)
    if (p.ndim != 2 or p.shape[1] != 3 or not np.isfinite(p).all()
            or pairs.ndim != 2 or pairs.shape[1] != 2 or pairs.dtype.kind not in "iu"
            or pairs.size and (pairs.min() < 0 or pairs.max() >= len(p))):
        raise ValueError("Expected finite positions and valid edge indices")
    if (bones.ndim != 2 or bones.shape != w.shape or len(bones) != len(p) or bones.dtype.kind not in "iu"
            or not 1 <= bones.shape[1] <= 4 or not np.isfinite(w).all() or (w < 0).any()):
        raise ValueError("Expected up to four joint indices and finite nonnegative weights per vertex")
    if not (0 < spacing < np.inf and 0 <= min_gradient < np.inf):
        raise ValueError("Invalid strain sampling parameters")

    pairs = np.unique(np.sort(pairs, axis=1), axis=0)
    length = np.linalg.norm(p[pairs[:, 0]]-p[pairs[:, 1]], axis=1)
    score = np.zeros(len(pairs))
    for start in range(0, len(pairs), 32768):
        tile = slice(start, start+32768)
        a, b = pairs[tile].T
        ids = np.concatenate((bones[a], bones[b]), axis=1)
        diff = np.concatenate((w[a], -w[b]), axis=1)
        # Squared norm after merging equal joint IDs, including repeated
        # influences on one vertex. Avoid a dense vertex-by-skeleton table.
        equal = ids[:, :, None] == ids[:, None, :]
        norm2 = np.einsum("ij,ik,ijk->i", diff, diff, equal)
        np.divide(np.sqrt(np.maximum(0, norm2)), length[tile], where=length[tile] > 1.e-9, out=score[tile])
    order = np.argsort(-score, kind="stable")
    order = order[(score[order] >= min_gradient) & (score[order] > 0)]
    cells = np.floor(p[pairs[order]].mean(axis=1)/spacing)
    _, first = np.unique(cells, axis=0, return_index=True)
    return pairs[order[np.sort(first)]]
