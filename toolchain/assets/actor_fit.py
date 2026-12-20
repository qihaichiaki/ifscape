"""Derive controller-independent character data from the imported skin and measured contact windows."""

from __future__ import annotations

import math

import numpy as np

from toolchain.projects.project import Problem
from . import gait_analysis, gait_swing, ragdoll_fit
from .model_nodes import Layout
from .retarget_io import library
from .retarget_match import SIDES, role
from .retarget_pose import inverse, rotate
from .skin_pose import vertex_samples


def sample(body, clip, phase):
    times = np.asarray(phase) * body.rig.length(clip)
    return body.fk(body.rig.sample(clip, times, transform_nodes=set(body.order)), len(times))


def phase_at(contact, other, time):
    """Map an authored offset after touchdown through both arcs of gait synchronization."""
    gap = (other["start"] - contact["start"]) % 1
    return 0.5 * (min(time / gap, 1) + max(time - gap, 0) / (1 - gap))


def spans(row):
    a, b = row["contacts"]
    return [round(phase_at(i, j, i["end"] - i["start"]), 6) for i, j in ((a, b), (b, a))]


def landing(body, joints, toes, walk, jump):
    # A short walk pivots where the midfoot passes under the hip.
    # A run aims at the leg already reaching down in the airborne loop.
    left, right = walk["contacts"]
    offset = np.linspace(0, left["end"] - left["start"], 49)
    pose = sample(body, walk["clip"], (left["start"] + offset) % 1)
    mid = 0.5 * (pose[joints["left.foot"]].p + pose[toes[0]].p)
    reach = (mid - pose[joints["left.thigh"]].p)[:, 2]
    slow = phase_at(left, right, offset[np.argmin(np.abs(reach))])
    air = sample(body, jump, np.linspace(0, 1, 49))
    heights = [air[i].p[:, 1] for i in toes]
    lead = int(np.median(heights[1] - heights[0]) < 0)
    return [round(float(slow), 6), lead * 0.5], {
        "jump": jump,
        "lead": SIDES[lead],
        "leadShare": round(float(np.mean(heights[lead] <= heights[1 - lead])), 4),
        "lowest": [round(float(h.min()), 5) for h in heights],
        "seam": round(max(float(np.linalg.norm(air[i].p[-1] - air[i].p[0])) for i in joints.values()), 5),
    }


def sole(side, body, joints, labels, points, warnings):
    roles = [f"{side}.{k}" for k in ("thigh", "calf", "foot")]
    hip, knee, ankle = [joints[r] for r in roles]
    toe = joints.get(f"{side}.toe", ankle)
    if hip not in body.rig.ancestors(knee) or knee not in body.rig.ancestors(ankle) or not body.rig.under(toe, ankle):
        warnings.append({"side": side, "message": "Foot IK needs thigh, calf, ankle and optional toe on one limb."})
        return None
    if len(points) < 8:
        warnings.append({"side": side, "message": "Too few visible vertices on this foot to estimate the sole."})
        return None
    origin, tip = body.neutral[ankle], body.neutral[toe]
    local = tip.p[0] - origin.p[0]
    local[1] = 0
    if np.linalg.norm(local) < 0.001:
        local = np.array([0.0, 0.0, 1.0])
    forward = local / np.linalg.norm(local)
    lateral = np.cross([0, 1, 0], forward)
    if forward[2] < 0.5:
        warnings.append({"side": side, "message": "The foot points away from +Z. Check the toe mapping or bind pose."})
        return None
    # Inset the two ends so isolated tip vertices and bevels do not
    # dominate tread clearance. The ball still rotates about the true toe.
    v = points - origin.p[0]
    low = np.quantile(v[:, 1], 0.01)
    back, front = np.quantile(v @ forward, [0.03, 0.97])
    a, b = np.quantile(v @ lateral, [0.05, 0.95])
    if front - back < 0.02 or b - a < 0.005:
        warnings.append({"side": side, "message": "Degenerate foot geometry. Check scale and skin weights."})
        return None
    ball = local @ forward if ankle != toe else back + 0.68 * (front - back)
    heel = min(back, ball - 0.01)
    if not heel < ball < front:
        warnings.append({"side": side, "message": "Ankle or toe is outside the boot. Check foot contact points."})
        return None

    def offset(distance, frame):
        p = origin.p[0] + distance * forward + [0, low, 0]
        return (rotate(inverse(frame.q), p - frame.p[0]) / frame.scale).round(6).tolist()

    half = (b - a) / (2 * origin.scale)
    if abs(rotate(origin.q, np.array([1.0, 0.0, 0.0])) @ lateral) < 0.95:
        warnings.append({"side": side, "message": "Ankle X is not the sole width axis. Using centre probes only."})
        half = 0
    foot = dict(zip(("hip", "knee", "ankle"), (labels[r] for r in roles)))
    if toe != ankle:
        foot["toe"] = labels[f"{side}.toe"]
    return {
        **foot,
        "heel": offset(heel, origin),
        "ball": offset(ball, origin),
        "tip": offset(front - 0.04 * (front - back), tip),
        "halfWidth": round(float(half), 6),
    }


