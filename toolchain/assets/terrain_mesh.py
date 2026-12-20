"""Error-bounded terrain triangulation and glTF tile packing.

The midpoint of an edge identifies a single split shared by both of the
incident binary triangle trees. Retain every perimeter sample at every LOD.
"""

from functools import lru_cache
import json
import math
import struct

import numpy as np


@lru_cache(maxsize=5)
def hierarchy(cells):
    """Return coarsest-to-finest pairs of upward-facing right triangles.

    Corners are flattened Z-major vertex indices. The first two span the
    hypotenuse. Children have consecutive indices 2*i and 2*i+1.
    """
    if not 2 <= cells <= 256 or cells & (cells - 1):
        raise ValueError("Terrain tile size must be a power of two in 2..256.")
    edge = cells + 1
    end = edge * edge - 1
    level = np.array([[0, end, cells], [end, 0, cells * edge]], dtype=np.int32)
    levels = [level]
    while len(level) < 2 * cells * cells:
        a, b, c = level.T
        mid = (a + b) // 2
        children = np.empty((2 * len(level), 3), np.int32)
        children[::2] = np.stack((c, a, mid), axis=-1)
        children[1::2] = np.stack((b, c, mid), axis=-1)
        levels.append(children)
        level = children
    for level in levels:
        level.flags.writeable = False
    return tuple(levels)


@lru_cache(maxsize=5)
def cells(side):
    faces = hierarchy(side)[-1]
    z, x = np.divmod(faces, side + 1)
    cell = z.min(axis=1) * side + x.min(axis=1)
    return faces[np.argsort(cell, kind="stable")].reshape(side, side, 2, 3)


def simplify(heights, tolerance, max_step):
    """Select complete, paired cuts of a bintree with a conservative error bound.

    The residual measured at a split midpoint peaks there because both
    children are linear. Adding the largest descendant residual bounds the
    deviation everywhere, including between the original lattice samples.
    Adjacent nodes may force more subdivision, never a coarser result.
    """
    cells = heights.shape[0] - 1
    levels = hierarchy(cells)
    if heights.shape != (cells + 1, cells + 1) or not tolerance >= 0 or not max_step >= 1:
        raise ValueError("Invalid terrain shape, height tolerance or maximum span.")
    h = np.asarray(heights, dtype=np.float64).ravel()
    error = np.zeros(len(h), np.float64)
    required = np.zeros_like(error, dtype=bool)
    border = required.reshape(heights.shape)
    border[0, :] = border[-1, :] = border[:, 0] = border[:, -1] = True
    # The corner vertices are always present. They are never split points.
    for triangles in reversed(levels[:-1]):
        a, b, c = triangles.T
        mid = (a + b) // 2
        left, right = (a + c) // 2, (b + c) // 2
        residual = np.abs(h[mid] - 0.5 * (h[a] + h[b]))
        # At the finest split the two legs are unit edges, so there are
        # no finer midpoints to look up (integer averaging is invalid).
        if len(triangles) < cells * cells:
            residual += np.maximum(error[left], error[right])
            np.logical_or.at(required, mid, required[left] | required[right])
        np.maximum.at(error, mid, residual)
        if len(triangles) * max_step * max_step < 2 * cells * cells:
            required[mid] = True
        required[mid] |= error[mid] > tolerance

    visible = np.ones(2, dtype=bool)
    leaves = []
    bound = 0.0
    for triangles in levels[:-1]:
        mid = (triangles[:, 0] + triangles[:, 1]) // 2
        refine = required[mid]
        emit = visible & ~refine
        if emit.any():
            leaves.append(triangles[emit])
            bound = max(bound, float(error[mid[emit]].max()))
        visible = np.repeat(visible & refine, 2)
        if not visible.any():
            break
    if visible.any():
        leaves.append(levels[-1][visible])
    return np.concatenate(leaves), bound


def normals(height, dx, dz):
    """Differentiate before tiling so the two copies of each border agree."""
    z, x = np.gradient(np.asarray(height, dtype=np.float32), dz, dx)
    inv = np.reciprocal(np.sqrt(1.0 + x * x + z * z))
    return np.stack((-x * inv, inv, -z * inv), axis=-1).astype("<f4")


