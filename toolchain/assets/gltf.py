"""glTF 2.0 binary writer for the procedural art kit.

The skeleton uses translation-only bind poses. Each rigid low-poly part belongs
to one joint. Every clip contains explicit local quaternion/TRS channels.
"""

from dataclasses import dataclass, field
from .materials import problems
import json
from math import cos, radians, sin
from struct import pack

import numpy as np

from .mesh import add


def quaternion(x=0, y=0, z=0):
    """Local euler degrees into glTF xyzw quaternion, applying X then Y then Z."""
    ax, ay, az = (radians(v) * 0.5 for v in (x, y, z))
    cx, cy, cz, sx, sy, sz = cos(ax), cos(ay), cos(az), sin(ax), sin(ay), sin(az)
    return (
        sx * cy * cz - cx * sy * sz,
        cx * sy * cz + sx * cy * sz,
        cx * cy * sz - sx * sy * cz,
        cx * cy * cz + sx * sy * sz,
    )


@dataclass
class Rig:
    joints: list = field(default_factory=list)
    nodes: list = field(default_factory=list)
    bind: list = field(default_factory=list)
    clips: dict = field(default_factory=dict)

    def bone(self, name, pos, parent=None):
        """Specify pivot in model space. Bind transforms are local to the parent."""
        i = len(self.nodes)
        if i >= 64:
            raise ValueError("Ifscape supports at most 64 joints per skin")
        if (i and parent is None) or (parent is not None and (type(parent) is not int or not 0 <= parent < i)):
            raise ValueError("Start with one root joint, then attach each bone to an earlier parent")
        if len(pos) != 3 or not np.isfinite(pos).all():
            raise ValueError("A joint pivot needs three finite coordinates")
        local = pos
        if parent is not None:
            local = tuple(v - t for v, t in zip(pos, self.bind[parent]))
            self.nodes[parent].setdefault("children", []).append(i)
        self.bind.append(pos)
        self.nodes.append({"name": name, "translation": local})
        self.joints.append(i)
        return i

    def channel(self, clip, joint, path, times, samples):
        if type(joint) is not int or not 0 <= joint < len(self.nodes):
            raise ValueError("Animation refers to an unknown joint")
        if not clip or path not in ("translation", "rotation", "scale"):
            raise ValueError("Choose a named clip and a translation, rotation or scale track")
        if len(times) == 0 or len(times) != len(samples) or not np.isfinite(times).all() or times[0] < 0:
            raise ValueError("Supply one non-negative time per sample")
        if any(b <= a for a, b in zip(times, times[1:])):
            raise ValueError("Animation times must increase strictly")
        if any(len(v) != 3 for v in samples) or not np.isfinite(samples).all():
            raise ValueError("Each sample must have three finite coordinates")
        if any(node == joint and route == path for node, route, _, _ in self.clips.get(clip, [])):
            raise ValueError("Duplicate animation track for the same joint")
        if path == "translation":
            samples = [add(self.nodes[joint]["translation"], s) for s in samples]
        if path == "rotation":
            samples = [quaternion(*s) for s in samples]
        self.clips.setdefault(clip, []).append((joint, path, times, samples))


