"""Check glTF dependency paths and structural limits before invoking a renderer."""

from __future__ import annotations

import base64
import binascii
from collections import OrderedDict
import hashlib
import os
from pathlib import Path
import struct
from threading import Lock
from urllib.parse import unquote

from toolchain.projects.project import Problem, parse_object, read_object
from toolchain.workspace.workspace import guard
from .materials import extension_problems, problems
from . import root_motion


def _metadata(file: Path) -> tuple[dict, int | None]:
    if file.suffix.lower() == ".gltf":
        return read_object(file), None
    raw, binary = _chunks(file)
    return parse_object(raw, str(file)), binary


def _chunks(file):
    with file.open("rb") as stream:
        header = stream.read(20)
        if len(header) < 20:
            raise Problem("invalid_glb", "missing GLB header")
        magic, version, size, length, kind = struct.unpack("<4sIII4s", header)
        if ((magic, version, size) != (b"glTF", 2, file.stat().st_size) or kind != b"JSON"
                or length % 4 or length > size - 20):
            raise Problem("invalid_glb", "invalid GLB 2.0 header, total size or JSON chunk")
        data = stream.read(length)
        if len(data) != length:
            raise Problem("invalid_glb", "truncated GLB JSON chunk")
        binary = None
        while stream.tell() < size:
            chunk = stream.read(8)
            if len(chunk) < 8:
                raise Problem("invalid_glb", "truncated GLB chunk header")
            length, kind = struct.unpack("<I4s", chunk)
            if length % 4 or stream.tell() + length > size:
                raise Problem("invalid_glb", "invalid GLB chunk size")
            if kind == b"BIN\0":
                if binary is not None:
                    raise Problem("invalid_glb", "duplicate GLB binary chunk")
                binary = length
            stream.seek(length, 1)
    return data, binary


class DependencySizes:
    """Share successful metadata probes during one project validation."""

    def __init__(self):
        self._sizes = {}
        self._shared = {}

    def length(self, ref, assets, uri):
        # Path equality folds case on Windows. Every distinct spelling must
        # pass the case-sensitive check required by the packaged asset tree.
        key = ref.as_posix()
        if key in self._sizes:
            self._shared[key] = ref
        else:
            self._sizes[key] = _local_length(ref, assets, uri)
        return self._sizes[key]

    def changed(self, assets):
        # Recheck the full chain, including links and exclusions, after use.
        for key, ref in self._shared.items():
            try:
                if _local_length(ref, assets, ref.name) == self._sizes[key]:
                    continue
            except (ValueError, OSError):
                pass
            yield ref


def _resource_length(file: Path, assets: Path, uri: str, dependencies=None) -> int:
    if not isinstance(uri, str) or not uri:
        raise ValueError("expected a relative file or data URI")
    if uri.startswith("data:"):
        descriptor, separator, payload = uri.partition(",")
        if not separator or not descriptor.endswith(";base64"):
            raise ValueError("embedded resources require base64")
        try:
            return len(base64.b64decode(payload, validate=True))
        except binascii.Error as exc:
            raise ValueError("invalid embedded base64") from exc
    ref = local_model_path(file, assets, uri)
    if dependencies is not None:
        return dependencies.length(ref, assets, uri)
    return _local_length(ref, assets, uri)


def _local_length(ref, assets, uri):
    try:
        target = guard(ref).resolve()
    except (OSError, Problem) as exc:
        raise ValueError("inaccessible or redirected model dependency") from exc
    if not target.is_relative_to(assets) or not target.is_file():
        raise ValueError(f"missing or out-of-project dependency {uri!r}")
    # Windows can open a mismatched case that the Web package cannot resolve.
    if ref.as_posix() != target.as_posix():
        raise ValueError(f"non-canonical path or case mismatch {uri!r}")
    return target.stat().st_size


def local_model_path(file: Path, assets: Path, uri: str) -> Path:
    """Decode a glTF URI lexically. This function never opens a referenced path."""
    if not isinstance(uri, str) or not uri:
        raise ValueError("expected a relative file URI")
    relative = unquote(uri, errors="strict")
    if relative.startswith("/") or any(c in relative for c in "\\:\0"):
        raise ValueError("expected a project-local relative path")
    ref = Path(os.path.abspath(file.parent / relative))
    if not ref.is_relative_to(assets):
        raise ValueError("dependency outside the asset directory")
    return ref


