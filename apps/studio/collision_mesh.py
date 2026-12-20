"""Bounded, read-only triangle pages for mesh collider authoring.

Faces retain source order, including degenerate triangles. The physics
backend welds and filters separately. Only sampled vertices are decoded.
"""

import base64
from bisect import bisect_left
import math
import posixpath
import struct
from urllib.parse import unquote

from toolchain.assets.model_nodes import Layout
from toolchain.assets.preflight_data import Rows, objects, ref
from toolchain.build.identity import digest
from toolchain.projects.project import Problem, parse_object
from toolchain.workspace.workspace import guard
from .bounds import local
from .document import require
from .transforms import UNITS, cross, dot, matrix, mul

MAX_FACES = 262144
MAX_BYTES = 96 * 1024**2
MAX_JSON = 16 * 1024**2
FORMATS = {5120: "b", 5121: "B", 5122: "h", 5123: "H", 5125: "I", 5126: "f"}
DIVISORS = {5120: 127, 5121: 255, 5122: 32767, 5123: 65535}
INDICES = (5121, 5123, 5125)


def check(ok, message):
    require(ok, message, "invalid_collision_mesh")


def integer(n, low=0):
    check(type(n) is int and n >= low, "网格索引、计数或字节范围无效。")
    return n


def metadata(raw, model):
    if model.lower().endswith(".gltf"):
        require(len(raw) <= MAX_JSON, "glTF 头超过 16 MiB。请使用低模代理。", "mesh_preview_limit")
        return parse_object(raw, model), None
    magic, version, length, size, kind = struct.unpack_from("<4sIII4s", raw)
    check((magic, version, length, kind) == (b"glTF", 2, len(raw), b"JSON"), "无效的 GLB 头。")
    require(size <= MAX_JSON, "GLB 头超过 16 MiB。请使用低模代理。", "mesh_preview_limit")
    end = 20 + size
    check(end <= length, "GLB 的 JSON 不完整。")
    doc = parse_object(raw[20:end], model)
    binary = None
    while end < length:
        size, kind = struct.unpack_from("<I4s", raw, end)
        end += 8 + size
        check(end <= length, "GLB 的数据块不完整。")
        if kind == b"BIN\0":
            check(binary is None, "GLB 有多个二进制数据块。")
            binary = memoryview(raw)[end - size : end]
    return doc, binary


def mounted_bytes(session, name, limit):
    mounted = session.versions["resources"]
    require(name.startswith("assets/") and name in mounted, "请使用已载入的模型及其缓冲文件。", "missing_resource")
    path = guard(session.project.path / name)
    require(path.is_file() and path.resolve() == path, "模型文件已移动或改为链接。", "source_conflict")
    require(
        path.stat().st_size <= limit,
        "网格预览最多读取 96 MiB，JSON 最多 16 MiB。请使用低模代理。",
        "mesh_preview_limit",
    )
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    require(
        len(data) <= limit and digest(data) == mounted[name],
        "模型或缓冲文件已在外部修改，请检查资源更新。",
        "source_conflict",
    )
    return data


