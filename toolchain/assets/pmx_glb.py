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

    def smooth_skin(self, vertices, bones, sigma):
        """Blend selected bone weights across a fitted patch in bind space.

        Supply all material layers that should move together, including UV
        seams. Choose a small set of drivers and their parent influences.
        Bones outside that set retain their weights. Call before add_mesh.
        """
        ids, group = np.asarray(vertices), np.asarray(bones)
        if (ids.dtype.kind not in "iu" or not ids.size or ids.min() < 0
                or ids.max() >= len(self.positions)):
            raise ValueError("Expected existing PMX vertex indices")
        if (group.dtype.kind not in "iu" or group.ndim != 1 or len(group) < 2
                or group.min() < 0 or group.max() >= len(self.bind)
                or len(np.unique(group)) != len(group)):
            raise ValueError("Expected distinct PMX skin joints")
        if not isinstance(sigma, Real) or not np.isfinite(sigma) or sigma <= 0:
            raise ValueError("Expected a positive skin smoothing distance")
        ids = np.unique(ids)
        j, w = self.joints[ids], self.weights[ids]
        weights = ((j[:, :, None] == group) * w[:, :, None]).sum(axis=1, dtype=np.float64)
        total = weights.sum(axis=1)
        locked = (w > 0) & ~np.isin(j, group)
        free = 4 - locked.sum(axis=1)
        active = (total > 0) & (free >= 2)
        if not active.any():
            return

        # A densely tessellated trim or a split UV seam should not outweigh
        # the garment beneath it. Average each small occupied cell once.
        p = self.positions[ids] / sigma
        sites, cell, counts = np.unique(np.rint(p * 4), axis=0, return_inverse=True, return_counts=True)
        sites *= .25
        field = np.zeros((len(sites), len(group)))
        np.add.at(field, cell.ravel(), weights)
        field /= counts[:, None]

        # Group queries spatially. Truncate smoothly at three sigma and
        # bound temporary memory independently of the number of queries.
        filtered = np.zeros_like(weights)
        boxes, box = np.unique(np.floor(p / 3), axis=0, return_inverse=True)
        for index, origin in enumerate(boxes):
            rows = np.flatnonzero(active & (box.ravel() == index))
            if not rows.size:
                continue
            nearby = (np.abs(sites - (origin * 3 + 1.5)) <= 4.5).all(axis=1)
            points, values = sites[nearby], field[nearby]
            for start in range(0, len(rows), 192):
                batch = rows[start:start + 192]
                delta = p[batch, None] - points
                kernel = np.exp(-.5 * np.einsum("ijk,ijk->ij", delta, delta))
                kernel = np.maximum(0, kernel - np.exp(-4.5))
                filtered[batch] = np.einsum("ij,jk->ik", kernel, values)

        # Keep up to four influences, spending exactly the original share
        # of the selected group. Copy on write to protect the PMX source.
        order = np.argsort(-filtered, axis=1, kind="stable")
        blend = np.take_along_axis(filtered, order, axis=1)
        blend *= np.arange(len(group)) < free[:, None]
        blend[active] *= (total[active] / blend[active].sum(axis=1))[:, None]
        weights = np.hstack([np.where(locked, w, 0), blend])
        joints = np.hstack([j, group[order]])
        keep = np.argsort(-weights, axis=1, kind="stable")[:, :4]
        self.joints, self.weights = self.joints.copy(), self.weights.copy()
        self.joints[ids[active]] = np.take_along_axis(joints, keep, axis=1)[active]
        self.weights[ids[active]] = np.take_along_axis(weights, keep, axis=1)[active]

    def skin_point(self, vertex):
        """Bind one spring3D skin contact point with the GLB's linear skinning.

        Use the vertex after fitting the garment. PMX bind nodes here are
        translations only, including after the handedness and unit conversion.
        """
        if not isinstance(vertex, (int, np.integer)) or not 0 <= vertex < len(self.positions):
            raise ValueError("Expected a PMX vertex index")
        weights = self.weights[vertex].astype(np.float64)
        if not np.isfinite(weights).all() or weights.min() < 0 or weights.sum() <= 0:
            raise ValueError("Invalid PMX contact weights")
        result = []
        for joint, w in zip(self.joints[vertex], weights / weights.sum(), strict=True):
            if w == 0:
                continue
            if not 0 <= joint < len(self.bind):
                raise ValueError("Invalid PMX contact joint")
            delta = self.positions[vertex] - self.bind[joint]
            if not np.isfinite(delta).all():
                raise ValueError("Invalid PMX contact point")
            result.append({"node": f"#{joint}", "weight": float(w), "offset": delta.tolist()})
        return result

    def skin_surface(self, triangles):
        """Build an indexed contact patch on the actual skinned mesh.

        Pass PMX source triangles. Reflect their winding as in the GLB
        primitive, keeping the original indices across materials and seams.
        """
        faces = np.asarray(triangles)
        if (faces.ndim != 2 or faces.shape[1] != 3 or not faces.size or faces.dtype.kind not in "iu"
                or faces.min() < 0 or faces.max() >= len(self.positions)
                or np.any(faces == faces[:, [1, 2, 0]])):
            raise ValueError("Expected indexed PMX triangles for a contact surface")
        ids, order = np.unique(faces[:, [0, 2, 1]].ravel(), return_inverse=True)
        return dict(vertices=[self.skin_point(i) for i in ids], triangles=order.reshape(faces.shape).tolist())

    def skin_triangle(self, vertices, barycentric):
        """Bind an interior virtual contact to the rendered triangle.

        Interpolate the *skinned* corners. Averaging their weights at a
        single bind position gives incorrect leverage across a bent pleat.
        Keep one distinct weighted lever per bone (at most twelve).
        """
        blend = np.asarray(barycentric, dtype=float)
        if (len(vertices) != 3 or blend.shape != (3,) or not np.isfinite(blend).all()
                or blend.min() < 0 or abs(blend.sum()-1.) > 1.e-6):
            raise ValueError("Expected three corners and normalised barycentric weights")
        terms = {}
        for index, fraction in zip(vertices, blend / blend.sum(), strict=True):
            for term in self.skin_point(index):
                w = term["weight"] * fraction
                if w > 0:
                    key = term["node"]
                    weight, lever = terms.get(key, (0., 0.))
                    terms[key] = (weight+w, lever+np.asarray(term["offset"])*w)
        return [dict(node=key, weight=float(w), offset=(lever/w).tolist())
                for key, (w, lever) in terms.items()]

    def skin_samples(self, vertices, spacing):
        """Make virtual collision points on a skinned surface, in metres.

        Supply candidate vertex indices in priority order, e.g. outer folds
        first. A grid keeps the spacing test local even on a dense garment.
        Render vertex splits at UV or normal seams produce only one sample.
        """
        if not np.isfinite(spacing) or spacing <= 0:
            raise ValueError("Expected a positive surface sample spacing")
        cells, samples = {}, []
        for i in vertices:
            if not isinstance(i, (int, np.integer)) or not 0 <= i < len(self.positions):
                raise ValueError("Invalid surface sample vertex")
            p = self.positions[i]
            if not np.isfinite(p).all():
                raise ValueError("Invalid surface sample position")
            x, y, z = np.floor(p / spacing).astype(np.int64)
            if any((p - q) @ (p - q) < spacing**2
                   for a in range(x-1, x+2) for b in range(y-1, y+2) for c in range(z-1, z+2)
                   for q in cells.get((a, b, c), ())):
                continue
            cells.setdefault((x, y, z), []).append(p)
            samples.append(self.skin_point(i))
        return samples

    def mount_frame(self, joint, body, *, node=None):
        """Recover a spring3D mount frame from one author-selected PMX 6-DoF joint.

        A rig can route several bodies through one inherited driver. The caller
        chooses the receiver and response. Keep the pivot, lever arm and joint
        orientation, leaving free, locked or preloaded axes to the author.
        """
        if not 0 <= joint < len(self.model.joints) or not 0 <= body < len(self.model.rigid_bodies):
            raise ValueError("Expected PMX joint and rigid body indices")
        j = self.model.joints[joint]
        b = self.model.rigid_bodies[body]
        if j.kind != 0 or body not in (j.a, j.b):
            raise ValueError("Expected a connected PMX spring 6-DoF body")
        if node is None:
            node = b.bone
        if not 0 <= node < len(self.model.skeleton):
            raise ValueError("Invalid PMX mount receiver")
        anchor = (np.asarray(j.position) - self.model.skeleton[node].position) * self.axis
        center = (np.asarray(b.position) - j.position) * self.axis
        # Reflection of Z negates the X and Y rotations. Both systems compose YXZ.
        frame = np.degrees(j.rotation) * [-1, -1, 1]
        if not np.isfinite([anchor, center, frame]).all():
            raise ValueError("Invalid PMX mount frame")
        return {"node": f"#{node}", "anchor": anchor.tolist(), "center": center.tolist(), "frame": frame.tolist()}

    def collider(self, index, *, node=None):
        """Approximate a PMX sphere or capsule in bind-joint space for spring3D.

        This uses YXZ Euler composition for PMX rigid bodies. Check the axis
        against the intended attachment when working with a different exporter.
        Set node to move the shape to a receiver without changing its bind pose.
        """
        if not 0 <= index < len(self.model.rigid_bodies):
            raise ValueError(f"Invalid PMX rigid body index {index}")
        body = self.model.rigid_bodies[index]
        if body.shape not in (0, 2) or not 0 <= body.bone < len(self.bind):
            raise ValueError(f"Expected a joint-bound PMX sphere or capsule: {index}")
        node = body.bone if node is None else node
        if not isinstance(node, (int, np.integer)) or not 0 <= node < len(self.bind):
            raise ValueError(f"Unknown PMX collider receiver: {node}")
        offset = self.bind[body.bone] - self.bind[node]
        center = np.asarray(body.position) - self.model.skeleton[body.bone].position
        sx, sy, sz = np.sin(body.rotation)
        cx, cy, cz = np.cos(body.rotation)
        up = np.array([-sz*cy + sx*cz*sy, cx*cz, sy*sz + cy*sx*cz])
        arm = up * (body.size[1] * .5 if body.shape == 2 else 0)
        radius = float(body.size[0] * self.axis[0])
        if not (np.isfinite([center, arm]).all() and 0 < radius < np.inf):
            raise ValueError(f"Invalid PMX rigid body dimensions: {index}")
        return {"nodeA": f"#{node}", "a": (offset + (center - arm) * self.axis).tolist(),
                "b": (offset + (center + arm) * self.axis).tolist(), "radius": radius}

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
