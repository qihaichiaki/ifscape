"""Batched model-space calibration, planted feet and object-relative hand contacts."""

from __future__ import annotations

from dataclasses import dataclass
import math

import numpy as np

from toolchain.projects.project import Problem
from .model_nodes import indexed
from .retarget import valid
from .retarget_match import binding_warnings, bindings, target_root


def dot(a, b):
    return (a*b).sum(axis=-1, keepdims=True)


def norm(v):
    return np.linalg.norm(v, axis=-1, keepdims=True)


def unit(v):
    length = norm(v)
    if np.any(length < 1.e-11):
        raise Problem("retarget_pose", "Undefined direction or zero rotation in the sampled pose")
    return v/length


def inverse(q):
    return q * (-1, -1, -1, 1)


def product(a, b):
    u, v = a[..., :3], b[..., :3]
    return np.concatenate((a[..., 3:]*v + b[..., 3:]*u + np.cross(u, v),
                           a[..., 3:]*b[..., 3:] - dot(u, v)), axis=-1)


def rotate(q, p):
    axis = q[..., :3]
    cross = 2*np.cross(axis, p)
    return p + q[..., 3:]*cross + np.cross(axis, cross)


def shortest(a, b):
    a, b = unit(a), unit(b)
    arc = np.concatenate((np.cross(a, b), 1 + dot(a, b)), axis=-1)
    flip = norm(arc)[..., 0] < 1.e-8
    if flip.any():
        seed = np.eye(3)[np.argmin(np.abs(a[flip]), axis=-1)]
        arc[flip, :3] = np.cross(a[flip], seed)
        arc[flip, 3] = 0
    return unit(arc)


def interpolate(keys, values, at, mode, path):
    """Match Track::sample, including held endpoints and glTF tangent units."""
    if len(keys) == 1:
        v = values[1 if mode == "CUBICSPLINE" else 0]
        return np.broadcast_to(v, (len(at), len(v)))
    right = np.clip(np.searchsorted(keys, at, side="right"), 1, len(keys)-1)
    left = right-1
    dt = (keys[right]-keys[left])[:, None]
    t = np.clip((at-keys[left])[:, None]/dt, 0., 1.)
    if mode == "STEP":
        return values[np.where(at >= keys[-1], len(keys)-1, left)]
    if mode == "CUBICSPLINE":
        s = t*t*(3-2*t)
        value = ((1-s)*values[3*left+1] + s*values[3*right+1] +
                 dt*t*(1-t)*((1-t)*values[3*left+2] - t*values[3*right]))
        return unit(value) if path == "rotation" else value
    a, b = values[left], values[right]
    if path != "rotation":
        return (1-t)*a + t*b
    return slerp(a, b, t)


def slerp(a, b, t):
    a, b = unit(a), unit(b)
    b = np.where(dot(a, b) < 0, -b, b)
    angle = np.arccos(np.clip(dot(a, b), 0., 1.))
    # sinc keeps the small-angle limit well defined.
    omega = angle/math.pi
    return unit((1-t)*np.sinc((1-t)*omega)*a + t*np.sinc(t*omega)*b)


@dataclass
class Frame:
    p: np.ndarray
    q: np.ndarray
    scale: float

    def point(self, offset):
        return self.p + rotate(self.q, self.scale*np.asarray(offset))


def quaternion_from_matrix(r):
    """Convert proper orthogonal rotation matrices to XYZW, also near pi."""
    # Each row of 4qq^T is a multiple of the same quaternion. Pick the
    # largest diagonal entry to avoid cancellation for half turns.
    trace = np.trace(r, axis1=-2, axis2=-1)
    v = r + r.swapaxes(-1, -2) + np.eye(3)*(1-trace)[..., None, None]
    w = np.stack((r[..., 2, 1]-r[..., 1, 2], r[..., 0, 2]-r[..., 2, 0],
                  r[..., 1, 0]-r[..., 0, 1]), axis=-1)
    outer = np.empty((*trace.shape, 4, 4), dtype=float)
    outer[..., :3, :3] = v
    outer[..., :3, 3] = outer[..., 3, :3] = w
    outer[..., 3, 3] = 1+trace
    best = np.argmax(np.diagonal(outer, axis1=-2, axis2=-1), axis=-1)
    return unit(np.take_along_axis(outer, best[..., None, None], axis=-2)[..., 0, :])


