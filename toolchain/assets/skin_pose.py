"""Apply glTF node, morph and skin transforms for offline geometry checks."""

from __future__ import annotations

import math

import numpy as np

from .lod_glb import geometry, raw
from .retarget_pose import rotate, unit


def vertex_samples(rig, nodes, local):
    """Use one stride across meshes, retaining samples from small accessories."""
    primitives, total = [], 0
    for i in nodes:
        mesh = rig.nodes[i]["mesh"]
        for idx, prim in enumerate(rig.doc["meshes"][mesh]["primitives"]):
            total += rig.doc["accessors"][prim["attributes"]["POSITION"]]["count"]
            primitives.append((i, f"/meshes/{mesh}/primitives/{idx}", prim))
    step = max(1, math.ceil(total / 131072))
    transforms = node_matrices(rig, local, 0)
    for i, path, prim in primitives:
        attrs, morphs, *_ = geometry(rig.streams, prim, path)
        attrs = {key: attrs[key][::step] for key in ("POSITION", "JOINTS_0", "WEIGHTS_0") if key in attrs}
        slots = [k for k, target in enumerate(prim.get("targets", [])) if "POSITION" in target]
        deltas = [(k, v[::step]) for k, v in zip(slots, morphs)]
        yield i, attrs, skin_positions(rig, local, 0, i, transforms, attrs, deltas)


def node_matrices(rig, local, frame):
    transforms = np.empty((len(rig.nodes), 4, 4))
    stack = [i for i in range(len(rig.nodes)) if i not in rig.parents]
    while stack:
        i = stack.pop()
        node = rig.nodes[i]
        if "matrix" in node:
            transform = np.asarray(node["matrix"], dtype=np.float64).reshape(4, 4).T
        else:

            def value(key, default):
                if (i, key) in local:
                    return local[i, key][frame]
                return np.asarray(node.get(key, default), dtype=np.float64)

            transform = np.eye(4)
            transform[:3, 3] = value("translation", [0, 0, 0])
            q = unit(value("rotation", [0, 0, 0, 1]))
            transform[:3, :3] = rotate(q, np.eye(3)).T * value("scale", [1, 1, 1])
        transforms[i] = transforms[rig.parents[i]] @ transform if i in rig.parents else transform
        stack.extend(node.get("children", []))
    return transforms


def skin_positions(rig, local, frame, node_id, transforms, attrs, deltas):
    points = attrs["POSITION"].astype(np.float64)
    if deltas:
        weights = local[node_id, "weights"][frame] if (node_id, "weights") in local else rig.morphs[node_id]["weights"]
        for slot, delta in deltas:
            points += weights[slot] * delta
    node = rig.nodes[node_id]
    if "skin" not in node:
        t = transforms[node_id]
        return points @ t[:3, :3].T + t[:3, 3]
    skin = rig.doc["skins"][node["skin"]]
    palette = transforms[skin["joints"]]
    if "inverseBindMatrices" in skin:
        rows = rig.streams.rows(skin["inverseBindMatrices"], "/skins", "MAT4")
        palette = palette @ raw(rows).reshape(-1, 4, 4).transpose(0, 2, 1)
    weights = attrs["WEIGHTS_0"].astype(np.float64)
    weights /= weights.sum(axis=1, keepdims=True)
    out = np.zeros_like(points)
    for joint, w in zip(attrs["JOINTS_0"].T, weights.T):
        t = palette[joint]
        out += w[:, None] * (np.einsum("nij,nj->ni", t[:, :3, :3], points) + t[:, :3, 3])
    return out
