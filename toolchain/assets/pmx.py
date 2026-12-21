"""Read a PMX character without loading any of its referenced files.

Keeps PMX coordinates, indices and material ranges intact. A game decides which
surfaces and expressions are exported. Do not derive asset paths from names.
"""

from dataclasses import dataclass
from math import isfinite
from pathlib import Path
from struct import Struct

import numpy as np


@dataclass
class Material:
    name: str
    english: str
    diffuse: tuple
    specular: tuple
    power: float
    ambient: tuple
    flags: int
    edge: tuple
    edge_scale: float
    texture: int
    sphere: int
    sphere_mode: int
    shared_toon: bool
    toon: int
    comment: str
    start: int
    count: int


@dataclass
class Bone:
    name: str
    english: str
    position: tuple
    parent: int
    layer: int
    flags: int
    tip: int | tuple
    inherit: int = -1
    factor: float = 0
    axis: tuple = ()
    basis: tuple = ()
    external: int = -1
    ik: tuple = ()


@dataclass
class Morph:
    name: str
    english: str
    panel: int
    kind: int
    offsets: np.ndarray


@dataclass
class Rigid:
    name: str
    english: str
    bone: int
    group: int
    collision_mask: int
    shape: int
    size: tuple
    position: tuple
    rotation: tuple
    mass: float
    move_damping: float
    spin_damping: float
    restitution: float
    friction: float
    mode: int

    def collides_with(self, other: "Rigid") -> bool:
        """PMX stores the two Bullet allow masks, despite the editor's exclusion checkboxes."""
        if not (0 <= self.group < 16 and 0 <= other.group < 16):
            raise ValueError("Expected PMX collision groups 0..15")
        return bool(self.collision_mask & (1 << other.group) and other.collision_mask & (1 << self.group))


@dataclass
class Joint:
    name: str
    english: str
    kind: int
    a: int
    b: int
    position: tuple
    rotation: tuple
    min_translation: tuple
    max_translation: tuple
    min_rotation: tuple
    max_rotation: tuple
    translation_spring: tuple
    rotation_spring: tuple

    def free_axes(self):
        """Free linear XYZ, then angular XYZ. Equal endpoints are locked."""
        return tuple(a > b for a, b in zip((*self.min_translation, *self.min_rotation),
                                           (*self.max_translation, *self.max_rotation)))


@dataclass
class Panel:
    """Selected rectangular bone grid with one joint index per aligned edge."""
    chains: list[list[int]]
    longitudinal: list[list[int]]
    transverse: list[list[int]]
    closed: bool

    def spring_chains(self):
        return [[f"#{node}" for node in column] for column in self.chains]


@dataclass
class Model:
    version: float
    name: str
    english: str
    comment: str
    english_comment: str
    positions: np.ndarray
    normals: np.ndarray
    uv: np.ndarray
    extra_uv: np.ndarray
    deform: np.ndarray
    bones: np.ndarray
    weights: np.ndarray
    edge: np.ndarray
    triangles: np.ndarray
    textures: list[str]
    materials: list[Material]
    skeleton: list[Bone]
    morphs: list[Morph]
    rigid_bodies: list[Rigid]
    joints: list[Joint]

    def panel(self, roots, ends) -> Panel:
        """Trace ordered tip-to-root selections, retaining the PMX joint graph.

        Authored rows can share a parent with ornaments and other garments.
        The explicit endpoints disambiguate these branches. Do not infer a
        seam between open edges or silently skip absent or parallel joints.
        """
        roots, ends = list(roots), list(ends)
        if len(roots) < 2 or len(roots) != len(ends):
            raise ValueError("Expected corresponding PMX panel roots and ends")
        used, chains = set(), []
        for start, node in zip(roots, ends):
            column = []
            while True:
                if not 0 <= node < len(self.skeleton) or node in used:
                    raise ValueError("Invalid, overlapping or disconnected PMX panel chain")
                used.add(node)
                column.append(node)
                if node == start:
                    break
                node = self.skeleton[node].parent
            if len(column) < 2 or (chains and len(column) != len(chains[0])):
                raise ValueError("PMX panel chains need equal nonzero segment counts")
            chains.append(list(reversed(column)))
        edges = {}
        for k, joint in enumerate(self.joints):
            if joint.kind or not all(0 <= i < len(self.rigid_bodies) for i in (joint.a, joint.b)):
                continue
            a, b = (self.rigid_bodies[i].bone for i in (joint.a, joint.b))
            if a != b and (a in used or b in used):
                edges.setdefault(tuple(sorted((a, b))), []).append(k)

        def edge(a, b):
            indices = edges.get(tuple(sorted((a, b))), [])
            if len(indices) != 1:
                raise ValueError(f"Expected one PMX panel joint between bones {a} and {b}, got {len(indices)}")
            return indices[0]

        down = [[edge(self.skeleton[node].parent, node) for node in column[:-1]] for column in chains]
        rows = list(zip(*(c[:-1] for c in chains)))
        closed = len(chains) > 2 and any(tuple(sorted((r[0], r[-1]))) in edges for r in rows)
        across = [[edge(row[i-1], row[i]) for i in range(0 if closed else 1, len(row))] for row in rows]
        return Panel(chains, down, across, closed)