def rest_frame(rig, i):
    node = rig.nodes[i]
    if "matrix" not in node:
        scale = np.asarray(node.get("scale", [1, 1, 1]), dtype=float)
        if np.min(scale) > 0 and np.allclose(scale, scale[0], rtol=1.e-5, atol=1.e-8):
            return Frame(np.asarray(node.get("translation", [0, 0, 0]), dtype=float),
                         unit(np.asarray(node.get("rotation", [0, 0, 0, 1]), dtype=float)), float(scale[0]))
    else:
        m = np.asarray(node["matrix"], dtype=float).reshape(4, 4).T
        scale = np.linalg.norm(m[:3, 0])
        r = m[:3, :3]/max(scale, 1.e-12)
        if (scale > 0 and np.allclose(r.T@r, np.eye(3), atol=1.e-5) and np.linalg.det(r) > 0
                and np.allclose(m[3], [0, 0, 0, 1])):
            return Frame(m[:3, 3], quaternion_from_matrix(r), float(scale))
    raise Problem("retarget_scale", "Apply nonuniform scale or shear on the rig before transfer",
                  file=str(rig.file), node=rig.label(i))


class Body:
    def __init__(self, rig, indices, reference):
        self.rig = rig
        active = set(indices)
        for i in tuple(active):
            active.update(rig.ancestors(i))
        self.order = sorted(active, key=lambda i: (len(list(rig.ancestors(i))), i))
        self.bind = {i: rest_frame(rig, i) for i in self.order}
        local = {}
        if reference:
            clip, time = reference["clip"], reference.get("time", 0.)
            valid(time <= rig.length(clip)+1.e-6, "/reference", f"Reference time outside {clip!r}")
            local = rig.sample(clip, np.array([time]))
        self.reference = {key: values for key, values in local.items() if key[0] in active}
        self.neutral = self.fk(local, 1)

    def fk(self, local, count, angles=None, positions=None):
        model = {}
        identity = Frame(np.zeros((count, 3)), np.array([0., 0., 0., 1.]), 1.)
        for i in self.order:
            parent = model.get(self.rig.parents.get(i), identity)
            bind = self.bind[i]
            p = local.get((i, "translation"), bind.p)
            q = unit(local.get((i, "rotation"), bind.q))
            s = local.get((i, "scale"))
            if s is not None and not np.allclose(s, bind.scale, rtol=1.e-5, atol=1.e-7):
                raise Problem("retarget_scale", "Animated scale changes the rig proportions. Bake it first.",
                              file=str(self.rig.file), node=self.rig.label(i))
            position = positions[i] if positions and i in positions else parent.point(p)
            rotation = angles[i] if angles and i in angles else product(parent.q, q)
            model[i] = Frame(position, rotation, parent.scale*bind.scale)
        return model

    def write(self, local, model, mapped, translations):
        for i in mapped:
            parent = model.get(self.rig.parents.get(i))
            angle = model[i].q
            local[i, "rotation"] = unit(product(inverse(parent.q), angle) if parent else angle)
            if i in translations:
                p = model[i].p
                if parent:
                    p = rotate(inverse(parent.q), p-parent.p)/parent.scale
                local[i, "translation"] = p


def mapping(src, dst, spec):
    aliases = bindings(src, spec.get("map", {}))
    a = src.node(spec["root"])
    b = target_root(src, dst, a, aliases)
    valid(dst.visible(b), "/root", "Target root does not drive a joint or mesh in the active scene")
    for i, (key, _) in aliases.items():
        valid(src.under(i, a), "/map/" + key, "Source bone must be under the motion root")
    result = {}
    for i, node in enumerate(src.nodes):
        if not src.under(i, a):
            continue
        if i in aliases:
            name, alias = aliases[i]
            if alias is None:
                continue
        else:
            name = alias = node.get("name")
            if not name or indexed(name) or name not in dst.names:
                continue
            src.node(name)  # Refuse ambiguous source sockets.
        j = dst.node(alias)
        if i not in aliases and ("mesh" in node or "mesh" in dst.nodes[j]):
            continue
        path = "/map/" + name
        valid(dst.under(j, b), path, "Target joint must be under the target root")
        valid("matrix" not in dst.nodes[j], path, "Convert a mapped target matrix to TRS first")
        valid(j not in result.values(), path, "Two source bones map to the same target joint")
        result[i] = j
    valid(a in result, "/root", "Select a skeletal motion root")
    mapped = set(result.values())
    for i, j in result.items():
        if i == a:
            continue
        parent = next(src_node for src_node in src.ancestors(i) if src_node in result)
        actual = next(dst_node for dst_node in dst.ancestors(j) if dst_node in mapped)
        valid(actual == result[parent], "/map/" + src.label(i),
              f"Mapped ancestors disagree. Expected {dst.label(result[parent])} above {dst.label(j)}")
    return result, a, b


def span_helpers(rig, mapped, chain, path):
    """The pivots drive each span. Other mapped joints need their own explicit chain."""
    helpers = []
    for a, b in zip(chain, chain[1:]):
        skipped = []
        for parent in rig.ancestors(b):
            if parent == a:
                break
            valid(
                parent not in mapped,
                path,
                f"{rig.label(parent)} has its own transferred rotation. Include it in the chain or --omit its source.",
            )
            skipped.append(rig.label(parent))
        else:
            valid(False, path, f"Expected {rig.label(a)} above {rig.label(b)}")
        helpers.extend(reversed(skipped))
    return helpers


