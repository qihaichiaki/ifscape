"""Offline support samples for boots whose skinned toe extends well beyond the ankle pivot."""

from __future__ import annotations

import numpy as np

from toolchain.projects.project import Problem
from .retarget import valid
from .retarget_pose import dot, interpolate, inverse, norm, product, rotate, shortest, slerp, span_helpers, unit
from .skin_pose import vertex_samples


def measure(rig, bind, pairs):
    """Measure both boots in one skin pass. Keep mixed weights at the flex joint."""
    collected = [[] for _ in pairs]
    selected = []
    for i in sorted(rig.active):
        node = rig.nodes[i]
        if "skin" in node and "mesh" in node:
            joints = rig.doc["skins"][node["skin"]]["joints"]
            if any(ankle in joints or toe in joints for ankle, toe in pairs):
                selected.append(i)
    for i, attrs, p in vertex_samples(rig, selected, {}):
        skin = rig.doc["skins"][rig.nodes[i]["skin"]]
        nodes = np.asarray(skin["joints"])[attrs["JOINTS_0"]]
        weights = attrs["WEIGHTS_0"]
        for rows, (ankle, toe) in zip(collected, pairs):
            foot = np.sum(weights * (nodes == ankle), axis=1)
            front = np.sum(weights * (nodes == toe), axis=1)
            shared = foot + front
            mask = (shared > 0) & (shared >= 0.65 * np.sum(weights, axis=1))
            if mask.any():
                rows.append(np.column_stack([p[mask], front[mask] / shared[mask]]))
    return [outline(rig, bind, ankle, toe, rows) for rows, (ankle, toe) in zip(collected, pairs)]


def outline(rig, bind, ankle, toe, rows):
    def require(ok):
        if not ok:
            raise Problem(
                "retarget_plant",
                "Expected a weighted heel and toe on the target. Use --soles joints or check the skin.",
                toe=rig.label(toe),
            )

    require(rows)
    mesh = np.concatenate(rows)
    require(np.isfinite(mesh).all())
    low = np.quantile(mesh[:, 1], 0.01)
    # Select ground-facing vertices at shallow and steep rolls. The
    # outermost edge in XZ alone can miss the curved heel on touchdown.
    rest = bind[ankle]
    band = 0.25 * np.linalg.norm(bind[toe].p - rest.p)
    mesh = mesh[(mesh[:, 1] >= low - 0.25 * band) & (mesh[:, 1] <= low + band)]
    tread = mesh[mesh[:, 1] <= low + 0.25 * band, 3]
    require(np.any(tread >= 0.65) and np.any(tread <= 0.35))
    directions = np.arange(8) * np.pi / 4
    axes = np.hstack(
        [
            np.stack([np.cos(directions), -np.ones_like(directions) / np.tan(np.radians(tilt)), np.sin(directions)])
            for tilt in (15, 70)
        ]
    )
    picks = []
    mesh = mesh[np.argsort(mesh[:, 3], kind="stable")]
    for group in np.split(mesh, np.searchsorted(mesh[:, 3], [0.35, 0.65])):
        if len(group):
            indices = np.r_[np.argmin(group[:, 1]), np.argmax(group[:, :3] @ axes, axis=0)]
            picks.append(group[indices])
    samples = np.unique(np.concatenate(picks).round(6), axis=0)
    require(len(samples) >= 4)
    local = rotate(inverse(rest.q), samples[:, :3] - rest.p[0]) / rest.scale
    return {"toe": rig.label(toe), "maxBend": 55, "points": np.column_stack([local, samples[:, 3]]).round(7).tolist()}


def envelope(turn, times, cyclic):
    # Include extra keys at event times. Limit how quickly a correction
    # engages and releases, subject to the available bend at each key.
    slope = np.radians(450.0) * times
    ahead = np.maximum.accumulate((turn - slope)[::-1])[::-1] + slope
    behind = np.maximum.accumulate(turn + slope) - slope
    result = np.maximum(ahead, behind)
    if cyclic:
        result = np.maximum(result, max(result[0], result[-1]) - np.minimum(slope, slope[-1] - slope))
    return result


UP = np.array([0.0, 1.0, 0.0])
IDENTITY = np.array([0.0, 0.0, 0.0, 1.0])


def filtered(delta, times, cyclic):
    # A nearly vertical tip can cross the floor in one key. Smooth the
    # correction in physical time without retiming any authored keys.
    if len(times) < 2:
        return delta
    result = 6 * delta
    for step, weight in ((-2, 1), (-1, 4), (1, 4), (2, 1)):
        t = times + step / 30
        if cyclic:
            t %= times[-1]
        result += weight * interpolate(times, delta, t, "LINEAR", "rotation")
    return unit(result)


