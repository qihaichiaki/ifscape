"""Publish new immutable placement streams only after the isolated player accepts a draft."""

from copy import copy
import json
from pathlib import PurePosixPath
import re
import time
import uuid

from toolchain.assets.instances import compile_instances
from toolchain.build.identity import digest, fingerprint
from toolchain.projects.project import Problem
from toolchain.workspace import locations
from toolchain.workspace.workspace import guard_project
from . import composition, instance_assets, track_assets, writeback
from .document import DEFAULTS, entity_path, require

FORMAT = "ifscape.scatter/1"
STREAMS, RECIPES = "assets/instances", "art/scatter"


def checked_path(project, name):
    # Names are never supplied by a caller. Reject aliasing of any component
    # even for the author file, which is outside the pack's content identity.
    guard_project(project.path / name)
    path = track_assets.target(project, name, "instances")
    locations.protect_generated(path)
    return path


def available(project, stem):
    names = set()
    for folder in (STREAMS, RECIPES):
        path = checked_path(project, folder)
        if path.exists():
            require(path.is_dir(), "散布目录已被文件占用。", "protected_path", file=folder)
            names.update(track_assets.folded(p.name) for p in path.iterdir())
    index = 1
    while True:
        base = stem if index == 1 else f"{stem}_{index:02}"
        pair = f"{STREAMS}/{base}.instances", f"{RECIPES}/{base}.json"
        if not any(track_assets.folded(PurePosixPath(name).name) in names for name in pair):
            for name in pair:
                checked_path(project, name)
            return pair
        index += 1


def stored(session, key):
    doc = session.doc
    require(isinstance(key, str) and key in doc.rows, "请选择散布实例组。", "unknown_entity")
    row = doc.rows[key]
    mesh = row.get("mesh") or {}
    match = re.fullmatch(r"assets/instances/(grove_[\w-]{1,128})\.instances", mesh.get("instances", ""))
    require(match and not row.get("prefab"), "该对象没有工作台散布配方。", "missing_recipe", id=key)
    require(
        not row.get("parent") and all(row.get(k, v) == v for k, v in DEFAULTS.items()),
        "散布按世界坐标绘制。请先恢复实例组的默认变换与可见性。",
        "moved_instances",
        id=key,
    )
    file, recipe = mesh["instances"], f"{RECIPES}/{match[1]}.json"
    _, source = instance_assets.mounted(session, file)
    path = checked_path(session.project, recipe)
    require(path.is_file() and path.stat().st_nlink == 1, "找不到独立散布配方。", "missing_recipe", file=recipe)
    raw, data = track_assets.load(path, "instances")
    require(
        isinstance(data, dict)
        and data.get("format") == FORMAT
        and data.get("scene") == doc.scene
        and data.get("id") == key
        and data.get("file") == file
        and data.get("source") == source
        and isinstance(data.get("copy"), dict)
        and set(data["copy"]) == {"ids", "scatter"}
        and isinstance(data["copy"]["ids"], list)
        and len(data["copy"]["ids"]) == 1
        and isinstance(data["copy"]["ids"][0], str)
        and isinstance(data["copy"]["scatter"], dict)
        and isinstance(data.get("mesh"), dict)
        and {**data["mesh"], "instances": file} == mesh,
        "实例组、模型或场景与配方不匹配。请从原件重新散布。",
        "recipe_conflict",
        file=recipe,
    )
    return {
        "id": key,
        "file": file,
        "recipeFile": recipe,
        "copy": data["copy"],
        "instances": {"replace": key, "clusterSize": data.get("clusterSize"), "recipeSource": digest(raw)},
    }


def read(session, args):
    require(
        args.keys() <= {"id", "scene"} and args.get("scene", session.doc.scene) == session.doc.scene, "请选择当前场景。"
    )
    result = stored(session, args.get("id", session.selection))
    # Author files may have been hand-edited. Validate the same shape and
    # mounted references used by plan before handing controls to the UI.
    composition.plan(session, {"copy": result["copy"]})
    return {**result, "revision": session.revision, "scene": session.doc.scene}


def proposal(session, plan, recipe, options):
    require(
        isinstance(options, dict) and options.keys() - {"clusterSize"} in (set(), {"replace", "recipeSource"}),
        "请提供 instances 对象。重绘前请先用 instances.read 读取配方。",
    )
    draft = instance_assets.draft(session, plan, {k: v for k, v in options.items() if k == "clusterSize"})
    stem = "grove_" + (re.sub(r"[^\w-]+", "_", plan["pattern"]["pivot"]).strip("_-")[:36] or "group")
    if "replace" in options:
        key = options["replace"]
        previous = stored(session, key)
        require(
            previous["instances"]["recipeSource"] == options["recipeSource"],
            "配方已更改，请重新读取。",
            "recipe_conflict",
        )
        mesh = session.doc.rows[key]["mesh"]
        require(
            previous["copy"]["ids"] == recipe["ids"] and {**draft["mesh"], "instances": previous["file"]} == mesh,
            "原件或材质已改变。请从新原件建立散布组。",
            "recipe_conflict",
        )
    else:
        used = (
            session.doc.origins.keys()
            | session.doc.instances.members.keys()
            | session.runtime.get("entities", {}).keys()
        )
        key = composition.new_id(used, stem)
    file, author = available(session.project, f"{stem}_{draft['sha256'][:10]}")
    ticket = fingerprint([session.stamp, session.doc.content, key, file, recipe, options, draft["sha256"]])
    return {**draft, "ticket": ticket, "file": file, "recipeFile": author, "id": key}