def chain_indices(src, dst, mapped, rule):
    source = [src.node(name) for name in rule["chain"]]
    valid(len(set(source)) == len(source), "/chain", "Use three distinct joints, by name or by #index")
    for i in source:
        valid(i in mapped, "/map/" + src.label(i), "Map each chain joint onto the destination")
    target = [mapped[i] for i in source]
    for a, b in zip(source, source[1:]):
        valid(src.under(b, a), "/chain", f"{src.label(b)} must be below {src.label(a)}")
    return source, target, span_helpers(dst, mapped.values(), target, "/chain")


def span_lengths(model, chain, reserve=0.0):
    sizes = [norm(model[b].p - model[a].p)[:, 0] for a, b in zip(chain, chain[1:])]
    valid(all(np.all(s > 1.0e-7) for s in sizes), "/chain", "A two-bone chain has a zero-length segment")
    if reserve:
        # Request a little flexion from the pelvis pass. Leave the actual
        # reach solve free to spend this margin if maxDrop binds.
        upper, lower = sizes
        return np.sqrt(upper**2 + lower**2 + 2 * upper * lower * math.cos(math.radians(reserve)))
    return sum(sizes)


def lengths(model, chain):
    return float(span_lengths(model, chain)[0])


def reach(model, chain, goal, angles, pole, weight=None):
    """Swing each target segment onto its solved span, retaining authored twist."""
    a, b, c = (model[i] for i in chain)
    ab, bc = b.p-a.p, c.p-b.p
    upper, lower = norm(ab), norm(bc)
    radius = norm(goal-a.p)
    direction = unit(np.where(radius > 1.e-8, goal-a.p, ab))
    distance = np.clip(radius, np.maximum(1.e-8, abs(upper-lower)), upper+lower)
    along = (upper**2-lower**2+distance**2)/(2*distance)
    high = np.sqrt(np.maximum(0., upper**2-along**2))

    def project(v):
        return v - direction*dot(v, direction)

    # Preserve the original bend plane. Projecting the upper segment
    # directly onto the new axis can flip the knee as a toe passes under it.
    chord = ab + bc
    bend = ab - chord * dot(chord, ab) / np.maximum(dot(chord, chord), 1.0e-14)
    side = project(np.where(norm(bend) > 1.0e-7, bend, ab))
    # The collinear case has no preferred plane. Pick a stable orthogonal axis.
    seed = np.eye(3)[np.argmin(np.abs(direction), axis=1)]
    side = unit(np.where(norm(side) > 1.e-7, side, project(seed)))
    if pole is not None:
        projected = project(np.asarray(pole))
        bend = unit(np.where(norm(projected) > 1.e-6, projected, side))
        if weight is None:
            side = bend
        else:
            # Rotate the elbow plane about the solved arm axis. At zero
            # weight a grip must leave the entire arm at its authored pose.
            transverse = np.cross(direction, side)
            turn = np.arctan2(dot(bend, transverse), dot(bend, side))*weight
            side = side*np.cos(turn) + transverse*np.sin(turn)
    middle = direction*along + side*high
    angles[chain[0]] = product(shortest(ab, middle), a.q)
    angles[chain[1]] = product(shortest(bc, direction*distance-middle), b.q)
    return float(np.max(abs(radius-distance)))


def smooth(x):
    v = np.clip(x, 0., 1.)
    return v*v*(3-2*v)


