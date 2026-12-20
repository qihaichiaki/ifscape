"""Export one draft hierarchy to a new library asset. Never rewrite its source."""

import os
import re

from toolchain.assets.prefab import extract, write_asset
from toolchain.projects.prefabs import PrefabLibrary, flatten, instance
from toolchain.workspace import locations

from . import resources, writeback
from .document import require


def proposed_name(session, key):
    stem = re.sub(r"[^\w.-]+", "_", key.rsplit("/", 1)[-1]).strip("_.-")[:80] or "object"
    if os.path.isreserved(stem):
        stem = "object_" + stem
    base = "assets/prefabs/" + stem
    taken = {path.casefold() for path in session.versions["resources"]}
    file = base + ".prefab.json"
    suffix = 2
    while file.casefold() in taken:
        file = f"{base}_{suffix:02}.prefab.json"
        suffix += 1
    return file


def prepare(session, args, *, write=False):
    doc = session.doc
    key = args.get("id", session.selection)
    require(session.dimension == "3d", "请先打开三维场景。", "wrong_scene")
    require(isinstance(key, str) and key in doc.rows, "请选择场景对象或实例根。", "prefab_member")
    keep = args.get("keepPlacement", False)
    require(type(keep) is bool, "是否保留位置需要布尔值。")
    if write:
        require(not session.interval and not session.draft, "请先结束反馈回看。", "review_active")
        require(not session.requests, "请先完成当前播放操作。", "viewport_busy")
        require(
            args.get("stamp") == session.stamp and args.get("content") == doc.content,
            "场景或草稿已变化，请重新检查。",
            "source_conflict",
        )
    # Use the authored hierarchy, not the default-filled inspector or live
    # simulation. A moving or scripted prop remains in its edit-time pose.
    parts = {
        item["id"]: (index, path, item)
        for index, row in enumerate(doc.rows.values())
        for path, item in flatten(instance(doc.instances.templates, row))
    }
    tree, mapping = extract(parts, key, keep)
    template = PrefabLibrary(session.project).resolve({"extracted": tree})["extracted"]
    result = {
        "id": key,
        "nodes": len(mapping),
        "scene": doc.scene,
        "stamp": session.stamp,
        "content": doc.content,
        "keepPlacement": keep,
    }
    if not write:
        return {
            **result,
            "revision": session.revision,
            "file": proposed_name(session, key),
            "renamed": {k: v for k, v in mapping.items() if k != v},
        }
    file = args.get("file")
    require(isinstance(file, str) and file, "请填写 assets/ 下的新预制件路径。", "bad_output")
    require(
        file.casefold() not in {path.casefold() for path in session.versions["resources"]},
        "已有同名资源，请使用新文件名。",
        "exists",
        file=file,
    )
    folder = session.folder / "history" / session.project.copy_id
    with locations.lock(folder / "write.lock"):
        writeback.check_version(session.project, session.stamp)
        write_asset(session.project, file, template)
    # The output exists independently of later preview failures. Never
    # silently reload someone else's simultaneous edits as part of this save.
    plan = resources.scan(session, {})
    target = plan["target"] if plan["files"] == [{"path": file, "kind": "added"}] and not plan.get("blocked") else None
    return {"exported": {**result, "file": file, "target": target}}
