"""Estimate whether swinging boots need extra ground clearance in a +Z locomotion cycle."""

from __future__ import annotations

import numpy as np

from .retarget_match import SIDES
from .retarget_pose import norm, unit


def smooth(t):
    t = np.clip(t, 0, 1)
    return t * t * (3 - 2 * t)


def curves(body, joints, rows, feet, spans):
    # Match the runtime's piecewise synchronization, including asymmetric
    # strides. Inspect the middle of the swing, away from intentional rolls.
    samples = []
    phase = np.arange(120) / 120
    for row, span in zip(rows, spans):
        for i, side in enumerate(SIDES):
            a, b = row["contacts"][i], row["contacts"][1 - i]
            gap = (b["start"] - a["start"]) % 1
            time = a["start"] + np.where(phase < 0.5, 2 * phase * gap, gap + (phase - 0.5) * 2 * (1 - gap))
            weight = smooth((phase - span[i]) / 0.15) * smooth((1 - phase) / 0.17)
            active = weight > 0.7
            if not active.any():
                continue
            times = (time[active] % 1) * body.rig.length(row["clip"])
            tracks = body.rig.sample(row["clip"], times, transform_nodes=set(body.order))
            pose = body.fk(tracks, len(times))
            hip, knee, ankle = [pose[joints[f"{side}.{k}"]] for k in ("thigh", "calf", "foot")]
            toe = pose[joints.get(f"{side}.toe", joints[f"{side}.foot"])]
            foot = feet[i]
            samples.append(
                (
                    weight[active],
                    weight[active] * smooth((0.82 - phase[active]) / 0.19),
                    hip.p,
                    knee.p,
                    ankle.p,
                    toe.p,
                    ankle.point(foot["heel"]),
                    ankle.point(foot["ball"]),
                    toe.point(foot["tip"]),
                )
            )
    return [np.concatenate(values) for values in zip(*samples)]


def evaluate(tracks, radius, clearance, ankle, toe):
    swing, curl, hip, knee, joint, pivot, heel, ball, tip = tracks

    def bend(v, degrees):
        angle = -np.radians(degrees) * curl
        sn, cs = np.sin(angle), np.cos(angle)
        return np.column_stack([v[:, 0], v[:, 1] * cs - v[:, 2] * sn, v[:, 1] * sn + v[:, 2] * cs])

    points = np.stack(
        [
            joint + bend(heel - joint, ankle),
            joint + bend(ball - joint, ankle),
            joint + bend(pivot - joint, ankle) + bend(tip - pivot, ankle + toe),
        ]
    )
    near = np.abs(norm(hip - knee) - norm(knee - joint))
    leg = joint - hip
    worst, margin = 0, np.inf
    # Simulate level ground and two opposing 25-degree grades. The
    # controller's lower sphere leaves its origin above an inclined plane.
    for slope in (0, np.tan(np.radians(25)), -np.tan(np.radians(25))):
        low = (points[:, :, 1] + points[:, :, 2] * slope).min(axis=0) + radius * (np.hypot(1, slope) - 1)
        goal = leg.copy()
        goal[:, 1] += np.clip(swing * clearance - low, 0, 0.26)
        distance = norm(goal)
        margin = min(margin, (distance - near).min())
        cosine = (unit(leg) * (goal / np.maximum(distance, 1.0e-8))).sum(axis=1)
        worst = max(worst, np.degrees(np.arccos(np.clip(cosine.min(), -1, 1))))
    return {
        "clearance": clearance,
        "ankle": ankle,
        "toe": toe,
        "kneeMargin": round(float(margin), 5),
        "legTurn": round(float(worst), 2),
    }


def fit(body, joints, rows, config, warnings, radius):
    data = curves(body, joints, rows, config["feet"], config["support"])
    if not data:
        return None
    report = {"samples": len(data[0]), "radius": radius, "lowShare": round(float(np.mean(data[-1][:, 1] < 0.035)), 5)}
    if report["lowShare"] < 0.05:
        return report
    # A foot that barely misses the ground can often just lift. On
    # short shins, first choose the smallest curl that avoids folding
    # the leg back on itself as the toe crosses under the hip.
    hinged = all("toe" in foot for foot in config["feet"])
    trials = report["trials"] = []
    for ankle, toe in ((0, 0), (8, 16), (14, 24), (18, 32), (24, 32), (30, 32)):
        trial = evaluate(data, radius, 0.06, ankle, toe if hinged else 0)
        trials.append(trial)
        if trial["kneeMargin"] >= 0.01 and trial["legTurn"] <= 25:
            config["swing"] = {key: trial[key] for key in ("clearance", "ankle", "toe")}
            return report
    warnings.append({"message": "No stable swing correction found. Review the shoe points and gait against slopes."})
    return report
