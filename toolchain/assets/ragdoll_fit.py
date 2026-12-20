"""Resolve biped topology and infer positive local flexion axes from the actual deformed chain."""

from __future__ import annotations

import math
import re

import numpy as np

from toolchain.projects.project import Problem
from .lod_glb import raw
from .ragdoll_shape import envelopes, fit_bodies
from .retarget_io import library
from .retarget_match import SIDES, candidates
from .retarget_pose import Body, inverse, norm, rotate, unit

CHAINS = (("upperArm", "lowerArm", "hand"), ("thigh", "calf", "foot"))
LIMBS = [(f"{side}.{a}", f"{side}.{b}", f"{side}.{c}") for side in SIDES for a, b, c in CHAINS]
REQUIRED = ["pelvis", "head", *(role for chain in LIMBS for role in chain)]
ROLES = [*REQUIRED, "spine", "neck", "left.toe", "right.toe"]


def label(rig, node):
    name = rig.label(node)
    return name if name and not name.startswith("#") and len(rig.names[name]) == 1 else f"#{node}"


def joint(rig, key):
    if re.fullmatch(r"#[0-9]+", key) and len(key) <= 11:
        i = int(key[1:])
        if i < len(rig.nodes):
            return i
    matching = rig.names.get(key, [])
    if len(matching) == 1:
        return matching[0]
    raise Problem("ragdoll_joint", "Name a unique node or use #index.", node=key, candidates=matching)


