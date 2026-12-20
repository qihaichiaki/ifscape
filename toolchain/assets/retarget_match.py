"""Conservative skeleton matching. All suggested pairs still pass the baker's ancestry checks."""

from __future__ import annotations

from collections import defaultdict
import re

from toolchain.projects.project import Problem
from .model_nodes import indexed
from .retarget import valid


CENTRE = {
    "root": "root",
    "rootmotion": "root",
    "motionroot": "root",
    "hips": "pelvis",
    "pelvis": "pelvis",
    "head": "head",
    "chest": "spine",
    "upperchest": "spine",
    "torso": "spine",
}
LIMBS = {
    "shoulder": "clavicle",
    "clavicle": "clavicle",
    "collar": "clavicle",
    "upperarm": "upperArm",
    "arm": "upperArm",
    "lowerarm": "lowerArm",
    "forearm": "lowerArm",
    "elbow": "lowerArm",
    "hand": "hand",
    "wrist": "wrist",
    "upleg": "thigh",
    "upperleg": "thigh",
    "thigh": "thigh",
    "hip": "thigh",
    "leg": "calf",
    "shin": "calf",
    "calf": "calf",
    "knee": "calf",
    "lowerleg": "calf",
    "foot": "foot",
    "ankle": "foot",
    "toebase": "toe",
    "toes": "toe",
    "ball": "toe",
    "toe": "toe",
}
SIDES = ("left", "right")
LEGS = tuple(f"{side}.{segment}" for side in SIDES for segment in ("thigh", "calf", "foot"))


def role(name):
    """Recognize an entire joint name, never partial words such as footIK or handSlot."""
    key = re.split(r"[:|]", name)[-1]
    key = re.sub(r"^(?:mixamorig\d*|bip\d+|def[_. -]+)", "", key, flags=re.I)
    key = re.sub(r"[^a-z0-9]", "", key.lower())
    if re.fullmatch(r"spine\d*", key):
        return "spine"
    if re.fullmatch(r"neck0*1?", key):
        return "neck"
    if key in CENTRE:
        return CENTRE[key]
    for side in SIDES:
        for prefix in (side, side[0]):
            for bone in (key.removeprefix(prefix), key.removesuffix(prefix)):
                if bone != key and bone in LIMBS:
                    return side + "." + LIMBS[bone]
    return None


def candidates(rig, root=None):
    result = defaultdict(list)
    for i, node in enumerate(rig.nodes):
        if "mesh" in node or not node.get("name") or (root is not None and not rig.under(i, root)):
            continue
        if key := role(node["name"]):
            result[key].append(i)
    for side in SIDES:
        if side + ".hand" not in result and side + ".wrist" in result:
            result[side + ".hand"] = result.pop(side + ".wrist")
    return dict(result)


def binding_warnings(job):
    """Flag accidental partial biped profiles while leaving deliberate single-joint transfers usable."""
    rig = job.src
    found = candidates(rig, job.root_in)
    if not all(key in found for key in (*LEGS, "pelvis")):
        return []
    aliases = {rig.node(key): value for key, value in job.spec.get("map", {}).items()}
    animated = {
        (c["target"]["node"], c["target"]["path"]) for name in job.spec["clips"] for c in rig.clips[name]["channels"]
    }
    missing = [
        rig.label(i)
        for k in LEGS
        for i in found[k]
        if i not in job.map and i not in aliases and (i, "rotation") in animated
    ]
    warnings = []
    if missing:
        warnings.append(
            {
                "code": "retarget_legs",
                "path": "/map",
                "joints": missing,
                "message": "Biped leg tracks are unmapped. Check for skating or use asset retarget-plan.",
            }
        )
    for i in found["pelvis"]:
        if job.pelvis is None and i != job.root_in and (i, "translation") in animated and aliases.get(i, i) is not None:
            warnings.append(
                {
                    "code": "retarget_pelvis",
                    "path": "/pelvis",
                    "node": rig.label(i),
                    "message": "Only the motion root receives translation. Set pelvis to retain hip motion.",
                }
            )
    return warnings


def unique(rig, roles, key):
    items = roles.get(key, [])
    if len(items) > 1:
        raise Problem(
            "retarget_ambiguous",
            "Several joints could play the same role. Narrow the root or map explicitly.",
            file=str(rig.file),
            role=key,
            candidates=[rig.label(i) for i in items],
        )
    return items[0] if items else None


def bindings(src, aliases):
    result = {}
    for key, alias in aliases.items():
        i = src.node(key, path="/map/" + key)
        valid(i not in result, "/map/" + key, "Map each source node only once, by name or by #index")
        result[i] = (key, alias)
    return result


def target_root(src, dst, root, overrides):
    # A glTF index has no identity in another file, even on an apparently
    # identical skeleton. Only unique, shared names can match implicitly.
    name = src.label(root)
    valid(root in overrides or not indexed(name), "/root", "Map an unnamed or ambiguous root explicitly in map")
    alias = overrides[root][1] if root in overrides else name
    valid(alias is not None, "/root", "Map the root to the target pelvis")
    return dst.node(alias, path="/root")