class Source:
    def __init__(self, session, model):
        self.session = session
        self.model = model
        self.remaining = MAX_BYTES
        self.files = {}
        self.doc, self.binary = metadata(self.read(model), model)
        self.views = objects(self.doc, "bufferViews")
        self.buffers = objects(self.doc, "buffers")
        self.accessors = objects(self.doc, "accessors")
        self.loaded = {}
        self.cache = {}

    def read(self, name):
        limit = min(self.remaining, MAX_JSON) if name.lower().endswith(".gltf") else self.remaining
        data = mounted_bytes(self.session, name, limit)
        self.files[name] = self.session.versions["resources"][name]
        self.remaining -= len(data)
        return data

    def buffer(self, index):
        b = ref(self.buffers, index, "buffers")
        if index in self.loaded:
            return self.loaded[index]
        size = integer(b["byteLength"], 1)
        uri = b.get("uri")
        if uri is None:
            check(index == 0 and self.binary is not None, "缺少模型缓冲文件。")
            data = self.binary
        elif uri.startswith("data:"):
            descriptor, _, payload = uri.partition(",")
            check(descriptor.endswith(";base64"), "内嵌缓冲区需要 base64。")
            data = base64.b64decode(payload, validate=True)
        else:
            relative = unquote(uri, errors="strict")
            check(
                relative and not relative.startswith("/") and not any(c in relative for c in "\\:\0"),
                "模型缓冲路径无效。",
            )
            name = posixpath.normpath(posixpath.join(posixpath.dirname(self.model), relative))
            data = self.read(name)
        check(len(data) >= size, "网格缓冲区不完整。")
        self.loaded[index] = memoryview(data)[:size]
        return self.loaded[index]

    def rows(self, entry, count, kind, width, divisor=0):
        view = ref(self.views, entry["bufferView"], "bufferViews")
        check("EXT_meshopt_compression" not in view.get("extensions", {}), "请先解压碰撞网格。")
        data = self.buffer(view["buffer"])
        start = integer(view.get("byteOffset", 0))
        length = integer(view["byteLength"], 1)
        offset = integer(entry.get("byteOffset", 0))
        unpack = struct.Struct(f"<{width}{FORMATS[kind]}")
        stride = integer(view.get("byteStride", unpack.size), unpack.size)
        check(
            start + length <= len(data) and offset + (count - 1) * stride + unpack.size <= length,
            "顶点数据超出缓冲区。",
        )
        return Rows(data, start + offset, stride, unpack, count, kind, "VEC3" if width == 3 else "SCALAR", divisor)

    def accessor(self, index, point):
        a = ref(self.accessors, index, "accessors")
        key = (index, point)
        if key in self.cache:
            return self.cache[key]
        kind = integer(a["componentType"])
        count = integer(a["count"], 1)
        check(a["type"] == ("VEC3" if point else "SCALAR"), "顶点或索引格式不正确。")
        check(kind in (FORMATS if point else INDICES), "顶点或索引类型不支持。")
        divisor = DIVISORS.get(kind, 0) if a.get("normalized") else 0
        rows = self.rows(a, count, kind, 3 if point else 1, divisor) if "bufferView" in a else None
        sparse = a.get("sparse")
        if sparse:
            check(point, "网格碰撞不支持稀疏的面索引。")
            n = integer(sparse["count"], 1)
            indices = sparse["indices"]
            check(n <= count and indices["componentType"] in INDICES, "稀疏顶点索引无效。")
            keys = self.rows(indices, n, indices["componentType"], 1)
            values = self.rows(sparse["values"], n, kind, 3, divisor)
        else:
            check(rows is not None, "缺少顶点或索引。")

        def fetch(i):
            check(0 <= i < count, "碰撞网格引用了不存在的顶点。")
            if sparse:
                at = bisect_left(keys, (i,), hi=n)
                if at < n and keys[at][0] == i:
                    return values[at]
            return rows[i] if rows else (0, 0, 0)

        self.cache[key] = fetch
        return fetch

    def parts(self, rules=None):
        nodes = objects(self.doc, "nodes")
        require(len(nodes) <= 65536, "网格预览最多支持 65536 个节点。请使用低模代理。", "mesh_preview_limit")
        scenes = objects(self.doc, "scenes")
        meshes = objects(self.doc, "meshes")
        if scenes:
            roots = ref(scenes, self.doc.get("scene", 0), "scene").get("nodes", [])
        else:
            children = {i for node in nodes for i in node.get("children", [])}
            roots = [i for i in range(len(nodes)) if i not in children]
        stack = [(i, [0, 0, 0], UNITS) for i in roots]
        posed = {}
        while stack:
            i, origin, axes = stack.pop()
            node = ref(nodes, i, "nodes")
            check(i not in posed, "模型节点层级重复。")
            point, basis = local(node)
            origin = [u + v for u, v in zip(origin, mul(axes, point))]
            axes = matrix(axes, basis)
            posed[i] = origin, axes
            stack.extend((child, origin, axes) for child in node.get("children", []))
        # Match the engine's selected-scene filter and source node order.
        total = vertices = sections = 0
        for i in sorted(Layout(self.doc).select(rules) if rules else posed):
            node = nodes[i]
            if "mesh" not in node:
                continue
            check(
                "skin" not in node and "EXT_mesh_gpu_instancing" not in node.get("extensions", {}),
                "蒙皮或实例模型需要单独提供静态碰撞代理。",
            )
            mesh = ref(meshes, node["mesh"], "meshes")
            for j, part in enumerate(objects(mesh, "primitives")):
                sections += 1
                require(sections <= 65536, "网格预览最多支持 65536 个图元。请使用低模代理。", "mesh_preview_limit")
                check(
                    part.get("mode", 4) == 4
                    and not part.get("targets")
                    and "KHR_draco_mesh_compression" not in part.get("extensions", {}),
                    "碰撞体需要未压缩、无形变目标的三角形列表。",
                )
                pos = ref(self.accessors, part["attributes"]["POSITION"], "POSITION")
                count = integer(pos["count"], 1)
                vertices += count
                if "indices" in part:
                    indices = ref(self.accessors, part["indices"], "indices")
                    check("sparse" not in indices, "网格碰撞不支持稀疏的面索引。")
                    count = integer(indices["count"], 1)
                total += count // 3
                check(
                    count % 3 == 0 and total <= MAX_FACES and vertices <= MAX_FACES * 3,
                    "网格必须由 1 到 262144 个三角形构成，顶点数最多 786432。",
                )
                yield total, count // 3, i, j, posed[i], part

    def page(self, offset, limit, sample):
        materials = objects(self.doc, "materials")
        parts = list(self.parts())
        check(parts, "默认场景中没有可用的静态三角形。")
        total = parts[-1][0]
        count = min(limit, max(0, total - offset))
        rows, current = [], 0
        for k in range(count):
            face = (total - 1) * k // max(1, count - 1) if sample else offset + k
            while face >= parts[current][0]:
                current += 1
            end, length, i, j, (origin, axes), part = parts[current]
            positions = self.accessor(part["attributes"]["POSITION"], True)
            indices = self.accessor(part["indices"], False) if "indices" in part else None
            first = 3 * (face - end + length)
            points = []
            for n in range(first, first + 3):
                p = positions(indices(n)[0] if indices else n)
                point = [a + b for a, b in zip(origin, mul(axes, p))]
                check(all(math.isfinite(v) and abs(v) <= 100000 for v in point), "网格顶点超出范围。")
                points.append(point)
            if dot(axes[0], cross(axes[1], axes[2])) < 0:
                points[1], points[2] = points[2], points[1]
            material = ref(materials, part["material"], "material") if "material" in part else {}
            rows.append(
                {"face": face, "node": i, "primitive": j, "material": material.get("name", "")[:128], "points": points}
            )
        return {"total": total, "offset": offset, "sampled": sample and count < total, "triangles": rows}


