"""Find typed references and rewrite only their original JSON tokens."""

from collections import defaultdict
from copy import deepcopy
import json
import posixpath
import re
import shutil
import struct
from urllib.parse import quote

from toolchain.projects.json_patch import patched
from toolchain.projects.project import Problem, parse_object
from .dependencies import Dependencies, Reference, _values
from .materials import MAPS
from .relocate_paths import conflict


_NODE = r"(?:/entities/\d+|/prefabs/[^/]+)(?:/children/[^/]+)*"
_FIELD = (
    rf"/(?:source|mesh/(?:model|lodModel|instances|texture|materials/[^/]+/(?:source|{'|'.join(MAPS)}))"
    r"|decal/(?:texture|normalMap|orm)|particles3d/[^/]+/texture|body3d/model|sprite/texture|light/cookie|probe/map|emitter3d/file)"
)
_SOUND = r"/(?:events/[^/]+(?:/surfaces/[^/]+)?/files(?:/\d+)?|scenes/[^/]+/layers/[^/]+/file)"
_SURFACE = r"/(?:height|paint|layers/\d+/(?:albedo|normal|orm|mask|relief))"


def declared(edge):
    kind, at = edge.kind, edge.at
    if kind == "manifest":
        return re.fullmatch(r"/preload/\d+", at)
    if kind == "scene":
        if re.fullmatch(r"/entities/\d+(?:/children/[^/]+)*/source", at):
            return False
        return re.fullmatch(_NODE + _FIELD, at) or at in (
            "/environment/ibl",
            "/environment/look",
            "/environment/irradiance",
        )
    if kind == "prefab":
        return re.fullmatch(r"(?:/children/[^/]+)*" + _FIELD, at)
    if kind == "material":
        return at.startswith("/") and at[1:] in MAPS
    if kind == "locomotion":
        return at in ("/properties/locomotion/graph", "/properties/locomotion/ragdoll")
    if kind == "soundBank":
        return re.fullmatch(_SOUND, at)
    if kind == "scatter":
        return at.startswith("/mesh/") and re.fullmatch(_FIELD, at)
    if kind == "terrain":
        return re.fullmatch(_SURFACE, at)
    if kind == "data":
        return (edge.source.endswith(".sprite.json") and at == "/texture") or (
            edge.source.endswith(".graph.json") and re.fullmatch(r"/states/[^/]+/motion", at)
        )
    return False


def ancillary(inputs, graph):
    # Recipes and regression expectations aren't mounted. Surface their
    # links too, without treating arbitrary text as an editable field.
    for name in inputs:
        if not name.startswith(("art/", "tests/", "assets/")) or not name.lower().endswith(".json"):
            continue
        if inputs.sizes[name] > 32 * 1024**2:
            if name not in graph.files:
                graph.issues.append(dict(file=name, at="", message="Skipped text larger than 32 MiB"))
            continue
        try:
            doc = json.loads(inputs.path(name).read_bytes())
        except (ValueError, RecursionError) as exc:
            if name not in graph.files:
                graph.issues.append(dict(file=name, at="", message=str(exc)))
            continue
        kind = "untyped"
        if isinstance(doc, dict):
            if name.startswith("art/scatter/") and doc.get("format") == "ifscape.scatter/1":
                kind = "scatter"
            elif (
                isinstance(doc.get("height"), str)
                and isinstance(doc.get("size"), list)
                and len(doc["size"]) == 3
                and doc.keys()
                <= {
                    "height",
                    "paint",
                    "size",
                    "origin",
                    "id",
                    "tile",
                    "atlas",
                    "heightBlend",
                    "layers",
                    "lod",
                    "partition",
                    "collision",
                    "category",
                }
            ):
                kind = "terrain"
        if name in graph.files and kind != "terrain":
            continue
        for at, value in _values(doc):
            graph.references.discard(Reference(name, at, value, "data"))
            graph.references.add(Reference(name, at, value, kind))
        if kind != "terrain" or not name.startswith("assets/"):
            continue
        # A recipe in the mounted tree can use names relative to its own folder.
        layers = doc.get("layers")
        paths = [("/height", doc["height"]), ("/paint", doc.get("paint"))]
        if isinstance(layers, list):
            for i, layer in enumerate(layers):
                if isinstance(layer, dict):
                    paths.extend(
                        (f"/layers/{i}/{k}", layer.get(k)) for k in ("albedo", "normal", "orm", "mask", "relief")
                    )
        for at, raw in paths:
            if isinstance(raw, str) and not raw.startswith(("art/", "assets/", "#")):
                target = posixpath.join(posixpath.dirname(name), raw)
                graph.references.add(Reference(name, at, target, "terrain"))
                graph.uris[name, at] = raw


