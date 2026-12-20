"""Read dense glTF motion channels and append portable clips to an intact target."""

from __future__ import annotations

from collections import defaultdict
from contextlib import ExitStack, contextmanager
import json
import mmap
import struct

import numpy as np

from toolchain.projects.project import Problem
from .model_nodes import candidates, selector
from .models import _metadata, check_model
from .preflight import Audit, notices
from .preflight_data import Streams, objects, require
from .retarget import valid
from .retarget_pose import interpolate, transfer

CONTACTS = "ifscapeFootContacts"


class Rig:
    def __init__(self, file, doc, streams, active, morphs):
        self.file = file
        self.doc = doc
        self.streams = streams
        self.nodes = doc.get("nodes", [])
        self.active = active
        self.morphs = morphs
        self.parents = {c: i for i, node in enumerate(self.nodes) for c in node.get("children", [])}
        self.names = defaultdict(list)
        for i, node in enumerate(self.nodes):
            if node.get("name"):
                self.names[node["name"]].append(i)
        self.clips = {clip.get("name", str(i)): clip for i, clip in enumerate(doc.get("animations", []))}
        self.duration = {}
        for name, clip in self.clips.items():
            self.duration[name] = max(self._end(i) for i in {s["input"] for s in self._samplers(clip)})

    def _end(self, index):
        rows = self.streams.rows(index, f"/accessors/{index}", "SCALAR")
        return rows[rows.count-1][0]

    def node(self, key, *, code="retarget_joint", path=None):
        nodes = candidates(self.nodes, self.names, key)
        if len(nodes) != 1:
            raise Problem(
                code,
                "Choose a unique bone name or #index",
                file=str(self.file),
                node=key,
                matches=len(nodes),
                candidates=[f"#{i}" for i in nodes],
                **({"path": path} if path is not None else {}),
            )
        return nodes[0]

    def label(self, i):
        return selector(self.nodes, self.names, i)

    def ancestors(self, i):
        while i in self.parents:
            i = self.parents[i]
            yield i

    def under(self, child, parent):
        return child == parent or parent in self.ancestors(child)

    def visible(self, root):
        for i in self.active:
            node = self.nodes[i]
            if "mesh" not in node:
                continue
            joints = self.doc["skins"][node["skin"]]["joints"] if "skin" in node else [i]
            if any(self.under(j, root) for j in joints):
                return True
        return False

    def length(self, clip):
        if clip not in self.duration:
            raise Problem("retarget_clip", "Unknown clip", file=str(self.file), animation=clip,
                          available=list(self.duration))
        return float(self.duration[clip])

    def steps(self, clip):
        clocks = {s["input"] for s in self._samplers(self.clips[clip]) if s.get("interpolation") == "STEP"}
        for index in clocks:
            yield self._rows(index, "SCALAR")[1:, 0]

    def corners(self, clip, budget):
        clocks = {s["input"] for s in self._samplers(self.clips[clip]) if s.get("interpolation", "LINEAR") == "LINEAR"}
        for index in clocks:
            if self.doc["accessors"][index]["count"] <= budget:
                yield self._rows(index, "SCALAR")[:, 0]

    @staticmethod
    def _samplers(clip):
        return [clip["samplers"][c["sampler"]] for c in clip["channels"]]

    def _rows(self, index, shape):
        rows = self.streams.rows(index, f"/accessors/{index}", shape)
        # Return owned arrays. Closing the GLB never invalidates a sampled pose.
        width = rows.unpacker.size // 4
        return np.ndarray((rows.count, width), dtype="<f4", buffer=rows.data, offset=rows.offset,
                          strides=(rows.stride, 4)).astype(np.float64)

    def transform_activity(self, name):
        """Inspect all keys. Many exporters also write constant tracks for idle joints."""
        clip = self.clips[name]
        for c, s in zip(clip["channels"], self._samplers(clip)):
            node, path = c["target"]["node"], c["target"]["path"]
            if path == "weights":
                continue
            values = self._rows(s["output"], "VEC4" if path == "rotation" else "VEC3")
            moving = False
            if s.get("interpolation") == "CUBICSPLINE":
                moving = np.any(np.abs(values[2:-1:3]) > 1.0e-6) or np.any(np.abs(values[3::3]) > 1.0e-6)
                values = values[1::3]
            if path == "rotation":
                values[values @ values[0] < 0] *= -1
            yield node, path, bool(moving or np.any(np.abs(values - values[0]) > 1.0e-5))

    def sample(self, name, times, *, transform_nodes=None):
        self.length(name)
        clip = self.clips[name]
        result, clocks = {}, {}
        for channel, sampler in zip(clip["channels"], self._samplers(clip)):
            node, path = channel["target"]["node"], channel["target"]["path"]
            if transform_nodes is not None and (node not in transform_nodes or path == "weights"):
                continue
            clock = sampler["input"]
            if clock not in clocks:
                clocks[clock] = self._rows(clock, "SCALAR")[:, 0]
            if path == "weights":
                width = len(self.morphs[node]["targets"])
                rows = self.streams.rows(sampler["output"], "/animations", "SCALAR",
                                         (5126, 5120, 5121, 5122, 5123), sparse=True)
                values = np.fromiter((v[0] for v in rows), float, count=rows.count).reshape(-1, width)
            else:
                values = self._rows(sampler["output"], "VEC4" if path == "rotation" else "VEC3")
            result[node, path] = interpolate(clocks[clock], values, times, sampler.get("interpolation"), path)
        return result