class Candidate:
    kind = "instances"

    def __init__(self, session, args, actor):
        require(
            args.keys() - {"scene"} == {"copy", "instances", "ticket"}
            and args.get("scene", session.doc.scene) == session.doc.scene,
            "请先试算，再提交 copy、instances 和 instanceDraft.ticket。",
        )
        recipe, self.options = args["copy"], args["instances"]
        plan = composition.plan(session, {"copy": recipe})
        info = proposal(session, plan, recipe, self.options)
        require(args["ticket"] == info["ticket"], "工程、配方或目标文件已变动，请重新试算。", "stale_instances")
        self.actor, self.id, self.mesh = actor, info["id"], info["mesh"]
        self.file, self.author = info["file"], info["recipeFile"]
        self.payload = compile_instances(info["source"]["instances"], info["clusterSize"])
        self.after = digest(self.payload)
        document = {
            "format": FORMAT,
            "scene": session.doc.scene,
            "id": self.id,
            "file": self.file,
            "source": self.after,
            "copy": recipe,
            "mesh": self.mesh,
            "clusterSize": info["clusterSize"],
        }
        self.recipe = (json.dumps(document, ensure_ascii=False, indent=2) + "\n").encode()
        require(len(self.recipe) <= track_assets.LIMIT, "配方超过 512 KiB，请精简避让列表。", "instances_limit")
        self.command = {
            "id": self.id,
            "file": self.file,
            "source": self.after,
            "recipeFile": self.author,
            "count": info["count"],
            "local": actor == "ui",
        }

    def preview_document(self, session, index):
        # Document rows and action snapshots are immutable. Fork only the
        # registries that replace() and record() append to during validation.
        doc = copy(session.doc)
        doc.origins, doc.undo, doc.redo = doc.origins.copy(), doc.undo.copy(), doc.redo.copy()
        doc.instances = copy(doc.instances)
        doc.instances.members = doc.instances.members.copy()
        doc.instances.hashes = doc.instances.hashes.copy()
        doc.scene_index = index
        if "replace" in self.options:
            after = {**doc.patch, entity_path(self.id) + "/mesh/instances": self.file}
        else:
            row = {"id": self.id, "mesh": {**self.mesh, "instances": self.file}}
            after = doc.composed([row], [])
        doc.pending_instance = self.file
        try:
            doc.record(after, f"烘焙散布 {self.command['count']} 份", self.actor)
        finally:
            del doc.pending_instance
        doc.undo[-1].selection = (session.selected_ids.copy(), [self.id])
        return doc

    def stage(self, root):
        path = root / ".instances" / PurePosixPath(self.file).name
        locations.install_bytes(path, self.payload)
        return path

    def publish(self, session, stamp):
        project = session.project
        folder = session.folder / "history" / project.copy_id
        key = str(time.time_ns()) + "-" + uuid.uuid4().hex[:8]
        outputs = [(self.author, self.recipe), (self.file, self.payload)]
        receipt = {
            "v": 1,
            "id": key,
            "actor": self.actor,
            "before": session.stamp,
            "after": stamp,
            "files": {name: {"before": None, "after": digest(raw)} for name, raw in outputs},
            "instances": self.file,
            "recipe": self.author,
        }
        with locations.lock(folder / "write.lock"):
            writeback.check_version(project, session.stamp)
            if "replace" in self.options:
                old = stored(session, self.id)
                require(
                    old["instances"]["recipeSource"] == self.options["recipeSource"],
                    "试载期间散布配方已更改。",
                    "recipe_conflict",
                )
            archive = folder / key
            locations.atomic_json(archive / "scope.json", receipt)
            created = []
            try:
                for name, raw in outputs:
                    file = checked_path(project, name)
                    try:
                        locations.install_bytes(file, raw)
                    except FileExistsError as exc:
                        raise Problem("source_conflict", "同名文件已存在，请重新试算。", file=name) from exc
                    created.append((file, raw))
                writeback.check_version(project, stamp)
                for file, raw in created:
                    writeback.verify_file(file, raw, project.path)
                locations.atomic_json(archive / "saved.json", receipt)
            except Exception as error:
                conflicts = []
                for file, raw in reversed(created):
                    try:
                        writeback.verify_file(file, raw, project.path)
                        file.unlink()
                    except (OSError, Problem):
                        conflicts.append(file.name)
                if conflicts:
                    raise Problem("rollback_conflict", "新文件再次变化，请核对文件。", files=conflicts) from error
                raise
        return receipt
