"""Optional batched shoulder swing and elbow opening for target-shaped arms."""

from __future__ import annotations

import numpy as np

from .retarget import valid
from .retarget_pose import between_keys, chain_indices, dot, inverse, norm, product, rotate, unit


def rotation(vector):
    angle = norm(vector)
    return np.concatenate([vector * 0.5 * np.sinc(angle / (2 * np.pi)), np.cos(0.5 * angle)], axis=-1)


def spread(times, curve, loop):
    """Smooth in seconds, independent of extra glTF keys at corners and contacts."""
    if len(times) < 2 or not np.any(curve):
        return curve
    result = 6 * curve
    for offset, weight in ((-1, 4), (1, 4), (-2, 1), (2, 1)):
        at = times + offset / 120
        if loop:
            at %= times[-1]
        result += weight * np.column_stack([np.interp(at, times, v) for v in curve.T])
    return result / 16


def project(v, u, target, elbow, axis, opening, swing, damping):
    """Project sphere separation onto a shoulder rotation and one existing elbow hinge."""
    turns = np.zeros_like(elbow)
    extra = np.zeros_like(opening)
    for _ in range(16):
        shoulder = rotation(turns)
        bend = rotation(axis * extra)
        lever = rotate(shoulder[:, None], rotate(bend[:, None], v - elbow[:, None]) + elbow[:, None])
        delta = lever[:, :, None] - u[:, None]
        distance = norm(delta)
        depth = np.maximum(target[None, :, :, None] - distance, 0)
        if not np.any(depth):
            break
        normal = delta / np.maximum(distance, 1.0e-12)
        # Differentiate distance about each pivot. The elbow can only
        # unfold in its current plane and must never pass through straight.
        g = np.cross(lever[:, :, None], normal)
        lower = lever - rotate(shoulder, elbow)[:, None]
        h = dot(np.cross(lower[:, :, None], normal), rotate(shoulder, axis)[:, None, None])
        fixed = ((h > 0) & (extra >= opening)[:, None, None]) | ((h < 0) & (extra <= 0)[:, None, None])
        h = np.where(fixed, 0, h)
        weight = depth**2 / np.maximum((depth**2).sum(axis=(1, 2), keepdims=True), 1.0e-18)
        amount = weight * depth / (dot(g, g) + h * h + damping[:, None, None])
        step = (amount * g).sum(axis=(1, 2))
        turns += step / np.maximum(1, norm(step) / 0.23)
        turns *= np.minimum(1, swing / np.maximum(norm(turns), 1.0e-12))
        extra = np.clip(extra + np.clip((amount * h).sum(axis=(1, 2)), -0.23, 0.23), 0, opening)
    return np.column_stack((turns, extra))


def centers(model, spheres):
    return np.stack([model[i].point(offset) for i, offset, _ in spheres], axis=1)


def chunks(count):
    for i in range(0, count, 512):
        yield slice(i, i + 512)


def penetration(points, body, target):
    result = np.zeros(len(points))
    for sl in chunks(len(points)):
        separation = points[sl, :, None] - body[sl, None, :]
        result[sl] = np.maximum(0, target - norm(separation)[..., 0]).max(axis=(1, 2))
    return result


def worst(values, phase):
    index = int(np.argmax(values))
    return float(values[index]), float(phase[index])


