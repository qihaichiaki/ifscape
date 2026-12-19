"""Bounded, read-only views of dense accessors in a self-contained GLB."""

from __future__ import annotations

from dataclasses import dataclass
import math
import struct

from toolchain.projects.project import Problem


def require(ok, path, message):
    if not ok:
        raise Problem("invalid_model", message, path=path)


def ref(items, index, path):
    require(type(index) is int and 0 <= index < len(items), path, f"Invalid reference {index!r}")
    return items[index]


def objects(data, key, prefix=""):
    items = data.get(key, [])
    require(isinstance(items, list) and all(isinstance(item, dict) for item in items),
            f"{prefix}/{key}", "Expected an array of objects")
    return items


@dataclass(frozen=True)
class Rows:
    data: object
    offset: int
    stride: int
    unpacker: struct.Struct
    count: int
    component: int
    shape: str
    divisor: int

    def __getitem__(self, index):
        if index < 0 or index >= self.count:
            raise IndexError(index)
        value = self.unpacker.unpack_from(self.data, self.offset + index * self.stride)
        if not self.divisor:
            return value
        return tuple(max(-1., v / self.divisor) for v in value)

    def check_finite(self, path):
        if self.component == 5126 and any(not math.isfinite(x) for row in self for x in row):
            require(False, path, "Non-finite accessor data")


def _binary_offset(data):
    # models._metadata checked the header, all chunk bounds and uniqueness.
    offset = 12
    while offset + 8 <= len(data):
        size, kind = struct.unpack_from("<I4s", data, offset)
        if kind == b"BIN\0":
            return offset + 8
        offset += size + 8
    raise Problem("invalid_glb", "A self-contained GLB needs a binary chunk.")


class Streams:
    def __init__(self, doc, data):
        self.doc = doc
        self.data = data
        self.start = _binary_offset(data)
        self.accessors = objects(doc, "accessors")
        self.views = objects(doc, "bufferViews")
        self.cache = {}

    def view(self, index, path):
        v = ref(self.views, index, path)
        start = self.start + v.get("byteOffset", 0)
        return start, v["byteLength"], v.get("byteStride")

    def rows(self, index, path, shapes, types=(5126,)):
        item = ref(self.accessors, index, path)
        if index not in self.cache:
            rows = self._rows(item, f"/accessors/{index}")
            rows.check_finite(path)
            self.cache[index] = rows
        result = self.cache[index]
        if isinstance(shapes, str):
            shapes = (shapes,)
        require(result.shape in shapes and result.component in types, path,
                f"Expected {shapes} with componentType {types}, got {result.shape}/{result.component}")
        return result

    def _rows(self, item, path):
        require("sparse" not in item, path, "Preflight needs dense accessors. Export without sparse data.")
        begin, size, stride = self.view(item.get("bufferView"), path + "/bufferView")
        kind = item.get("componentType")
        shape = item.get("type")
        fields = {5120: "b", 5121: "B", 5122: "h", 5123: "H", 5125: "I", 5126: "f"}
        widths = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}
        require(type(kind) is int and kind in fields and isinstance(shape, str) and shape in widths,
                path, "Unsupported accessor type")
        unit = struct.calcsize("<" + fields[kind])
        unpacker = struct.Struct("<" + str(widths[shape]) + fields[kind])
        offset, count = item.get("byteOffset", 0), item["count"]
        require(type(offset) is int and offset >= 0 and offset % unit == 0 and begin % unit == 0,
                path + "/byteOffset", "Invalid accessor alignment")
        if stride is None:
            stride = unpacker.size
        else:
            require(type(stride) is int and unpacker.size <= stride <= 252 and stride % 4 == 0,
                    path, "Invalid buffer view stride")
        require(offset + (count - 1) * stride + unpacker.size <= size, path, "Accessor outside its buffer view")
        normalized = item.get("normalized", False)
        divisors = {5120: 127, 5121: 255, 5122: 32767, 5123: 65535}
        require(type(normalized) is bool and (not normalized or kind in divisors),
                path + "/normalized", "Invalid normalization")
        return Rows(self.data, begin + offset, stride, unpacker, count, kind, shape,
                    divisors[kind] if normalized else 0)
