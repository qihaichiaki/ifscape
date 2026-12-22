"""Bake solved socket frames, including physical parents, into a separate playback GLB."""

from pathlib import Path

import numpy as np

from .preflight_data import require
from .retarget_io import Writer, library
from .retarget_pose import quaternion_from_matrix


def bake_solved(source, destination, nodes, clips):
    """Write only the supplied takes. The input model is never modified.

    nodes gives the GLB indices in capture order. Each (name, seconds, frames)
    contains F time stamps and F x N x 4 x 3 model-space socket values. The
    four rows are basis X, Y, Z and position. Include all parents. For world
    space capture, remove scene travel before baking an in-place clip.
    """
    with library(Path(source)) as rig:
        indices = list(nodes)
        require(indices and all(type(i) is int and 0 <= i < len(rig.nodes) for i in indices)
                and len(set(indices)) == len(indices), "/nodes", "Expected distinct captured node indices")
        slots = {node: k for k, node in enumerate(indices)}
        for i in indices:
            require(i not in rig.parents or rig.parents[i] in slots, f"/nodes/{i}", "Capture the parent as well")
            node = rig.nodes[i]
            require("matrix" not in node and np.allclose(node.get("scale", 1), 1, rtol=0, atol=1.e-6),
                    f"/nodes/{i}", "Bake on an unscaled TRS hierarchy")
            # The solved parent/child deltas already contain append rotation
            # and translation. The playback copy must not apply them again.
            if isinstance(node.get("extras"), dict):
                node["extras"].pop("ifscapeAppend", None)
        rig.doc["animations"] = []
        rig.clips.clear()
        out = Writer(rig)
        for name, seconds, frames in clips:
            times = np.asarray(seconds, dtype=float)
            require(isinstance(name, str) and name.strip() and times.ndim == 1 and len(times) >= 2
                    and times[0] == 0 and np.isfinite(times).all() and np.all(np.diff(times) > 0),
                    "/animations", "Supply a named take with increasing seconds starting at zero")
            frames = np.asarray(frames)
            require(frames.shape == (len(times), len(indices), 4, 3) and np.isfinite(frames).all(),
                    "/animations", "Expected finite F x N x 4 x 3 socket frames")
            channels = {}
            for i, slot in slots.items():
                frame = frames[:, slot].astype(float, copy=False)
                basis, position = frame[:, :3].swapaxes(1, 2), frame[:, 3]
                require(np.allclose(frame[:, :3] @ basis, np.eye(3), rtol=0, atol=1.e-4)
                        and np.all(np.linalg.det(basis) > 0),
                        f"/nodes/{i}", "Expected a proper rotation without shear or scale")
                if i in rig.parents:
                    parent = frames[:, slots[rig.parents[i]]].astype(float, copy=False)
                    position = np.einsum("nij,nj->ni", parent[:, :3], position - parent[:, 3])
                    basis = parent[:, :3] @ basis
                channels[i, "translation"] = position
                channels[i, "rotation"] = quaternion_from_matrix(basis)
            out.clip(name, times, channels)
        require(bool(out.names), "/animations", "Capture at least one take")
        out.save(Path(destination))