class Clearance:
    def __init__(self, job):
        cfg = job.spec["armClearance"]
        rig = job.dst
        self.clips = set(cfg["clips"])
        self.swing = np.radians(cfg.get("maxSwing", 42))
        self.extension = np.radians(cfg.get("maxExtension", 42))
        self.nodes = set()

        def spheres(items, prefix, parent):
            result = []
            for idx, item in enumerate(items):
                at = f"{prefix}/{idx}/node"
                node = rig.node(item["node"], code="invalid_retarget", path=at)
                valid(rig.under(node, parent), at, f"Choose a node on or under {rig.label(parent)}")
                self.nodes.add(node)
                result.append((node, item["offset"], item["radius"]))
            return result

        self.body = spheres(cfg["body"], "/armClearance/body", job.root_out)
        radii = np.array([s[2] for s in self.body]) + cfg.get("padding", 0.0)
        self.arms = []
        roots = [target[0] for _, _, target in job.legs]
        for idx, arm in enumerate(cfg["arms"]):
            at = f"/armClearance/arms/{idx}"
            _, chain, _ = chain_indices(job.src, rig, job.map, arm)
            root = chain[0]
            valid(
                root != job.root_out and not any(rig.under(root, r) or rig.under(r, root) for r in roots),
                at + "/chain",
                "Use separate arm and leg chains under the motion root",
            )
            valid(
                not any(rig.under(i, root) for i, _, _ in self.body),
                "/armClearance/body",
                "Body spheres must be independent of the arms",
            )
            roots.append(root)
            probes = spheres(arm["probes"], at + "/probes", chain[1])
            distance = np.array([s[2] for s in probes])[:, None] + radii
            self.arms.append((chain, probes, distance))

    def adjust(self, rig, chain, model, local, points, body, target, times, loop):
        a, b, c = chain
        pivot = model[a].p
        elbow = model[b].p - pivot
        forearm = model[c].p - model[b].p
        upper, lower = unit(elbow), unit(forearm)
        normal = np.cross(lower, upper)
        length = norm(normal)
        axis = normal / np.maximum(length, 1.0e-10)
        opening = np.minimum(np.arctan2(length, dot(upper, lower)), self.extension)
        opening *= np.minimum(1, length / 0.02)
        damping = ((norm(elbow) + norm(forearm)) * 0.095) ** 2
        v, u = points - pivot[:, None], body - pivot[:, None]
        curve = np.zeros((len(times), 4))
        for sl in chunks(len(times)):
            curve[sl] = project(v[sl], u[sl], target, elbow[sl], axis[sl], opening[sl], self.swing, damping[sl])

        parent = model[rig.parents[a]].q
        curve[:, :3] = rotate(inverse(parent), curve[:, :3])
        curve = spread(times, curve, loop)
        turns = curve[:, :3]
        extra = np.minimum(opening, curve[:, 3:])
        # Compose into the local tracks after all absolute rotations have
        # been resolved. Fingers, sockets and intervening bones follow once.
        if np.any(turns):
            local[a, "rotation"] = unit(product(rotation(turns), local[a, "rotation"]))
        if np.any(extra):
            bend = rotate(inverse(model[rig.parents[b]].q), axis * extra)
            local[b, "rotation"] = unit(product(rotation(bend), local[b, "rotation"]))
        return round(float(np.degrees(norm(turns).max())), 4), round(float(np.degrees(extra.max())), 4)

    def apply(self, job, name, report, model, local, times, loop):
        rig = job.dst
        body = centers(model, self.body)
        mids = between_keys(job.target, local, len(times)) if len(times) > 1 else {}
        if mids:
            mid_body = centers(mids, self.body)
        results = report["armClearance"] = []
        for chain, probes, target in self.arms:
            root, _, hand = chain
            points = centers(model, probes)
            before = float(penetration(points, body, target).max())
            if mids:
                before = max(before, float(penetration(centers(mids, probes), mid_body, target).max()))
            row = {"node": rig.label(hand), "before": round(before, 7), "swing": 0.0, "extension": 0.0}
            if any(
                rig.under(g.anchor, root) or rig.under(g.chain[0], root) or rig.under(root, g.chain[0])
                for g in job.grips[name]
            ):
                row["preserved"] = "grip"
            elif before > 1.0e-8:
                row["swing"], row["extension"] = self.adjust(
                    rig, chain, model, local, points, body, target, times, loop
                )
            results.append(row)
        return job.target.fk(local, len(times))

    def measure(self, report, before, after, mids, phase):
        body = centers(after, self.body)
        if mids:
            mid_body = centers(mids, self.body)
        for row, (chain, probes, target) in zip(report["armClearance"], self.arms):
            hand = chain[-1]
            moved = norm(after[hand].p - before[hand].p)
            row["handShift"] = round(float(moved.max()), 7)
            peak = worst(penetration(centers(after, probes), body, target), phase)
            if mids:
                mid = penetration(centers(mids, probes), mid_body, target)
                middle = worst(mid, (phase[:-1] + phase[1:]) * 0.5)
                if middle[0] > peak[0]:
                    peak = middle
            row.update(after=round(peak[0], 7), peakPhase=round(peak[1], 7))
            if peak[0] > 0.01 and "preserved" not in row:
                report["warnings"].append(
                    {
                        "node": row["node"],
                        "message": "Review residual arm clearance",
                        "distance": row["after"],
                        "phase": row["peakPhase"],
                    }
                )
