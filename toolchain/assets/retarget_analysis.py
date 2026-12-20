"""Explain a proposed retarget profile before baking a whole library."""

from __future__ import annotations

import math
import numpy as np

from toolchain.projects.project import Problem
from .retarget import name, valid
from .retarget_io import library
from .retarget_match import LEGS, SIDES, suggest
from .retarget_pose import Transfer, chain_indices, lengths, rotate


def selection(src, dst, names, prefix):
    selected = names or list(src.clips)
    valid(selected and len(selected) == len(set(selected)), "/clips", "Select at least one distinct source clip")
    for key in selected:
        src.length(key)
        valid(name(key) and name(prefix + key), "/clips", "Choose nonempty names for the clips")
    used = [prefix + key for key in selected if prefix + key in dst.clips]
    if used:
        raise Problem(
            "retarget_conflict", "Clip names already exist on the target. Choose a different --prefix.", conflicts=used
        )
    return {key: {"as": prefix + key} if prefix else {} for key in selected}


def calibration(job, roles, warnings):
    src, dst = job.a, job.b
    profile = job.spec
    target = {k: job.map[i] for k, i in roles.items()}
    scale = 1.0
    yaw = 0.0
    if all(key in roles for key in LEGS):

        def measure(bind, keys):
            legs = [[keys[side + "." + joint] for joint in ("thigh", "calf", "foot")] for side in SIDES]
            axis = bind[legs[0][0]].p[0] - bind[legs[1][0]].p[0]
            if math.hypot(axis[0], axis[2]) < 1.0e-6:
                raise Problem(
                    "retarget_incompatible", "The thigh joints coincide. Align a neutral pose before transfer."
                )
            return sum(lengths(bind, leg) for leg in legs), math.atan2(axis[0], axis[2])

        a, first = measure(src, roles)
        b, second = measure(dst, target)
        scale = b / a
        if abs(scale - 1) > 1.0e-5:
            profile["scale"] = scale
        yaw = math.remainder(second - first, math.tau)
        if abs(yaw) > math.radians(1.0):
            profile["yaw"] = round(math.degrees(yaw), 6)
            warnings.append(
                {
                    "code": "heading",
                    "message": "Check the proposed yaw against the character's forward axis.",
                    "yaw": profile["yaw"],
                }
            )
        else:
            yaw = 0.0
    axis = np.array([0.0, math.sin(yaw / 2), 0.0, math.cos(yaw / 2)])
    segments = []
    for side in SIDES:
        for start, end in (("thigh", "calf"), ("calf", "foot"), ("upperArm", "lowerArm"), ("lowerArm", "hand")):
            key, child = side + "." + start, side + "." + end
            if key not in roles or child not in roles:
                continue
            a = rotate(axis, src[roles[child]].p[0] - src[roles[key]].p[0])
            b = dst[target[child]].p[0] - dst[target[key]].p[0]
            x, y = float(np.linalg.norm(a)), float(np.linalg.norm(b))
            if min(x, y) < 1.0e-7:
                raise Problem("retarget_incompatible", "A limb segment has zero length.", role=key, child=child)
            angle = math.degrees(math.acos(np.clip(np.dot(a, b) / (x * y), -1.0, 1.0)))
            segments.append(
                {
                    "role": key,
                    "child": child,
                    "sourceLength": x,
                    "targetLength": y,
                    "relativeScale": round(y / (scale * x), 6),
                    "angleDegrees": round(angle, 4),
                }
            )
    for code, message, keys in (
        (
            "pose",
            "Neutral directions differ. Set sourcePose and targetPose to matching reference frames.",
            [s["role"] for s in segments if s["angleDegrees"] > 12],
        ),
        (
            "proportions",
            "Limb proportions differ. Review foot contacts and prop grips after transfer.",
            [s["role"] for s in segments if abs(s["relativeScale"] - 1) > 0.08],
        ),
    ):
        if keys:
            warnings.append({"code": code, "message": message, "roles": keys})
    return segments


def coverage(job, warnings):
    src = job.src
    turns = set(job.source.bind)
    translations = {job.root_in, *src.ancestors(job.root_in)}
    if job.pelvis is not None:
        translations.update((job.pelvis, *src.ancestors(job.pelvis)))
    clips, lost, extracted, blocked = [], set(), [], []
    for key, rule in job.spec["clips"].items():
        changing, used, capable = set(), set(), False
        for i, prop, moves in src.transform_activity(key):
            if prop == "scale" and i in turns and moves:
                raise Problem(
                    "retarget_scale", "Bake animated joint scale before transfer.", animation=key, node=src.label(i)
                )
            contributes = (prop == "rotation" and i in turns) or (prop == "translation" and i in translations)
            capable |= contributes
            if moves:
                changing.add(i)
                if contributes:
                    used.add(i)
        if not capable or (changing and not used):
            blocked.append(key)
        lost.update(changing - used)
        clips.append(
            {
                "source": key,
                "name": rule.get("as", key),
                "duration": src.length(key),
                "moving": len(changing),
                "contributing": len(used),
            }
        )
        extras = src.clips[key].get("extras")
        if isinstance(extras, dict) and "ifscapeRootMotion" in extras:
            extracted.append(key)
    if blocked:
        raise Problem(
            "retarget_incompatible",
            "Some clips would lose all skeletal motion. Check the mapping or select other clips.",
            clips=blocked,
            ignored=sorted(src.label(i) for i in lost),
        )
    if lost:
        warnings.append(
            {
                "code": "ignored",
                "message": "Some moving nodes do not drive the selected target joints.",
                "joints": sorted(src.label(i) for i in lost),
            }
        )
    if extracted:
        warnings.append(
            {
                "code": "extracted",
                "message": "Root motion metadata is not transferred. Use the original moving clips.",
                "clips": extracted,
            }
        )
    return clips


