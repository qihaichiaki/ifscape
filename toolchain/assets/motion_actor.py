"""Seed an editable matching recipe from the same joints and gaits as a playable actor."""

from __future__ import annotations

import math

from toolchain.build.package import sha256
from toolchain.projects.project import Problem, Project, read_object
from toolchain.workspace.workspace import guard_project
from .motion_index import number, require, valid_name
from .relocate_paths import asset


class Actor:
    def __init__(self, root, name):
        self.project = Project.load(str(guard_project(root)))
        self.inputs = {}
        prefab = self.read(name)
        mesh, props = prefab.get("mesh"), prefab.get("properties")
        require(isinstance(mesh, dict), "/mesh", "Choose a locomotion prefab with a skinned mesh.")
        cfg = props.get("locomotion") if isinstance(props, dict) else None
        path = "/properties/locomotion"
        require(
            isinstance(cfg, dict) and cfg.get("schema") == "ifscape.locomotion/1",
            path,
            "Choose the actor prefab created by asset actor.",
        )
        self.config = cfg
        self.source = self.resolve(mesh.get("model"), ".glb")
        graph = self.read(cfg.get("graph"))
        states = graph.get("states")
        move = states.get("move") if isinstance(states, dict) else None
        require(isinstance(move, dict), "/states/move", "The actor graph needs a move state with a gait motion.")
        self.gait = self.read(move.get("motion"))
        self.report = dict(prefab=name, graph=cfg["graph"], motion=move["motion"], model=mesh["model"])

    def resolve(self, name, extension):
        path = guard_project(self.project.path / asset(name))
        require(
            name.endswith(extension)
            and path.is_file()
            and path.resolve().relative_to(self.project.path).as_posix() == name,
            name,
            f"Choose an existing project {extension} asset using its exact case.",
        )
        return path

    def read(self, name):
        path = self.resolve(name, ".json")
        self.inputs[path] = sha256(path)
        return read_object(path)

    def check(self):
        for path, digest in self.inputs.items():
            if sha256(guard_project(path)) != digest:
                raise Problem("changed", "The actor changed during indexing. Run the command again.", file=str(path))

    def contacts(self):
        feet = self.config.get("feet")
        if feet is not None:
            path = "/properties/locomotion/feet"
            require(
                isinstance(feet, list) and len(feet) == 2 and all(isinstance(f, dict) for f in feet),
                path,
                "Choose left and right foot bindings.",
            )
            ankles = [f.get("ankle") for f in feet]
            toes = [f.get("toe", a) for f, a in zip(feet, ankles)]
            require(all(map(valid_name, ankles + toes)), path, "Choose ankles and optional toe joints.")
            if not all("toe" in f for f in feet):
                return toes, None
            legs = []
            for i, foot in enumerate(feet):
                if "hip" in foot or "knee" in foot:
                    limb = {field: foot.get(field) for field in ("hip", "knee", "ankle")}
                    require(all(map(valid_name, limb.values())), f"{path}/{i}", "Choose both hip and knee pivots.")
                    legs.append(limb)
                else:
                    legs.append(foot["ankle"])
            return toes, legs
        # Characters without measured soles can still match poses using
        # the contact markers produced by asset gait.
        tags = []
        events = self.gait.get("events")
        for phase in (0, 0.5):
            candidates = (
                [
                    event.get("tag")
                    for event in events
                    if isinstance(event, dict) and event.get("name") == "step" and event.get("phase") == phase
                ]
                if isinstance(events, list)
                else []
            )
            require(
                len(candidates) == 1 and valid_name(candidates[0]),
                "/events",
                "This actor has no foot bindings. Choose gait step tags at phase 0 and 0.5, or use --profile.",
            )
            tags.append(candidates[0])
        return tags, None

    def recipe(self, rig, extra):
        feet, legs = self.contacts()
        nodes = [rig.node(foot, code="motion_index", path="/" + side) for foot, side in zip(feet, ("left", "right"))]
        require(nodes[0] != nodes[1], "/right", "Choose distinct foot joints.")
        # The physics setup is optional. A shared ancestor still identifies
        # the pelvis for ordinary actor rigs with no ragdoll or recovery.
        key = self.config.get("pelvis")
        if key is not None:
            require(valid_name(key), "/properties/locomotion/pelvis", "Choose a pelvis joint.")
            hips = rig.node(key, code="motion_index", path="/hips")
        else:
            ancestors = set(rig.ancestors(nodes[1]))
            hips = next((i for i in rig.ancestors(nodes[0]) if i in ancestors), None)
        require(
            hips is not None and all(hips in rig.ancestors(i) for i in nodes),
            "/hips",
            "Choose one pelvis above both legs or use --profile.",
        )
        self.report["hipsSource"] = "prefab" if key is not None else "commonAncestor"
        source = self.gait.get("clips")
        require(
            isinstance(source, list) and len(source) >= 2 and len(source) + len(extra) <= 256,
            "/clips",
            "Choose a stationary pose and one or more increasing forward gaits (256 clips total).",
        )
        clips = []
        for i, row in enumerate(source):
            path = f"/clips/{i}"
            require(isinstance(row, dict) and valid_name(row.get("clip")), path, "Expected a gait clip.")
            speed = row.get("speed")
            require(
                number(speed, 0, 1000) and (speed == 0 if not i else speed > clips[-1]["velocity"][1]),
                path + "/speed",
                "Start at zero speed and order forward gaits from slow to fast.",
            )
            clips.append(dict(clip=row["clip"], velocity=[0, speed]))
        clips[1].update(stance=clips[0]["clip"], bidirectional=True)
        recipe = dict(left=feet[0], right=feet[1], hips=rig.label(hips), clips=clips)
        if legs:
            recipe["feet"] = dict(left=legs[0], right=legs[1], settle=True)
        else:
            self.report["warnings"] = ["noAnkleCorrection"]
        if extra:
            self.report["measured"] = extend(rig, nodes, feet, clips, extra)
        self.steps(source, clips)
        return recipe

    def steps(self, source, clips):
        """Transfer the two synchronized gait contacts to native clip time."""
        events = self.gait.get("events", [])
        require(isinstance(events, list), "/events", "Expected a gait event list.")
        footfalls = [v for v in events if isinstance(v, dict) and v.get("name") == "step"]
        if not footfalls:
            return
        sync = [0, 0.5]
        steps = [next((v for v in footfalls if v.get("phase") == p), None) for p in sync]
        if self.gait.get("sync") != sync or len(footfalls) != 2 or not all(steps):
            self.report.setdefault("warnings", []).append("manualStepTiming")
            return
        spans = self.config.get("support")
        for i, clip in enumerate(clips[1:], 1):
            if i < len(source):
                phases = source[i].get("sync", sync)
                require(
                    isinstance(phases, list)
                    and len(phases) == 2
                    and all(number(p, 0, 1) and p < 1 for p in phases)
                    and phases[0] != phases[1],
                    f"/clips/{i}/sync",
                    "Choose the two foot phases in [0,1).",
                )
            else:
                measured = self.report["measured"][i - len(source)]
                phases = [v["start"] for v in measured["contacts"]]
            clip["events"] = [dict(event, phase=p) for event, p in zip(steps, phases)]
            if not clip.get("bidirectional"):
                continue
            if spans is None:
                self.report.setdefault("warnings", []).append("noReverseContact")
                continue
            require(
                isinstance(spans, list)
                and len(spans) > i - 1
                and isinstance(spans[i - 1], list)
                and len(spans[i - 1]) == 2,
                "/properties/locomotion/support",
                "Expected both support spans for the reversible gait.",
            )
            # Running backwards touches down at the end of the forward
            # support window. Undo the common clock's half-stride remap.
            for side, (event, span) in enumerate(zip(clip["events"], spans[i - 1])):
                require(
                    number(span, 0, 1) and 0 < span < 1,
                    f"/properties/locomotion/support/{i - 1}/{side}",
                    "Choose a support span between zero and one cycle.",
                )
                gap = (phases[1 - side] - phases[side]) % 1
                distance = gap * min(1, 2 * span) + (1 - gap) * max(0, 2 * span - 1)
                event["reversePhase"] = round((phases[side] + distance) % 1, 6) % 1