class BinaryScene:
    def __init__(self, mesh, *, materials=None, rig=None, generator="Ifscape procedural art"):
        if not mesh.triangles:
            raise ValueError("Add at least one triangle before exporting")
        self.data = bytearray()
        self.views, self.accessors = [], []
        self.doc = {
            "asset": {"version": "2.0", "generator": generator},
            "scene": 0,
            "scenes": [{"nodes": [0]}],
            "nodes": [{"name": mesh.name, "mesh": 0}],
            "meshes": [{"name": mesh.name, "primitives": []}],
            "bufferViews": self.views,
            "accessors": self.accessors,
            "materials": [],
        }
        defaults = {
            "clay": {"roughness": 0.89},
            "brass": {"roughness": 0.38, "metallic": 0.4},
            "glow": {"roughness": 0.9, "emissive": [1.0, 0.55, 0.12]},
            "cloud": {"roughness": 0.98, "emissive": [0.42, 0.4, 0.32]},
        }
        defaults.update(materials or {})
        for slot, (name, part) in enumerate(mesh.parts.items()):
            if name not in defaults:
                raise ValueError(f"Provide the material settings for {name!r}")
            self.material(name, defaults[name])
            size = len(part.position)
            attrs = {
                "POSITION": self.accessor(part.position, "VEC3", bounds=True),
                "NORMAL": self.accessor(part.normal, "VEC3"),
                "COLOR_0": self.accessor(part.color, "VEC4", "u1", normalized=True),
            }
            if part.uvs:
                if len(part.uvs) != size:
                    raise ValueError(f"UVs must cover every vertex of {name!r}")
                attrs["TEXCOORD_0"] = self.accessor(part.uvs, "VEC2")
            if rig:
                if min(part.joints) < 0 or max(part.joints) >= len(rig.nodes):
                    raise ValueError("Mesh references an unknown joint")
                indices = np.zeros((size, 4), dtype="<u2")
                indices[:, 0] = part.joints
                attrs["JOINTS_0"] = self.accessor(indices, "VEC4", "<u2")
                attrs["WEIGHTS_0"] = self.accessor([(1, 0, 0, 0)] * size, "VEC4")
            ind = self.accessor(part.indices, "SCALAR", "<u2" if size < 65535 else "<u4")
            for index in attrs.values():
                self.views[self.accessors[index]["bufferView"]]["target"] = 34962
            self.views[self.accessors[ind]["bufferView"]]["target"] = 34963
            self.doc["meshes"][0]["primitives"].append({"attributes": attrs, "indices": ind, "material": slot})
        if rig:
            self.skin(mesh.name, rig)
        self.doc["buffers"] = [{"byteLength": len(self.data)}]

    def material(self, name, fields):
        pbr = {"roughnessFactor": fields["roughness"], "metallicFactor": fields.get("metallic", 0)}
        mat = {"name": name, "pbrMetallicRoughness": pbr}
        if "ifscape" in fields:
            settings = fields["ifscape"]
            for key, error in problems(settings, embedded=True):
                raise ValueError(f"{name}.ifscape.{key}: {error}")
            mat["extras"] = {"ifscape": settings}
        if "factor" in fields:
            pbr["baseColorFactor"] = list(fields["factor"])
        if fields.get("doubleSided"):
            mat["doubleSided"] = True
        if "alpha" in fields:
            mode = fields["alpha"]
            if mode not in ("OPAQUE", "MASK", "BLEND"):
                raise ValueError("Expected OPAQUE, MASK or BLEND for the glTF alpha mode")
            mat["alphaMode"] = mode
            if mode == "MASK":
                mat["alphaCutoff"] = fields.get("cutoff", .5)

        def extension(key, values):
            used = self.doc.setdefault("extensionsUsed", [])
            if key not in used:
                used.append(key)
            mat.setdefault("extensions", {})[key] = values

        if fields.get("unlit"):
            extension("KHR_materials_unlit", {})
        if "emissive" in fields:
            rgb = fields["emissive"]
            if len(rgb) != 3 or min(rgb) < 0:
                raise ValueError("Expected three nonnegative emissive channels")
            strength = max(rgb)
            if strength > 1:
                extension("KHR_materials_emissive_strength", {"emissiveStrength": strength})
                rgb = [v / strength for v in rgb]
            mat["emissiveFactor"] = list(rgb)

        def texture(data):
            if data.startswith(b"\x89PNG\r\n\x1a\n"):
                mime = "image/png"
            elif data.startswith(b"\xff\xd8\xff"):
                mime = "image/jpeg"
            else:
                raise ValueError("Expected an encoded PNG or JPEG texture")
            idx = len(self.doc.setdefault("images", []))
            self.doc["images"].append({"bufferView": self.view(data), "mimeType": mime})
            self.doc.setdefault("textures", []).append({"source": idx})
            return {"index": idx}

        if "texture" in fields:
            pbr["baseColorTexture"] = texture(fields["texture"])
        if "normal" in fields:
            mat["normalTexture"] = dict(texture(fields["normal"]), scale=fields.get("normalScale", 1))
        if "orm" in fields:
            packed = texture(fields["orm"])
            pbr["metallicRoughnessTexture"] = packed
            mat["occlusionTexture"] = dict(packed, strength=fields.get("occlusionStrength", 1))
        if "glow" in fields:
            mat["emissiveTexture"] = texture(fields["glow"])
        self.doc["materials"].append(mat)

    def view(self, data):
        while len(self.data) % 4:
            self.data.append(0)
        self.views.append({"buffer": 0, "byteOffset": len(self.data), "byteLength": len(data)})
        self.data.extend(data)
        return len(self.views) - 1

    def accessor(self, values, kind, dtype="<f4", *, bounds=False, normalized=False):
        array = np.asarray(values, dtype=dtype)
        if not np.isfinite(array).all():
            raise ValueError("Non-finite value in GLB accessor")
        comp = {"<f4": 5126, "<u2": 5123, "u1": 5121, "<u4": 5125}[dtype]
        accessor = {
            "bufferView": self.view(array.tobytes()),
            "count": len(values),
            "type": kind,
            "componentType": comp,
        }
        if bounds:
            accessor["min"] = np.atleast_1d(array.min(axis=0)).tolist()
            accessor["max"] = np.atleast_1d(array.max(axis=0)).tolist()
        if normalized:
            accessor["normalized"] = True
        self.accessors.append(accessor)
        return len(self.accessors) - 1

    def skin(self, name, rig):
        root = len(rig.nodes)
        self.doc["nodes"] = rig.nodes + [{"name": name, "mesh": 0, "skin": 0}]
        self.doc["scenes"][0]["nodes"] = [0, root]
        inverse = np.tile(np.eye(4), (root, 1, 1))
        # NumPy writes rows contiguously. Translation belongs in elements 12..14.
        inverse[:, 3, :3] = -np.asarray(rig.bind)
        self.doc["skins"] = [
            {
                "name": name,
                "joints": rig.joints,
                "skeleton": 0,
                "inverseBindMatrices": self.accessor(inverse, "MAT4"),
            }
        ]
        if rig.clips:
            self.doc["animations"] = []
        for title, channels in rig.clips.items():
            anim = {"name": title, "samplers": [], "channels": []}
            shared = {}
            for i, (node, path, times, values) in enumerate(channels):
                signature = tuple(times)
                if signature not in shared:
                    shared[signature] = self.accessor(times, "SCALAR", bounds=True)
                output = self.accessor(values, "VEC4" if path == "rotation" else "VEC3")
                anim["samplers"].append({"input": shared[signature], "output": output, "interpolation": "LINEAR"})
                anim["channels"].append({"sampler": i, "target": {"node": node, "path": path}})
            self.doc["animations"].append(anim)

    def bytes(self):
        header = json.dumps(self.doc, separators=(",", ":"), allow_nan=False).encode("utf-8")
        header += b" " * (-len(header) % 4)
        payload = self.data + b"\0" * (-len(self.data) % 4)
        total = 12 + 8 + len(header) + 8 + len(payload)
        return (
            pack("<4sII", b"glTF", 2, total)
            + pack("<I4s", len(header), b"JSON")
            + header
            + pack("<I4s", len(payload), b"BIN\0")
            + payload
        )
