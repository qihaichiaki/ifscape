"""Estimate editable arm and body spheres from the target skin in its reference pose."""

from __future__ import annotations

import numpy as np

from toolchain.projects.project import Problem
from .retarget import arm_clearance, valid
from .retarget_match import SIDES
from .retarget_pose import chain_indices, inverse, rotate
from .skin_pose import vertex_samples


def samples(job, groups):
    rig = job.dst
    nodes = [i for i in sorted(rig.active) if "skin" in rig.nodes[i] and "mesh" in rig.nodes[i]]
    rows = {j: [] for j in groups}
    for i, attrs, points in vertex_samples(rig, nodes, job.target.reference):
        joints = rig.doc["skins"][rig.nodes[i]["skin"]]["joints"]
        sources = np.asarray(joints)[attrs["JOINTS_0"]]
        weights = attrs["WEIGHTS_0"]
        # Joint-by-joint thresholds lose most of a smoothly weighted tunic.
        for key, members in groups.items():
            shared = (weights * np.isin(sources, members)).sum(axis=1)
            mask = (shared > 0) & (shared >= 0.55 * weights.sum(axis=1))
            if mask.any():
                rows[key].append(points[mask])
    result = {}
    for key, parts in rows.items():
        if not parts or sum(map(len, parts)) < 6:
            raise Problem(
                "retarget_clearance",
                "Not enough weighted skin samples. Check this part or author spheres manually.",
                file=str(rig.file),
                node=rig.label(key),
                joints=[rig.label(i) for i in groups[key]],
            )
        result[key] = np.concatenate(parts)
    return result


def fit(job, roles, clips):
    valid(
        len(clips) == len(set(clips)) and all(k in job.spec["clips"] for k in clips),
        "/armClearance/clips",
        "Use distinct selected clips for --arm-clearance",
    )
    chains = [[side + "." + part for part in ("upperArm", "lowerArm", "hand")] for side in SIDES]
    missing = [key for key in ("pelvis", "head", *chains[0], *chains[1]) if key not in roles]
    if missing:
        raise Problem(
            "retarget_clearance", "Pair both arms, the pelvis and head before fitting clearance.", missing=missing
        )
    rig, bind = job.dst, job.b
    hip, head = (job.map[roles[k]] for k in ("pelvis", "head"))

    def lineage(child, parent):
        nodes = []
        for i in rig.ancestors(child):
            nodes.append(i)
            if i == parent:
                return nodes
        raise Problem(
            "retarget_clearance", "Check the target hierarchy.", node=rig.label(child), expected=rig.label(parent)
        )

    def pivot(i):
        return bind[i].p[0]

    def sphere(i, center, radius):
        if radius < 1.0e-6 or not np.isfinite(radius):
            raise Problem("retarget_clearance", "Check reference geometry before fitting a radius.", node=rig.label(i))
        offset = rotate(inverse(bind[i].q), center - bind[i].p)[0] / bind[i].scale
        return {"node": rig.label(i), "offset": offset.round(8).tolist(), "radius": round(float(radius), 7)}

    trunk = lineage(head, hip)
    groups = {hip: trunk, head: sorted(i for i in rig.active if rig.under(i, head))}
    arms = []
    for roles_in_arm in chains:
        arm = {"chain": [job.src.label(roles[k]) for k in roles_in_arm]}
        _, (_, elbow, hand), _ = chain_indices(job.src, rig, job.map, arm)
        groups[elbow] = lineage(hand, elbow)
        groups[hand] = [hand]
        arms.append((arm, elbow, hand))
    geometry = samples(job, groups)
    axis = pivot(head) - pivot(hip)
    height = np.linalg.norm(axis)
    if height < 1.0e-5:
        raise Problem("retarget_clearance", "The head and pelvis coincide in the reference pose.")
    up = axis / height
    body = []
    for root, levels in ((hip, (0.24, 0.48, 0.75)), (head, (0.38, 0.63))):
        cloud = geometry[root]
        y = (cloud - pivot(hip)) @ up
        low, high = (0, height) if root == hip else np.quantile(y, [0.01, 0.99])
        for fraction in levels:
            at = low + fraction * (high - low)
            center = pivot(hip) + up * at
            band = cloud[np.abs(y - at) <= 0.19 * (high - low)]
            if len(band) < 6:
                band = cloud[np.argsort(np.abs(y - at))[:6]]
            delta = band - center
            anchor = min(trunk, key=lambda i: np.linalg.norm(pivot(i) - center)) if root == hip else head
            # Sleeves meet the upper chest naturally. Budget less overlap at
            # the head, where a glove passing through a helmet is conspicuous.
            if root == hip:
                delta -= (delta @ up)[:, None] * up
            body.append(
                sphere(anchor, center, np.quantile(np.linalg.norm(delta, axis=1), 0.86 if root == hip else 0.95))
            )

    lengths = []
    for arm, elbow, hand in arms:
        lower = pivot(hand) - pivot(elbow)
        length = np.linalg.norm(lower)
        lengths.append(length)
        axis = lower / length
        points = geometry[elbow] - pivot(elbow)
        sleeve = np.quantile(np.linalg.norm(points - (points @ axis)[:, None] * axis, axis=1), 0.60)
        # Taper near the elbow. A sleeve can intentionally meet the side of a jacket.
        palm = geometry[hand]
        center = np.quantile(palm, [0.015, 0.985], axis=0).mean(axis=0)
        arm["probes"] = [
            sphere(elbow, pivot(elbow) + 0.24 * lower, 0.50 * sleeve),
            sphere(elbow, pivot(elbow) + 0.66 * lower, 0.90 * sleeve),
            sphere(hand, center, np.quantile(np.linalg.norm(palm - center, axis=1), 0.85)),
        ]
    result = {
        "clips": clips,
        "body": body,
        "arms": [arm for arm, _, _ in arms],
        "padding": round(0.024 * float(np.mean(lengths)), 7),
        "maxSwing": 42,
        "maxExtension": 42,
    }
    arm_clearance(result, job.spec["clips"])
    return result
