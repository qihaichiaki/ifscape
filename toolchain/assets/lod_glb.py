"""Repack changed GLB geometry without re-exporting the skeleton, clips or images."""

from __future__ import annotations

from collections import Counter
import json
import struct

import numpy as np

from .preflight_data import objects, require

TYPES = {5120: "i1", 5121: "u1", 5122: "<i2", 5123: "<u2", 5125: "<u4", 5126: "<f4"}
VECTOR = ("SCALAR", "VEC2", "VEC3", "VEC4")


def raw(rows):
    """Read quantized/interleaved values in their original storage type."""
    kind = np.dtype(TYPES[rows.component])
    shape = (rows.count, rows.unpacker.size // kind.itemsize)
    if rows.data is None:
        values = np.zeros(shape, dtype=kind)
    else:
        values = np.ndarray(shape, kind, rows.data, rows.offset, (rows.stride, kind.itemsize))
    if rows.indices is not None:
        values = values.copy()
        values[rows.indices] = raw(rows.replacements)
    return values


def geometry(streams, primitive, path):
    attrs = primitive["attributes"]
    count = streams.rows(attrs["POSITION"], path + "/attributes/POSITION", "VEC3").count
    require(primitive.get("mode", 4) == 4, path + "/mode", "Expected triangles")
    extensions = primitive.get("extensions", {})
    require(
        isinstance(extensions, dict) and "KHR_draco_mesh_compression" not in extensions, path, "Export without Draco"
    )
    attributes = {}
    deltas = []
    fields = []
    for i, group in enumerate([attrs, *objects(primitive, "targets", path)]):
        prefix = path + ("/attributes/" if not i else f"/targets/{i - 1}/")
        for name, index in group.items():
            rows = streams.rows(index, prefix + name, VECTOR, TYPES, sparse=True)
            require(rows.count == count, prefix + name, "Attribute count differs from POSITION")
            values = raw(rows)
            fields.append((group, name, values))
            if not i:
                if name in ("JOINTS_0", "WEIGHTS_0"):
                    require(rows.shape == "VEC4", prefix + name, "Expected four influences")
                attributes[name] = np.maximum(-1.0, values / rows.divisor) if rows.divisor else values
            elif name == "POSITION":
                require(rows.shape == "VEC3", prefix + name, "Expected a 3D morph delta")
                deltas.append(values)
    indices = None
    if "indices" in primitive:
        rows = streams.rows(primitive["indices"], path + "/indices", "SCALAR", (5121, 5123, 5125))
        indices = raw(rows)
        require(not rows.divisor and indices.max() < count, path + "/indices", "Invalid vertex index")
    faces = np.arange(count, dtype=np.int64) if indices is None else indices.astype(np.int64)
    require(faces.size > 0 and faces.size % 3 == 0, path, "Expected complete triangles")
    return attributes, deltas, faces.reshape(-1, 3), fields, indices


def _references(doc):
    uses = Counter()
    for mesh in doc["meshes"]:
        for primitive in mesh["primitives"]:
            uses.update(primitive["attributes"].values())
            for target in primitive.get("targets", []):
                uses.update(target.values())
            if "indices" in primitive:
                uses[primitive["indices"]] += 1
    for skin in doc.get("skins", []):
        if "inverseBindMatrices" in skin:
            uses[skin["inverseBindMatrices"]] += 1
    for clip in doc.get("animations", []):
        for sampler in clip.get("samplers", []):
            for key in ("input", "output"):
                if type(sampler.get(key)) is int:
                    uses[sampler[key]] += 1
    return uses


def _views(value):
    if isinstance(value, dict):
        if type(value.get("bufferView")) is int:
            yield value["bufferView"]
        for item in value.values():
            yield from _views(item)
    elif isinstance(value, list):
        for item in value:
            yield from _views(item)


def _elements(values, index):
    width = values.shape[1] * values.itemsize
    target = 34963 if index else 34962
    meta = dict(buffer=0, target=target)
    if not index and width % 4:
        stride = (width + 3) & ~3
        block = np.zeros((len(values), stride), dtype=np.uint8)
        block[:, :width] = np.ascontiguousarray(values).view(np.uint8)
        values = block
        meta["byteStride"] = stride
    return meta, values.tobytes()


def _rewrite(doc, edits):
    uses = _references(doc)
    accessors = doc["accessors"]
    retired = set()
    packed = []
    for ref, key, values in edits:
        old = ref[key]
        previous = accessors[old]
        current = dict(previous, count=len(values))
        prior = current.pop("bufferView", None)
        current.pop("byteOffset", None)
        current.pop("sparse", None)
        for name, fn in (("min", np.min), ("max", np.max)):
            if name in previous or key == "POSITION":
                current[name] = fn(values, axis=0).tolist()
        uses[old] -= 1
        if uses[old] == 0:
            # An unchanged primitive or a clip may still share this accessor.
            retired.update(_views(previous))
            accessors[old] = current
        else:
            ref[key] = len(accessors)
            accessors.append(current)
        packed.append((current, prior, key == "indices", values))
    # Split interleaved attributes. Reclaim a view only after the last user
    # has moved. Image and animation view indices remain stable.
    views = doc["bufferViews"]
    free = retired.difference(_views(doc))
    blocks = {}
    for current, prior, index, values in packed:
        view, data = _elements(values, index)
        if prior in free:
            slot = prior
            free.remove(slot)
            for key in ("name", "extras"):
                if key in views[slot]:
                    view[key] = views[slot][key]
            views[slot] = view
        else:
            slot = len(views)
            views.append(view)
        current["bufferView"] = slot
        view["byteLength"] = len(data)
        blocks[slot] = data
    return blocks


def write(streams, edits, staged):
    if not edits:
        staged.write_bytes(streams.data)
        return
    doc = streams.doc
    blocks = _rewrite(doc, edits)
    binary = bytearray()
    for i, view in enumerate(streams.views):
        binary.extend(b"\0" * (-len(binary) % 4))
        block = blocks.get(i)
        if block is None:
            start, size, _ = streams.view(i, "/bufferViews")
            block = memoryview(streams.data)[start : start + size]
        view["byteOffset"] = len(binary)
        binary.extend(block)
    doc["buffers"][0]["byteLength"] = len(binary)
    binary.extend(b"\0" * (-len(binary) % 4))
    metadata = json.dumps(doc, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf8")
    metadata += b" " * (-len(metadata) % 4)
    total = 28 + len(metadata) + len(binary)
    require(total < 2**32, "/buffers", "Generated GLB is too large")
    with staged.open("xb") as stream:
        stream.write(struct.pack("<4sIII4s", b"glTF", 2, total, len(metadata), b"JSON"))
        stream.write(metadata)
        stream.write(struct.pack("<I4s", len(binary), b"BIN\0"))
        stream.write(binary)