class _Reader:
    def __init__(self, data):
        self.data = data
        self.cursor = 0
        self.formats = {}

    def take(self, size):
        start = self.cursor
        if size < 0 or size > len(self.data) - start:
            raise ValueError(f"Truncated PMX at byte {start}")
        self.cursor += size
        return start

    def fields(self, fmt):
        if fmt not in self.formats:
            self.formats[fmt] = Struct("<" + fmt)
        schema = self.formats[fmt]
        values = schema.unpack_from(self.data, self.take(schema.size))
        if "f" in fmt and any(not isfinite(v) for v in values if isinstance(v, float)):
            raise ValueError(f"Non-finite PMX value in block ending at byte {self.cursor}")
        return values

    def scalar(self, fmt="B"):
        return self.fields(fmt)[0]

    def count(self, minimum=1):
        n = self.scalar("i")
        if n < 0 or n * minimum > len(self.data) - self.cursor:
            raise ValueError(f"Invalid PMX section length {n} at byte {self.cursor - 4}")
        return n

    def string(self):
        size = self.count()
        first = self.take(size)
        return self.data[first:first + size].decode(self.encoding).rstrip("\0")

    def array(self, dtype, n):
        start = self.take(np.dtype(dtype).itemsize * n)
        return np.frombuffer(self.data, dtype=dtype, count=n, offset=start)

    def read(self):
        magic, version, size = self.fields("4sfB")
        if magic != b"PMX " or round(version, 5) not in (2.0, 2.1) or size < 8:
            raise ValueError("Expected a PMX 2.0 or 2.1 model")
        encoding, uv_count, *indices = self.fields(f"{size}B")
        widths = indices[:6]
        if encoding > 1 or uv_count > 4 or any(i not in (1, 2, 4) for i in widths):
            raise ValueError("Unsupported PMX encoding, UV count or index width")
        self.encoding = "utf-16-le" if encoding == 0 else "utf-8"
        v, t, m, b, f, r = [{1: "b", 2: "h", 4: "i"}[i] for i in widths]
        v = v.upper()
        strings = [self.string() for _ in range(4)]
        # Variable-length rows, with packed SDEF control points after the two
        # influences. The glTF conversion currently uses equivalent BDEF weights.
        n = self.count(38 + uv_count * 16)
        packed = np.empty((n, 8 + uv_count * 4), np.float32)
        bones = np.zeros((n, 4), np.int32)
        weights = np.zeros((n, 4), np.float32)
        edge = np.empty(n, np.float32)
        deform = np.empty(n, np.uint8)
        row = f"{packed.shape[1]}f"
        for i in range(n):
            packed[i] = self.fields(row)
            kind = deform[i] = self.scalar()
            if kind == 0:
                bones[i, 0] = self.scalar(b)
                weights[i, 0] = 1
            elif kind in (1, 3):
                bones[i, :2] = self.fields("2" + b)
                weight = self.scalar("f")
                weights[i, :2] = weight, 1 - weight
                if kind == 3:
                    self.take(36)
            elif kind in (2, 4):
                bones[i] = self.fields("4" + b)
                weights[i] = self.fields("4f")
            else:
                raise ValueError(f"Unknown PMX deformation type {kind}")
            edge[i] = self.scalar("f")

        count = self.count(widths[0])
        faces = self.array("<" + v, count)
        if count % 3 or (count and int(faces.max()) >= n):
            raise ValueError("Invalid PMX triangle list")
        textures = [self.string() for _ in range(self.count(4))]
        materials = []
        start = 0
        for _ in range(self.count(80)):
            name = self.string()
            english = self.string()
            diffuse = self.fields("4f")
            specular = self.fields("3f")
            power = self.scalar("f")
            ambient = self.fields("3f")
            flags = self.scalar()
            edge_color = self.fields("4f")
            edge_scale = self.scalar("f")
            texture, sphere, mode, shared = self.fields("2" + t + "BB")
            if shared > 1 or not -1 <= texture < len(textures) or not -1 <= sphere < len(textures):
                raise ValueError(f"Invalid texture index for PMX material {name!r}")
            toon = self.scalar("B" if shared else t)
            comment = self.string()
            size = self.scalar("i")
            if size < 0 or size % 3 or start + size > count:
                raise ValueError(f"Invalid PMX material index range for {name!r}")
            materials.append(Material(name, english, diffuse, specular, power, ambient, flags, edge_color,
                                      edge_scale, texture, sphere, mode, bool(shared), toon, comment,
                                      start // 3, size // 3))
            start += size
        if start != count:
            raise ValueError("PMX material ranges do not cover the triangle list")
        skeleton = []
        for _ in range(self.count(24)):
            name = self.string()
            english = self.string()
            position = self.fields("3f")
            parent, layer, flags = self.fields(b + "iH")
            tip = self.scalar(b) if flags & 1 else self.fields("3f")
            bone = Bone(name, english, position, parent, layer, flags, tip)
            if flags & 0x300:
                bone.inherit, bone.factor = self.fields(b + "f")
            if flags & 0x400:
                bone.axis = self.fields("3f")
            if flags & 0x800:
                bone.basis = self.fields("6f")
            if flags & 0x2000:
                bone.external = self.scalar("i")
            if flags & 0x20:
                target, steps, limit = self.fields(b + "if")
                links = []
                for _ in range(self.count(widths[3] + 1)):
                    index, limited = self.fields(b + "B")
                    links.append((index, self.fields("6f") if limited else ()))
                bone.ik = (target, steps, limit, links)
            skeleton.append(bone)

        # Keep the source index and vector channels, including the mode byte
        # where one is present. Packed records do not require any padding.
        specs = {0: (f, 1), 1: (v, 3), 2: (b, 7), 8: (m, 28), 9: (f, 1), 10: (r, 6)}
        specs.update({i: (v, 4) for i in range(3, 8)})
        morphs = []
        for _ in range(self.count(14)):
            name, english = self.string(), self.string()
            panel, kind = self.fields("2B")
            if kind not in specs:
                raise ValueError(f"Unsupported PMX morph type {kind}")
            index_type, length = specs[kind]
            fields = [("index", "<" + index_type)]
            if kind in (8, 10):
                fields.append(("mode", "B"))
            fields.append(("delta", "<f4", (length,)))
            offsets = self.array(fields, self.count())
            if not np.isfinite(offsets["delta"]).all():
                raise ValueError(f"Non-finite PMX morph {name!r}")
            if kind in (1, 3, 4, 5, 6, 7) and len(offsets) and offsets["index"].max() >= n:
                raise ValueError(f"Invalid PMX morph vertex index in {name!r}")
            morphs.append(Morph(name, english, panel, kind, offsets))
        for _ in range(self.count(13)):  # editor display frames
            self.string()
            self.string()
            self.take(1)
            for _ in range(self.count(2)):
                self.take(widths[4] if self.scalar() else widths[3])
        rigid = []
        for _ in range(self.count(60)):
            name, english = self.string(), self.string()
            body = self.fields(b + "BHB")
            rigid.append(Rigid(name, english, *body, self.fields("3f"), self.fields("3f"),
                               self.fields("3f"), *self.fields("5fB")))
        joints = []
        for _ in range(self.count(100)):
            name, english = self.string(), self.string()
            joints.append(Joint(name, english, *self.fields("B2" + r), *(self.fields("3f") for _ in range(8))))
        if version > 2 and self.count():
            raise ValueError("PMX soft bodies are not supported")
        if self.cursor != len(self.data):
            raise ValueError(f"Unexpected PMX payload after byte {self.cursor}")
        return Model(round(version, 1), *strings, packed[:, :3], packed[:, 3:6], packed[:, 6:8],
                     packed[:, 8:].reshape(n, uv_count, 4), deform, bones, weights, edge,
                     faces.reshape(-1, 3), textures, materials, skeleton, morphs, rigid, joints)


def load(path: Path | str) -> Model:
    """Read PMX from disk. Texture loading and coordinate conversion are separate."""
    return _Reader(Path(path).read_bytes()).read()
