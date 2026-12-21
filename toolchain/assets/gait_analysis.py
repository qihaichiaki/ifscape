"""Offline biped contact estimates. All positions are in model space, with +Y up."""

from __future__ import annotations

import math

import numpy as np

from toolchain.projects.project import Problem
from .retarget import scalar
from .retarget_io import CONTACTS, library
from .retarget_pose import Body, slerp
from .root_motion import FIELD


def rounded(x):
    return round(float(x), 6)


def runs(mask):
    """Circular [start,end) spans. A contact can cross phase zero."""
    starts = np.flatnonzero(mask & ~np.roll(mask, 1))
    ends = np.flatnonzero(~mask & np.roll(mask, 1))
    if not starts.size:
        return []
    first = int(ends[0] < starts[0])
    return [(int(i), int(j if j > i else j + mask.size)) for i, j in zip(starts, np.roll(ends, -first))]


def support(mask, clip, foot):
    # Bridge brief noise at the floor. Never join across a sustained swing.
    n = mask.size
    for start, end in runs(~mask):
        if end - start <= round(n * 0.024):
            mask[np.arange(start, end) % n] = True
    windows = sorted(runs(mask), key=lambda pair: pair[0] - pair[1])
    longest = windows[0][1] - windows[0][0] if windows else 0
    if not 0.04 * n <= longest <= 0.82 * n:
        raise Problem(
            "gait_contact", "No sustained support. Check the foot node, clearance and clip.", clip=clip, foot=foot
        )
    if len(windows) > 1 and windows[1][1] - windows[1][0] >= longest * 0.65:
        raise Problem("gait_contact", "Multiple support intervals. Choose a single stride.", clip=clip, foot=foot)
    return np.arange(*windows[0])


def sample(body, nodes, clip):
    rig = body.rig
    duration = rig.length(clip)
    if duration <= 0:
        raise Problem("gait", "Expected a positive clip duration.", clip=clip)
    n = min(4096, max(160, math.ceil(duration * 240)))
    if (n + 1) * len(body.order) > 1_000_000:
        raise Problem("gait", "The combined clip length and foot hierarchy are too large.", clip=clip)
    phase = np.linspace(0, 1, n + 1)
    local = rig.sample(clip, phase * duration, transform_nodes=set(body.order))
    frames = body.fk(local, n + 1)
    pose = np.stack([frames[i].p for i in nodes])
    points = pose.copy()
    extras = rig.clips[clip].get("extras")
    motion = extras.get(FIELD) if isinstance(extras, dict) else None
    if motion:
        if motion.get("version") == 2:
            raise Problem(
                "gait_direction",
                "Select a planar locomotion cycle. Extract its root motion without --vertical.",
                clip=clip,
            )
        keys = np.asarray(motion["keys"])
        if np.abs(keys[:, 3]).max() > 5:
            raise Problem("gait_direction", "Choose straight locomotion cycles without turning.", clip=clip)
        x, z, yaw = (np.interp(phase, keys[:, 0], column) for column in keys[:, 1:].T)
        c, s = np.cos(np.radians(yaw)), np.sin(np.radians(yaw))
        px, pz = points[:, :, 0].copy(), points[:, :, 2].copy()
        points[:, :, 0] = c * px + s * pz + x
        points[:, :, 2] = c * pz - s * px + z
        stride = np.array([x[-1], z[-1]])
    else:
        stride = (points[:, -1] - points[:, 0]).mean(axis=0)[[0, 2]]
    # Remove endpoint motion to differentiate across the seam, retaining any
    # within-stride acceleration from the source or reconstructed trajectory.
    residual = points - phase[:, None] * np.array([stride[0], 0, stride[1]])
    seam = np.linalg.norm(residual[:, -1] - residual[:, 0], axis=-1).max()
    if seam > 0.02:
        raise Problem(
            "gait_seam", "Foot positions do not loop. Trim to one continuous cycle.", clip=clip, seam=rounded(seam)
        )
    if np.linalg.norm(stride) < 0.02:
        mode = "support"
    else:
        mode = "rootMotion" if motion else "source"
    return duration, residual[:, :-1], pose[:, :-1], stride, mode, rounded(seam)