def read_mesh(model, operation):
    try:
        return operation()
    except (
        KeyError,
        TypeError,
        ValueError,
        IndexError,
        AttributeError,
        OverflowError,
        RecursionError,
        struct.error,
    ) as e:
        raise Problem("invalid_collision_mesh", "无法读取碰撞网格，请检查模型格式。", model=model) from e
    except OSError as e:
        raise Problem("source_conflict", "无法访问已载入的模型，请检查资源更新。", model=model) from e


def inspect_mesh(session, args):
    require(args.keys() <= {"model", "stamp", "offset", "limit", "sample"}, "请检查网格取样字段。")
    require(args.get("stamp", session.stamp) == session.stamp, "工程资源已更新。", "source_conflict")
    model = args.get("model")
    require(isinstance(model, str) and model.lower().endswith((".glb", ".gltf")), "请选择一个 GLB 或 glTF 文件。")
    offset, limit, sample = args.get("offset", 0), args.get("limit", 256), args.get("sample", False)
    require(
        type(offset) is int and offset >= 0 and type(limit) is int and 1 <= limit <= 512,
        "需要非负起点，每页最多 512 个三角形。",
    )
    require(type(sample) is bool and (not sample or not offset), "均匀取样时请省略 offset。")
    result = read_mesh(model, lambda: Source(session, model).page(offset, limit, sample))
    return {"revision": session.revision, "stamp": session.stamp, "model": model, **result}
