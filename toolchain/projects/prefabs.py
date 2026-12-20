"""Read and inspect named prefab hierarchies without loading any game code."""

from __future__ import annotations

from toolchain.projects.project import Problem, parse_object
from toolchain.workspace.workspace import policy


def merge(base: dict, patch: dict) -> dict:
    """Apply the same object merge-patch rules as scene prefabs."""
    result = dict(base)
    for key, value in patch.items():
        if value is None:
            result.pop(key, None)
        elif isinstance(value, dict):
            result[key] = merge(result[key] if isinstance(result.get(key), dict) else {}, value)
        else:
            result[key] = value
    return result


def pointer(name):
    return name.replace("~", "~0").replace("/", "~1")


def require(condition, message):
    if not condition:
        raise Problem("bad_prefab", message)


def source_path(path):
    if not isinstance(path, str) or not path.startswith("assets/") or not path.endswith(".prefab.json"):
        return False
    if len(path.encode("utf-8", "replace")) > 240 or any(c in path for c in ":\\\0"):
        return False
    return all(
        part and not part.startswith(".") and not part.endswith((".", " ")) and part != "__pycache__"
        for part in path.split("/")
    )


class PrefabLibrary:
    """One immutable read of each referenced asset per inspection or edit transaction."""

    def __init__(self, project):
        self.project = project
        self.files = {}
        self.documents = {}
        self.rules = policy()

    def read(self, name):
        require(source_path(name), "expected a project-relative assets/*.prefab.json source")
        if name not in self.documents:
            try:
                file = self.rules.guard(self.project.path / name).resolve()
                require(
                    file.is_relative_to(self.project.path)
                    and file.is_file()
                    and file.relative_to(self.project.path).as_posix() == name,
                    f"missing or non-canonical source {name!r}",
                )
                raw = file.read_bytes()
            except (ValueError, OSError, Problem) as exc:
                raise Problem("bad_prefab", f"cannot read {name!r}: {exc}", file=name) from exc
            self.files[name] = raw
            self.documents[name] = parse_object(raw, name)
        return self.documents[name]

    def resolve(self, templates):
        require(isinstance(templates, dict), "prefabs must be an object")
        result = {}
        for key, raw in templates.items():
            require(key, "expected a nonempty prefab name")
            try:
                result[key] = _Resolver(self).node({}, raw)
            except Problem as exc:
                raise Problem("bad_prefab", f"prefab {key!r}: {exc}", prefab=key) from exc
        return result


class _Resolver:
    def __init__(self, library=None):
        self.library = library
        self.visited = 0

    def node(self, base, patch, *, child=False, depth=0, active=()):
        self.visited += 1
        require(depth <= 32 and self.visited <= 4096, "prefab exceeds 32 levels or 4096 nodes")
        require(isinstance(patch, dict), "expected a prefab object")
        require("prefab" not in patch, "nested prefab references must use source")
        if "source" in patch:
            require(self.library is not None, "an instance cannot load a prefab source")
            name = patch["source"]
            require(name not in active, f"cyclic prefab source {name!r}")
            external = self.library.read(name)
            try:
                base = self.node({}, external, child=child, depth=depth + 1, active=(*active, name))
            except Problem as exc:
                raise Problem("bad_prefab", f"{name}: {exc}") from exc
        result = merge(base, {k: v for k, v in patch.items() if k not in ("children", "source")})
        if child:
            require(
                not result.keys() & {"id", "parent", "body2d", "body3d"},
                "child id and parent are automatic, bodies belong to the root",
            )
        if "children" not in patch:
            return result
        changes = patch["children"]
        if changes is None:
            result.pop("children", None)
            return result
        require(isinstance(changes, dict), "children must be a named object")
        children = dict(result.get("children", {}))
        for key, value in changes.items():
            require(
                key not in ("", ".", "..") and not any(c in key for c in "/\\\0"), f"invalid prefab child name {key!r}"
            )
            require(
                key in children or (self.library is not None and value is not None), f"unknown prefab child {key!r}"
            )
            if value is None:
                del children[key]
                continue
            try:
                children[key] = self.node(children.get(key, {}), value, child=True, depth=depth + 1, active=active)
            except Problem as exc:
                raise Problem("bad_prefab", f"child {key!r}: {exc}") from exc
        if children:
            result["children"] = children
        else:
            result.pop("children", None)
        return result


def instance(library, row):
    """Expand a named instance while preserving its id and prefab link."""
    if "prefab" not in row:
        require(not row.keys() & {"children", "source"}, "declare child hierarchies and sources in scene prefabs")
        return row
    name = row["prefab"]
    require(isinstance(name, str) and name in library, f"unknown prefab {name!r}")
    patch = {k: v for k, v in row.items() if k not in ("id", "prefab")}
    result = _Resolver().node(library[name], patch)
    return {**result, "id": row.get("id"), "prefab": name}


def flatten(row, path=""):
    """Yield (relative JSON pointer, effective entity) pairs in runtime creation order."""
    yield path, {k: v for k, v in row.items() if k != "children"}
    for key, child in sorted(row.get("children", {}).items()):
        parent = row.get("id", "")
        fields = {**child, "parent": parent, "id": f"{parent}/{key}"}
        yield from flatten(fields, path + "/children/" + pointer(key))


def origins(scene, file, index, library, path):
    """Existing locations that contribute to a resolved node, base to override.

    Only follow references from an already resolved tree. A replacement source
    discards earlier child layers just like the runtime resolver.
    """

    def append(layers, node, at):
        if "source" in node:
            name = node["source"]
            layers.clear()
            append(layers, library.documents[name], name + "#")
        layers.append((node, at))

    item = scene["entities"][index]
    layers = []
    if "prefab" in item:
        key = item["prefab"]
        append(layers, scene["prefabs"][key], file + "#/prefabs/" + pointer(key))
    append(layers, item, f"{file}#/entities/{index}")
    for part in path.split("/")[2::2]:
        key = part.replace("~1", "/").replace("~0", "~")
        next_layers = []
        for node, at in layers:
            children = node.get("children", {})
            if children is None or (key in children and children[key] is None):
                next_layers.clear()
            elif key in children:
                append(next_layers, children[key], at + "/children/" + part)
        layers = next_layers
    return [at for _, at in layers]