def resolve(rig, overrides):
    unknown = overrides.keys() - set(ROLES)
    if unknown:
        raise Problem("ragdoll_option", "Unknown --map role.", unknown=sorted(unknown), available=ROLES)
    matched = {role: joint(rig, key) for role, key in overrides.items()}
    roles = {role: [i for i in ids if i in rig.active] for role, ids in candidates(rig, matched.get("pelvis")).items()}
    issues = {}
    for role in ROLES:
        if role in matched or role == "spine":
            continue
        choices = roles.get(role, [])
        if len(choices) == 1:
            matched[role] = choices[0]
        elif choices or role in REQUIRED:
            issues[role] = [label(rig, i) for i in choices]
    if issues:
        raise Problem(
            "ragdoll_roles", "Resolve missing or ambiguous joints with --map ROLE=JOINT.", roles=issues, available=ROLES
        )
    if "spine" not in matched:
        branches = [matched[k] for k in ("head", "left.upperArm", "right.upperArm")]
        chain = [
            i
            for i in rig.ancestors(branches[0])
            if i in roles.get("spine", []) and all(rig.under(k, i) for k in branches)
        ]
        if not chain:
            raise Problem(
                "ragdoll_roles",
                "Use --map spine=JOINT for a torso above the pelvis carrying both arms and head.",
                roles={"spine": [label(rig, i) for i in roles.get("spine", [])]},
            )
        # Choose a central vertebra when several span the rib cage.
        chain.reverse()
        matched["spine"] = chain[len(chain) // 2]
    if len(set(matched.values())) != len(matched):
        raise Problem("ragdoll_roles", "Choose a different joint for each role.", mapping=matched)
    for role, i in matched.items():
        if i not in rig.active or "mesh" in rig.nodes[i]:
            raise Problem(
                "ragdoll_roles", "Choose an active bone, not a mesh or hidden node.", role=role, node=label(rig, i)
            )
    segments = {"pelvis": "spine", "spine": "neck" if "neck" in matched else "head", "head": None}
    paths = [["pelvis", "spine", *(["neck"] if "neck" in matched else []), "head"]]
    for upper, lower, tip in LIMBS:
        segments[upper] = lower
        segments[lower] = tip
        paths.append(["spine" if upper.endswith(".upperArm") else "pelvis", upper, lower, tip])
        if tip.endswith(".hand"):
            # Let each palm catch the fall in its actual animated direction.
            segments[tip] = None
        else:
            toe = tip[:-4] + "toe"
            segments[tip] = toe if toe in matched else None
            if toe in matched:
                paths[-1].append(toe)
    selected = set(matched.values())
    for path in paths:
        for parent, child in zip(path, path[1:]):
            nearest = next((i for i in rig.ancestors(matched[child]) if i in selected), None)
            if nearest != matched[parent]:
                raise Problem(
                    "ragdoll_chain",
                    "Expected a descendant along this chain.",
                    role=child,
                    chain=path,
                    nodes=[label(rig, matched[k]) for k in path],
                )
    return matched, segments


def sample_times(rig, clip, nodes):
    """Keep isolated bend spikes at authored key times as well as the uniform sweep."""
    duration = rig.length(clip)
    count = min(49, max(13, math.ceil(duration * 15) + 1))
    action = rig.clips[clip]
    clocks = {
        action["samplers"][channel["sampler"]]["input"]
        for channel in action["channels"]
        if channel["target"]["node"] in nodes and channel["target"]["path"] != "weights"
    }
    moments = set(np.linspace(0, duration, count))
    clipped = False
    for clock in sorted(clocks):
        rows = rig.streams.rows(clock, f"/accessors/{clock}", "SCALAR")
        times = raw(rows).ravel()
        step = max(1, math.ceil(rows.count / 512))
        moments.update(times[::step].tolist())
        clipped |= step > 1
    times = np.array(sorted(moments))
    if len(times) > 1024:
        return times[np.linspace(0, len(times) - 1, 1024, dtype=int)], True
    return times, clipped


def sample(body, joints, clips):
    # Keep just the four short limb measurements per frame, even for large rigs.
    probes = {name: [] for _, name, _ in LIMBS}
    markers = []
    sparse = []
    nodes = set(body.order)
    preview = body.neutral
    for clip in (None, *clips):
        if clip is None:
            frame, times = body.neutral, [0.0]
        else:
            times, clipped = sample_times(body.rig, clip, nodes)
            if clipped:
                sparse.append(clip)
            frame = body.fk(body.rig.sample(clip, times, transform_nodes=nodes), len(times))
            if clip == clips[0]:
                preview = frame
        markers.extend((clip, float(t)) for t in times)
        for upper, lower, tip in LIMBS:
            a, b, c = [frame[joints[key]] for key in (upper, lower, tip)]
            if min(norm(b.p - a.p).min(), norm(c.p - b.p).min()) < 0.0002:
                raise Problem("ragdoll_chain", "A limb has a zero-length segment.", role=lower, clip=clip)
            u = rotate(inverse(b.q), unit(b.p - a.p))
            v = rotate(inverse(b.q), unit(c.p - b.p))
            probes[lower].append((np.cross(u, v), (u * v).sum(axis=1), v))
    return preview, markers, probes, sparse


def hinge(role, data, markers, override):
    cross, dot, directions = (np.concatenate(parts) for parts in zip(*data))
    lengths = norm(cross).ravel()
    mask = lengths > math.sin(math.radians(10))
    total = cross[mask].sum(axis=0)
    support = int(mask.sum())
    agreement = float(np.linalg.norm(total) / max(1.0e-8, lengths[mask].sum()))
    evidence = {"bentSamples": support, "axisAgreement": round(agreement, 5)}
    if override is None and (support < 3 or agreement < 0.86):
        return None, {**evidence, "issue": "Not enough consistent bend. Supply --axis or choose an active --clip."}
    # Use a local hinge, not a global X convention. Mirrored rigs may use
    # opposite signs, or a different axis entirely, for the two elbows.
    axis = unit(np.asarray(override if override is not None else total))
    angles = np.degrees(np.arctan2(cross @ axis, dot))
    parallel = np.abs(directions @ axis)
    peak = int(angles.argmax())
    evidence.update(
        axisSource="explicit" if override is not None else "motion",
        bendDegrees=[round(float(angles.min()), 3), round(float(angles.max()), 3)],
        peak={"clip": markers[peak][0], "time": markers[peak][1]},
    )
    # Match the engine's signed hinge validation with a small safety margin.
    bad = np.flatnonzero((angles < -9.5) | (parallel > 0.495))
    if len(bad):
        i = int(bad[0])
        clip, time = markers[i]
        evidence.update(
            issue="Inverted bend or axis along the lower segment.",
            clip=clip,
            time=time,
            angle=round(float(angles[i]), 4),
            parallel=round(float(parallel[i]), 4),
        )
        if override is not None:
            raise Problem("ragdoll_axis", "The supplied axis conflicts with this pose.", role=role, **evidence)
        return None, evidence
    if override is None and np.ptp(angles) < 3:
        return None, {**evidence, "issue": "Nearly fixed bend. Supply --axis or choose a clip with more flexion."}
    limit = min(180, max(150, math.ceil(float(angles.max()) + 4)))
    return {"joint": "hinge", "axis": axis.round(6).tolist(), "limit": limit}, evidence


def analyze(source, clips, mapping, axes, mass):
    with library(source) as rig:
        return analyze_rig(rig, clips, mapping, axes, mass)[0]


def measure(rig, mapping, visible=None):
    joints, segments = resolve(rig, mapping)
    body = Body(rig, joints.values(), None)
    labels = {k: label(rig, i) for k, i in joints.items()}
    surfaces = envelopes(rig, {joints[k]: k for k in segments}, visible)
    return body, joints, segments, labels, surfaces


def analyze_rig(rig, clips, mapping, axes, mass, *, visible=None):
    bends = [k for _, k, _ in LIMBS]
    if set(axes) - set(bends):
        raise Problem("ragdoll_option", "Use --axis only for elbows or knees.", available=bends)
    body, joints, segments, labels, surfaces = measure(rig, mapping, visible)
    if clips is None:
        clips = sorted(rig.clips, key=lambda name: not name.lower().startswith("idle"))
    elif len(set(clips)) != len(clips) or any(name not in rig.clips for name in clips):
        raise Problem("ragdoll_clip", "Choose distinct existing clips.", available=list(rig.clips))
    preview, markers, probes, sparse = sample(body, joints, clips)
    profile, report = fit_bodies(body.neutral, preview, joints, labels, segments, surfaces, mass)
    warnings = []
    if sparse:
        warnings.append({"clips": sparse, "message": "Dense clips were subsampled. Check extreme poses manually."})
    for k, probe in probes.items():
        rule, evidence = hinge(k, probe, markers, axes.get(k))
        report[k]["bend"] = evidence
        if rule:
            profile[k].update(rule)
        else:
            warnings.append({"role": k, "joint": "ball", "message": evidence["issue"]})
    for role, entry in report.items():
        if entry["estimate"]:
            warnings.append({"role": role, "message": "Check estimated dimensions or tip against the rendered skin."})
    result = {
        "status": "review" if warnings else "ready",
        "warnings": warnings,
        "copyright": rig.doc.get("asset", {}).get("copyright", ""),
        "joints": labels,
        "explicit": sorted(mapping),
        "reference": {"clip": clips[0] if clips else None, "time": 0},
        "clips": clips,
        "samples": len(markers),
        "segments": report,
        "profile": {"frequency": 0.6, "bones": list(profile.values())},
    }
    return result, body, joints, surfaces
