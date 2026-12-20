"""Scene references and camera framing scoped to the currently mounted bundle."""

from itertools import product
from math import radians, tan

from toolchain.assets.mesh import ZERO, add, cross, dot, mul, sub, unit
from toolchain.build.identity import digest
from toolchain.projects.project import Problem, parse_object
from toolchain.workspace import locations


def frame_cell(row, camera, aspect):
    """Fit the authored world bounds without loading or running the child.

    Match Scene.fitCamera's padding, orientation and near/far treatment.
    Use a small neighbourhood for cells described by a point.
    """
    target = add(row.get("origin", ZERO), row.get("center", ZERO))
    front = unit(sub(camera["target"], camera["eye"]))
    right = unit(cross(front, camera["up"]))
    up = cross(right, front)
    slope = tan(radians(camera["fov"]) / 2)
    half, far = 0.25, 0
    distance = half / slope
    size = row.get("size", ZERO)
    extent = mul(size, 0.5) if any(size) else (4, 2, 4)
    for corner in product(*[(-n, n) for n in extent]):
        z = dot(corner, front)
        lateral = max(abs(dot(corner, right)) / aspect, abs(dot(corner, up))) * 1.27
        half = max(half, lateral)
        distance = max(distance, lateral / slope - z, camera["near"] * 2 - z)
        far = max(far, z)
    return dict(
        camera,
        eye=list(sub(target, mul(front, distance))),
        target=list(target),
        focus=0,
        height=2 * half,
        far=max(camera["far"], (distance + far) * 1.05),
    ), distance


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
