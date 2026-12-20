"""Summarise measured skeleton motion without requiring a renderer, editor or project script edits."""

from __future__ import annotations

from collections import Counter, defaultdict
import math


def validate(spec, require):
    def name(text):
        return isinstance(text, str) and "\0" not in text and 1 <= len(text.encode("utf-8")) <= 256

    def number(value):
        return type(value) in (int, float) and -3.0e38 < value < 3.0e38

    root = "/trace/pose"
    require(
        isinstance(spec, dict) and set(spec) <= {"entity", "joints", "mask", "probes"},
        "expected an object with pose options",
        root,
    )
    require(name(spec.get("entity")), "expected an entity name (1..256 bytes)", root + "/entity")
    joints = spec.get("joints", [])
    require(
        isinstance(joints, list) and len(joints) <= 32 and all(map(name, joints)) and len(set(joints)) == len(joints),
        "expected up to 32 distinct joint names or #indices",
        root + "/joints",
    )
    mask = spec.get("mask", 1)
    require(type(mask) is int and 1 <= mask <= 65535, "expected a ground mask in 1..65535", root + "/mask")
    path = root + "/probes"
    probes = spec.get("probes", {})
    require(isinstance(probes, dict), "expected contact groups", path)
    total = 0
    for group, points in probes.items():
        require(name(group) and isinstance(points, dict) and points, "expected named contact points", path)
        total += len(points)
        require(total <= 16, "expected up to 16 contact points", path)
        for label, point in points.items():
            where = path + "/" + group + "/" + label
            require(
                name(label)
                and isinstance(point, dict)
                and set(point) <= {"node", "offset"}
                and name(point.get("node")),
                "expected a node with an optional local offset",
                where,
            )
            offset = point.get("offset", [0, 0, 0])
            require(
                isinstance(offset, list) and len(offset) == 3 and all(map(number, offset)),
                "expected a 3D offset",
                where + "/offset",
            )


def moment(row):
    pose = row["pose"]
    result = {key: row[key] for key in ("tick", "frame", "generation")}
    for key in ("clip", "state", "phase"):
        if key in pose:
            result[key] = pose[key]
    rule = pose.get("transition", {}).get("rule") or pose.get("fading")
    if rule:
        result["rule"] = rule
    return result


class Distances:
    def __init__(self):
        self.history = []
        self.high = -1
        self.peak = None

    def add(self, value, row, **detail):
        self.history.append(value)
        if value > self.high:
            self.high = value
            self.peak = {"metres": round(value, 6), **moment(row), **detail}

    def summary(self):
        values = sorted(self.history)
        return {
            "count": len(values),
            "p95": round(values[math.ceil(0.95 * len(values)) - 1], 6) if values else None,
            "peak": self.peak,
        }


class Joint:
    def __init__(self):
        self.travel = Distances()
        self.change = Distances()

    def measure(self, row, values):
        # Subtract consecutive displacements to reveal abrupt direction or
        # speed changes. Local positions remove the actor's own root motion.
        a, b, c = values
        if a is None or b is None:
            return
        self.travel.add(math.dist(a, b), row)
        if c is not None:
            change = math.hypot(*(x - 2 * y + z for x, y, z in zip(a, b, c)))
            self.change.add(change, row)
            return change


NEAR = 0.035


class Contact:
    def __init__(self):
        self.frames = self.hits = self.near = 0
        self.low = None
        self.slide = Distances()
        self.by_point = defaultdict(Distances)

    def measure(self, row, points, previous):
        self.frames += 1
        candidates = []
        low = None
        for label, point in points.items():
            if "gap" not in point:
                continue
            gap = point["gap"]
            low = gap if low is None else min(low, gap)
            if self.low is None or gap < self.low["gap"]:
                self.low = {"gap": gap, "point": label, "floor": point["floor"], **moment(row)}
            prior = previous.get(label)
            if prior and prior.get("floor") == point["floor"] and prior.get("anchor") and point.get("anchor"):
                height = max(prior["gap"], gap)
                if height <= NEAR:
                    candidates.append((height, label, math.dist(point["anchor"], prior["anchor"]), point["floor"]))
        if low is not None:
            self.hits += 1
            self.near += int(low <= NEAR)
        if candidates:
            # Compare one material point throughout this interval. A change
            # from heel to toe must never count as a shoe-length slide.
            height, label, distance, floor = min(candidates)
            self.slide.add(distance, row, point=label, floor=floor, gap=height)
            self.by_point[label].add(distance, row, floor=floor, gap=height)

    def summary(self):
        def movement(distances):
            result = distances.summary()
            total = math.fsum(distances.history)
            result["total"] = round(total, 6)
            result["mean"] = round(total / result["count"], 6) if result["count"] else None
            return result

        slide = movement(self.slide)
        slide["byPoint"] = {point: movement(samples) for point, samples in self.by_point.items()}
        return {
            "samples": self.frames,
            "groundHits": self.hits,
            "near": self.near,
            "lowest": self.low,
            "slide": slide,
        }


