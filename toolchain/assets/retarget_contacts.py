"""Calibrate straight biped cycles on the source skeleton before the target can distort contacts."""

from __future__ import annotations

import numpy as np

from toolchain.projects.project import Problem
from .gait_analysis import cycle
from .retarget import valid
from .retarget_match import LEGS, SIDES
from .retarget_pose import Body, Transfer, inverse, rotate
from .root_motion import FIELD


def sole(rig, bind, ankle, toe):
    foot = bind[ankle]
    offset = bind[toe].p - foot.p
    if not rig.under(toe, ankle) or np.linalg.norm(offset[0, [0, 2]]) < 1e-5:
        raise Problem(
            "retarget_plant",
            "Expected a toe joint below each ankle with a horizontal offset. Use manual soles for this rig.",
            file=str(rig.file),
            ankle=rig.label(ankle),
            toe=rig.label(toe),
        )

    def local(factor):
        return (rotate(inverse(foot.q), offset * [factor, 1, factor])[0] / foot.scale).tolist()

    return local(1), local(-0.5)


def inspect(body, motion, feet, nodes, key, clearance, pace):
    rig = body.rig
    extras = rig.clips[key].get("extras")
    if isinstance(extras, dict) and FIELD in extras:
        raise Problem("retarget_plant", "Use the original stride before root motion extraction.", clip=key)
    # A turn can pass a height-only contact test. Reject it before inferring
    # the displacement of adjacent cycles in a single common heading.
    root = Body(rig, [motion], None)
    local = rig.sample(key, np.linspace(0, rig.length(key), 17), transform_nodes=set(root.order))
    pose = root.fk(local, 17)[motion]
    q = np.broadcast_to(pose.q, (17, 4))
    arc = np.degrees(2 * np.arccos(np.clip(np.abs(q @ q[0]), 0, 1)))
    if arc[-1] > 5 or arc.max() > 45 or abs(pose.p[-1, 1] - pose.p[0, 1]) > 0.02:
        raise Problem(
            "retarget_plant",
            "Expected a straight, level stride. Leave turns and jumps out of --plant.",
            clip=key,
            rotationDegrees=round(float(arc[-1]), 3),
        )
    try:
        return cycle(body, nodes, feet, key, clearance, pace, compensate=True)
    except Problem as exc:
        raise Problem(
            "retarget_plant",
            "Choose one alternating straight stride. Leave jumps, turns and idle clips out of --plant.",
            clip=key,
            reason=str(exc),
            detail=exc.details,
        ) from exc


def prepare(job, roles, names, clearance, pace, soles):
    valid(0 < clearance <= 1, "/clearance", "Choose a positive clearance of at most one meter")
    valid(len(names) <= 64 and len(names) == len(set(names)), "/plant", "Choose up to 64 distinct strides")
    clips = job.spec["clips"]
    missing = [key for key in names if key not in clips]
    if missing:
        raise Problem("retarget_plant", "Use selected source clip names for --plant.", clips=missing)
    required = [*LEGS, *(side + ".toe" for side in SIDES)]
    absent = [k for k in required if k not in roles]
    if absent:
        raise Problem("retarget_plant", "Map both leg chains through the toes, or author manual soles.", missing=absent)
    rig = job.src
    legs, nodes, targets = [], [], []
    for side in SIDES:
        chain = [roles[side + "." + joint] for joint in ("thigh", "calf", "foot")]
        toe = roles[side + ".toe"]
        nodes.append(toe)
        targets.append(job.dst.label(job.map[toe]))
        source, _ = sole(rig, job.a, chain[-1], toe)
        target, heel = sole(job.dst, job.b, job.map[chain[-1]], job.map[toe])
        legs.append(
            {
                "chain": [rig.label(i) for i in chain],
                "sourceSole": source,
                "targetSole": target,
                "probes": [heel],
            }
        )
    if soles == "mesh":
        from .retarget_shoe import measure

        pairs = [(job.map[roles[s + ".foot"]], job.map[roles[s + ".toe"]]) for s in SIDES]
        for leg, shoe in zip(legs, measure(job.dst, job.b, pairs)):
            del leg["probes"]  # The measured heel replaces the synthetic joint lever.
            leg["shoe"] = shoe
    job.spec.update(legs=legs, legClips=names)
    Transfer(rig, job.dst, job.spec)  # Reject incompatible target chains before writing a plan.
    feet = [rig.label(i) for i in nodes]
    body = Body(rig, nodes, None)
    rows = []
    for key in names:
        row = inspect(body, job.root_in, feet, nodes, key, clearance, pace)
        contacts = {}
        for leg, window in zip(legs, row["contacts"]):
            end = window["end"]
            contacts[leg["chain"][-1]] = [[window["start"], round(end - 1, 6) if end > 1 else end]]
        rule = clips[key]
        rule.update(contacts=contacts, contactCycle=True)
        # The source pose already carries its authored travel. For a fitted
        # moving clip the controller must supply only the signed difference.
        if "compensation" in row:
            rule["travel"] = row["compensation"]
        elif row["speedSource"] in {"support", "contacts"}:
            rule["travel"] = [round(x * row["stride"], 6) for x in row["directionXZ"]]
        rows.append(row)
    return {
        "sourceFeet": feet,
        "targetFeet": targets,
        "clearance": clearance,
        "pace": pace,
        "soles": soles,
        "clips": rows,
    }