def contact_track(body, nodes, clip):
    """Reuse authored windows only when the measured nodes coincide with both locked pivots."""
    rig = body.rig
    extras = rig.clips[clip].get("extras")
    if not isinstance(extras, dict) or CONTACTS not in extras:
        return None
    track = extras[CONTACTS]

    def valid(data):
        if not data:
            raise Problem("gait_contact", "Invalid baked foot contact track. Rebuild this clip.", clip=clip)

    def vector(value, size):
        valid(isinstance(value, list) and len(value) == size and all(map(scalar, value)))
        return value

    valid(isinstance(track, dict) and type(track.get("version")) is int and track["version"] == 1)
    soles = track.get("soles")
    valid(isinstance(soles, dict) and len(soles) == 2)
    travel = np.array(vector(track.get("travel"), 2), dtype=float)
    windows = []
    for node in nodes:
        ankle = next((i for i in (node, *rig.ancestors(node)) if rig.label(i) in soles), None)
        if ankle is None:
            return None
        sole = soles[rig.label(ankle)]
        valid(isinstance(sole, dict))
        point = body.neutral[ankle].point(vector(sole.get("offset"), 3))
        if np.linalg.norm(point - body.neutral[node].p) > 0.0001:
            return None
        start, end = vector(sole.get("window"), 2)
        valid(0 <= start < 1 and 0 < end <= 1 and start != end)
        windows.append((start, end + int(end < start)))
    return travel, windows


def support_stride(tangent, low, direction, clip, feet):
    # A long contact can dominate a pooled median. First measure each
    # foot separately, then fit a common speed along the authored heading.
    strides = []
    for i, foot in enumerate(feet):
        travel = -np.median(tangent[i, low[i]], axis=0)
        projection = travel @ direction
        if projection <= 0 or projection < math.cos(math.radians(30)) * np.linalg.norm(travel):
            raise Problem(
                "gait_direction",
                "Low-foot motion disagrees with the authored direction. Check the stride and foot nodes.",
                clip=clip,
                foot=foot,
                travel=[rounded(x) for x in travel],
            )
        strides.append(projection)
    return direction * np.mean(strides)