def lattice(values):
    """Use the finest common binary unit that can represent local differences.

    Round once before tiling. Both copies of an edge then give identical
    float32 world coordinates after adding their different local centers.
    """
    lo, hi = float(values.min()), float(values.max())
    largest = max(abs(lo), abs(hi), hi - lo)
    unit = 2.0 ** (math.ceil(math.log2(largest)) - 24) if largest else 0.0
    if not unit:
        return values.astype("<f4"), unit
    result = np.rint(values / unit).astype("<f4")
    result *= unit
    return result, unit


def project(height, normal, coarse):
    """Prolong the far surface onto the fine grid, including its shading normals."""
    result = np.dstack((height, normal)).reshape(-1, 4)
    retained = np.zeros(len(result), dtype=bool)
    retained[coarse.ravel()] = True
    for faces in hierarchy(height.shape[0] - 1)[:-1]:
        a, b, _ = faces.T
        mid = (a + b) // 2
        fill = ~retained[mid]
        result[mid[fill]] = (result[a[fill]] + result[b[fill]]) * 0.5
    return result


def _align(payload):
    payload.extend(bytes(-len(payload) % 4))


def pack(height, normal, faces, axes, material, weights, *, level=None):
    """Compact indexed GLB, per-tile weights and shared project textures."""
    rows, cols = height.shape
    used, indices = np.unique(faces.ravel(), return_inverse=True)
    z, x = np.divmod(used, cols)
    uv = np.stack((x, z), axis=1).astype("<f4") / np.array([cols - 1, rows - 1], dtype="<f4")
    p = np.empty((len(used), 3), dtype="<f4")
    p[:, 0] = axes[0][x]
    p[:, 2] = axes[1][z]
    p[:, 1] = height[z, x]
    norm = normal[z, x]
    # Tangent is the projection of +X along the slope. V increases toward
    # +Z, so the handedness is negative for the Y-up surface.
    tangent = np.zeros((len(used), 4), "<f4")
    length = np.hypot(norm[:, 0], norm[:, 1])
    tangent[:, 0] = norm[:, 1] / length
    tangent[:, 1] = -norm[:, 0] / length
    tangent[:, 3] = -1
    body = bytearray()
    views = []
    accessors = []

    def view(data):
        _align(body)
        i = len(views)
        views.append(dict(buffer=0, byteOffset=len(body), byteLength=len(data)))
        body.extend(data)
        return i

    def accessor(array, kind, component=5126, **kw):
        i = len(accessors)
        accessors.append(
            dict(bufferView=view(array.tobytes()), componentType=component, count=len(array), type=kind, **kw)
        )
        return i

    attrs = dict(
        POSITION=accessor(p, "VEC3", min=p.min(axis=0).tolist(), max=p.max(axis=0).tolist()),
        NORMAL=accessor(norm, "VEC3"),
        TANGENT=accessor(tangent, "VEC4"),
        TEXCOORD_0=accessor(uv, "VEC2"),
    )
    if level is not None:
        attrs["_IFSCAPE_LOD"] = accessor(level[used].astype("<f4"), "VEC4")
    faces_index = accessor(
        indices.astype("<u2" if len(used) <= 65536 else "<u4"), "SCALAR", 5123 if len(used) <= 65536 else 5125
    )
    model = dict(
        asset=dict(version="2.0", generator="Ifscape terrain"),
        scene=0,
        scenes=[dict(nodes=[0])],
        nodes=[dict(name="ground", mesh=0)],
        meshes=[dict(primitives=[dict(attributes=attrs, indices=faces_index, material=0)])],
        materials=[material],
        accessors=accessors,
        bufferViews=views,
    )
    if weights:
        model["images"] = [dict(uri=name + ".png") for name in ("base", "normal", "surface")]
        model["images"].append(dict(bufferView=view(weights), mimeType="image/png"))
        model["textures"] = [dict(source=i) for i in range(4)]
    model["buffers"] = [dict(byteLength=len(body))]
    desc = json.dumps(model, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()
    desc += b" " * (-len(desc) % 4)
    _align(body)
    raw = struct.pack("<4s4I", b"glTF", 2, 28 + len(desc) + len(body), len(desc), 0x4E4F534A) + desc
    return raw + struct.pack("<II", len(body), 0x004E4942) + body
