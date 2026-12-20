"""Optional deformation-space checks for GLB geometry levels."""

from __future__ import annotations

import math

import numpy as np

from toolchain.projects.project import Problem

from .lod_error import measure
from .preflight import Audit
from .retarget_io import Rig
from .skin_pose import node_matrices, skin_positions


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
                transforms = node_matrices(self.rig, local, frame)
                for node in nodes:
                    # A collapse keeps the exact skin and morph rows at every
                    # survivor, so both surfaces use the same deformed points.
                    points = skin_positions(self.rig, local, frame, node, transforms, attrs, deltas)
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