def cycle(body, nodes, feet, clip, clearance, pace, *, compensate=False):
    duration, sample_points, pose, stride, mode, seam = sample(body, nodes, clip)
    n = sample_points.shape[1]
    y = sample_points[:, :, 1]
    xz = sample_points[:, :, [0, 2]]
    track = contact_track(body, nodes, clip)
    if not track and np.ptp(y, axis=1).min() <= clearance * 1.5:
        raise Problem("gait_contact", "Both feet must lift. Check the nodes or lower --clearance.", clip=clip)
    # The minimum alone can contain a single toe penetration. Use a low
    # percentile per foot and also require low horizontal speed in world space.
    low = y < np.quantile(y, 0.08, axis=1, keepdims=True) + clearance
    span = round(n * 0.012)
    tangent = (np.roll(xz, -span, axis=1) - np.roll(xz, span, axis=1)) * (0.5 * n / span)
    estimate = -np.median(tangent[low], axis=0)
    warnings = []
    # A previous retarget can carry a signed controller correction. Keep it
    # separate from the displacement already present in the raw skeleton.
    embedded = stride if mode == "source" and compensate else None
    if track:
        travel, windows = track
        if mode == "support" and np.linalg.norm(travel) >= 0.02:
            stride, mode = travel, "contacts"
        else:
            stride = stride + travel
    if mode == "support":
        stride = estimate
        warnings.append("estimatedSpeed")
    elif mode == "source":
        if pace == "support" and not compensate:
            raise Problem(
                "gait_pace", "Use asset root-motion to separate travel before fitting playback speed.", clip=clip
            )
        warnings.append("motionInPose")
    distance = np.linalg.norm(stride)
    if distance < 0.02 or not np.isfinite(distance):
        raise Problem("gait", "Unable to determine a stride direction.", clip=clip)
    contacts = []
    direction = stride / distance
    # A wrong root speed can reject every support sample before the
    # requested fit gets a chance to measure it. Keep default/root timing
    # unchanged and only use the new estimate to gate an explicit fit.
    gate = stride
    if pace == "support" and not track and mode in {"source", "rootMotion"}:
        gate = support_stride(tangent, low, direction, clip, feet)
    slow = np.linalg.norm(tangent + gate, axis=-1) < max(0.36 * duration, 0.35 * np.linalg.norm(gate))
    fits = []
    for i, foot in enumerate(feet):
        heights, points, local = y[i], xz[i], pose[i][:, [0, 2]]
        if track:
            start, end = windows[i]
            # Match six-decimal phase boundaries without adding any swing samples.
            indices = np.arange(math.ceil((start - 5e-7) * n), math.ceil((end - 5e-7) * n))
            if len(indices) < 2:
                raise Problem("gait_contact", "Baked support window is too short to measure.", clip=clip, foot=foot)
        else:
            indices = support(low[i] & slow[i], clip, foot)
            start, end = indices[0] / n, (indices[-1] + 1) / n
        u = indices / n
        world = points[indices % n] + u[:, None] * stride
        drift = np.linalg.norm(np.diff(world, axis=0), axis=1).sum()
        # Fit a constant horizontal correction also for authored trajectories.
        # This exposes disagreement with the artist's travel distance.
        t = u - u.mean()
        planted = (points if mode == "source" else local)[indices % n]
        fitted = -(t @ (planted - planted.mean(axis=0))) @ direction / (t @ t)
        fits.append((u, planted, fitted))
        contacts.append(
            {
                "node": foot,
                "start": rounded(start),
                "end": rounded(end),
                "seconds": rounded((end - start) * duration),
                "minY": rounded(heights.min()),
                "lift": rounded(np.ptp(heights)),
                "startY": rounded(heights[indices[0] % n]),
                "slide": rounded(drift),
                "supportSpeed": rounded(fitted / duration),
            }
        )
    separation = (contacts[1]["start"] - contacts[0]["start"]) % 1
    if not 0.25 < separation < 0.75:
        raise Problem("gait_contact", "Expected alternating foot contacts.", clip=clip, contacts=contacts)
    if abs(separation - 0.5) > 0.10:
        warnings.append("unevenTiming")
    # Equal weight per foot avoids a long or noisy stance dominating its partner.
    if pace == "support" or mode == "support":
        distance = sum(fit for _, _, fit in fits) / len(fits)
        if distance < 0.02 or not np.isfinite(distance):
            raise Problem("gait_pace", "Unable to fit support velocity. Check the foot tracks.", clip=clip)
    for contact, (u, planted, _) in zip(contacts, fits):
        controlled = planted + u[:, None] * (distance * direction)
        contact["controlledSlide"] = rounded(np.linalg.norm(np.diff(controlled, axis=0), axis=1).sum())
        if mode == "support":
            contact["slide"] = contact["controlledSlide"]
    if max(c["slide"] for c in contacts) > 0.04:
        warnings.append("contactSlide")
    provenance = {}
    if embedded is not None:
        provenance["embeddedTravel"] = [rounded(x) for x in embedded]
        if pace == "support" or (track and np.any(track[0])):
            provenance["compensation"] = [rounded(x) for x in distance * direction - embedded]
    return {
        "clip": clip,
        "duration": rounded(duration),
        "samples": n,
        "speed": rounded(distance / duration),
        "speedSource": mode if pace == "auto" else "support",
        "contactSource": "retarget" if track else "estimated",
        "authoredSpeed": None if mode == "support" else rounded(np.linalg.norm(stride) / duration),
        **provenance,
        "stride": rounded(distance),
        "directionXZ": [rounded(v) for v in direction],
        "seam": seam,
        "contacts": contacts,
        "warnings": warnings,
    }