def references(inputs, moves):
    graph = Dependencies(inputs.project, inputs=inputs)
    ancillary(inputs, graph)
    changes = defaultdict(list)
    blocked = list(graph.issues)
    art = []
    for edge in sorted(graph.prefixes):
        prefix = re.split(r"[%{]", edge.target, 1)[0]
        if any(name.startswith(prefix) for name in moves):
            blocked.append({**edge.json(), "message": "Review a possible computed path."})
    for edge in sorted(graph.references):
        source, target = edge.source, edge.target
        key = (source, edge.at)
        if target not in moves and not (source in moves and key in graph.uris):
            continue
        before = graph.uris.get(key, target)
        next_source, after = moves.get(source, source), moves.get(target, target)
        if key in graph.uris:
            if target not in inputs.hashes:
                blocked.append({**edge.json(), "message": "Missing or non-canonical relative dependency."})
                continue
            old = posixpath.relpath(target, posixpath.dirname(source))
            new = posixpath.relpath(after, posixpath.dirname(next_source))
            if old == new:
                continue
            if edge.kind == "gltf":
                after = quote(new, safe="/-._~")
        elif not declared(edge):
            if edge.kind == "untyped" and source.startswith("art/") and target.lower().endswith(".glb"):
                art.append(edge)
                continue
            blocked.append({**edge.json(), "message": "Code or custom data requires manual review."})
            continue
        changes[source].append({"at": edge.at, "kind": edge.kind, "before": before, "after": after})
    if art:
        from .relocate_fbx import relocate

        relocate(inputs, moves, art, changes, blocked)
    return dict(changes), blocked


def rewrite(raw, name, edits):
    before = parse_object(raw, name)
    after = deepcopy(before)
    for edit in edits:
        parts = [k.replace("~1", "/").replace("~0", "~") for k in edit["at"].split("/")[1:]]
        parent = after
        try:
            for token in parts[:-1]:
                parent = parent[int(token) if isinstance(parent, list) else token]
            leaf = int(parts[-1]) if isinstance(parent, list) else parts[-1]
            if parent[leaf] != edit["before"]:
                raise conflict(name)
            parent[leaf] = edit["after"]
        except (IndexError, KeyError, ValueError, TypeError) as exc:
            raise conflict(name) from exc
    return patched(raw, before, after)


def write_candidate(source, name, stream, edits):
    """Read the archived source. Copy GLB binary and extension chunks verbatim."""
    with source.open("rb") as reader:
        if edits and name.lower().endswith(".glb"):
            magic, version, total, size, kind = struct.unpack("<4sIII4s", reader.read(20))
            if magic != b"glTF" or version != 2 or kind != b"JSON" or total != source.stat().st_size:
                raise conflict(name)
            doc = rewrite(reader.read(size), name, edits).rstrip(b" ")
            doc += b" " * (-len(doc) % 4)
            stream.write(struct.pack("<4sIII4s", magic, version, total + len(doc) - size, len(doc), kind))
            stream.write(doc)
        elif edits:
            stream.write(rewrite(reader.read(), name, edits))
            return
        shutil.copyfileobj(reader, stream)
