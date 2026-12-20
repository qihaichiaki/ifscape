"""Endpoint-only quadric edge collapses. A kept vertex always retains its own attributes."""

from __future__ import annotations

import math

import numpy as np

from toolchain.projects.project import Problem


def _dot(a, b):
    return np.einsum("...i,...i->...", a, b)


def _normals(points, faces):
    d = points[faces[:, 1:]] - points[faces[:, 0], None]
    normal = np.cross(d[:, 0], d[:, 1])
    area = np.linalg.norm(normal, axis=1)
    return normal / np.maximum(area, 1e-24)[:, None], area


def _signed(uv, faces):
    d = uv[faces[:, 1:]] - uv[faces[:, 0], None]
    return d[:, 0, 0] * d[:, 1, 1] - d[:, 0, 1] * d[:, 1, 0]


def _weights(attributes):
    if "JOINTS_0" not in attributes or "WEIGHTS_0" not in attributes:
        return None
    joints = attributes["JOINTS_0"]
    weights = attributes["WEIGHTS_0"].astype(np.float64)
    for i in range(1, 4):
        for j in range(i):
            repeated = joints[:, i] == joints[:, j]
            weights[repeated, j] += weights[repeated, i]
            weights[repeated, i] = 0
    return joints, weights / np.maximum(weights.sum(axis=1, keepdims=True), 1e-20)


def _skin_distance(skin, source, target):
    # Compare the joint-weight vectors by joint number. Joint slot order
    # can change even across a flat surface with identical deformation.
    joint, weight = skin
    a, b = weight[source], weight[target]
    distance = _dot(a, a) + _dot(b, b)
    other = joint[target]
    for i in range(4):
        matches = joint[source, i, None] == other
        distance -= 2 * a[:, i] * (matches * b).sum(axis=1)
    return np.maximum(distance, 0)


def _edges(faces, size):
    pairs = faces[:, [0, 1, 1, 2, 2, 0]].reshape(-1, 2)
    x, y = pairs.T
    # Use 64 bits even for meshes whose source indices are 16 bits.
    key = np.minimum(x, y).astype(np.int64) * size + np.maximum(x, y)
    ids, inverse, count = np.unique(key, return_inverse=True, return_counts=True)
    directed = np.bincount(inverse, weights=np.where(x < y, 1, -1))
    return ids // size, ids % size, count, directed


def _quadrics(points, faces, normal, area):
    # Twice the incident area weights every original face plane. Its error
    # at the retained endpoint is accumulated over the complete contraction.
    plane = np.column_stack([normal, -_dot(normal, points[faces[:, 0]])])
    mass = np.zeros(len(points))
    q = np.zeros((len(points), 4, 4))
    for i in range(0, len(faces), 65536):
        batch = slice(i, i + 65536)
        terms = plane[batch, :, None] * plane[batch, None, :] * area[batch, None, None]
        for v in faces[batch].T:
            np.add.at(q, v, terms)
            np.add.at(mass, v, area[batch])
    return q, mass


def _costs(q, mass, points, source, target, channels, skin, threshold):
    cost = np.empty(len(source))
    error = np.empty_like(cost)
    for i in range(0, len(cost), 65536):
        batch = slice(i, i + 65536)
        s, t = source[batch], target[batch]
        p = points[t]
        e = np.einsum("ni,nij,nj->n", p, q[s] + q[t], p) / np.maximum(mass[s] + mass[t], 1e-24)
        error[batch] = np.maximum(0, e)
        # Limit long, skinny triangles on nearly planar patches. Appearance
        # channels affect priority, never interpolate a new normal or skin.
        delta = points[s] - p
        value = error[batch] + 0.005 * _dot(delta, delta)
        for channel, weight in channels:
            delta = channel[s] - channel[t]
            value += weight * _dot(delta, delta)
        if skin is not None:
            change = _skin_distance(skin, s, t)
            value += 0.0001 * change
            # Moving half of the influence from one bone to another has
            # squared distance 0.5. Larger jumps flattened the bent knee
            # during motion even when the rest pose looked nearly flat.
            value[change > 0.5] = np.inf
        value[e > threshold**2] = np.inf
        cost[batch] = value
    order = np.argsort(cost, kind="stable")
    return order[np.isfinite(cost[order])], error