def clips_for(rig, args):
    names = [args.idle, *args.clip, args.jump, *args.rise]
    if args.jab is not None:
        names.append(args.jab)
    if len(names) != len(set(names)) or any(name not in rig.clips or not name for name in names):
        raise Problem(
            "actor_clip", "Choose distinct clips present on this character.", clips=names, available=list(rig.clips)
        )
    for name in names:
        if (name != args.jump and rig.length(name) <= 0) or len(name.encode("utf-8")) > 256:
            raise Problem("actor_clip", "Check clip duration and name length.", clip=name)
    return names


def upper_body(rig, joints, meshes, args, warnings):
    """Start above the gait, independently of the physical torso's centre of mass."""
    arms = [joints[f"{side}.upperArm"] for side in SIDES]
    legs = [joints[f"{side}.thigh"] for side in SIDES]
    pelvis = joints["pelvis"]
    trunk = []
    for i in rig.ancestors(joints["head"]):
        if i == pelvis:
            break
        if all(rig.under(arm, i) for arm in arms) and not any(rig.under(leg, i) for leg in legs):
            trunk.append(i)
    trunk.reverse()
    if args.jab_root is not None:
        root = ragdoll_fit.joint(rig, args.jab_root)
        if root not in trunk:
            raise Problem(
                "actor_jab_root",
                "Choose a torso joint above the pelvis carrying both arms and the head.",
                node=args.jab_root,
                available=[ragdoll_fit.label(rig, i) for i in trunk],
            )
        return ragdoll_fit.label(rig, root)
    # Prefer the lowest keyed spine in the visible skin. A held orientation
    # is significant too: the layer may need to cancel the run's torso lean.
    skinned = {i for m in meshes if "skin" in rig.nodes[m] for i in rig.doc["skins"][rig.nodes[m]["skin"]]["joints"]}
    keyed = {c["target"]["node"] for c in rig.clips[args.jab]["channels"] if c["target"]["path"] == "rotation"}
    for i in trunk:
        if i in keyed and i in skinned and role(rig.nodes[i].get("name", "")) == "spine":
            return ragdoll_fit.label(rig, i)
    root = joints["spine"]
    if root not in trunk:
        raise Problem("actor_jab_root", "No upper-body mask separates the arms from both thighs.")
    warnings.append(
        {"clip": args.jab, "message": "No keyed spine was identified. Check the upper-body mask or set --jab-root."}
    )
    return ragdoll_fit.label(rig, root)


def movement(body, joints, labels, args, warnings):
    keys = [f"{side}.toe" if f"{side}.toe" in joints else f"{side}.foot" for side in SIDES]
    toes = [joints[key] for key in keys]
    gait = gait_analysis.analyze_rig(
        body.rig, [labels[key] for key in keys], args.clip, args.idle, args.clearance, "auto", nodes=toes
    )
    for row in gait["clips"]:
        if row["speedSource"] == "source":
            raise Problem(
                "actor_motion", "Extract travel with asset root-motion before driving a controller.", clip=row["clip"]
            )
        if row["directionXZ"][1] < math.cos(math.radians(15)):
            raise Problem(
                "actor_direction", "Choose a forward (+Z) stride.", clip=row["clip"], direction=row["directionXZ"]
            )
        for issue in row["warnings"]:
            if issue != "estimatedSpeed":
                warnings.append({"clip": row["clip"], "message": issue})
    plant, report = landing(body, joints, toes, gait["clips"][0], args.jump)
    if report["leadShare"] < 0.8:
        warnings.append({"clip": args.jump, "message": "The lower foot changes during flight. Review landing phases."})
    if report["seam"] > 0.05:
        warnings.append({"clip": args.jump, "message": "Airborne pose changes at the loop seam. Review long jumps."})
    return gait, plant, report


def recovery(body, joints, idle, clips, warnings):
    head = joints["head"]
    height = idle[head].p[0, 1]
    for clip in clips:
        frames = sample(body, clip, [0, 1])
        first, last = frames[head].p[:, 1]
        if first > 0.85 * height or abs(last - height) > 0.15 * height:
            warnings.append(
                {
                    "clip": clip,
                    "message": "Expected a get-up starting low and ending upright. Check playback direction.",
                }
            )
        yield {"clip": clip, "headY": [round(float(y), 5) for y in (first, last, height)]}


