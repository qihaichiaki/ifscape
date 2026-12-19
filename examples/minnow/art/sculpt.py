"""Small parametric GLB authoring kit. Requires Python 3.11+ and NumPy."""

from collections import defaultdict
import json
from pathlib import Path
import struct

import numpy as np


def xyz(a, b=0., c=0.):
    return np.stack(np.broadcast_arrays(a, b, c), axis=-1).astype(float)


def unit(a):
    return a/np.maximum(np.linalg.norm(a, axis=-1, keepdims=True), 1e-12)


def rgb(s):
    if not isinstance(s, str):
        return np.asarray(s)
    c = np.array(list(bytes.fromhex(s)), float)/255.
    return np.where(c <= .04045, c/12.92, ((c+.055)/1.055)**2.4)


def mix(a, b, t):
    return rgb(a)+(rgb(b)-rgb(a))*np.asarray(t)[..., None]


def smooth(t):
    u = np.clip(t, 0., 1.)
    return u*u*(3.-2.*u)


def quats(euler):
    a, b, c = np.deg2rad(euler).T*.5
    x, y, z = np.sin(a), np.sin(b), np.sin(c)
    i, j, k = np.cos(a), np.cos(b), np.cos(c)
    return np.column_stack((x*j*k-i*y*z, i*y*k+x*j*z, i*j*z-x*y*k, i*j*k+x*y*z))