class Shoe:
    def __init__(self, leg, index, rig, bind, ankle, mapped):
        rule = leg["shoe"]
        path = f"/legs/{index}/shoe"
        self.path = path
        self.ankle = ankle
        self.toe = rig.node(rule["toe"], code="invalid_retarget", path=path + "/toe")
        valid(self.toe in mapped, path + "/toe", "Map the target toe in the transfer")
        self.helpers = span_helpers(rig, mapped, (ankle, self.toe), path + "/toe")
        self.label = rig.label(self.toe)
        self.foot, self.front = bind[ankle], bind[self.toe]
        self.sole = np.asarray(leg.get("targetSole", [0.0, 0.0, 0.0]))
        valid(
            np.linalg.norm(self.foot.point(self.sole) - self.front.p) < 1e-4,
            path,
            "Place targetSole at the toe joint before fitting a skinned shoe",
        )
        self.bend = np.radians(rule.get("maxBend", 55))
        points = np.asarray(rule["points"], dtype=float)
        self.vertices = rotate(self.foot.q, (points[:, :3] - self.sole) * self.foot.scale)
        self.weight = points[:, 3]
        self.forward = self.weight >= 0.5
        valid(
            np.any(self.forward) and not np.all(self.forward),
            path + "/points",
            "Include tread samples on both sides of the toe joint",
        )
        self.floor = leg.get("floor", min(self.foot.point(p)[0, 1] for p in [self.sole, *leg.get("probes", [])]))
        self.ground = self.floor + np.min(self.vertices[:, 1])

    def height(self, model, toe=None):
        """Lowest tread point after blending the ankle and toe skin influences."""
        foot = product(model[self.ankle].q, inverse(self.foot.q))
        toe = model[self.toe].q if toe is None else toe
        front = product(toe, inverse(self.front.q))
        rear = rotate(inverse(foot), UP) @ self.vertices.T
        tip = rotate(inverse(front), UP) @ self.vertices.T
        return self.ground - np.min(rear + self.weight * (tip - rear), axis=-1)

    def fit(self, model, y, times, cyclic):
        ankle, toe = model[self.ankle], model[self.toe]
        valid(
            np.max(norm(ankle.point(self.sole) - toe.p)) < 1e-4,
            self.path,
            "A flexing toe requires a fixed ankle pivot",
        )
        valid(len(times) * len(self.weight) <= 1_000_000, self.path, "Trim the stride or reduce shoe samples")
        # Keep yaw and reduce only the tilt that would drive the forefoot
        # underground. Preserve a portion of the original lift in swing.
        # A translation-only clip may use one shared bind rotation at all keys.
        toe_q = np.broadcast_to(toe.q, (len(times), 4))
        tilt = product(toe_q, inverse(self.front.q))
        axis = rotate(inverse(tilt), UP)
        angles = np.arccos(np.clip(axis[:, 1], -1, 1))
        direction = axis[:, [0, 2]]
        direction /= np.maximum(norm(direction), 1e-8)
        vertices = self.vertices[self.forward]
        horizontal = direction @ vertices[:, [0, 2]].T
        gap = 0.45 * np.maximum(0.0, y - self.floor)

        def clear(alpha):
            bottom = np.min(np.sin(alpha)[:, None] * horizontal + np.cos(alpha)[:, None] * vertices[:, 1], axis=1)
            return y + bottom >= self.ground + gap

        lo, hi = np.zeros_like(angles), angles.copy()
        for _ in range(10):
            mid = 0.5 * (lo + hi)
            good = clear(mid)
            lo[good], hi[~good] = mid[good], mid[~good]
        turn = envelope(np.where(clear(angles), 0.0, angles - lo), times, cyclic)
        relative = product(inverse(ankle.q), toe_q)
        bind = product(inverse(self.foot.q), self.front.q)
        original = 2 * np.arccos(np.clip(np.abs(dot(relative, bind)[:, 0]), 0, 1))
        budget = np.maximum(0.0, self.bend - original)
        # Do not invent a correction axis for an upside-down foot.
        budget[angles > np.radians(150)] = 0
        amount = np.minimum(np.minimum(angles, turn), budget)
        flatten = shortest(rotate(tilt, UP), np.broadcast_to(UP, axis.shape))
        delta = filtered(slerp(IDENTITY, flatten, (amount / np.maximum(angles, 1e-8))[:, None]), times, cyclic)
        measured = 2 * np.arccos(np.clip(delta[:, 3], 0, 1))
        amount = np.minimum(measured, budget)
        rotation = slerp(toe_q, product(delta, toe_q), (amount / np.maximum(measured, 1e-8))[:, None])
        flex = product(inverse(ankle.q), rotation)
        after = 2 * np.arccos(np.clip(np.abs(dot(flex, bind)[:, 0]), 0, 1))
        before = np.maximum(self.height(model) - y, 0.0)
        lift = np.maximum(self.height(model, rotation) - y, 0.0)
        detail = {
            "toe": self.label,
            "samples": len(self.weight),
            "penetrationBefore": round(float(before.max()), 7),
            "tiltCorrection": round(float(np.degrees(amount.max())), 3),
            "bendBefore": round(float(np.degrees(original.max())), 3),
            "bendAfter": round(float(np.degrees(after.max())), 3),
            "lift": round(float(lift.max()), 7),
        }
        return rotation, lift, detail
