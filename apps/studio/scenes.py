"""File-qualified scene identity. Only one document can own pending writes."""

from pathlib import Path

from .document import Document, entity_path, require


class SceneLibrary:
    """Keep a small number of clean undo histories while switching rooms."""

    def __init__(self, session):
        self.session = session
        self.names = sorted(k for k in session.versions["resources"] if k.startswith("scenes/") and k.endswith(".json"))
        self.cache = {}
        self.views = {}
        self.updated = set()
        self.inspected = None

    def get(self, path):
        s = self.session
        require(isinstance(path, str) and path in self.names, "请选择工程内的场景源文件。", "unknown_scene")
        if path == s.doc.scene:
            return s.doc
        doc = self.cache.get(path)
        if self.inspected and self.inspected.scene == path:
            doc = self.inspected
        if doc is None or any(s.versions["resources"].get(k) != v for k, v in doc.hashes.items()):
            doc = Document(s.project, path)
        require(
            all(s.versions["resources"].get(k) == v for k, v in doc.hashes.items()),
            "场景已在外部修改。请在新会话中核对。",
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
            self.cache.pop(path, None)
            self.inspected = None
            self.cache[s.doc.scene] = s.doc
            while len(self.cache) > 5:
                self.cache.pop(next(iter(self.cache)))
            s.doc = doc

    def bootstrap(self):
        # A browser refresh starts from the original compiled archive. Restore
        # prior saves from every room, even if its undo history was evicted.
        files = {}
        for name in sorted(self.updated):
            doc = self.session.doc if name == "game.json" else self.get(name)
            files[name] = doc.docs[name]
        return files

    def list(self):
        s = self.session
        return {
            "entry": s.project.game["scene"],
            "editor": s.doc.scene,
            "live": s.route if s.runtime else None,
            "scenes": self.names,
        }

    def source(self, args):
        s = self.session
        path = args.get("scene", s.route)
        doc = self.get(path)
        scene = doc.docs[path]
        live = s.runtime if s.runtime.get("scene") == path and s.runtime.get("content") == s.doc.content else {}
        result = {
            "scene": path,
            "name": scene.get("name") or Path(path).stem,
            "dimension": "3d" if doc.three else "2d",
            "editor": s.doc.scene == path,
            "entry": s.project.game["scene"] == path,
            "entities": len(doc.rows),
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
        if key not in doc.rows:
            return {**result, "origin": "runtime" if found else "missing"}
        row = doc.rows[key]
        result.update(
            origin="scene",
            path=entity_path(key),
            index=list(doc.rows).index(key),
            fields=row,
        )
        if row.get("prefab"):
            result["prefab"] = scene["prefabs"][row["prefab"]]
        return result
