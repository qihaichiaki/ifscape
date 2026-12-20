"""Optional deformation-space checks for GLB geometry levels."""

from __future__ import annotations

import math

import numpy as np

from toolchain.projects.project import Problem

from .lod_error import measure
from .lod_glb import raw
from .preflight import Audit
from .retarget_io import Rig
from .retarget_pose import rotate, unit


def _transforms(rig, local, frame):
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


def _positions(rig, local, frame, node_id, transforms, attrs, deltas):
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


class PoseChecks:
    def __init__(self, source, streams, args):
        audit = Audit(streams.doc, streams, {})
        active = audit.graph()
        self.rig = Rig(source, streams.doc, streams, active, audit.morphs)
        self.samples = args.samples or 5
        self.limit = args.max_pose_deviation
        self.summary = {}
        for name in args.clip:
            if name not in self.rig.clips:
                raise Problem(
                    "lod_clip",
                    "Choose an existing animation for pose checks.",
                    clip=name,
                    available=list(self.rig.clips),
                )
            duration = self.rig.length(name)
            self.summary[name] = dict(
                clip=name, duration=duration, poses=self.samples, sampleCount=0, squares=0.0, samplePeak=-1.0
            )

    def visit(self, mesh, index, primitive, attrs, morphs, source, faces, mapping):
        nodes = [i for i in sorted(self.rig.active) if self.rig.nodes[i].get("mesh") == mesh]
        if not nodes:
            return
        slots = [i for i, target in enumerate(primitive.get("targets", [])) if "POSITION" in target]
        deltas = list(zip(slots, morphs))
        for name, result in self.summary.items():
            times = np.linspace(0, result["duration"], self.samples)
            local = self.rig.sample(name, times)
            for frame, time in enumerate(times):
                transforms = _transforms(self.rig, local, frame)
                for node in nodes:
                    # A collapse keeps the exact skin and morph rows at every
                    # survivor, so both surfaces use the same deformed points.
                    points = _positions(self.rig, local, frame, node, transforms, attrs, deltas)
                    metrics = measure(points, source, faces, mapping)
                    result["sampleCount"] += metrics["sampleCount"]
                    result["squares"] += metrics["sampleRms"] ** 2 * metrics["sampleCount"]
                    if metrics["samplePeak"] > result["samplePeak"]:
                        result.update(
                            samplePeak=metrics["samplePeak"], time=float(time), node=node, mesh=mesh, primitive=index
                        )

    def reports(self):
        for result in self.summary.values():
            result["sampleRms"] = math.sqrt(result.pop("squares") / result["sampleCount"])
            if self.limit is not None and result["samplePeak"] > self.limit:
                raise Problem(
                    "lod_pose_deviation",
                    "Animated surface samples exceed --max-pose-deviation. Raise --ratio.",
                    limit=self.limit,
                    **result,
                )
        return list(self.summary.values())
