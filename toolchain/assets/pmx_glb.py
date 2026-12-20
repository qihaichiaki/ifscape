"""Build a right-handed, +Z-facing glTF character from selected PMX surfaces.

Explicit material and morph selection avoids silently exporting hidden variants.
Bind joints keep their PMX index for motion authoring. Each draw group is given
a compact skin; the skeleton itself need not fit inside one GPU matrix palette.
"""

from pathlib import Path, PureWindowsPath
from numbers import Real

import numpy as np

from .gltf import BinaryScene
from .pmx import Model


def texture_path(directory: Path, model: Model, index: int) -> Path:
    """Resolve a PMX texture relative to the model directory, never outside it."""
    if not 0 <= index < len(model.textures):
        raise ValueError(f"Unknown texture index {index}")
    reference = PureWindowsPath(model.textures[index])
    if reference.anchor or ".." in reference.parts or any(":" in part for part in reference.parts):
        raise ValueError(f"Expected a relative texture path: {reference}")
    root = directory.resolve(strict=True)
    path = root.joinpath(*reference.parts).resolve(strict=True)
    if not path.is_relative_to(root) or not path.is_file():
        raise ValueError(f"Texture outside model directory: {reference}")
    return path


def toon_curve(directory: Path, model: Model, index: int, samples=256):
    """Read an external MMD toon image as an sRGB shadow-to-light row.

    PMX uses the vertical centre line of a toon image. For a shared toon,
    callers must provide their own palette instead of a texture index.
    """
    from PIL import Image

    if not isinstance(samples, int) or not 2 <= samples <= 4096:
        raise ValueError("Expected between 2 and 4096 toon samples")
    with Image.open(texture_path(directory, model, index)) as image:
        if max(image.size) > 8192:
            raise ValueError("Toon image exceeds 8192 pixels on one axis")
        left, right = (image.width - 1) // 2, image.width // 2
        strip = image.crop((left, 0, right + 1, image.height)).convert("RGB")
        ramp = np.array(strip, dtype=np.float32)[::-1].mean(axis=1) / 255
    axis = np.linspace(0, 1, len(ramp))
    x = np.linspace(0, 1, samples)
    return np.column_stack([np.interp(x, axis, c) for c in ramp.T]).astype(np.float32)