def lock_sole(points, phase, windows, height, travel, loop, motion=None, swing=None):
    """Lock the shoe in world space, then remove the controller's travel again."""
    # A single automatic gait contact has an authored swing on both rigs.
    # Keep manually positioned contacts and multi-contact clips independent.
    stride = swing is not None and len(windows) == 1
    fade = 0.055 if swing is None else 0.085
    if swing is None:
        swing = points
    correction = np.zeros_like(points)
    total = np.zeros((len(points), 1))
    contacts = []
    active = np.zeros(len(points), dtype=bool)
    planted = np.empty_like(points)
    for start, stop in windows:
        if start > stop:
            stop += 1
        centre, half = (start+stop)*.5, (stop-start)*.5
        delta = phase-centre
        if loop:
            delta = (delta+.5) % 1.-.5
        inside = np.abs(delta) <= half+1.e-7
        valid(np.any(inside), "/contacts", "Contact window contains no baked sample")
        valid(not (active & inside).any(), "/contacts", "Contact windows overlap on the same ankle")
        active |= inside
        shift = (delta+centre)[:, None]*travel
        if motion is not None:
            # A moving pose already includes this cycle's displacement. Add
            # only whole cycles to bring a wrapped stance into one world frame.
            shift += np.rint(delta + centre - phase)[:, None] * motion
        at = np.median((points + shift)[inside], axis=0)
        if stride:
            # Balance source travel against the new body's stance. A wide
            # boot on a short leg may never reach the scaled source print.
            at = (at + np.median((swing + shift)[inside], axis=0)) * 0.5
        anchor = np.broadcast_to(at, points.shape).copy()
        anchor[:, 1] = height
        planted[inside] = (anchor-shift)[inside]
        strength = (1 - smooth((np.abs(delta) - half) / fade))[:, None]
        pull = anchor - shift - swing
        if stride:
            first = np.argmin(np.where(inside, delta, np.inf))
            last = np.argmax(np.where(inside, delta, -np.inf))
            edge = np.where(delta[:, None] < 0, pull[first], pull[last])
            # Blend the displacement at contact instead of dragging the
            # airborne sole to ground. Ease out the extra horizontal pull
            # with zero slope at either boundary to avoid snapping the knee.
            pull[:, 1] = np.maximum(pull[:, 1], edge[:, 1])
            pull[:, [0, 2]] = edge[:, [0, 2]] + strength * (pull[:, [0, 2]] - edge[:, [0, 2]])
        correction += strength * pull
        total += strength
        contacts.append((inside, shift, anchor))
    eased = swing + correction / np.maximum(1.0, total)
    return np.where(active[:, None], planted, eased), contacts


def sole_height(leg, sole, rest, animated):
    # A rigid shoe rolls from heel to toe. The planted pivot has to rise
    # when the opposite edge touches the floor, without sliding horizontally.
    probes = leg.get("probes", [])
    floor = leg.get("floor", min(float(rest.point(v)[0, 1]) for v in [sole, *probes]))
    height = np.full(len(animated.p), floor, dtype=float)
    for probe in probes:
        delta = animated.scale*(np.asarray(probe)-sole)
        height = np.maximum(height, floor-rotate(animated.q, delta)[..., 1])
    return height


def grip_weight(grip, phase):
    weight = np.ones_like(phase)
    if "engage" in grip:
        a, b = grip["engage"]
        weight *= smooth((phase-a)/(b-a))
    if "release" in grip:
        a, b = grip["release"]
        weight *= 1-smooth((phase-a)/(b-a))
    valid((weight > .99999).any(), "/grips", "No fully engaged grip at this sampling rate")
    return weight[:, None]


@dataclass
class Grip:
    rule: dict
    chain: list
    anchor: int
    socket: int
    helpers: list
    follow: int | None = None
    origin: int | None = None
    alignment: np.ndarray | None = None

    def point(self, model):
        return model[self.socket].point(self.rule.get("offset", [0.0, 0.0, 0.0]))

    def desired(self, model, source):
        prop = model[self.anchor]
        goal = prop.point(self.rule.get("point", [0.0, 0.0, 0.0]))
        if self.follow is None:
            return goal
        # Match the live offset in the *source anchor's* frame. Align the
        # neutral bases before applying the current target anchor, which may
        # itself be a hand already corrected by an earlier grip.
        reference = source[self.origin]
        relative = rotate(inverse(reference.q), source[self.follow].p - reference.p)
        return goal + rotate(product(prop.q, self.alignment), relative) * self.rule.get("followScale", 1.0)


def spread_drop(value, fps, loop):
    # A short smooth envelope anticipates an extension limit while keeping
    # every sample at least as deep as its own analytic reach requires.
    if len(value) < 2:
        return value
    source = value[:-1].copy() if loop else value
    if loop:
        source[0] = max(source[0], value[-1])
    result = source.copy()
    width = min(len(source)-1, round(fps*.074))
    for i in range(1, width+1):
        v = source*(1-smooth(i/(width+1)))
        if loop:
            result = np.maximum(result, np.maximum(np.roll(v, -i), np.roll(v, i)))
        else:
            result[i:] = np.maximum(result[i:], v[:-i])
            result[:-i] = np.maximum(result[:-i], v[i:])
    return np.r_[result, result[0]] if loop else result


def worst_contact(points, contacts, midpoints=None, heights=None):
    slide, error = 0., 0.
    for mask, shift, anchor in contacts:
        held = (points+shift)[mask]
        slide = max(slide, float(np.linalg.norm(np.ptp(held[:, [0, 2]], axis=0))))
        error = max(error, float(norm(held-anchor[mask]).max()))
        between = mask[:-1] & mask[1:]
        if midpoints is not None and between.any():
            mids = (midpoints + (shift[:-1]+shift[1:])*.5)[between]
            goal = anchor[:-1][between]
            goal[:, 1] = heights[between]
            error = max(error, float(norm(mids-goal).max()))
            combined = np.vstack((held, mids))
            slide = max(slide, float(np.linalg.norm(np.ptp(combined[:, [0, 2]], axis=0))))
    return round(slide, 7), round(error, 7)