def adjacent(row, previous, every):
    return (
        previous is not None
        and row["generation"] == previous["generation"]
        and row["tick"] - previous["tick"] == every
        and row["frame"] - previous["frame"] == every
        and row["pose"]["model"] == previous["pose"]["model"]
    )


def marker(row, prev, event):
    # The event carries its exact fraction of the simulation step. Use the
    # previous sample only when it is the immediately preceding step and
    # both probes hit the same carrier. Never infer a crossing across a gap.
    item = {**event, **moment(row), "eventPhase": event["phase"]}
    tag = event["tag"]
    points = row["pose"].get("probes", {}).get(tag, {})
    earlier = prev["pose"].get("probes", {}).get(tag, {}) if prev else {}
    hits = []
    for key, p in points.items():
        q = earlier.get(key)
        if q and "gap" in p and q.get("floor") == p["floor"]:
            hits.append((q["gap"] + (p["gap"] - q["gap"]) * event["fraction"], key, p["floor"]))
    if hits:
        gap, key, floor = min(hits)
        item.update(gap=round(gap, 6), point=key, floor=floor, near=gap <= NEAR)
    return item


def summarize(trace):
    every = trace["every"]
    joints = defaultdict(Joint)
    contacts = defaultdict(Contact)
    missing = Counter()
    transitions = []
    markers = []
    observed = suppressed = 0
    older = previous = active = None
    for row in trace["rows"]:
        pose = row["pose"]
        if "missing" in pose:
            missing[pose["missing"]] += 1
            older = previous = active = None
            continue
        observed += 1
        if not adjacent(row, previous, every):
            older = previous = active = None
        if "transition" in pose:
            active = {**moment(row), **pose["transition"], "peakChange": None}
            transitions.append(active)
        elif not (pose.get("fadeWeight", 1) < 1 and pose.get("evaluated")):
            active = None
        for node, point in pose.get("joints", {}).items():
            before = [r["pose"].get("joints", {}).get(node, {}).get("local") if r else None for r in (previous, older)]
            change = joints[node].measure(row, (point["local"], *before))
            if active and change is not None:
                peak = active["peakChange"]
                if peak is None or change > peak["metres"]:
                    active["peakChange"] = {"metres": round(change, 6), "node": node, "tick": row["tick"]}
        for tag, points in pose.get("probes", {}).items():
            old = previous["pose"].get("probes", {}).get(tag, {}) if previous else {}
            contacts[tag].measure(row, points, old)
        suppressed += pose.get("suppressed", 0)
        for event in pose.get("events", []):
            markers.append(marker(row, previous if every == 1 else None, event))
        older, previous = previous, row

    def largest(metric):
        peaks = [{**getattr(j, metric).peak, "node": node} for node, j in joints.items() if getattr(j, metric).peak]
        return max(peaks, key=lambda p: p["metres"], default=None)

    coverage = "partial" if missing else "complete"
    if not observed:
        coverage = "neverFound" if missing else "noSamples"
    return {
        "schema": "ifscape.pose/1",
        "entity": trace["pose"]["entity"],
        "every": every,
        "observed": observed,
        "missing": dict(missing),
        "coverage": coverage,
        "truncated": trace["truncated"],
        "nearDistance": NEAR,
        "contacts": {tag: c.summary() for tag, c in contacts.items()},
        "joints": {node: {"travel": j.travel.summary(), "change": j.change.summary()} for node, j in joints.items()},
        "peakTravel": largest("travel"),
        "peakChange": largest("change"),
        "transitionCount": len(transitions),
        "transitions": transitions,
        "markerCount": len(markers),
        "markers": markers,
        "suppressed": suppressed,
        "markerContacts": sum("near" in m for m in markers),
        "markerNear": sum(m.get("near", False) for m in markers),
    }


def brief(summary):
    # The report retains every sample, joint and edge. Keep the console
    # response short enough for inspection in a terminal or an agent turn.
    result = {k: v for k, v in summary.items() if k not in ("joints", "markers", "transitions")}
    result["transitions"] = summary["transitions"][:8]
    result["markers"] = summary["markers"][:4]
    return result
