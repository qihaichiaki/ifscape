"""Typed GLB dependencies declared by scenes, prefabs and the locomotion controller."""

from __future__ import annotations

from dataclasses import dataclass

from toolchain.projects.prefabs import pointer
from toolchain.projects.project import Problem, read_object

from .model_nodes import Layout


@dataclass(frozen=True)
class Reference:
    file: str
    path: str
    kind: str
    name: str

    def issue(self, model, message):
        return dict(
            file=self.file, path=self.path, kind=self.kind, name=self.name, model=model, message=f"{model}: {message}"
        )


class Interface:
    """Match the runtime's animation keys and default-scene node lookup."""

    def __init__(self, data):
        self.nodes = Layout(data)
        animations = data.get("animations", [])
        self.clips = {
            row.get("name", str(i))
            for i, row in enumerate(animations if isinstance(animations, list) else [])
            if isinstance(row, dict) and isinstance(row.get("name", ""), str)
        }

    def loses(self, old):
        if old.clips - self.clips or old.nodes.active - self.nodes.active:
            return True
        for name, indexes in old.nodes.names.items():
            if len(indexes) == 1 and indexes[0] in old.nodes.active:
                now = self.nodes.names.get(name, ())
                if len(now) != 1 or now[0] not in self.nodes.active:
                    return True
        return False

    def missing(self, ref):
        if ref.kind == "clip":
            return None if ref.name in self.clips else f"missing animation clip {ref.name!r}"
        try:
            self.nodes.resolve(ref.name)
        except Problem as exc:
            return str(exc)
        return None


def objects(rows):
    if isinstance(rows, list):
        for i, row in enumerate(rows):
            if isinstance(row, dict):
                yield i, row


class Bindings:
    """One useful source for each distinct binding, even across many instances."""

    def __init__(self, project, rules, *, targets=None):
        self.project = project
        self.rules = rules
        self.targets = targets
        self.refs = {}
        self.profiles = {}
        self.visited = set()
        self.issues = []

    def add(self, model, file, path, kind, name):
        if not isinstance(name, str) or not name:
            return
        refs = self.refs.setdefault(model, {})
        key = kind, name
        prior = refs.get(key)
        # Prefer the editable source over an expanded scene instance.
        if prior is None or (prior.file.startswith("scenes/") and file.startswith("assets/")):
            refs[key] = Reference(file, path, kind, name)

    def entity(self, file, path, mesh, obj):
        model = mesh.get("model")
        if not isinstance(model, str) or not model.endswith((".glb", ".gltf")):
            return
        if self.targets is not None and model not in self.targets:
            return
        prefix = path + "/mesh"
        for field in ("animation", "blendAnimation"):
            if field in mesh:
                self.add(model, file, prefix + "/" + field, "clip", mesh[field])
        for i, capsule in objects(mesh.get("occluders")):
            for field in ("nodeA", "nodeB"):
                self.add(model, file, prefix + f"/occluders/{i}/" + field, "node", capsule.get(field))
        for i, layer in objects(mesh.get("layers")):
            base = prefix + f"/layers/{i}/"
            for field in ("animation", "reference"):
                self.add(model, file, base + field, "clip", layer.get(field))
            self.add(model, file, base + "root", "node", layer.get("root"))
            exclude = layer.get("exclude")
            if isinstance(exclude, list):
                for j, node in enumerate(exclude):
                    self.add(model, file, base + f"exclude/{j}", "node", node)
        props = obj.get("properties")
        config = props.get("locomotion") if isinstance(props, dict) else None
        if isinstance(config, dict) and config.get("schema") == "ifscape.locomotion/1":
            self.controller(model, file, path + "/properties/locomotion", config)

    def profile(self, model, file, path, kind, name):
        if not isinstance(name, str):
            return None
        key = model, kind, name
        if key in self.visited:
            return None
        self.visited.add(key)
        try:
            if (
                not name.startswith("assets/")
                or not name.endswith(".json")
                or "\\" in name
                or ":" in name
                or any(not part or part.startswith(".") for part in name.split("/"))
            ):
                raise ValueError("Expected a project asset JSON path")
            if name not in self.profiles:
                source = self.rules.guard_project(self.project.path / name)
                if source.resolve().relative_to(self.project.path).as_posix() != name:
                    raise ValueError("Non-canonical project asset")
                self.profiles[name] = read_object(source)
        except (OSError, ValueError, Problem, RecursionError) as exc:
            self.issues.append(Reference(file, path, kind, name).issue(model, f"cannot read {name}: {exc}"))
            return None
        return self.profiles[name]

    def controller(self, model, file, base, config):
        jab = config.get("jab")
        if isinstance(jab, dict):
            self.add(model, file, base + "/jab/clip", "clip", jab.get("clip"))
            self.add(model, file, base + "/jab/root", "node", jab.get("root"))
        rise = config.get("rise")
        if isinstance(rise, list):
            for i, clip in enumerate(rise):
                self.add(model, file, base + f"/rise/{i}", "clip", clip)
        for key in ("pelvis", "impact"):
            self.add(model, file, base + "/" + key, "node", config.get(key))
        for i, foot in objects(config.get("feet")):
            for key in ("hip", "knee", "ankle", "toe"):
                self.add(model, file, base + f"/feet/{i}/" + key, "node", foot.get(key))
        physics = config.get("ragdoll")
        rig = self.profile(model, file, base + "/ragdoll", "ragdoll", physics)
        if rig:
            for i, bone in objects(rig.get("bones")):
                for key in ("node", "tip"):
                    self.add(model, physics, f"/bones/{i}/" + key, "node", bone.get(key))
        graph = config.get("graph")
        doc = self.profile(model, file, base + "/graph", "graph", graph)
        if not doc or not isinstance(doc.get("states"), dict):
            return
        for state, row in doc["states"].items():
            if not isinstance(row, dict):
                continue
            prefix = "/states/" + pointer(state)
            self.add(model, graph, prefix + "/clip", "clip", row.get("clip"))
            motion = row.get("motion")
            profile = self.profile(model, graph, prefix + "/motion", "motion", motion)
            if profile:
                for i, clip in objects(profile.get("clips")):
                    self.add(model, motion, f"/clips/{i}/clip", "clip", clip.get("clip"))

    def check(self, model, current, old=None):
        for ref in self.refs.get(model, {}).values():
            reason = current.missing(ref)
            if reason and (old is None or old.missing(ref) is None):
                yield ref.issue(model, reason)

    def inspect(self, model, data):
        self.issues.extend(self.check(model, Interface(data)))

    def summary(self, model):
        keys = self.refs.get(model, {})
        clips = sorted(name for kind, name in keys if kind == "clip")
        nodes = sorted(name for kind, name in keys if kind == "node")
        return dict(clipCount=len(clips), clips=clips[:32], nodeCount=len(nodes), nodes=nodes[:32])