@contextmanager
def library(file, motion_only=False):
    doc, binary = _metadata(file)
    buffers = objects(doc, "buffers")
    require(binary and len(buffers) == 1 and "uri" not in buffers[0], "/buffers", "Embed one GLB binary chunk")
    require(all("uri" not in item for item in objects(doc, "images")), "/images", "Embed images in the GLB")
    issues = []

    def issue(path, message):
        # The source contributes only a node graph and animation channels.
        # Its renderer budgets (including the 256-joint skin limit) do not apply.
        if not motion_only or not path.startswith(("/skins/", "/meshes/", "/materials/")):
            issues.append({"path": path, "message": message})

    check_model(file, file.parent, issue)
    if issues:
        raise Problem("bad_model", "Invalid retarget input", file=str(file), issues=issues)
    with file.open("rb") as stream, mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ) as data:
        streams = Streams(doc, data)
        audit = Audit(doc, streams, {})
        active = audit.graph()
        if not motion_only:
            audit.rig()
            audit.geometry(active)
        audit.clips()
        if audit.issues:
            raise Problem("bad_model", "Invalid retarget input", file=str(file), issues=audit.issues)
        yield Rig(file, doc, streams, active, audit.morphs)


class Writer:
    def __init__(self, target):
        self.target = target
        self.doc = target.doc
        self.size = self.doc["buffers"][0]["byteLength"]
        self.appended = bytearray((-self.size) % 4)
        self.names = set(target.clips)

    def accessor(self, table, *, weights=False):
        views, accessors = self.doc["bufferViews"], self.doc["accessors"]
        raw = np.asarray(table, dtype="<f4")
        if weights:
            raw = raw.ravel()
        require(np.isfinite(raw).all(), "/animations", "Non-finite baked sample")
        views.append({"buffer": 0, "byteOffset": self.size + len(self.appended), "byteLength": raw.nbytes})
        item = {"componentType": 5126, "bufferView": len(views)-1, "count": len(raw)}
        if weights:
            item["type"] = "SCALAR"
        elif raw.ndim == 1:
            require(np.all(np.diff(raw) > 0), "/animations", "Single-precision baked key times overlap")
            item.update(type="SCALAR", min=[float(raw[0])], max=[float(raw[-1])])
        else:
            item["type"] = f"VEC{raw.shape[1]}"
        self.appended.extend(raw.tobytes())
        accessors.append(item)
        return len(accessors)-1

    def clip(self, name, times, channels):
        valid(name not in self.names, "/clips", f"Clip {name!r} already exists. Give the new clip a different 'as'.")
        self.names.add(name)
        clock = self.accessor(times)
        sparse_clock = None
        samplers, targets = [], []
        for (node, path), values in sorted(channels.items()):
            width = len(self.target.morphs[node]["targets"]) if path == "weights" else (4 if path == "rotation" else 3)
            values = np.broadcast_to(values, (len(times), width))
            if path == "rotation":
                # Keep neighbouring keys in the same quaternion hemisphere.
                same = (values[:-1]*values[1:]).sum(axis=1) >= 0
                sign = np.cumprod(np.r_[1., np.where(same, 1., -1.)])
                values = values * sign[:, None]
            source = clock
            if len(times) > 2 and np.max(np.abs(values - values[0])) < 1.e-7:
                if sparse_clock is None:
                    sparse_clock = self.accessor(times[[0, -1]])
                source = sparse_clock
                values = values[[0, -1]]
            targets.append({"sampler": len(samplers), "target": {"node": node, "path": path}})
            output = self.accessor(values, weights=path == "weights")
            samplers.append({"input": source, "output": output, "interpolation": "LINEAR"})
        self.doc.setdefault("animations", []).append({"name": name, "channels": targets, "samplers": samplers})

    def save(self, path):
        binary = self.size + len(self.appended)
        self.doc["buffers"][0]["byteLength"] = binary
        raw = json.dumps(self.doc, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()
        raw += b" " * (-len(raw) % 4)
        total = 28 + len(raw) + binary
        require(total < 2**32, "/buffers", "Baked GLB exceeds the 32-bit file size limit")
        data = self.target.streams
        with path.open("xb") as f:
            f.write(struct.pack("<4sIII4s", b"glTF", 2, total, len(raw), b"JSON"))
            f.write(raw)
            f.write(struct.pack("<I4s", binary, b"BIN\0"))
            f.write(memoryview(data.data)[data.start:data.start+self.size])
            f.write(self.appended)


def bake(source, target, spec, staged):
    with ExitStack() as files, np.errstate(invalid="raise", over="raise"):
        def load(file, motion_only):
            try:
                return files.enter_context(library(file, motion_only))
            except Problem as exc:
                exc.details.setdefault("file", str(file))
                raise

        src, dst = load(source, True), load(target, False)
        out = Writer(dst)
        try:
            report = transfer(src, dst, spec, out.clip)
        except FloatingPointError as exc:
            raise Problem("retarget_range", "Check bone scales and motion values for numerical overflow.") from exc
        except MemoryError as exc:
            raise Problem("retarget_memory", "Trim the source, split the clips or lower the sample rate.") from exc
        clips = report["clips"]
        for clip, row in zip(out.doc["animations"][-len(clips) :], clips):
            if "contactTrack" in row:
                clip.setdefault("extras", {})[CONTACTS] = row["contactTrack"]
        copyright = notices(out.doc["asset"].get("copyright"), src.doc["asset"].get("copyright"))
        if copyright:
            out.doc["asset"]["copyright"] = copyright
        out.save(staged)
        return report