def extend(rig, nodes, feet, clips, names):
    """Measure requested directions from alternating support, independent of naming conventions."""
    from .gait_analysis import cycle
    from .retarget_pose import Body

    seen = {row["clip"] for row in clips}
    body = Body(rig, nodes, None)
    first = len(clips)
    walk = clips[1]["velocity"][1]
    report = []
    for name in names:
        require(valid_name(name) and name not in seen, "--loop", f"Choose a unique additional gait. Got {name!r}.")
        seen.add(name)
        row = cycle(body, nodes, feet, name, 0.011, "support")
        speed = row["speed"]
        velocity = [round(speed * x, 6) for x in row["directionXZ"]]
        record = dict(clip=name, velocity=velocity)
        if speed <= walk * 1.5:
            record["stance"] = clips[0]["clip"]
        clips.append(record)
        report.append(row)
    pair_sides(report, clips[first:], walk, clips[0]["clip"])
    return report


def pair_sides(report, clips, walk, idle):
    """Keep measured left/right strides usable when their speeds straddle the short-step cutoff."""
    # Pair from the initial measurements only. A promoted or faster loop
    # must never enable another promotion. Do not change the measured speed.
    threshold = math.cos(math.radians(30))
    seeds = [row for row, clip in zip(report, clips) if "stance" in clip and abs(row["directionXZ"][0]) >= 0.5]
    for row, clip in zip(report, clips):
        x, z = row["directionXZ"]
        if "stance" in clip or abs(x) < 0.5 or row["speed"] > 2 * walk:
            continue
        choices = []
        for seed in seeds:
            sx, sz = seed["directionXZ"]
            if x * sx + z * sz >= threshold:  # This side already has a walking pace.
                break
            mirrored = -x * sx + z * sz
            if mirrored >= threshold and row["speed"] <= 1.5 * seed["speed"]:
                choices.append((-mirrored, seed["clip"]))
        else:
            if choices:
                clip["stance"] = idle
                row["stancePair"] = min(choices)[1]