_verified = OrderedDict()
_verified_lock = Lock()


def _check_embedded(file, assets, issue, dependencies):
    # The structural checks below consume JSON and the BIN length, never vertex
    # bytes. Recheck framing on every visit. Staging and the runtime still hash
    # and load complete files, even if only the mesh or texture pixels changed.
    raw, binary = _chunks(file)
    key = hashlib.sha256(raw).digest(), binary
    with _verified_lock:
        if key in _verified:
            _verified.move_to_end(key)
            return
    data = parse_object(raw, str(file))
    valid = True

    def report(path, message):
        nonlocal valid
        valid = False
        issue(path, message)

    _check_data(data, binary, file, assets, report, dependencies=dependencies)
    if not valid or any("uri" in item for name in ("buffers", "images") for item in data.get(name, [])):
        return
    # Keep only digests. No file names, decoded models or references to a
    # project survive, even in a Studio process that opens many unrelated games.
    with _verified_lock:
        _verified[key] = None
        if len(_verified) > 8192:
            _verified.popitem(last=False)


def check_model(
    file: Path,
    assets: Path,
    issue,
    *,
    collision=False,
    selections=None,
    placements=None,
    dependencies=None,
    motion_only=False,
    bindings=None,
):
    if (
        dependencies is not None
        and file.suffix.lower() == ".glb"
        and not (collision or selections or placements or motion_only or bindings)
    ):
        return _check_embedded(file, assets, issue, dependencies)
    data, binary = _metadata(file)
    _check_data(
        data,
        binary,
        file,
        assets,
        issue,
        collision=collision,
        selections=selections,
        placements=placements,
        dependencies=dependencies,
        motion_only=motion_only,
    )
    if bindings:
        bindings(data)


