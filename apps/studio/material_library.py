"""Shared surface recipes. Use staged resource adoption for both writes and restores."""

import json
import re

from toolchain.assets.materials import MAPS, problems
from toolchain.build.identity import digest
from toolchain.projects.project import Problem, read_object
from toolchain.workspace import locations
from toolchain.workspace.workspace import guard_project
from . import track_assets
from .document import entity_path, material_slot, require, split


def describe(swatches):
    name = "assets/materials/ceramic.material.json"
    return {
        "read": {"op": "material.read", "args": {"file": name}},
        "list": {"op": "material.read", "args": {"query": "", "offset": 0, "limit": 12}},
        "save": {
            "op": "material.save",
            "args": {
                "file": name,
                "source": None,
                "stamp": "<state.stamp>",
                "material": {"roughness": 0.28},
                "changes": [{"path": "/entities/vase/mesh/materials/*", "value": {"source": name}}],
            },
        },
        "update": "更新已有文件时请传 material.read 的当前 source 摘要。省略 changes 只更新共享文件。",
        "restore": "用 restore 替换 material，值为 previous.receipt。撤销和重做仅作用于场景槽。",
        **(
            {
                "swatches": {
                    "op": "material.swatches",
                    "args": {"items": [{"file": name}], "shape": "sphere", "angle": 0},
                }
            }
            if swatches
            else {}
        ),
    }


def checked(session, value):
    for key, reason in problems(value, library=True):
        raise Problem("invalid_material", f"{key or 'material'}: {reason}", field=key)
    for key in MAPS:
        if name := value.get(key):
            require(
                name.startswith("assets/") and name in session.versions["resources"],
                "请使用已载入的工程贴图。",
                "missing_resource",
                field=key,
                file=name,
            )
    raw = (json.dumps(value, ensure_ascii=False, allow_nan=False, indent=2) + "\n").encode()
    require(len(raw) <= track_assets.LIMIT, "材质超过 512 KiB。", "material_limit")
    return raw


def load(session, name):
    track_assets.name(name, "material")
    expected = session.versions["resources"].get(name)
    require(expected, "找不到已载入的材质。请先检查资源更新。", "missing_resource", file=name)
    path = guard_project(session.project.path / name)
    require(path.is_file() and path.resolve() == path, "材质文件不可用。", "source_conflict", file=name)
    raw, value = track_assets.load(path, "material")
    require(digest(raw) == expected, "材质已在外部修改，请检查资源更新。", "source_conflict", file=name)
    checked(session, value)
    return {"file": name, "source": expected, "material": value}


def previous(session, name, expected):
    """Offer just the last committed write of these bytes, never a caller-provided path."""
    folder = session.folder / "history" / session.project.copy_id
    if not folder.is_dir() or folder.resolve() != folder:
        return
    for archive in sorted(folder.iterdir(), reverse=True):
        if not re.fullmatch(r"\d{15,22}-[a-f0-9]{8}", archive.name) or locations.linked(archive):
            continue
        backup = archive / name
        if not backup.is_file() or backup.resolve() != backup:
            continue
        try:
            saved = archive / "saved.json"
            if not saved.is_file() or locations.linked(saved) or saved.stat().st_size > 8192:
                continue
            receipt = read_object(saved)
            if receipt.get("material") != name or receipt.get("id") != archive.name:
                continue
            info = receipt["files"][name]
            if info["after"] != expected:
                continue
            raw, material = track_assets.load(backup, "material")
            if digest(raw) == info["before"]:
                return {"receipt": archive.name, "source": info["before"]}, raw, material
        except (OSError, KeyError, TypeError, Problem):
            continue


def users(doc, file):
    for entity, row in doc.current["entities"].items():
        for slot, value in (row.get("mesh") or {}).get("materials", {}).items():
            if value.get("source") == file:
                pointer = entity_path(entity) + "/mesh/materials/" + slot.replace("~", "~0").replace("/", "~1")
                yield {"id": entity, "slot": slot, "path": pointer, "overrides": sorted(value.keys() - {"source"})}


def read(session, args):
    require(args.get("stamp", session.stamp) == session.stamp, "材质目录已更新。", "source_conflict")
    meta = {"revision": session.revision, "stamp": session.stamp}
    if "files" in args:
        names = args["files"]
        require(
            args.keys() <= {"files", "stamp"}
            and isinstance(names, list)
            and 0 < len(names) <= 64
            and all(isinstance(name, str) for name in names),
            "请指定 1～64 份材质。",
        )
        return {**meta, "items": [load(session, file) for file in dict.fromkeys(names)]}
    offset, limit = args.get("offset", 0), args.get("limit", 24)
    require(type(offset) is int and offset >= 0 and type(limit) is int and 1 <= limit <= 100, "分页参数无效。")
    if "file" in args:
        require(args.keys() <= {"file", "stamp", "offset", "limit"}, "读取材质时有未知参数。")
        item = load(session, args["file"])
        uses, total = [], 0
        for row in users(session.doc, item["file"]):
            if offset <= total < offset + limit:
                uses.append(row)
            total += 1
        if before := previous(session, item["file"], item["source"]):
            item["previous"] = {**before[0], "material": before[2]}
        return {**meta, **item, "scene": session.doc.scene, "usage": uses, "total": total, "offset": offset}
    query = args.get("query", "")
    require(args.keys() <= {"query", "stamp", "offset", "limit"} and isinstance(query, str), "请提供材质名或路径片段。")
    words = query.casefold().split()
    names = sorted(
        k
        for k in session.versions["resources"]
        if k.startswith("assets/") and k.endswith(".material.json") and all(word in k.casefold() for word in words)
    )
    return {**meta, "offset": offset, "total": len(names), "files": names[offset : offset + limit]}


class Draft(track_assets.Draft):
    def __init__(self, session, args, actor):
        require(
            args.keys() <= {"file", "source", "stamp", "scene", "material", "changes", "restore"},
            "保存共享材质时有未知参数。",
            "invalid_material",
        )
        options = dict(args)
        self.changes = options.pop("changes", None)
        if self.changes is not None:
            require(isinstance(self.changes, list) and 0 < len(self.changes) <= 128, "请选择 1～128 个材质槽。")
            for change in self.changes:
                require(
                    isinstance(change, dict)
                    and change.keys() <= {"path", "value"}
                    and material_slot(split(change.get("path")))
                    and isinstance(change.get("value"), dict)
                    and change["value"].get("source") == options.get("file"),
                    "保存材质时只能在选定槽中引用这一份文件。",
                    "invalid_material_binding",
                )
        if "restore" in options:
            require("material" not in options and not self.changes, "还原共享文件时请勿同时修改材质或场景。")
            receipt = options.pop("restore")
            item = load(session, options.get("file"))
            before = previous(session, item["file"], item["source"])
            require(before and before[0]["receipt"] == receipt, "可还原版本已改变，请重新读取。", "source_conflict")
            options["material"] = before[2]
        super().__init__(session, options, actor, "material", "material", checked)
        if "restore" in args:
            self.payload = before[1]
            self.command["source"] = self.after = digest(self.payload)
        require(self.after != self.before, "材质没有变化。可直接编辑场景中的引用。", "unchanged_resources")

    def preview_document(self, session, index):
        if not self.changes:
            return session.doc
        doc = session.doc.fork(index)
        doc.pending_material = (self.file, self.command["material"])
        try:
            doc.edit({"changes": self.changes, "label": "引用共享材质 " + self.leaf}, self.actor)
        finally:
            del doc.pending_material
        return doc