def midpoint(body, nodes, slow, fast):
    """Measure the actual half blend. Joint rotations make its stride nonlinear."""
    direction = np.add(slow["directionXZ"], fast["directionXZ"])
    direction /= np.linalg.norm(direction)
    intervals = []
    for index, node in enumerate(nodes):

        def segment(row):
            start = row["contacts"][index]["start"]
            gap = (row["contacts"][1 - index]["start"] - start) % 1
            return start, gap, (row["contacts"][index]["end"] - start) / gap

        a, b = segment(slow), segment(fast)
        t = np.linspace(0, min(a[2], b[2], 1.0), 64, endpoint=False)

        def tracks(name, span):
            times = (span[0] + span[1] * t) % 1.0 * body.rig.length(name)
            return body.rig.sample(name, times, transform_nodes=set(body.order))

        first, second = tracks(slow["clip"], a), tracks(fast["clip"], b)
        local = {}
        for i, path in first.keys() | second.keys():
            if path == "scale":
                continue  # Both clips were already checked for static, uniform scale.
            bind = body.bind[i].q if path == "rotation" else body.bind[i].p
            left, right = first.get((i, path), bind), second.get((i, path), bind)
            local[i, path] = slerp(left, right, 0.5) if path == "rotation" else (left + right) * 0.5
        foot = body.fk(local, len(t))[node].p[:, [0, 2]]
        u = t - t.mean()
        length = -(u @ (foot - foot.mean(axis=0))) @ direction / (u @ u)
        predicted = (slow["stride"] * a[1] + fast["stride"] * b[1]) / 2
        intervals.append((t, foot, predicted, length))

    def slide(scale):
        return sum(
            np.linalg.norm(np.diff(foot + t[:, None] * (scale * segment * direction), axis=0), axis=1).sum()
            for t, foot, segment, _ in intervals
        )

    baseline = sum(segment for _, _, segment, _ in intervals)
    stride = sum(fit for _, _, _, fit in intervals)
    before, after = slide(1), slide(stride / baseline)
    accepted = stride > 0.51 * baseline and all(fit > 0 for _, _, _, fit in intervals) and after < before
    return {
        "to": fast["clip"],
        "linearStride": rounded(baseline),
        "fittedStride": rounded(stride),
        "linearSlide": rounded(before),
        "fittedSlide": rounded(after),
        "accepted": bool(accepted),
    }


def analyze(source, feet, clips, idle, clearance, pace):
    with library(source) as rig:
        return analyze_rig(rig, feet, clips, idle, clearance, pace)


def analyze_rig(rig, feet, clips, idle, clearance, pace, *, nodes=None):
    if nodes is None:
        nodes = [rig.node(foot, code="gait", path=side) for foot, side in zip(feet, ("/left", "/right"))]
    if len(set(nodes)) != 2:
        raise Problem("gait", "Choose two distinct foot nodes.", feet=feet)
    if any(node not in rig.active for node in nodes):
        raise Problem("gait", "Choose foot nodes in the active scene.")
    body = Body(rig, nodes, None)
    if idle:
        _, positions, _, stride, _, _ = sample(body, nodes, idle)
        if np.linalg.norm(stride) >= 0.02 or np.ptp(positions, axis=1).max() > 0.1:
            raise Problem("gait_idle", "Choose a stationary idle clip.", clip=idle)
    rows = sorted((cycle(body, nodes, feet, clip, clearance, pace) for clip in clips), key=lambda row: row["speed"])
    tracks = [{"clip": idle, "speed": 0, "stance": [1, 1]}] if idle else []
    for i, row in enumerate(rows):
        if np.dot(rows[0]["directionXZ"], row["directionXZ"]) < math.cos(math.radians(30)):
            raise Problem("gait_direction", "Use one locomotion direction per profile.", clip=row["clip"])
        if row["speed"] <= 0 or tracks and row["speed"] <= tracks[-1]["speed"]:
            raise Problem("gait_speed", "Use clips with distinct speeds.", clip=row["clip"])
        # Once travel lives outside the visual pose, an extracted clip
        # can be distance-driven just like an authored in-place cycle.
        if i and all(c["speedSource"] != "source" for c in (rows[i - 1], row)):
            fit = midpoint(body, nodes, rows[i - 1], row)
            rows[i - 1]["midpoint"] = fit
            if fit["accepted"]:
                tracks[-1]["midStride"] = fit["fittedStride"]
        tracks.append({
            "clip": row["clip"],
            "speed": row["speed"],
            "sync": [c["start"] for c in row["contacts"]],
            # A contact can straddle phase zero. Keep its unwrapped span.
            "stance": [rounded(c["end"] - c["start"]) for c in row["contacts"]],
        })
    sync = [0, 0.5]
    threshold = {"minSpeed": rounded(rows[0]["speed"] * 0.25)} if idle else {}
    events = [{"phase": p, "name": "step", "tag": node, **threshold} for p, node in zip(sync, feet)]
    profile = {"sync": sync, "clips": tracks, "events": events}
    return {"profile": profile, "clips": rows, "clearance": clearance, "pace": pace}