def _check_data(
    data,
    binary,
    file,
    assets,
    issue,
    *,
    collision=False,
    selections=None,
    placements=None,
    dependencies=None,
    motion_only=False,
):
    if not isinstance(data.get("asset"), dict) or data["asset"].get("version") != "2.0":
        issue("/asset/version", "expected glTF 2.0")

    def objects(key, source=data, prefix=""):
        array = source.get(key, [])
        if not isinstance(array, list):
            issue(f"{prefix}/{key}", "expected an array")
            return
        for i, item in enumerate(array):
            path = f"{prefix}/{key}/{i}"
            if not isinstance(item, dict):
                issue(path, "expected an object")
                continue
            yield i, path, item

    # Check element types even for arrays whose detailed decoding belongs to cgltf.
    for name in ("nodes", "textures"):
        if not isinstance(data.get(name, []), list):
            issue("/" + name, "expected an array")
        elif not all(isinstance(item, dict) for item in data.get(name, [])):
            issue("/" + name, "expected object elements")
    for _, path, item in objects("animations"):
        extras = item.get("extras")
        if isinstance(extras, dict) and root_motion.FIELD in extras:
            root_motion.check(extras[root_motion.FIELD], path + "/extras/" + root_motion.FIELD, issue)
    for _, path, item in objects("materials"):
        textures = data.get("textures")
        for sub, message in extension_problems(item, len(textures) if isinstance(textures, list) else 0):
            issue(path + sub, message)
        extras = item.get("extras")
        if isinstance(extras, dict) and "ifscape" in extras:
            for key, message in problems(extras["ifscape"], embedded=True):
                issue(path + "/extras/ifscape/" + key, message)
        if isinstance(extras, dict) and "ifscapeGround" in extras:
            _ground(data, item, extras["ifscapeGround"], path, issue)
    accessors = set()
    for i, path, item in objects("accessors"):
        accessors.add(i)
        if type(item.get("count")) is not int or item["count"] <= 0:
            issue(path + "/count", "expected a positive vertex or index count")
    buffers = {}
    for i, path, item in objects("buffers"):
        size = item.get("byteLength")
        if type(size) is not int or size < 1:
            issue(path + "/byteLength", "expected a positive byteLength")
            continue
        buffers[i] = size
        try:
            length = (
                _resource_length(file, assets, item["uri"], dependencies)
                if "uri" in item
                else (binary if i == 0 else None)
            )
            if length is None or length < size:
                issue(path, "buffer data missing or shorter than byteLength")
        except ValueError as exc:
            issue(path + "/uri", str(exc))

    views = set()
    for i, path, view in objects("bufferViews"):
        key, offset, size = view.get("buffer"), view.get("byteOffset", 0), view.get("byteLength")
        if (any(type(n) is not int for n in (key, offset, size)) or offset < 0 or size < 1
                or key not in buffers or offset + size > buffers[key]):
            issue(path, "buffer view is out of bounds")
        else:
            views.add(i)

    for _, path, item in objects("images"):
        if "uri" in item:
            try:
                if not _resource_length(file, assets, item["uri"], dependencies):
                    issue(path, "empty image data")
            except ValueError as exc:
                issue(path + "/uri", str(exc))
        elif type(item.get("bufferView")) is not int or item["bufferView"] not in views:
            issue(path, "expected an image URI or valid buffer view")

    library = motion_only and not data.get("meshes")
    for _, path, skin in objects("skins"):
        if not isinstance(skin.get("joints"), list) or not skin["joints"]:
            issue(path + "/joints", "expected a non-empty list of joints")
        elif not library and len(skin["joints"]) > 256:
            issue(path + "/joints", "expected 1..256 joints per skin")

    for _, path, mesh in objects("meshes"):
        if not mesh.get("primitives"):
            issue(path + "/primitives", "mesh has no primitives")
        for _, where, primitive in objects("primitives", mesh, path):
            if primitive.get("mode", 4) != 4:
                issue(where + "/mode", "only triangle primitives are supported")
            if not isinstance(primitive.get("attributes"), dict) or "POSITION" not in primitive["attributes"]:
                issue(where + "/attributes", "missing POSITION accessor")
            else:
                for attr, index in primitive["attributes"].items():
                    if type(index) is not int or index not in accessors:
                        issue(where + "/attributes/" + attr, "invalid accessor index")
            if "indices" in primitive:
                index = primitive["indices"]
                if type(index) is not int or index not in accessors:
                    issue(where + "/indices", "invalid index accessor")
            if isinstance(primitive.get("extensions"), dict) and "KHR_draco_mesh_compression" in primitive["extensions"]:
                issue(where + "/extensions", "export an uncompressed triangle mesh")
    if collision or selections or placements:
        from .model_nodes import Layout

        try:
            layout = Layout(data)
        except Problem as exc:
            issue("/nodes", str(exc))
            return
        if collision:
            _collision(data, issue, layout.active)
        for (items, collider), where in (selections or {}).items():
            try:
                selected = layout.select(dict(items))
            except Problem as exc:
                issue("/nodes", f"{where}: {exc}")
                continue
            if collider:
                _collision(data, lambda path, message: issue(path, f"{where}: {message}"), selected)
        for rules, where in (placements or {}).items():
            try:
                selected = layout.select(dict(rules))
            except Problem:
                continue  # invalid rules have already been diagnosed above
            _placements(data, lambda path, message: issue(path, f"{where}: {message}"), selected)


def _item(array, index):
    if isinstance(array, list) and type(index) is int and 0 <= index < len(array) and isinstance(array[index], dict):
        return array[index]
    return {}