def hands(job, roles):
    """Resolve anatomical pivots once for baked grips and runtime contact fitting."""
    src, dst = job.src, job.dst

    def points(rig, node):
        return [rig.label(i) for i in rig.nodes[node].get("children", []) if "mesh" not in rig.nodes[i]][:8]

    def runtime(row, shoulder, elbow, hand):
        spans = ((shoulder, elbow), (elbow, hand))
        if not all(a in dst.ancestors(b) for a, b in spans):
            row["contactIssue"] = "Check the shoulder and elbow hierarchy before runtime IK."
            return
        if any(np.linalg.norm(job.b[b].p - job.b[a].p) < 1.0e-7 for a, b in spans):
            row["contactIssue"] = "The upper arm or forearm has zero length. Check the runtime IK pivots."
            return
        rule = {"node": dst.label(hand)}
        if any(dst.parents.get(b) != a for a, b in spans):
            rule.update(root=dst.label(shoulder), joint=dst.label(elbow))
        slots = [
            key
            for key in row["targetPoints"]
            if any("mesh" in dst.nodes[i] for i in dst.nodes[dst.node(key)].get("children", []))
        ]
        if len(slots) == 1:
            rule["point"] = slots[0]
        row["contactFit"] = rule

    result = []
    for side in SIDES:
        keys = [side + "." + part for part in ("upperArm", "lowerArm", "hand")]
        if not all(k in roles for k in keys):
            continue
        origin = [roles[k] for k in keys]
        target = [job.map[i] for i in origin]
        row = {
            "side": side,
            "chain": [src.label(i) for i in origin],
            "target": [dst.label(i) for i in target],
            "sourcePoints": points(src, origin[-1]),
            "targetPoints": points(dst, target[-1]),
        }
        try:
            _, _, helpers = chain_indices(src, dst, job.map, row)
        except Problem as exc:
            row["gripIssue"] = str(exc)
        else:
            if helpers:
                row["helpers"] = helpers
        runtime(row, *target)
        result.append(row)
    return result


def analyze(
    source, target, names, prefix, root, overrides, plant=None, clearance=None, pace=None, soles=None, arms=None
):
    with library(source, motion_only=True) as src, library(target) as dst:
        chosen = selection(src, dst, names, prefix)
        profile, roles, methods = suggest(src, dst, root, overrides)
        profile["clips"] = chosen
        job = Transfer(src, dst, profile)
        warnings = []
        segments = calibration(job, roles, warnings)
        clips = coverage(job, warnings)
        valid(clearance is None or plant, "/clearance", "Use --clearance with --plant")
        valid(
            pace is None or (pace in ("auto", "support") and plant), "/pace", "Use --pace auto or support with --plant"
        )
        valid(
            soles is None or (soles in ("joints", "mesh") and plant),
            "/soles",
            "Use --soles joints or mesh with --plant",
        )
        if plant:
            from .retarget_contacts import prepare

            contacts = prepare(
                job, roles, plant, 0.011 if clearance is None else clearance, pace or "auto", soles or "joints"
            )
            warnings.append(
                {
                    "code": "soles",
                    "message": "Check boot geometry, ankle and toe weights, and toe bend under load."
                    if soles == "mesh"
                    else "Sole offsets and heels are estimated from the ankle and toe joints. Check actual shoes.",
                }
            )
        if arms:
            from .retarget_shell import fit

            profile["armClearance"] = fit(job, roles, arms)
            warnings.append(
                {
                    "code": "arm_clearance",
                    "message": "Review fitted body and arm spheres. Keep intentional touches out of automatic correction.",
                }
            )
        by_node = {i: key for key, i in roles.items()}
        pairs = [
            {"source": src.label(i), "target": dst.label(j), "method": methods.get(i, "name"), "role": by_node.get(i)}
            for i, j in job.map.items()
        ]
        missing = sorted(
            src.label(i)
            for i, node in enumerate(src.nodes)
            if node.get("name") and i not in job.map and "mesh" not in node and src.under(i, job.root_in)
        )
        if missing:
            warnings.append(
                {"code": "unmapped", "message": "Review omitted joints and helper chains.", "joints": missing}
            )
        return {
            "status": "review" if warnings else "ready",
            **({"plant": contacts} if plant else {}),
            "profile": profile,
            "warnings": warnings,
            "pairs": pairs,
            "hands": hands(job, roles),
            "segments": segments,
            "clips": clips,
            "coverage": {"mapped": len(job.map), "unmapped": len(missing), "clips": len(clips)},
            "copyright": {
                "source": src.doc.get("asset", {}).get("copyright"),
                "target": dst.doc.get("asset", {}).get("copyright"),
            },
        }
