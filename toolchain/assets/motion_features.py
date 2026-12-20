"""Sample a rig once per clip and bake local pose, contact and future trajectory channels."""

from __future__ import annotations

import math

import numpy as np

from toolchain.projects.project import Problem
from .motion_index import require
from .retarget_pose import Body
from .root_motion import FIELD

# Matches the order used by the immutable native MotionDatabase.
CHANNELS = (
    ("pose", 0, 9, 0.15),
    ("poseVelocity", 9, 18, 0.4),
    ("velocity", 18, 20, 0.5),
    ("turn", 20, 21, 60.0),
    ("path", 21, 27, 0.4),
    ("facing", 27, 33, 0.35),
)


def smooth(values, a, b):
    t = np.clip((values - a) / (b - a), 0, 1)
    return t * t * (3 - 2 * t)


class Track:
    def __init__(self, rig, profile, rate, path):
        self.name = name = profile["clip"]
        self.duration = duration = rig.length(name)
        self.path = path
        require(0.025 <= duration <= 600, path, f"{name}: expected a clip duration of 0.025..600 seconds.")
        self.count = max(2, math.ceil(duration * rate - 1e-5))
        self.next = None
        extras = rig.clips[name].get("extras")
        motion = extras.get(FIELD) if isinstance(extras, dict) else None
        require(
            not motion or motion.get("version") != 2,
            path,
            f"{name}: motion matching needs a planar trajectory. Extract this clip without --vertical.",
        )
        velocity = profile.get("velocity")
        require(
            motion or velocity is not None,
            path,
            f"{name}: run asset root-motion first or declare [x,z] velocity for an in-place loop.",
        )
        if velocity is not None:
            if motion:
                require(
                    all(abs(row[3]) < 1e-4 for row in motion["keys"]),
                    path + "/velocity",
                    "Use the extracted trajectory for a turning clip.",
                )
            x, z = velocity
            if "stance" in profile or profile.get("bidirectional"):
                require(
                    math.hypot(x, z) * duration >= 0.001,
                    path + "/velocity",
                    "A step needs at least 1 mm of travel per cycle.",
                )
            curve = [[0, 0, 0, 0], [1, x * duration, z * duration, 0]]
        else:
            curve = motion["keys"]
        phase, x, z, yaw = np.asarray(curve, dtype=float).T
        self.times = phase * duration
        # z + i*x gives the same positive yaw as the engine's Planar transform.
        self.travel = z + 1j * x
        self.angle = np.radians(yaw)

    def at(self, times):
        if self.next is None:
            cycles = np.floor(times / self.duration)
            local = times - cycles * self.duration
            yaw = cycles * self.angle[-1]
            rotation = np.exp(1j * yaw)
            delta = np.expm1(1j * self.angle[-1])
            scale = cycles if abs(delta) < 1e-10 else np.expm1(1j * yaw) / delta
            position = scale * self.travel[-1] + rotation * np.interp(local, self.times, self.travel)
            return position, yaw + np.interp(local, self.times, self.angle)
        position = np.interp(times, self.times, self.travel)
        yaw = np.interp(times, self.times, self.angle)
        end = times >= self.duration
        if end.any():
            local, turn = self.next.at(times[end] - self.duration)
            position[end] += np.exp(1j * self.angle[-1]) * local
            yaw[end] += turn
        return position, yaw

    def features(self, body, nodes, horizons, legs=()):
        name = self.name
        require(
            (self.count + 1) * len(body.order) <= 1_000_000, self.path, f"{name}: trim this clip or lower sampleRate."
        )
        times = np.linspace(0, self.duration, self.count + 1)
        step = self.duration / self.count
        local = body.rig.sample(name, times, transform_nodes=set(body.order))
        pose = body.fk(local, len(times))
        for path, hip, knee, ankle in legs:
            for a, b in ((hip, knee), (knee, ankle)):
                distance = np.linalg.norm(pose[a].p - pose[b].p, axis=1)
                bad = np.flatnonzero(distance <= 1e-6)
                if len(bad):
                    raise Problem(
                        "motion_index",
                        f"{name} at {times[bad[0]]:.4f}s: zero-length segment {body.rig.label(a)} → {body.rig.label(b)}. "
                        "Choose hip, knee and ankle around helper nodes.",
                        path=path,
                        clip=name,
                        time=float(times[bad[0]]),
                    )
        positions = np.stack([pose[i].p for i in nodes], axis=1)
        seam = np.linalg.norm(positions[-1] - positions[0], axis=1).max()
        require(
            self.next is not None or seam <= 0.10,
            self.path,
            f"{name}: endpoint mismatch {seam:.3f} m. Use next for a one-shot or extract root motion.",
        )
        derivatives = np.gradient(positions, step, axis=0)
        if self.next is None:
            derivatives[0] = derivatives[-1] = (positions[1] - positions[-2]) / (2 * step)
        origin, yaw = self.at(times)
        basis = np.exp(-1j * yaw)
        velocity = np.gradient(origin, step) * basis
        turn = np.gradient(yaw, step)
        paths = []
        facing = []
        for horizon in horizons:
            ahead, angle = self.at(times + horizon)
            delta = (ahead - origin) * basis
            paths.extend((delta.imag, delta.real))
            facing.extend((np.sin(angle - yaw), np.cos(angle - yaw)))
        # Confidence in support, including rotation of the foot about the root.
        feet = positions[:, :2]
        speed = np.hypot(
            derivatives[:, :2, 0] + velocity.imag[:, None] + turn[:, None] * feet[:, :, 2],
            derivatives[:, :2, 2] + velocity.real[:, None] - turn[:, None] * feet[:, :, 0],
        )
        support = (1 - smooth(feet[:, :, 1] - feet[:, :, 1].min(axis=0), 0.012, 0.06)) * (1 - smooth(speed, 0.55, 1.65))
        values = np.column_stack(
            (
                positions.reshape(len(times), 9),
                derivatives.reshape(len(times), 9),
                velocity.imag,
                velocity.real,
                np.degrees(turn),
                *paths,
                *facing,
                support,
            )
        )
        require(
            np.isfinite(values).all() and np.max(np.abs(values)) <= 100_000,
            self.path,
            f"{name}: pose, velocity or trajectory exceeded motion-index limits.",
        )
        detail = dict(
            clip=name,
            duration=self.duration,
            samples=len(times),
            loop=self.next is None,
            travel=[
                round(float(x), 5) for x in (self.travel[-1].imag, self.travel[-1].real, np.degrees(self.angle[-1]))
            ],
            poseSeam=round(float(seam), 6),
            support=np.round(np.mean(support > 0.5, axis=0), 4).tolist(),
        )
        detail["warnings"] = []
        # Report evidence instead of silently correcting stylized side steps.
        if self.next is None and np.max(np.abs(turn)) < 1e-3 and np.abs(velocity).mean() > 0.1:
            estimated = []
            for side in (0, 1):
                y = feet[:-1, side, 1]
                planted = y <= y.min() + 0.024
                measured = -np.median(derivatives[:-1, side][:, [0, 2]][planted], axis=0)
                estimated.append(measured)
            detail["lowFootVelocity"] = np.round(estimated, 4).tolist()
            delta = np.linalg.norm(
                np.asarray(estimated) - np.array([velocity.imag.mean(), velocity.real.mean()]), axis=1
            )
            if np.max(delta) > max(0.5, 0.2 * np.abs(velocity).mean()):
                detail["warnings"].append("travelMismatch")
            if min(detail["support"]) < 0.03:
                detail["warnings"].append("weakContact")
        return values, detail


