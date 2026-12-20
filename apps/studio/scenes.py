"""File-qualified scene identity. Only one document can own pending writes."""

from pathlib import Path

from toolchain.projects.prefabs import origins
from .document import Document, entity_path, require
from .partitions import SceneIndex


def source_address(doc, key, index):
    """The edit pointer uses an ID. The source pointer addresses its sparse owner row."""
    result = {"path": entity_path(key), "index": index}
    member = doc.instances.members.get(key)
    if member:
        result["instance"] = member.summary()
        result["sourcePath"] = f"/entities/{index}" + member.path
        result["origins"] = origins(doc.docs[doc.scene], doc.scene, index, doc.library, member.path)
    return result


class SceneLibrary:
    """Keep a small number of clean undo histories while switching rooms."""

    def __init__(self, session, index=None):
        self.session = session
        self.index = index or SceneIndex(session.project, session.versions)
        session.doc.scene_index = self.index
        self.cache = {}
        self.views = {}
        self.updated = set()
        self.inspected = None

    @property
    def names(self):
        return self.index.names

    def get(self, path):
        s = self.session
        require(isinstance(path, str) and path in self.names, "请选择工程内的场景源文件。", "unknown_scene")
        if path == s.doc.scene:
            return s.doc
        doc = self.cache.get(path)
        if self.inspected and self.inspected.scene == path:
            doc = self.inspected
        if doc is None or not doc.sources_match(s.versions):
            doc = Document(s.project, path, scene_index=self.index)
        require(
            doc.sources_match(s.versions),
            "场景或预制件已在外部修改。请先核对资源更新。",
            "source_conflict",
            file=path,
        )
        self.inspected = doc
        return doc

    def activate(self, doc):
        s = self.session
        path = doc.scene
        if s.doc.scene != path:
            for name, file in doc.files.items():
                require(
                    file.resolve() == file
                    and file.is_file()
                    and file.stat().st_nlink == 1
                    and file.read_bytes() == doc.raw[name],
                    "场景文件已在外部更改。",
                    "source_conflict",
                    file=name,
                )
            for name in doc.instances.hashes:
                file = s.project.path / name
                require(
                    file.resolve() == file and file.is_file() and file.read_bytes() == doc.library.files[name],
                    "预制件已在外部更改。请先核对资源更新。",
                    "source_conflict",
                    file=name,
                )
            self.cache.pop(path, None)
            self.inspected = None
            self.cache[s.doc.scene] = s.doc
            while len(self.cache) > 5:
                self.cache.pop(next(iter(self.cache)))
            doc.scene_index = self.index
            s.doc = doc

    def bootstrap(self):
        # A browser refresh starts from the original compiled archive. Restore
        # prior saves from every room, even if its undo history was evicted.
        files = {}
        for name in sorted(self.updated):
            doc = self.session.doc if name == "game.json" else self.get(name)
            files[name] = doc.docs[name]
        return files

    def list(self, args=None):
        s = self.session
        result = {
            "entry": s.project.game["scene"],
            "editor": s.doc.scene,
            "live": s.route if s.runtime else None,
            "scenes": self.names,
        }
        if args and args.get("partitions") is True:
            result["partitions"] = self.index.listing(s.doc.scene, s.doc.docs[s.doc.scene])
            result["revision"] = s.revision
        return result

    def source(self, args, *, resolve_cell=True, sample=None):
        s = self.session
        frame = s.runtime if sample is None else sample
        path = args.get("scene", frame.get("scene", s.route) if sample is not None else s.route)
        doc = self.get(path)
        scene = doc.docs[path]
        live = frame if frame.get("scene") == path and frame.get("content") == s.doc.content else {}
        result = {
            "scene": path,
            "name": scene.get("name") or Path(path).stem,
            "dimension": "3d" if doc.three else "2d",
            "editor": s.doc.scene == path,
            "entry": s.project.game["scene"] == path,
            "entities": len(doc.current["entities"]),
            "prefabs": len(scene.get("prefabs", {})),
            "content": doc.content,
            "revision": s.revision,
            "instant": {k: live.get(k) for k in ("ticks", "frame", "generation")} if live else None,
        }
        key = args.get("id")
        if key is None:
            return result
        require(isinstance(key, str) and key, "请指定对象 ID。")
        found = key in live.get("entities", {})
        result.update(id=key, present=found)
        if key not in doc.current["entities"]:
            if resolve_cell and "partition" in scene:
                # The declared namespace lets agents resolve even an unloaded
                # cell. A live entity must additionally prove its provenance.
                name, _, local = key.partition("/")
                row = next((r for r in scene["partition"]["cells"] if r["id"] == name), None)
                if local and row:
                    cell = {"id": name, "scene": row["scene"], "entity": local}
                    observed = live["entities"][key].get("cell") if found else None
                    if not found or isinstance(observed, dict) and all(observed.get(k) == v for k, v in cell.items()):
                        child = self.source({"scene": row["scene"], "id": local}, resolve_cell=False, sample=frame)
                        return {**result, "origin": "partition", "cell": cell, "source": child}
            return {**result, "origin": "runtime" if found else "missing"}
        member = doc.instances.members.get(key)
        root = doc.instances.owner(key)
        row = member.local(doc.rows) if member else doc.rows[key]
        index = list(doc.rows).index(root)
        result.update(origin="scene", fields=row, **source_address(doc, key, index))
        if member:
            result["prefab"] = {k: v for k, v in member.inherited.items() if k != "children"}
        return result
