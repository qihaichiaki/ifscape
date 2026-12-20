"""A lazy scene reference index scoped to the currently mounted bundle."""

from toolchain.build.identity import digest
from toolchain.projects.project import Problem, parse_object
from toolchain.workspace import locations


def summary(doc):
    """Keep one record per *file* even when thousands of cells reuse it."""
    if "partition" not in doc:
        return None
    spec = doc["partition"]
    rows = spec.get("cells") if isinstance(spec, dict) else None
    if not isinstance(rows, list):
        raise Problem("invalid_scene", "请检查分区列表。")
    sources = {}
    for row in rows:
        if not isinstance(row, dict) or not all(isinstance(row.get(k), str) for k in ("scene", "id")):
            raise Problem("invalid_scene", "请检查分区名称和场景路径。")
        use = sources.setdefault(row["scene"], {"first": row["id"], "count": 0})
        use["count"] += 1
    return {"cells": len(rows), "sources": sources, "prefetchMiB": spec.get("prefetchMiB", 64)}


class SceneIndex:
    def __init__(self, project, versions):
        self.project = project
        self.cache = {}
        self.hashes = {}
        self.bind(versions)

    def bind(self, versions):
        hashes = versions["resources"]
        self.cache = {k: v for k, v in self.cache.items() if self.hashes[k] == hashes.get(k)}
        self.hashes = hashes
        self.names = sorted(k for k in hashes if k.startswith("scenes/") and k.endswith(".json"))
        self.parents = None

    def get(self, name):
        if name not in self.cache:
            if name not in self.hashes or not name.startswith("scenes/") or not name.endswith(".json"):
                raise Problem("unknown_scene", "分区来源不在当前工程版本内。", file=name)
            file = self.project.path / name
            if not (
                file.resolve() == file and file.is_file() and not locations.linked(file) and file.stat().st_nlink == 1
            ):
                raise Problem("source_conflict", "无法安全读取分区来源。", file=name)
            raw = file.read_bytes()
            if digest(raw) != self.hashes[name]:
                raise Problem("source_conflict", "场景文件已在外部更改。请先核对资源更新。", file=name)
            self.cache[name] = summary(parse_object(raw, name))
        return self.cache[name]

    def listing(self, scene, draft):
        result = {}
        for name in self.names:
            spec = summary(draft) if name == scene else self.get(name)
            if spec is not None:
                result[name] = spec
        return result

    def check_root(self, scene):
        # Check what the other direction of the edge means before promoting
        # a standalone scene into a host, including during undo or recovery.
        if self.parents is None:
            parents = {}
            for name in self.names:
                spec = self.get(name)
                if spec:
                    for child in spec["sources"]:
                        parents.setdefault(child, name)
            self.parents = parents
        if scene in self.parents:
            parent = self.parents[scene]
            raise Problem(
                "nested_partition", f"{scene} 已用作 {parent} 的分区来源，不能再嵌套分区。", file=scene, parent=parent
            )
