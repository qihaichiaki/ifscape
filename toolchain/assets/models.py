"""Check glTF dependency paths and structural limits before invoking a renderer."""

from __future__ import annotations

import base64
import binascii
import os
from pathlib import Path
import struct
from urllib.parse import unquote

from toolchain.projects.project import Problem, parse_object, read_object
from toolchain.workspace.workspace import guard
from .materials import problems
from . import root_motion


def _metadata(file: Path) -> tuple[dict, int | None]:
    if file.suffix.lower() == ".gltf":
        return read_object(file), None
    with file.open("rb") as stream:
        header = stream.read(20)
        if len(header) < 20:
            raise Problem("invalid_glb", "missing GLB header")
        magic, version, size, length, kind = struct.unpack("<4sIII4s", header)
        if ((magic, version, size) != (b"glTF", 2, file.stat().st_size) or kind != b"JSON"
                or length % 4 or length > size - 20):
            raise Problem("invalid_glb", "invalid GLB 2.0 header, total size or JSON chunk")
        data = parse_object(stream.read(length), str(file))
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


def _resource_length(file: Path, assets: Path, uri: str) -> int:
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
    relative = unquote(uri, errors="strict")
    if relative.startswith("/") or any(c in relative for c in "\\:\0"):
        raise ValueError("expected a project-local relative path")
    # Resolve only after checking lexical containment and rejecting redirects.
    ref = Path(os.path.abspath(file.parent / relative))
    if not ref.is_relative_to(assets):
        raise ValueError("dependency outside the asset directory")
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


def check_model(file: Path, assets: Path, issue):
    data, binary = _metadata(file)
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
        extras = item.get("extras")
        if isinstance(extras, dict) and "ifscape" in extras:
            for key, message in problems(extras["ifscape"], embedded=True):
                issue(path + "/extras/ifscape/" + key, message)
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
            length = _resource_length(file, assets, item["uri"]) if "uri" in item else (binary if i == 0 else None)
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
                if not _resource_length(file, assets, item["uri"]):
                    issue(path, "empty image data")
            except ValueError as exc:
                issue(path + "/uri", str(exc))
        elif type(item.get("bufferView")) is not int or item["bufferView"] not in views:
            issue(path, "expected an image URI or valid buffer view")

    for _, path, skin in objects("skins"):
        if not isinstance(skin.get("joints"), list) or not 1 <= len(skin["joints"]) <= 256:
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