class Data:
    def __init__(self, nodes, joints):
        self.buf = bytearray()
        self.g = dict(asset={"version": "2.0", "generator": "Minnow / sculpt.py"}, scene=0,
                      scenes=[dict(nodes=[0])], nodes=nodes, meshes=[], materials=[],
                      animations=[], bufferViews=[], accessors=[], extensionsUsed=["KHR_materials_emissive_strength"])
        matrices = np.tile(np.eye(4), (len(joints), 1, 1))
        matrices[:, 3, :3] = -np.array(joints)
        self.g["skins"] = [dict(joints=list(range(len(joints))), skeleton=0,
                                inverseBindMatrices=self.rows(matrices, "MAT4"))]

    def view(self, raw):
        self.buf.extend(b"\0"*(-len(self.buf) % 4))
        self.g["bufferViews"].append(dict(buffer=0, byteOffset=len(self.buf), byteLength=raw.nbytes))
        self.buf.extend(raw.tobytes())
        return len(self.g["bufferViews"])-1

    def rows(self, values, kind, dtype="<f4", *, bounds=False, normalized=False, sparse=False):
        a = np.asarray(values, dtype=dtype)
        if not np.isfinite(a).all():
            raise ValueError("Check non-finite attribute")
        v = dict(count=len(a), type=kind, componentType={"<f4": 5126, "<u2": 5123, "u1": 5121}[dtype])
        if normalized:
            v["normalized"] = True
        if sparse:
            a[np.abs(a) < 2.e-6] = 0.
        if bounds:
            v.update(min=np.atleast_1d(a.min(axis=0)).tolist(), max=np.atleast_1d(a.max(axis=0)).tolist())
        if sparse:
            changed = np.flatnonzero(np.any(a, axis=1))
            if len(changed)*14 >= len(a)*12:
                v["bufferView"] = self.view(a)
            elif len(changed):
                v["sparse"] = dict(count=len(changed),
                                   indices=dict(componentType=5123, bufferView=self.view(changed.astype("<u2"))),
                                   values=dict(bufferView=self.view(a[changed])))
        else:
            v["bufferView"] = self.view(a)
        self.g["accessors"].append(v)
        return len(self.g["accessors"])-1

    def save(self, path):
        self.g["buffers"] = [dict(byteLength=len(self.buf))]
        self.buf.extend(b"\0"*(-len(self.buf) % 4))
        raw = json.dumps(self.g, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()
        raw += b" "*(-len(raw) % 4)
        stream = struct.pack("<4sIII4s", b"glTF", 2, 28+len(raw)+len(self.buf), len(raw), b"JSON")
        Path(path).write_bytes(stream+raw+struct.pack("<I4s", len(self.buf), b"BIN\0")+self.buf)


def normals(p, triangles, shape):
    n = np.zeros_like(p)
    a, b, c = triangles.T
    faces = np.cross(p[b]-p[a], p[c]-p[a])
    for i in (a, b, c):
        np.add.at(n, i, faces)
    # Smooth coincident pole vertices of a ring grid.
    for k in (0, -1):
        row = np.arange(len(p)).reshape(shape)[:, k]
        if np.ptp(p[row], axis=0).max() < 1.e-9:
            n[row] = n[row].sum(axis=0)
    n = unit(n)
    n[np.linalg.norm(n, axis=1) < .5] = [0, 1, 0]
    return n


class Patch:
    def __init__(self, count):
        self.tris, self.colors, self.joints, self.weights = [], [], [], []
        self.patches = [[] for _ in range(count+1)]
        self.size = 0

    def primitive(self, out, material):
        if self.size > 65535:
            raise ValueError("Segment the mesh into smaller parts")
        profiles = [np.concatenate(x) for x in self.patches]
        p, n = profiles[0][:, :3], profiles[0][:, 3:]
        attrs = dict(POSITION=out.rows(p, "VEC3", bounds=True), NORMAL=out.rows(n, "VEC3"),
                     COLOR_0=out.rows(np.concatenate(self.colors), "VEC4", "u1", normalized=True),
                     JOINTS_0=out.rows(np.concatenate(self.joints), "VEC4", "u1"),
                     WEIGHTS_0=out.rows(np.concatenate(self.weights), "VEC4", "u1", normalized=True))
        obj = dict(material=material, attributes=attrs,
                   indices=out.rows(np.concatenate(self.tris).ravel(), "SCALAR", "<u2"))
        if len(profiles)>1:
            targets = obj["targets"] = []
            for pp in profiles[1:]:
                item = dict(POSITION=out.rows(pp[:, :3]-p, "VEC3", bounds=True, sparse=True))
                if np.max(np.abs(pp[:, 3:]-n)) > 2.e-6:
                    item["NORMAL"] = out.rows(pp[:, 3:]-n, "VEC3", sparse=True)
                targets.append(item)
        return obj


class Workshop:
    def __init__(self):
        self.nodes, self.bind, self.ids = [], [], {}
        self.tracks = defaultdict(list)
        self.materials, self.groups = {}, {}
        self.parts = defaultdict(dict)

    def joint(self, name, xyz, parent=None):
        node = dict(name=name, translation=np.array(xyz).tolist())
        if parent is not None:
            i = self.ids[parent]
            node["translation"] = (np.array(xyz)-self.bind[i]).tolist()
            self.nodes[i].setdefault("children", []).append(len(self.nodes))
        self.ids[name] = len(self.nodes)
        self.nodes.append(node)
        self.bind.append(np.array(xyz, float))

    def group(self, name, *shapes):
        self.groups[name] = shapes
        self.active = name

    def paint(self, key, rough, metal=0., glow=None, *, both=False):
        value = dict(name=key, pbrMetallicRoughness=dict(metallicFactor=metal, roughnessFactor=rough),
                     doubleSided=both)
        if glow:
            strength = max(1., max(glow))
            value["emissiveFactor"] = (np.array(glow)/strength).tolist()
            value["extensions"] = dict(KHR_materials_emissive_strength=dict(emissiveStrength=strength))
        self.materials[key] = value

    def surface(self, fn, color, material, bone="heart", *, nu=16, nv=8, periodic=True,
                flip=False, morph=None):
        keys = self.groups[self.active]
        batch = self.parts[self.active].setdefault(material, Patch(len(keys)))
        u, v = np.meshgrid(np.linspace(0., 1., nu if periodic else nu+1, endpoint=not periodic),
                           np.linspace(0., 1., nv+1), indexing="ij")
        grid = np.arange(u.size).reshape(u.shape)
        a, b = grid[:nu, :-1].ravel(), np.roll(grid, -1, 0)[:nu, :-1].ravel()
        triangles = np.vstack((np.column_stack((a, b, b+1)), np.column_stack((a, b+1, a+1))))
        if flip:
            triangles = triangles[:, ::-1]
        for i, key in enumerate(("", *keys)):
            if i and morph is not None and key not in morph:
                batch.patches[i].append(batch.patches[0][-1])
                continue
            points = fn(u, v, key).reshape((-1, 3))
            angle = normals(points, triangles, u.shape)
            batch.patches[i].append(np.column_stack((points, angle)))
        tone = color(u, v) if callable(color) else rgb(color)
        out = np.full((u.size, 4), 255, "u1")
        out[:, :3] = np.clip(np.rint(tone.reshape(-1, 3)*255.), 0., 255.)
        batch.colors.append(out)
        j, w = np.zeros_like(out), np.zeros_like(out)
        if isinstance(bone, str):
            j[:, 0] = self.ids[bone]
            w[:, 0] = 255
        else:
            first, second, field = bone
            j[:, :2] = [self.ids[first], self.ids[second]]
            w[:, 1] = np.clip(np.rint(field(u, v).ravel()*255.), 0., 255.)
            w[:, 0] = 255-w[:, 1]
        batch.joints.append(j)
        batch.weights.append(w)
        batch.tris.append(triangles+batch.size)
        batch.size += len(out)

    def channel(self, clip, node, times, kind, values, method="LINEAR"):
        if kind == "rotation":
            values = quats(values)
        if kind == "translation":
            values = values+self.nodes[self.ids[node]]["translation"]
        if kind == "weights":
            if method == "CUBICSPLINE":
                dt = times[1]-times[0]
                d = np.roll(values[:-1], -1, axis=0)-np.roll(values[:-1], 1, axis=0)
                tangent = np.vstack((d, d[0]))/(2.*dt)
                values = np.stack((tangent, values, tangent), axis=1)
            values = np.asarray(values).ravel()
        self.tracks[clip].append((node, np.asarray(times), kind, values, method))

    def save(self, path):
        out = Data(self.nodes.copy(), self.bind)
        out.g["materials"] = list(self.materials.values())
        ids = self.ids.copy()
        for name, group in self.parts.items():
            mesh = dict(name=name, primitives=[part.primitive(out, list(self.materials).index(material))
                                               for material, part in group.items()])
            if targets := self.groups[name]:
                mesh.update(weights=[0.]*len(targets), extras=dict(targetNames=targets))
            ids[name] = len(out.g["nodes"])
            out.g["scenes"][0]["nodes"].append(ids[name])
            out.g["nodes"].append(dict(name=name, mesh=len(out.g["meshes"]), skin=0))
            out.g["meshes"].append(mesh)
        for name, tracks in self.tracks.items():
            clip = dict(name=name, channels=[], samplers=[])
            clocks = {}
            for joint, time, prop, value, curve in tracks:
                clock = tuple(time)
                if clock not in clocks:
                    clocks[clock] = out.rows(time, "SCALAR", bounds=True)
                dtype = {"rotation": "VEC4", "weights": "SCALAR", "translation": "VEC3"}[prop]
                clip["channels"].append(dict(sampler=len(clip["samplers"]), target=dict(node=ids[joint], path=prop)))
                clip["samplers"].append(dict(input=clocks[clock], output=out.rows(value, dtype), interpolation=curve))
            out.g["animations"].append(clip)
        out.save(path)