def between_keys(body, local, count):
    """Approximate runtime interpolation at half ticks to expose sub-frame slip."""
    between = {}
    for key, values in local.items():
        if values.ndim == 1 or len(values) == 1:
            between[key] = values
        elif key[1] == "rotation":
            between[key] = slerp(values[:-1], values[1:], .5)
        else:
            between[key] = (values[:-1]+values[1:])*.5
    return body.fk(between, count-1)


def minimum_bend(model, mids, chain, phase):
    def measure(space, at):
        a, b, c = (space[i].p for i in chain)
        upper, lower = unit(b - a), unit(c - b)
        angle = np.arctan2(norm(np.cross(upper, lower)), dot(upper, lower))[:, 0]
        index = int(angle.argmin())
        return math.degrees(angle[index]), float(at[index])

    result = measure(model, phase)
    if mids:
        result = min(result, measure(mids, (phase[:-1] + phase[1:]) * 0.5))
    return round(result[0], 4), round(result[1], 7)


def check_error(report, spec, clip, node, error):
    if "maxError" in spec and error > spec["maxError"] + 1.e-6:
        raise Problem("retarget_reach", "Contact exceeds maxError. Check the grip, stride scale or pelvis drop.",
                      animation=clip, node=node, distance=error, limit=spec["maxError"])
    if error > .01:
        report["warnings"].append({"node": node, "message": "Contact needs visual review", "distance": error})