def _ground(data, material, spec, path, issue):
    where = path + "/extras/ifscapeGround"
    if not isinstance(spec, dict):
        issue(where, "expected a terrain material object")
        return
    if "layers" in spec:
        labels = spec["layers"]
        if not (
            isinstance(labels, list)
            and isinstance(spec.get("tiles"), list)
            and len(labels) == len(spec["tiles"])
            and all(isinstance(name, str) and 1 <= len(name) <= 64 and "\0" not in name for name in labels)
            and len(set(labels)) == len(labels)
        ):
            issue(where + "/layers", "expected one unique name per ground layer")
    for field, counts, low, high in (
        ("tiles", (1, 2, 3, 4), 0.025, 10000),
        ("corner", (2,), -100000, 100000),
        ("span", (2,), 0.001, 100000),
        ("heightBlend", (1,), 0, 1),
    ):
        value = spec.get(field)
        values = [value] if field == "heightBlend" else value
        if not (
            isinstance(values, list)
            and len(values) in counts
            and all(type(x) in (int, float) and low <= x <= high for x in values)
        ):
            issue(where + "/" + field, "invalid terrain material parameter")
    for slot in ("baseColorTexture", "metallicRoughnessTexture", "normalTexture", "occlusionTexture"):
        parent = (
            material.get("pbrMetallicRoughness")
            if slot in ("baseColorTexture", "metallicRoughnessTexture")
            else material
        )
        desc = parent.get(slot) if isinstance(parent, dict) else None
        texture = _item(data.get("textures"), desc.get("index")) if isinstance(desc, dict) else {}
        image = _item(data.get("images"), texture.get("source"))
        if not image or desc.get("texCoord", 0) != 0:
            issue(path + "/" + slot, "ground material needs a texture on TEXCOORD_0")
        elif slot == "occlusionTexture" and "layers" in spec and "bufferView" not in image:
            issue(path + "/" + slot, "ground control map must be embedded for collision queries")


def _placements(data, issue, selected):
    for i in sorted(selected):
        node = _item(data.get("nodes"), i)
        if "mesh" not in node:
            continue
        if "skin" in node:
            issue(f"/nodes/{i}", "placements require a static mesh without skinning")
        mesh = node["mesh"]
        primitives = _item(data.get("meshes"), mesh).get("primitives")
        if not isinstance(primitives, list):
            continue
        for j, part in enumerate(primitives):
            if not isinstance(part, dict):
                continue
            path = f"/meshes/{mesh}/primitives/{j}"
            if part.get("targets"):
                issue(path, "placements cannot use morph targets")
            if _item(data.get("materials"), part.get("material")).get("alphaMode") == "BLEND":
                issue(path, "use OPAQUE or MASK materials for placements")


def _collision(data, issue, selected):
    """Check the same active scene and triangle budget as the CPU collision loader."""

    nodes, meshes = data.get("nodes", []), data.get("meshes", [])
    if not isinstance(nodes, list):
        return
    vertices = triangles = 0
    accessors = data.get("accessors")
    for i in sorted(selected):
        node = _item(nodes, i)
        if "mesh" not in node:
            continue
        extensions = node.get("extensions")
        if "skin" in node or isinstance(extensions, dict) and "EXT_mesh_gpu_instancing" in extensions:
            issue(f"/nodes/{i}", "use a static collider proxy without skin or GPU instancing")
        index = node["mesh"]
        primitives = _item(meshes, index).get("primitives")
        if not isinstance(primitives, list):
            issue(f"/nodes/{i}/mesh", "missing collision mesh")
            continue
        for j, part in enumerate(primitives):
            if not isinstance(part, dict) or not isinstance(part.get("attributes"), dict):
                continue
            path = f"/meshes/{index}/primitives/{j}"
            if part.get("targets"):
                issue(path + "/targets", "use a static collider proxy without morph targets")
            positions = _item(accessors, part["attributes"].get("POSITION"))
            indices = _item(accessors, part["indices"]) if "indices" in part else positions
            if positions.get("type") != "VEC3":
                issue(path + "/attributes/POSITION", "expected VEC3 for mesh collider")
            if type(positions.get("count")) is int:
                vertices += positions["count"]
            count = indices.get("count")
            if type(count) is not int or count < 3 or count % 3 or ("indices" in part and "sparse" in indices):
                issue(path, "expected complete triangles and non-sparse indices")
                continue
            triangles += count // 3
            if triangles > 262144 or vertices > 786432:
                issue(path, "mesh collider exceeds 262144 triangles or 786432 vertices, use a simpler proxy")
                return
    if not triangles:
        issue("/nodes", "default scene has no collision triangles")
