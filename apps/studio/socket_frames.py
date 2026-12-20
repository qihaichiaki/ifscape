"""Sample authoring poses in the mounted player, independently of game scripts."""

from collections import OrderedDict
import json

from toolchain.projects.project import Problem
from .document import ANIMATION
from .transforms import world_fields

POSE_FIELDS = ("model", *ANIMATION, "layers", "constraints", "morphs")


class Provider:
    def __init__(self, session):
        self.session = session
        self.cache = OrderedDict()
        self.version = None

    def bind(self):
        doc = self.session.doc
        version = (self.session.project.copy_id, self.session.stamp)
        if self.version != version or doc.sampler is not self:
            doc.sampler = self
            if self.version != version:
                self.version = version
                self.cache.clear()
            if doc.linked:
                self.fill(doc.current["entities"], doc.linked)

    def mounted(self, reply):
        doc = self.session.doc
        if not doc.linked:
            return
        rows = doc.current["entities"]
        missing = [k for k in doc.linked if "parentNodeFrame" not in rows[k]]
        if missing:
            self.fill(rows, missing)
            reply["authorFrames"] = {
                "frames": {k: rows[k]["parentNodeFrame"] for k in missing if "parentNodeFrame" in rows[k]},
                "world": world_fields(rows, changed=set(missing)),
            }

    def preview(self, entry):
        members = entry.get("members", [])
        linked = [row["id"] for row in members if row.get("parentNode")]
        if not linked:
            return entry
        # Prefab catalog entries are shared across undo and refreshed
        # projects. Derived frames belong only to this observation.
        rows = {row["id"]: dict(row) for row in members}
        self.fill({"": entry["visual"], **rows}, linked)
        if any("parentNodeFrame" not in rows[key] for key in linked):
            raise Problem("attachment_frame", "请在已载入当前骨骼模型的 Windows 工作台中查看组装姿态。")
        return {**entry, "members": list(rows.values())}

    @staticmethod
    def signature(mesh):
        return json.dumps({k: mesh[k] for k in POSE_FIELDS if k in mesh}, sort_keys=True, separators=(",", ":"))

    def resolve(self, signature, nodes):
        # Cache by rig and authored motion, never by entity name or live
        # frame. Remove evicted entries only after collecting this batch.
        frames = {}
        for node in nodes:
            key = (signature, node)
            if key in self.cache:
                frames[node] = self.cache[key]
                self.cache.move_to_end(key)
        missing = [node for node in nodes if node not in frames]
        if not missing:
            return frames
        host = self.session.native
        if not host or not host.player or not host.player.running():
            raise Problem("attachment_frame", "请先在 Windows 工作台中载入场景。")
        subject = {"id": "subject", "mesh": json.loads(signature)}
        for start in range(0, len(missing), 64):
            query = {
                "isolated": True,
                "onlyMotion": True,
                "additions": [subject],
                "motion": {"id": "subject", "nodeFrames": missing[start : start + 64]},
            }
            sample = host.observe(query)["motion"]["nodeFrames"]
            for node, frame in sample.items():
                self.cache[(signature, node)] = frames[node] = frame
            while len(self.cache) > 1024:
                self.cache.popitem(last=False)
        return frames

    def fill(self, rows, linked):
        groups = {}
        fallback = self.session.doc.current["entities"]
        for key in linked:
            row = rows[key]
            row.pop("parentNodeFrame", None)
            parent = rows.get(row["parent"]) or fallback.get(row["parent"])
            if parent and "mesh" in parent:
                token = self.signature(parent["mesh"])
                groups.setdefault(token, {}).setdefault(row["parentNode"], []).append(key)
        for token, nodes in groups.items():
            try:
                frames = self.resolve(token, nodes)
            except (Problem, OSError):
                # Offline documents keep local edits. Any operation needing
                # a missing frame fails in parent_pose before changing data.
                continue
            for name, ids in nodes.items():
                for key in ids:
                    rows[key]["parentNodeFrame"] = frames[name]