class Transfer:
    def __init__(self, src, dst, spec):
        self.src, self.dst, self.spec = src, dst, spec
        self.map, self.root_in, self.root_out = mapping(src, dst, spec)
        self.pelvis = src.node(spec["pelvis"]) if "pelvis" in spec else None
        if self.pelvis is not None:
            valid(
                self.pelvis in self.map and self.pelvis != self.root_in,
                "/pelvis",
                "Map the source pelvis onto a target joint under the motion root",
            )
        self.legs, self.leg_helpers = [], {}
        for leg in spec.get("legs", []):
            source, target, helpers = chain_indices(src, dst, self.map, leg)
            self.legs.append((leg, source, target))
            self.leg_helpers[target[-1]] = helpers
        valid(
            len({i for _, chain, _ in self.legs for i in chain}) == 3 * len(self.legs),
            "/legs",
            "Two chains cannot control the same bone",
        )
        self.leg_clips = set(spec.get("legClips", spec["clips"]))
        self.hip = self.root_out if self.pelvis is None else self.map[self.pelvis]
        valid(
            all(dst.under(leg[0], self.hip) for _, _, leg in self.legs),
            "/legs",
            "The mapped pelvis must drive both legs",
        )
        self.grips = {}
        self.contacts = {}
        ankles = {chain[-1] for _, chain, _ in self.legs}
        active = set(self.map.values())
        reverse = {j: i for i, j in self.map.items()}
        sampled = set(self.map)
        for name, clip in spec["clips"].items():
            contacts = self.contacts[name] = {}
            for key, windows in clip.get("contacts", {}).items():
                path = f"/clips/{name}/contacts/{key}"
                ankle = src.node(key, code="invalid_retarget", path=path)
                valid(ankle in ankles, path, "Contact needs a leg ending at this ankle")
                valid(ankle not in contacts, path, "Use a single list of contact windows per ankle")
                contacts[ankle] = windows
            grips = []
            leg_joints = {i for _, _, leg in self.legs for i in leg} if name in self.leg_clips else set()
            for slot, rule in enumerate(clip.get("grips", [])):
                path = f"/clips/{name}/grips/{slot}"
                arm, chain, helpers = chain_indices(src, dst, self.map, rule)
                anchor = dst.node(rule["anchor"])
                socket = dst.node(rule["socket"]) if "socket" in rule else chain[-1]
                valid(
                    dst.under(socket, chain[-1]),
                    path + "/socket",
                    f"Choose a contact on or under {dst.label(chain[-1])}",
                )
                valid(leg_joints.isdisjoint(chain), "/grips", "Arm and leg chains must be distinct")
                active.update((anchor, socket))
                grip = Grip(rule, chain, anchor, socket, helpers)
                if "follow" in rule:
                    grip.follow = src.node(rule["follow"])
                    valid(
                        src.under(grip.follow, arm[-1]),
                        path + "/follow",
                        f"Choose a source point on or under {src.label(arm[-1])}",
                    )
                    valid(
                        anchor in reverse,
                        path + "/anchor",
                        "Following an animated source point needs an anchor paired in map",
                    )
                    grip.origin = reverse[anchor]
                    sampled.add(grip.follow)
                grips.append(grip)
            for i, grip in enumerate(grips):
                valid(
                    not any(dst.under(grip.anchor, other.chain[0]) for other in grips[i:]),
                    "/grips",
                    "A hand cannot depend on itself or on a later grip. Solve the prop holder first.",
                )
                valid(
                    not any(
                        dst.under(grip.chain[0], other.chain[0]) or dst.under(other.chain[0], grip.chain[0])
                        for other in grips[i + 1 :]
                    ),
                    "/grips",
                    "Two arm chains must be independent",
                )
            self.grips[name] = grips
        self.clearance = None
        if "armClearance" in spec:
            from .retarget_arms import Clearance

            self.clearance = Clearance(self)
            active.update(self.clearance.nodes)
        self.source = Body(src, sampled, spec.get("sourcePose"))
        self.target = Body(dst, active, spec.get("targetPose"))
        self.a, self.b = self.source.neutral, self.target.neutral
        self.shoes = {}
        for index, (leg, _, chain) in enumerate(self.legs):
            if "shoe" in leg:
                from .retarget_shoe import Shoe

                shoe = Shoe(leg, index, dst, self.b, chain[-1], reverse)
                self.leg_helpers[chain[-1]].extend(shoe.helpers)
                valid(
                    not any(shoe.toe in target for _, _, target in self.legs)
                    and not any(shoe.toe in grip.chain for clip in self.leg_clips for grip in self.grips[clip]),
                    shoe.path + "/toe",
                    "Another chain already drives this toe",
                )
                self.shoes[chain[-1]] = shoe
        self.fps = spec.get("fps", 60)
        yaw = math.radians(spec.get("yaw", 0))*.5
        self.axis = np.array([0., math.sin(yaw), 0., math.cos(yaw)])
        for grips in self.grips.values():
            for grip in grips:
                if grip.follow is not None:
                    grip.alignment = product(inverse(self.b[grip.anchor].q), product(self.axis, self.a[grip.origin].q))
        src_length = sum(lengths(self.a, leg) for _, leg, _ in self.legs)
        dst_length = sum(lengths(self.b, leg) for _, _, leg in self.legs)
        self.scale = float(spec.get("scale", dst_length/src_length if self.legs else 1.))
        self.limit = spec.get("maxDrop", .12*dst_length/max(1, len(self.legs)))

    def delta(self, vector):
        return self.scale*rotate(self.axis, vector)

    def positions(self, source, angles):
        a, b = self.root_in, self.root_out
        origin = self.b[b].p + self.delta(source[a].p - self.a[a].p)
        positions = {b: origin}
        if self.pelvis is not None:
            # Follow the target's own hip offset around the turning motion root.
            # Scale only the residual motion, never the neutral body proportions.
            i, j = self.pelvis, self.map[self.pelvis]
            src_turn = product(source[a].q, inverse(self.a[a].q))
            dst_turn = product(angles[b], inverse(self.b[b].q))
            src_pivot = source[a].p + rotate(src_turn, self.a[i].p - self.a[a].p)
            dst_pivot = origin + rotate(dst_turn, self.b[j].p - self.b[b].p)
            positions[j] = dst_pivot + self.delta(source[i].p - src_pivot)
        return positions

    def clock(self, name, rule, length):
        valid(length*self.fps <= 2**24, "/clips/" + name,
              "Baked times need more than float32 precision. Trim the clip or lower fps.")
        count = max(1, int(math.ceil(length*self.fps-1.e-5))) if length else 0
        times = np.arange(count+1)/self.fps
        times[-1] = length
        # Sample exact contact and grip boundaries. Otherwise interpolation
        # still approaches the prop at the declared instant of latching.
        events = [p for windows in rule.get("contacts", {}).values() for pair in windows for p in pair]
        events.extend(p for grip in rule.get("grips", []) for key in ("engage", "release")
                      for p in grip.get(key, []))
        extra = [times, np.asarray(events)*length]
        sources = [(self.src, name, "sourcePose")]
        if "base" in rule:
            sources.append((self.dst, rule["base"], "targetPose"))
        for rig, clip, pose in sources:
            duration = rig.length(clip)
            if not duration:
                continue
            ref = self.spec.get(pose, {})
            if ref.get("clip") == clip:
                extra.append([min(length, ref.get("time", 0)*length/duration)])
            # A 48 Hz LINEAR corner otherwise falls between 120 Hz ticks.
            # Keep the source knots unless intentionally downsampling.
            for corners in rig.corners(clip, count+1):
                extra.append(corners*length/duration)
            # Transferred channels are LINEAR. Keep a held key until the
            # previous representable glTF time, then step to the new value.
            for steps in rig.steps(clip):
                exact = steps*length/duration
                edges = exact.astype(np.float32)
                edges = np.where(edges < exact, np.nextafter(edges, np.float32(np.inf)), edges)
                edges = np.minimum(edges, np.float32(length))
                edges = edges[edges > 0]
                extra.extend((edges, np.nextafter(edges, np.float32(0))))
        return np.unique(np.concatenate(extra).astype(np.float32)).astype(np.float64)

    def sample(self, name, rule):
        length = self.src.length(name)
        times = self.clock(name, rule, length)
        phase = times/length if length else times
        motion = self.src.sample(name, times)
        valid(any(i in self.source.bind and prop != "weights" for i, prop in motion), "/clips/" + name,
              "The source clip does not animate any mapped joint or ancestor. Check root and map.")
        source = self.source.fk(motion, len(times))
        angles = {}
        for i, j in self.map.items():
            # Transfer absolute rotation changes in a common model frame.
            # Unmapped source helpers (e.g. collar bones) still contribute.
            change = product(source[i].q, inverse(self.a[i].q))
            aligned = product(product(self.axis, change), inverse(self.axis))
            angles[j] = product(aligned, self.b[j].q)
        positions = self.positions(source, angles)
        local = self.target.reference.copy()
        if "base" in rule:
            base = rule["base"]
            tracks = self.dst.sample(base, phase*self.dst.length(base))
            for j in self.map.values():
                tracks.pop((j, "translation"), None)
            local.update(tracks)
        travel = rule.get("travel", [0., 0.])
        stride = self.delta(np.array([travel[0], 0., travel[1]]))
        report = {"name": rule.get("as", name), "source": name, "samples": len(times), "duration": length,
                  "velocity": (stride[[0, 2]]/length).tolist() if length else [0., 0.],
                  "travel": stride[[0, 2]].tolist(), "legs": [], "grips": [], "warnings": []}

        def evaluate():
            return self.target.fk(local, len(times), angles, positions)

        model = evaluate()
        # Resolve rotations to target-local space before IK. Sockets, props
        # and any mapped finger bones must follow the corrected wrist.
        self.target.write(local, model, self.map.values(), positions)
        cyclic = rule.get("contactCycle", False)
        wrap = cyclic or rule.get("loop", False)
        displacement = None
        if cyclic:
            hips = positions[self.hip]
            displacement = (hips[-1] - hips[0]) * np.array([1.0, 0.0, 1.0])
        angles = {}
        need = np.zeros(len(times))
        tasks = []
        soles = {}
        shoe_report = {}
        for leg, source_chain, target_chain in self.legs if name in self.leg_clips else ():
            i, j = source_chain[-1], target_chain[-1]
            offset = leg.get("sourceSole", [0., 0., 0.])
            sole = leg.get("targetSole", [0., 0., 0.])
            neutral = self.b[j].point(sole)
            footpath = neutral + self.delta(source[i].point(offset) - self.a[i].point(offset))
            windows = self.contacts[name].get(i, [])
            height = sole_height(leg, sole, self.b[j], model[j])
            initial = model[j].point(sole)
            locked, contacts = lock_sole(
                footpath, phase, windows, height, stride, wrap, displacement, initial if cyclic and windows else None
            )
            if cyclic and len(windows) == 1:
                soles[self.dst.label(j)] = {"offset": sole, "window": windows[0]}
            if leg.get("probes") or "floor" in leg or j in self.shoes:
                locked[:, 1] = np.maximum(height, locked[:, 1])
            if shoe := self.shoes.get(j):
                angles[shoe.toe], lift, shoe_report[j] = shoe.fit(model, locked[:, 1], times, wrap)
                locked[:, 1] += lift
                for _, _, anchor in contacts:
                    anchor[:, 1] += lift
            goal = locked - rotate(model[j].q, model[j].scale*np.asarray(sole))
            hip = model[target_chain[0]].p
            # Target base clips can animate an unmapped helper within a span.
            extent = span_lengths(model, target_chain, 12.0 if cyclic and len(windows) == 1 else 0.0)
            diff = goal-hip
            depth = np.sqrt(np.maximum(0., extent**2-diff[:, 0]**2-diff[:, 2]**2))
            need = np.maximum(need, -diff[:, 1]-depth)
            tasks.append((leg, target_chain, sole, goal, contacts, initial))
        if len(soles) == len(tasks) == 2:
            report["contactTrack"] = {"version": 1, "travel": report["travel"], "soles": soles}
        if tasks:
            drop = spread_drop(np.minimum(need, self.limit), self.fps, wrap)
            positions[self.hip][:, 1] -= drop
            report["drop"] = round(float(drop.max()), 7)
            model = evaluate()
            for leg, chain, _, goal, _, _ in tasks:
                angles[chain[-1]] = model[chain[-1]].q
                reach(model, chain, goal, angles, leg.get("pole"))
            model = evaluate()

        grips = []
        for grip in self.grips[name]:
            chain = grip.chain
            prop, wrist = model[grip.anchor], model[chain[-1]]
            current = grip.point(model)
            # Sample the actual animated socket, including an unpaired
            # finger or tool, before preserving the wrist's orientation.
            arm = rotate(inverse(wrist.q), current - wrist.p)
            weight = grip_weight(grip.rule, phase)
            contact = (1 - weight) * current + weight * grip.desired(model, source)
            miss = float(norm(contact - current).max())
            angles[chain[-1]] = wrist.q
            if "rotation" in grip.rule:
                held = product(prop.q, unit(np.asarray(grip.rule["rotation"])))
                angles[chain[-1]] = slerp(wrist.q, held, weight)
            goal = contact - rotate(angles[chain[-1]], arm)
            reach(model, chain, goal, angles, grip.rule.get("pole"), weight)
            for node in chain:
                angles[node] = np.where(weight > 0, angles[node], model[node].q)
            model = evaluate()
            grips.append((grip, contact, miss, weight[:, 0] > 0.99999))
        self.target.write(local, model, self.map.values(), positions)
        clear = self.clearance and name in self.clearance.clips
        if clear:
            before = model
            model = self.clearance.apply(self, name, report, model, local, times, wrap)
        mids = between_keys(self.target, local, len(times)) if len(times) > 1 and (tasks or grips or clear) else {}
        if clear:
            self.clearance.measure(report, before, model, mids, phase)
        for leg, chain, sole, goal, contacts, initial in tasks:
            end = chain[-1]
            key = self.dst.label(end)
            points = model[end].point(sole)
            mid = mids[end].point(sole) if mids else None
            heights = sole_height(leg, sole, self.b[end], mids[end]) if mids else None
            shoe = self.shoes.get(end)
            if shoe and mids:
                heights = np.maximum(heights, shoe.height(mids))
            slide0 = worst_contact(initial, contacts)[0]
            slide, contact = worst_contact(points, contacts, mid, heights)
            error = round(float(norm(model[end].p-goal).max()), 7)
            penetration = 0.
            if shoe or leg.get("probes") or "floor" in leg:
                minimum = sole_height(leg, sole, self.b[end], model[end])
                if shoe:
                    minimum = np.maximum(minimum, shoe.height(model))
                penetration = max(0.0, float(np.max(minimum - points[:, 1])))
                if mids:
                    penetration = max(penetration, float(np.max(heights-mid[:, 1])))
            bend, at = minimum_bend(model, mids, chain, phase)
            report["legs"].append(
                {
                    "node": key,
                    "slideBefore": slide0,
                    "slideAfter": slide,
                    "stanceError": contact,
                    "reachError": error,
                    "penetration": round(penetration, 7),
                    "minimumBend": bend,
                    "minimumBendPhase": at,
                }
            )
            if self.leg_helpers[end]:
                report["legs"][-1]["helpers"] = self.leg_helpers[end]
            if shoe:
                report["legs"][-1]["shoe"] = shoe_report[end]
            check_error(report, self.spec, name, key, max(error, contact, slide, penetration))
        samples = None
        for grip, contact, miss, held in grips:
            key = self.dst.label(grip.chain[-1])
            errors = norm(contact - grip.point(model))[:, 0]
            error = float(errors.max())
            worst = float(phase[errors.argmax()])
            steady = float(errors[held].max())
            locked = held[:-1] & held[1:]
            if locked.any():
                if grip.follow is not None and samples is None:
                    middle = (times[:-1] + times[1:]) * 0.5
                    sampled = self.src.sample(name, middle, transform_nodes=set(self.source.order))
                    samples = self.source.fk(sampled, len(middle))
                midway = norm(grip.desired(mids, samples) - grip.point(mids))[:, 0]
                midway[~locked] = 0
                peak = int(midway.argmax())
                steady = max(steady, float(midway[peak]))
                if midway[peak] > error:
                    error = float(midway[peak])
                    worst = float((phase[peak] + phase[peak + 1]) * 0.5)
            error = round(error, 7)
            row = {
                "node": key,
                "anchor": grip.rule["anchor"],
                "before": round(miss, 7),
                "after": error,
                "heldError": round(steady, 7),
                "peakPhase": round(worst, 7),
            }
            if grip.helpers:
                row["helpers"] = grip.helpers
            for field in ("socket", "follow", "followScale"):
                if field in grip.rule:
                    row[field] = grip.rule[field]
            report["grips"].append(row)
            check_error(report, self.spec, name, key, error)
        return report, times, local


def transfer(src, dst, spec, emit):
    job = Transfer(src, dst, spec)
    clips = []
    for name, rule in spec["clips"].items():
        report, times, channels = job.sample(name, rule)
        emit(report["name"], times, channels)
        clips.append(report)
    return {
        "fps": job.fps,
        "scale": job.scale,
        "clips": clips,
        "warnings": binding_warnings(job),
        "map": {src.label(i): dst.label(j) for i, j in job.map.items()},
        "unmapped": sorted(
            src.label(i)
            for i, node in enumerate(src.nodes)
            if i not in job.map and src.under(i, job.root_in) and node.get("name")
        ),
    }