def bake(rig, config):
    with np.errstate(invalid="raise", over="raise", divide="raise"):
        seen = set()

        def bind(name, path):
            i = rig.node(name, code="motion_index", path=path)
            require(i not in seen, path, f"Already using {rig.label(i)} for another pose node.")
            require(i in rig.active and rig.visible(i), path, f"{rig.label(i)} does not drive a visible skin.")
            seen.add(i)
            return i

        nodes = [bind(name, "/" + key) for name, key in zip(config["nodes"], ("left", "right", "hips"))]
        legs = []
        if "feet" in config:
            for side, contact in zip(("left", "right"), nodes):
                leg = config["feet"][side]
                path = "/feet/" + side
                if isinstance(leg, dict):
                    hip, knee, ankle = [bind(leg[field], path + "/" + field) for field in ("hip", "knee", "ankle")]
                    require(
                        hip in rig.ancestors(knee) and knee in rig.ancestors(ankle) and ankle in rig.ancestors(contact),
                        path,
                        f"Expected hip → knee → ankle → {rig.label(contact)} on one limb.",
                    )
                else:
                    ankle = bind(leg, path)
                    knee = rig.parents.get(ankle)
                    require(
                        rig.parents.get(contact) == ankle and knee in rig.parents,
                        path,
                        f"Expected a direct leg ending at {rig.label(contact)}. Choose hip, knee and ankle around helpers.",
                    )
                    hip = rig.parents[knee]
                legs.append((path, hip, knee, ankle))
        body = Body(rig, nodes, None)
        tracks = {
            clip["clip"]: Track(rig, clip, config["sampleRate"], f"/clips/{i}")
            for i, clip in enumerate(config["clips"])
        }
        require(sum(t.count + 1 for t in tracks.values()) <= 65536, "/clips", "Limit a database to 65536 samples.")
        data = []
        report = []
        for clip in config["clips"]:
            track = tracks[clip["clip"]]
            track.next = tracks.get(clip.get("next"))
            try:
                values, row = track.features(body, nodes, config["horizons"], legs)
            except FloatingPointError as exc:
                raise Problem(
                    "motion_index", "Check joint transforms and root trajectory values.", clip=track.name
                ) from exc
            data.append(values)
            if "stance" in clip:
                row["stance"] = clip["stance"]
            if clip.get("bidirectional"):
                row["bidirectional"] = True
            if "events" in clip:
                row["events"] = clip["events"]
            report.append(row)
            clip.update(duration=track.duration, rows=np.round(values, 6).tolist())
        # Normalize by RMS distance for a whole vector group. Per-component
        # scaling would amplify nearly static axes on straight-only libraries.
        all_values = np.concatenate(data)
        if "feet" in config:
            for n, side in enumerate(("left", "right")):
                require(
                    np.any(all_values[:, 33 + n] >= 0.85),
                    "/feet/" + side,
                    "No confident support sample. Include a standing clip or omit feet.",
                )
        config["scales"] = {
            name: round(max(minimum, float(np.sqrt(all_values[:, lo:hi].var(axis=0).sum()))), 6)
            for name, lo, hi, minimum in CHANNELS
        }
        return config, report