def _independent(edge, size, source, target, order, blocked):
    # Select contractions whose endpoints are not adjacent to any other
    # selected endpoint. Each modified face then has exactly one new corner.
    a, b = edge
    rows = np.concatenate([a, b])
    neighbors = np.concatenate([b, a])[np.argsort(rows, kind="stable")]
    offsets = np.cumsum(np.bincount(rows, minlength=size))
    offsets = np.concatenate(([0], offsets)).tolist()

    def ring(i):
        return neighbors[offsets[i] : offsets[i + 1]].tolist()

    selected = []
    used = set()
    for index in order.tolist():
        x, y = int(source[index]), int(target[index])
        if x in used or y in used or (x, y) in blocked:
            continue
        rx, ry = ring(x), ring(y)
        common = set(rx).intersection(ry)
        # Link condition for an interior edge. Reject a tetrahedron or an
        # already bridged opposite edge rather than create coincident faces.
        if len(common) != 2:
            continue
        c, d = common
        if d in ring(c):
            continue
        selected.append(index)
        used.update(rx)
        used.update(ry)
    return np.asarray(selected, dtype=np.int64)


def _change(faces, mapping):
    changed = mapping[faces]
    a, b, c = changed.T
    touched = (changed != faces).any(axis=1)
    # Pre-existing degenerate faces are protected and retained.
    removed = touched & ((a == b) | (b == c) | (a == c))
    return changed, removed, touched & ~removed


def _flips(points, faces, moved, affected, original, current, textures):
    old, after = faces[affected], moved[affected]
    normals, area = _normals(points, after)
    invalid = (area < 1e-12) | (_dot(normals, current[affected]) < 0.65) | (_dot(normals, original[affected]) < 0.5)
    for uv in textures:
        before, now = _signed(uv, old), _signed(uv, after)
        invalid |= (np.abs(before) > 1e-12) & (before * now <= 0)
    bad = np.zeros(len(points), bool)
    bad[old[invalid]] = True
    return bad


def simplify(attributes, faces, morphs, ratio, threshold):
    position = attributes["POSITION"].astype(np.float64)
    extent = max(1e-20, float(np.max(np.ptp(position, axis=0))))
    points = (position - position.mean(axis=0)) / extent
    size = len(points)
    target = math.ceil(len(faces) * ratio)
    normals, area = _normals(points, faces)
    original = normals
    a, b, count, winding = _edges(faces, size)
    invalid = (count > 2) | ((count == 2) & (winding != 0))
    hard = np.zeros(size, bool)
    hard[a[invalid]] = True
    hard[b[invalid]] = True
    hard[faces[area < 1e-12]] = True
    locked = hard.copy()
    locked[a[count == 1]] = True
    locked[b[count == 1]] = True
    # A UV or split normal seam is a boundary in the indexed mesh. Protect
    # it in both adjacent materials without welding coincident positions.
    report = dict(boundaryEdges=int(np.sum(count == 1)), lockedVertices=int(locked.sum()), targetTriangles=target)
    mapping = np.arange(size)
    if locked.all() or len(faces) <= target:
        return faces, mapping, dict(report, quadricError=0.0, passes=0)
    q, mass = _quadrics(points, faces, normals, area)
    h = np.column_stack([points, np.ones(size)])
    channels = []
    textures = []
    for name, values in attributes.items():
        if name.startswith("TEXCOORD_") and values.shape[1] == 2:
            textures.append(values.astype(np.float64))
            channels.append((textures[-1], 0.00003))
        elif name in {"NORMAL", "TANGENT", "COLOR_0"}:
            channels.append((values.astype(np.float64), 0.00004))
    for delta in morphs:
        channels.append((delta.astype(np.float64) / extent, 0.1))
    skin = _weights(attributes)
    blocked = set()
    maximum = 0.0
    rounds = 0
    while len(faces) > target and rounds < 128:
        rounds += 1
        x, y = np.concatenate((a, b)), np.concatenate((b, a))
        eligible = ~locked[x] & ~hard[y]
        source, dest = x[eligible], y[eligible]
        order, errors = _costs(q, mass, h, source, dest, channels, skin, threshold)
        if not len(order):
            break
        take = _independent((a, b), size, source, dest, order, blocked)
        if not len(take):
            break
        x, y = source[take], dest[take]
        trial = np.arange(size)
        trial[x] = y
        moved, removed, affected = _change(faces, trial)
        bad = _flips(points, faces, moved, affected, original, normals, textures)
        blocked.update(zip(x[bad[x]].tolist(), y[bad[x]].tolist()))
        take = take[~bad[x]][: (len(faces) - target + 1) // 2]
        if not len(take):
            continue
        x, y = source[take], dest[take]
        trial = np.arange(size)
        trial[x] = y
        moved, removed, _ = _change(faces, trial)
        if np.count_nonzero(removed) != 2 * len(x):
            raise Problem("lod_topology", "Unexpected connectivity change while reducing an interior edge.")
        mapping = trial[mapping]
        faces = moved[~removed]
        original = original[~removed]
        normals, _ = _normals(points, faces)
        q[y] += q[x]
        mass[y] += mass[x]
        maximum = max(maximum, float(np.max(errors[take])))
        a, b, _, _ = _edges(faces, size)
    return faces, mapping, dict(report, quadricError=math.sqrt(maximum), passes=rounds)