def choose_roots(src, dst, explicit, overrides):
    if explicit is not None:
        i = src.node(explicit)
        return i, target_root(src, dst, i, overrides)
    a, b = candidates(src), candidates(dst)

    def pair(key):
        i = unique(src, a, key)
        if i in overrides:
            valid(overrides[i][1] is not None, "/map/" + src.label(i), "Do not omit the motion root or pelvis")
            return i, dst.node(overrides[i][1])
        return i, unique(dst, b, key)

    i, j = pair("pelvis")
    root, other = pair("root")
    if i is not None and j is not None:
        if root is None or other is None or not src.under(i, root) or not dst.under(j, other):
            return i, j
    if root is not None and other is not None:
        return root, other
    raise Problem(
        "retarget_incompatible",
        "No shared pelvis or motion root. Choose --root NAME and optionally --map NAME=TARGET.",
        sourceRoots=[src.label(k) for k in (i, root) if k is not None],
        targetRoots=[dst.label(k) for k in (j, other) if k is not None],
    )


def spine(rig, roles, omitted=()):
    items = sorted((i for i in roles.get("spine", []) if i not in omitted), key=lambda i: len(list(rig.ancestors(i))))
    if any(not rig.under(child, parent) for parent, child in zip(items, items[1:])):
        raise Problem(
            "retarget_ambiguous",
            "Spine candidates are on different branches.",
            file=str(rig.file),
            candidates=[rig.label(i) for i in items],
        )
    return items


def sample_chain(items, count):
    # Match both ends of chains with different numbers of auxiliary vertebrae.
    if count == 1:
        return [items[-1]]
    return [items[round(i * (len(items) - 1) / (count - 1))] for i in range(count)]


def suggest(src, dst, explicit, overrides):
    overrides = bindings(src, overrides)
    root, target = choose_roots(src, dst, explicit, overrides)
    a, b = candidates(src, root), candidates(dst, target)
    omitted = {i for i, (_, value) in overrides.items() if value is None}
    pairs, methods, used = {}, {}, set()

    def add(i, j, method):
        if i in pairs or j in used:
            if method == "explicit" and pairs.get(i) != j:
                raise Problem(
                    "retarget_ambiguous",
                    "Explicit mappings must pair distinct joints.",
                    source=src.label(i),
                    target=dst.label(j),
                )
            return
        pairs[i] = j
        same_name = not indexed(src.label(i)) and src.label(i) == dst.label(j)
        methods[i] = "name" if method != "explicit" and same_name else method
        used.add(j)

    add(root, target, "explicit" if root in overrides else "root")
    known = {i for items in a.values() for i in items}
    target_roles = {items[0]: key for key, items in b.items() if len(items) == 1 and key != "spine"}
    for i, (key, value) in overrides.items():
        if i in omitted:
            valid(src.under(i, root), "/map/" + key, "Omit only descendants of the selected source root")
            continue
        j = dst.node(value)
        valid(src.under(i, root) and dst.under(j, target), "/map/" + key, "Map only descendants of the selected roots")
        add(i, j, "explicit")
        # An artist can identify an anonymous source ankle or wrist by
        # pairing it with a named target. Never displace an existing role.
        if i not in known and j in target_roles and target_roles[j] not in a:
            a[target_roles[j]] = [i]
    roles = {}
    for key in sorted(a):
        if key == "spine":
            continue
        open_src = [i for i in a[key] if i not in pairs and i not in omitted]
        open_dst = [i for i in b.get(key, []) if i not in used]
        if open_src and open_dst:
            i = unique(src, {key: open_src}, key)
            j = unique(dst, {key: open_dst}, key)
            add(i, j, "role")
        mapped = [i for i in a[key] if i in pairs]
        if len(mapped) == 1:
            roles[key] = mapped[0]

    x, y = spine(src, a, omitted), spine(dst, b)
    count = min(len(x), len(y))
    for i, j in zip(sample_chain(x, count), sample_chain(y, count)):
        add(i, j, "spine")
    aliases = {
        src.label(i): dst.label(j)
        for i, j in pairs.items()
        if i in overrides or indexed(src.label(i)) or src.label(i) != dst.label(j)
    }
    aliases.update({src.label(i): None for i in sorted(omitted)})
    for i, node in enumerate(src.nodes):
        key = node.get("name")
        if (
            not key
            or indexed(key)
            or "mesh" in node
            or i in pairs
            or i in omitted
            or key not in dst.names
            or not src.under(i, root)
        ):
            continue
        j = dst.node(key)
        if i in x or j in used or "mesh" in dst.nodes[j] or not dst.under(j, target):
            aliases[src.label(i)] = None
    profile = {"root": src.label(root)}
    hips = roles.get("pelvis")
    if hips is not None and hips != root:
        profile["pelvis"] = src.label(hips)
    if aliases:
        profile["map"] = aliases
    missing = [key for key in (*LEGS, "pelvis") if key in a and key not in roles]
    if missing and all(key in a for key in LEGS):
        raise Problem(
            "retarget_incompatible",
            "A biped would lose part of its lower body motion. Map the missing joints.",
            missing={key: [src.label(i) for i in a[key]] for key in missing},
            suggested=profile,
        )
    return profile, roles, methods