class PmxScene(BinaryScene):
    def __init__(self, model: Model, *, scale: float, origin=(0, 0, 0), names=None):
        if isinstance(scale, bool) or not isinstance(scale, Real) or not np.isfinite(scale) or scale <= 0:
            raise ValueError("Expected a positive model scale")
        origin = np.asarray(origin, dtype=np.float64)
        if origin.shape != (3,) or not np.isfinite(origin).all():
            raise ValueError("Expected a finite PMX origin [x,y,z]")
        self.data = bytearray()
        self.views, self.accessors = [], []
        self.model = model
        self.axis = np.array([scale, scale, -scale])
        self.positions = (model.positions - origin) * self.axis
        self.normals = model.normals * [1, 1, -1]
        self.uv = model.uv.copy()
        self.color = np.ones((len(self.positions), 4), dtype=np.float32)
        self.joints, self.weights = model.bones, model.weights
        self.texture_indices = {}
        self.bind = (np.array([b.position for b in model.skeleton]) - origin) * self.axis
        if not np.isfinite(self.bind).all() or self.bind.shape != (len(model.skeleton), 3):
            raise ValueError("Invalid PMX bone positions or origin")
        names = names or {}
        self.nodes = []
        used = set()
        for i, bone in enumerate(model.skeleton):
            name = names.get(i, bone.name)
            if not name or name in used:
                name = f"Bone_{i}_{name}"
            if name in used:
                raise ValueError(f"Duplicate bone name {name!r}")
            used.add(name)
            self.nodes.append({"name": name})
        root = []
        for i, bone in enumerate(model.skeleton):
            pos = self.bind[i]
            parent = bone.parent
            if parent == -1:
                root.append(i)
            elif not 0 <= parent < len(self.nodes):
                raise ValueError(f"Invalid parent of PMX bone {i}")
            else:
                pos = pos - self.bind[parent]
                self.nodes[parent].setdefault("children", []).append(i)
            self.nodes[i]["translation"] = pos.tolist()
        pending = root.copy()
        visited = 0
        while pending:
            visited += 1
            pending.extend(self.nodes[pending.pop()].get("children", []))
        if visited != len(self.nodes):
            raise ValueError("Loop in PMX bone hierarchy")
        self.doc = {
            "asset": {"version": "2.0", "generator": "Ifscape PMX"},
            "scene": 0,
            "scenes": [{"nodes": root}],
            "nodes": self.nodes,
            "meshes": [],
            "skins": [],
            "bufferViews": self.views,
            "accessors": self.accessors,
            "materials": [],
        }

    def triangles(self, *materials):
        """Return PMX vertex rows for the requested surface indices, in source winding."""
        blocks = []
        for i in materials:
            if not 0 <= i < len(self.model.materials):
                raise ValueError(f"Invalid PMX material index {i}")
            m = self.model.materials[i]
            blocks.append(self.model.triangles[m.start : m.start + m.count])
        return np.concatenate(blocks)

    def duplicate_vertices(self, ids):
        """Clone a skinned surface edge for piping, seams or other custom geometry.

        New rows keep the source bind weights but have no PMX morph displacements.
        Modify the scene's position, normal, UV and color arrays before add_mesh.
        """
        ids = np.asarray(ids)
        start = len(self.positions)
        if ids.dtype.kind not in "iu" or not ids.size or ids.min() < 0 or ids.max() >= start:
            raise ValueError("Expected existing vertex indices")
        for key in ("positions", "normals", "uv", "color", "joints", "weights"):
            rows = getattr(self, key)
            setattr(self, key, np.concatenate([rows, rows[ids.ravel()]]))
        return np.arange(start, start + ids.size).reshape(ids.shape)

    def collider(self, index):
        """Approximate a PMX sphere or capsule in bind-joint space for spring3D.

        This uses YXZ Euler composition for PMX rigid bodies. Check the axis
        against the intended attachment when working with a different exporter.
        """
        if not 0 <= index < len(self.model.rigid_bodies):
            raise ValueError(f"Invalid PMX rigid body index {index}")
        body = self.model.rigid_bodies[index]
        if body.shape not in (0, 2) or not 0 <= body.bone < len(self.bind):
            raise ValueError(f"Expected a joint-bound PMX sphere or capsule: {index}")
        center = np.asarray(body.position) - self.model.skeleton[body.bone].position
        sx, sy, sz = np.sin(body.rotation)
        cx, cy, cz = np.cos(body.rotation)
        up = np.array([-sz*cy + sx*cz*sy, cx*cz, sy*sz + cy*sx*cz])
        arm = up * (body.size[1] * .5 if body.shape == 2 else 0)
        radius = float(body.size[0] * self.axis[0])
        if not (np.isfinite([center, arm]).all() and 0 < radius < np.inf):
            raise ValueError(f"Invalid PMX rigid body dimensions: {index}")
        return {"nodeA": f"#{body.bone}", "a": ((center - arm) * self.axis).tolist(),
                "b": ((center + arm) * self.axis).tolist(), "radius": radius}

    def _material(self, name, fields):
        # Reuse images shared by multiple PMX surface slots.
        key = fields.get("texture")
        found = self.texture_indices.get(key)
        if found is not None:
            fields = fields.copy()
            del fields["texture"]
        self.material(name, fields)
        slot = len(self.doc["materials"]) - 1
        pbr = self.doc["materials"][slot]["pbrMetallicRoughness"]
        if found is not None:
            pbr["baseColorTexture"] = {"index": found}
        elif key is not None:
            self.texture_indices[key] = pbr["baseColorTexture"]["index"]
        return slot

    def add_mesh(self, name, surfaces, *, expressions=None):
        """Each surface maps a material name to (source triangles, material settings).

        The optional expressions table maps target names to PMX vertex morph indices.
        Keep facial expressions in a separate mesh to avoid full-body morph buffers.
        """
        expressions = expressions or {}
        if not surfaces or not name or any(n["name"] == name for n in self.nodes):
            raise ValueError(f"Expected a nonempty mesh and a unique node name: {name!r}")
        model = self.model
        parts = []
        active = set()
        for slot, (triangles, material) in surfaces.items():
            tri = np.asarray(triangles)
            if (tri.ndim != 2 or tri.shape[1] != 3 or not tri.size or tri.dtype.kind not in "iu"
                    or tri.min() < 0 or tri.max() >= len(self.positions)):
                raise ValueError(f"Invalid triangles for PMX slot {slot!r}")
            ids, order = np.unique(tri[:, ::-1].ravel(), return_inverse=True)
            weights = self.weights[ids].copy()
            total = weights.sum(axis=1, keepdims=True)
            if not np.isfinite(weights).all() or np.any(total <= 0) or np.any(weights < 0):
                raise ValueError(f"Invalid PMX skin weights in {slot!r}")
            weights /= total
            joints = self.joints[ids].copy()
            active.update(int(j) for j in np.unique(joints[weights > 0]))
            parts.append((slot, material, ids, order, weights, joints))
        palette = sorted(active)
        if not 1 <= len(palette) <= 256:
            raise ValueError(f"{name!r} uses {len(palette)} joints; split into groups of at most 256")
        if palette[0] < 0 or palette[-1] >= len(self.bind):
            raise ValueError(f"Invalid PMX skin joint in {name!r}")
        compact = np.zeros(len(self.bind), dtype=np.uint16)
        compact[palette] = np.arange(len(palette))
        index = len(self.doc["meshes"])
        node = len(self.nodes)
        self.doc["scenes"][0]["nodes"].append(node)
        self.nodes.append({"name": name, "mesh": index, "skin": index})
        inverse = np.tile(np.eye(4), (len(palette), 1, 1))
        inverse[:, 3, :3] = -self.bind[palette]
        self.doc["skins"].append({
            "name": name, "joints": palette, "inverseBindMatrices": self.accessor(inverse, "MAT4")
        })
        mesh = {"name": name, "primitives": []}
        self.doc["meshes"].append(mesh)
        if expressions:
            mesh["extras"] = {"targetNames": list(expressions)}
            mesh["weights"] = [0.0] * len(expressions)
        for slot, material, ids, order, weights, joints in parts:
            joints[weights == 0] = palette[0]
            attrs = {
                "POSITION": self.accessor(self.positions[ids], "VEC3", bounds=True),
                "NORMAL": self.accessor(self.normals[ids], "VEC3"),
                "TEXCOORD_0": self.accessor(self.uv[ids], "VEC2"),
                "JOINTS_0": self.accessor(compact[joints], "VEC4", "<u2"),
                "WEIGHTS_0": self.accessor(weights, "VEC4"),
            }
            if np.any(self.color[ids] != 1):
                packed = np.round(np.clip(self.color[ids], 0, 1) * 255)
                attrs["COLOR_0"] = self.accessor(packed, "VEC4", "u1", normalized=True)
            indices = self.accessor(order, "SCALAR", "<u2" if len(ids) < 65535 else "<u4")
            for attr in attrs.values():
                self.views[self.accessors[attr]["bufferView"]]["target"] = 34962
            self.views[self.accessors[indices]["bufferView"]]["target"] = 34963
            primitive = {"attributes": attrs, "indices": indices, "material": self._material(slot, material)}
            mesh["primitives"].append(primitive)
            if expressions:
                primitive["targets"] = []
                for morph in expressions.values():
                    if not 0 <= morph < len(model.morphs) or model.morphs[morph].kind != 1:
                        raise ValueError(f"Expected a PMX vertex morph: {morph}")
                    source = model.morphs[morph].offsets
                    if len(source) and source["index"].max() >= len(model.positions):
                        raise ValueError(f"Vertex index out of bounds in PMX morph {morph}")
                    _, rows, offsets = np.intersect1d(ids, source["index"], return_indices=True)
                    delta = np.zeros((len(ids), 3), dtype=np.float32)
                    delta[rows] = source["delta"][offsets] * self.axis
                    primitive["targets"].append({"POSITION": self.accessor(delta, "VEC3", bounds=True)})
        return node

    def clip(self, name, times, rotations, translations=None):
        """Write local XYZW rotation tracks and bind-relative translation offsets in meters."""
        times = np.asarray(times, dtype=np.float32)
        if (times.ndim != 1 or not len(times) or not np.all(np.isfinite(times)) or times[0] < 0 or np.any(np.diff(times) <= 0)
                or not name or any(x["name"] == name for x in self.doc.get("animations", []))):
            raise ValueError(f"Expected increasing times and a unique clip name: {name!r}")
        timeline = self.accessor(times, "SCALAR", bounds=True)
        animation = {"name": name, "samplers": [], "channels": []}
        for path, tracks, width in (("rotation", rotations, 4), ("translation", translations or {}, 3)):
            for joint, track in tracks.items():
                values = np.asarray(track, dtype=np.float64)
                if (isinstance(joint, bool) or not isinstance(joint, (int, np.integer)) or not 0 <= joint < len(self.bind)
                        or values.shape != (len(times), width) or not np.isfinite(values).all()):
                    raise ValueError(f"Invalid {path} track in clip {name!r} on joint {joint}")
                if path == "translation":
                    values = values + self.nodes[joint]["translation"]
                else:
                    norm = np.linalg.norm(values, axis=1, keepdims=True)
                    if not np.isfinite(norm).all() or np.any(norm < 1e-8):
                        raise ValueError(f"Degenerate rotation in clip {name!r}")
                    values = values / norm
                out = self.accessor(values, f"VEC{width}")
                index = len(animation["samplers"])
                animation["samplers"].append({"input": timeline, "output": out})
                animation["channels"].append({"sampler": index, "target": {"node": int(joint), "path": path}})
        if not animation["channels"]:
            raise ValueError("A clip needs at least one track")
        self.doc.setdefault("animations", []).append(animation)

    def bytes(self):
        if not self.doc["meshes"]:
            raise ValueError("Add a skinned surface before exporting")
        self.doc["buffers"] = [{"byteLength": len(self.data)}]
        return super().bytes()