def bounds(rig, meshes, idle, controller, warnings):
    local = rig.sample(idle, np.array([0.0]))
    count = 0
    lower, upper = np.full(3, np.inf), np.full(3, -np.inf)
    for _, _, points in vertex_samples(rig, meshes, local):
        count += len(points)
        lower = np.minimum(lower, points.min(axis=0))
        upper = np.maximum(upper, points.max(axis=0))
    if not np.isfinite([lower, upper]).all():
        raise Problem("actor_pose", "The idle pose has invalid mesh bounds.", clip=idle)
    if abs(lower[1]) > 0.05:
        warnings.append({"message": "Check scale and floor origin. Idle geometry should touch Y=0."})
    if "height" in controller and upper[1] > controller["height"] + 0.05:
        warnings.append(
            {"message": "The standing capsule is shorter than the visible character. Review overhead clearance."}
        )
    return {"clip": idle, "time": 0, "samples": count, "min": lower.round(5).tolist(), "max": upper.round(5).tolist()}


def assemble(args, src, folder, graph, mapping, axes, controller):
    controller = {
        key: v
        for key, v in controller.items()
        if key in ("height", "radius", "speed") and type(v) in (int, float) and 0 < v < 1.0e5
    }
    with library(src) as rig:
        clips = clips_for(rig, args)
        if "*" in args.hide or len(set(args.hide)) != len(args.hide):
            raise Problem("actor_node", "Name each hidden subtree once. Wildcards are not allowed.")
        nodes = dict.fromkeys(args.hide, False)
        visible = Layout(rig.doc).select(nodes)
        meshes = sorted(i for i in visible if "mesh" in rig.nodes[i])
        warnings, files = [], {}
        mesh = {"model": args.model, "animation": args.idle, "nearFade": 1.1}
        if nodes:
            mesh["nodes"] = nodes
        cfg = {"schema": "ifscape.locomotion/1", "graph": f"{folder}/actor.graph.json"}
        if args.rise:
            physics, body, joints, surfaces = ragdoll_fit.analyze_rig(rig, clips, mapping, axes, 70.0, visible=visible)
            labels = physics["joints"]
            warnings.extend(physics["warnings"])
            files["actor.ragdoll.json"] = physics.pop("profile")
            cfg.update(
                ragdoll=f"{folder}/actor.ragdoll.json", impact=labels["spine"], pelvis=labels["pelvis"], rise=args.rise
            )
        else:
            body, joints, _, labels, surfaces = ragdoll_fit.measure(rig, mapping, visible)
            physics = None
        gait, cfg["landing"], report = movement(body, joints, labels, args, warnings)
        shape = bounds(rig, meshes, args.idle, controller, warnings)
        # A GLB → FBX → GLB resample can shift inferred sole speed by a few μm/s.
        if "speed" in controller and controller["speed"] + 1e-4 < gait["clips"][-1]["speed"]:
            warnings.append({"message": "The controller speed cap prevents reaching the fastest gait."})
        feet = [sole(side, body, joints, labels, surfaces[f"{side}.foot"], warnings) for side in SIDES]
        swing = None
        if all(feet):
            cfg.update(feet=feet, support=[spans(row) for row in gait["clips"]])
            swing = gait_swing.fit(body, joints, gait["clips"], cfg, warnings, controller.get("radius", 0.35))
            mesh["occluders"] = [
                {
                    "nodeA": f["ankle"],
                    "nodeB": f.get("toe", f["ankle"]),
                    "radius": round(max(0.045, min(0.15, f["halfWidth"] * 1.5)), 5),
                    "strength": 0.9,
                }
                for f in feet
            ]
        idle = sample(body, args.idle, [0])
        hip = round(float(idle[joints["pelvis"]].p[0, 1]), 5)
        if args.rise:
            cfg["hipHeight"] = hip
            physics["recovery"] = list(recovery(body, joints, idle, args.rise, warnings))
        if args.jab:
            cfg["jab"] = {
                "clip": args.jab,
                "root": upper_body(rig, joints, meshes, args, warnings),
                "duration": round(rig.length(args.jab), 6),
            }
        for state in ("rest", "move", "approach"):
            graph["states"][state]["motion"] = f"{folder}/gait.motion.json"
        graph["states"]["air"]["clip"] = args.jump
        files["actor.graph.json"] = graph
        files["gait.motion.json"] = gait.pop("profile")
        files["actor.prefab.json"] = {"mesh": mesh, "properties": {"locomotion": cfg}}
        rigid = [ragdoll_fit.label(rig, i) for i in meshes if "skin" not in rig.nodes[i]]
        if rigid:
            warnings.append(
                {"nodes": rigid, "message": "Check rigid accessories. Use --hide NODE for unused equipment."}
            )
        return files, {
            "status": "review" if warnings else "ready",
            "warnings": warnings,
            "copyright": rig.doc.get("asset", {}).get("copyright", ""),
            "visibleMeshes": [ragdoll_fit.label(rig, i) for i in meshes],
            "controller": controller,
            "bounds": shape,
            "joints": labels,
            "hipHeight": hip,
            "landing": report,
            "swing": swing,
            "gait": gait,
            "physics": physics,
        }
