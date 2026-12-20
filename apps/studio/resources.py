"""Stage a checked resource snapshot without replacing a live build or editing project files."""

from pathlib import Path
import re
import secrets
import shutil
import tempfile

from toolchain.build.build import sha256, stage
from toolchain.build.identity import fingerprint, identify
from toolchain.projects.project import Problem, Project, scratch_dir
from toolchain.projects.validate import validate
from toolchain.workspace import locations
from toolchain.workspace.workspace import policy
from . import composition, continuity, lighting, writeback
from .bounds import model_info
from .document import Addition, Document, require
from .partitions import SceneIndex
from .scenes import SceneLibrary


MEDIA = {".wav", ".ogg", ".png", ".jpg", ".jpeg"}


def media_tag(digest):
    # Cache key for browser-resident media, independent of scene edits.
    # The server still checks the complete digest on every request.
    return digest[:16]


def files(project, versions, *, previous=None):
    """Only list mounted assets. Hidden and linked inputs must not leak into the palette."""
    mounted = {**versions["resources"], **versions["scripts"]}
    models = {}
    if previous:
        # The palette reads only the model header. A new script or external
        # texture cannot change it. Keep only this session's accepted rows.
        old = previous.versions["resources"]
        models = {
            row["path"]: row
            for row in previous.files
            if row["type"] in ("glb", "gltf")
            and "clips" in row
            and row["path"] in old
            and old[row["path"]] == mounted.get(row["path"])
        }
    rules = policy()
    paths = [
        (name, item, info.st_size)
        for folder in ("assets", "scenes", "src")
        for name, item, info in rules.project_files(project.path / folder)
        if name in mounted or folder == "src"
    ]
    headers = {}
    for name, item, size in sorted(paths):
        suffix = item.suffix.lower()
        if suffix in MEDIA or suffix == ".instances":
            if not name.startswith("assets/"):
                continue
        elif suffix not in (".glb", ".gltf", *lighting.FORMATS, ".json", ".lua", ".cpp", ".hpp", ".h"):
            continue
        if name in models and models[name]["bytes"] == size:
            yield models[name]
            continue
        # Reuse only a header already read in this pass. Relative texture
        # references depend on its directory and terrain LOD on the suffix.
        key = None
        if suffix in (".glb", ".gltf") and name in mounted:
            key = (mounted[name], item.parent, suffix, item.stem.endswith("_far"), size)
            if key in headers:
                yield {**headers[key], "path": name}
                continue
        # These formats need a content read after sorting. Recheck
        # their location before opening an external model or lighting file.
        if suffix in (".glb", ".gltf", *lighting.FORMATS):
            try:
                rules.guard_project(item)
            except (OSError, Problem):
                continue
        row = {
            "path": name,
            "type": suffix[1:],
            "bytes": size,
            **({"mediaTag": media_tag(mounted[name])} if suffix in MEDIA else {}),
            **(model_info(item, root=project.path) if suffix in (".glb", ".gltf") else {}),
            **(lighting.info(item, project.path) if suffix in lighting.FORMATS else {}),
        }
        if key:
            headers[key] = row
        yield row


def program(binary, files):
    return {name: sha256(binary / name) for name in files} if binary else {}


def reviewed_changes(session, args):
    """The caller knows the exact bytes it wrote. Never open a supplied path."""
    if "changed" not in args:
        return None
    changed = args["changed"]
    require(
        "target" not in args and isinstance(changed, dict) and 1 <= len(changed) <= 32,
        "changed 需要 1 至 32 个文件，请勿与 target 同时使用。",
        "invalid_changes",
    )
    require(
        args.get("stamp") == session.stamp,
        "挂载版本已变动。请核对当前 stamp 和 revision 后重新提交。",
        "stale_resources",
    )
    checked = {}
    for name, value in changed.items():
        require(
            isinstance(name, str)
            and len(name) <= 1024
            and (name == "game.json" or name.startswith(("assets/", "scenes/")))
            and not any(part in ("", ".", "..") for part in name.split("/"))
            and "\\" not in name,
            "请使用工程内的 game.json、assets/ 或 scenes/ 文件路径。原生源码改动需要重新构建。",
            "invalid_changes",
        )
        require(
            value is None or isinstance(value, str) and re.fullmatch("[a-fA-F0-9]{64}", value),
            f"{name} 需要实际文件字节的 SHA-256，删除文件请填 null。",
            "invalid_changes",
            path=name,
        )
        checked[name] = value.lower() if value else None
    return checked


def check_changes(reviewed, names, before, after):
    # names contains every change, independently of the visible scan page.
    rename = "改名时，请将旧路径设为 null，并给出新路径的 SHA-256。"
    for name in names:
        if name not in reviewed:
            action = "删除" if name not in after else "新增" if name not in before else "修改"
            raise Problem("stale_resources", f"发现未确认的{action}，{name}。{rename}", path=name, reason="unexpected")
    for name, expected in reviewed.items():
        if name not in names:
            raise Problem(
                "stale_resources", f"{name} 没有对应的改动，请核对路径与大小写。", path=name, reason="unchanged"
            )
        if name not in after and expected is not None:
            raise Problem("stale_resources", f"{name} 已被删除。{rename}", path=name, reason="deleted")
        if expected is None and name in after:
            raise Problem("stale_resources", f"{name} 仍然存在，请核对删除操作。", path=name, reason="not_deleted")
        if after.get(name) != expected:
            raise Problem(
                "stale_resources", f"{name} 与提交的 SHA-256 不符，请核对文件字节。", path=name, reason="digest"
            )


def scan(session, args, versions=None, *, reviewed=None):
    offset, limit = args.get("offset", 0), args.get("limit", 80)
    require(type(offset) is int and offset >= 0 and type(limit) is int and 0 < limit <= 200, "请检查分页范围。")
    old = session.versions
    versions = versions or identify(session.project)
    before = {**old["resources"], **old["scripts"]}
    after = {**versions["resources"], **versions["scripts"]}
    names = sorted(k for k in before.keys() | after.keys() if before.get(k) != after.get(k))
    kinds = ["added" if k not in before else "removed" if k not in after else "changed" for k in names]
    docs = [session.doc, *session.library.cache.values()]
    reset = [doc.scene for doc in docs if (doc.undo or doc.redo) and not doc.sources_match(versions)]
    result = {
        "revision": session.revision,
        "stamp": session.stamp,
        "target": fingerprint(versions),
        "total": len(names),
        "counts": {kind: kinds.count(kind) for kind in ("added", "removed", "changed")},
        "files": [{"path": names[i], "kind": kinds[i]} for i in range(offset, min(offset + limit, len(names)))],
        "resetHistory": reset,
        "draft": len(session.doc.overrides),
    }
    blocked = None
    if any(old[key] != versions[key] for key in ("engine", "engineSha256", "codeSha256")):
        blocked = ("rebuild_required", "引擎或 C++ 源码已变动。请重新构建并打开工作台。")
    elif not session.doc.sources_match(versions) and session.doc.overrides:
        blocked = ("source_conflict", "工程配置、当前场景或引用的预制件已在外部修改。请先核对草稿和外部版本。")
    elif session.doc.scene not in after:
        blocked = ("missing_scene", "编辑中的场景已被移走。请先打开其他场景或恢复源文件。")
    if blocked:
        result["blocked"] = {"code": blocked[0], "message": blocked[1]}
    elif reviewed is not None:
        check_changes(reviewed, names, before, after)
    return result


def referenced(value, removed):
    if isinstance(value, str):
        return value in removed
    if isinstance(value, Addition):
        return referenced(value.row, removed)
    if isinstance(value, dict):
        return any(referenced(v, removed) for v in value.values())
    return isinstance(value, list) and any(referenced(v, removed) for v in value)


def used_in_history(doc, removed):
    return (
        referenced(doc.first, removed)
        or any(referenced(a.before, removed) for a in doc.undo)
        or any(referenced(a.after, removed) for a in doc.redo)
    )


def check_history(doc, removed, *, scene_index=None, graph_changed=False, verified_assets=None):
    """Deleting an asset used only by an undo or redo must not strand that action."""
    doc.check(doc.docs, scene_index=scene_index, verified_assets=verified_assets)
    if not (removed or graph_changed) or not (doc.undo or doc.redo):
        return
    initial = bool(removed) and referenced(doc.first, removed)
    checked = set()
    for actions, direction in ((doc.undo, "before"), (doc.redo, "after")):
        for action in reversed(actions):
            patch = getattr(action, direction)
            # An empty patch can also restore a host after a saved removal.
            # Do not revalidate the same graph for every unrelated transform.
            graph = patch.get("/partition", doc.first[doc.scene].get("partition"))
            if (
                initial
                or (graph_changed and graph and id(graph) not in checked)
                or (removed and referenced(patch, removed))
            ):
                try:
                    doc.materialize(patch, scene_index=scene_index)
                    checked.add(id(graph))
                except Problem as exc:
                    raise Problem(
                        "history_conflict",
                        "撤销或重做仍需已移走的资源。请先恢复对应文件。",
                        scene=doc.scene,
                        action=action.label,
                        issues=exc.details.get("issues", []),
                    ) from exc


class Pending:
    """The existing player and document remain authoritative until the browser can boot this pack."""

    def __init__(self, session, args, candidate=None, *, preview=None, reset=(), open_scene=None):
        self.preserve = continuity.selection(args, session.target)
        self.mismatch = None
        reviewed = reviewed_changes(session, args)
        versions = self.versions = identify(preview or session.project)
        self.management = None
        self.preload = ()
        self.candidate = candidate
        if candidate:
            require(versions == session.versions, "工程已有外部改动，请先检查资源更新。", "source_conflict")
            versions["resources"][candidate.file] = candidate.after
        plan = scan(session, {}, versions, reviewed=reviewed)
        self.target = plan["target"]
        self.revision = plan["revision"]
        require(
            candidate or preview or reviewed or args.get("target") == self.target,
            "资源又有变动，请重新检查。",
            "stale_resources",
        )
        if "blocked" in plan:
            error = plan["blocked"]
            raise Problem(error["code"], error["message"])
        require(self.target != session.stamp, "工程资源没有变化。", "unchanged_resources")
        require(
            not plan["resetHistory"] or args.get("resetHistory") is True,
            "外部修改会重置对应文件的撤销历史，请先核对。",
            "history_reset_required",
            scenes=plan["resetHistory"],
        )
        require(type(args.get("replay", False)) is bool, "重播选项无效。")
        project = self.project = preview or Project.load(str(session.project.path))
        require(
            project.id == session.project.id and ("script" in project.game) == ("script" in session.project.game),
            "工程 ID 或脚本入口模式已变动。请重新构建并打开工作台。",
            "rebuild_required",
        )
        # Only this refresh may reuse its just-scanned, checked asset names.
        # Unpublished replacements and private project copies have different
        # disk layouts. Keep their normal per-reference verification.
        names = None
        if not candidate and not preview:
            names = frozenset(
                name for group in ("resources", "scripts") for name in versions[group] if name.startswith("assets/")
            )
        report = validate(project, mounted_assets=names)
        require(report["ok"], "更新后的工程未通过校验。", "invalid_resources", issues=report["issues"][:8])
        self.index = SceneIndex(project, versions)
        self.doc = (
            Document(project, open_scene, scene_index=self.index)
            if open_scene
            else (
                session.doc
                if session.doc.scene not in reset and session.doc.sources_match(versions)
                else Document(project, session.doc.scene, scene_index=self.index)
            )
        )
        require(self.doc.sources_match(versions), "装入资源期间场景或预制件已更改，请再次扫描。", "source_conflict")
        self.cache = {k: d for k, d in session.library.cache.items() if k not in reset and d.sources_match(versions)}
        if open_scene:
            self.cache.pop(open_scene, None)
        removed = session.versions["resources"].keys() - versions["resources"].keys()
        graph_changed = any(
            self.index.hashes[name] != session.versions["resources"].get(name) for name in self.index.names
        )
        for doc in [self.doc, *self.cache.values()]:
            check_history(
                doc,
                removed,
                scene_index=self.index,
                graph_changed=graph_changed,
                verified_assets=names if doc.project.path == project.path else None,
            )
        if candidate:
            if candidate.kind in ("instances", "material"):
                self.doc = candidate.preview_document(session, self.index)
            updated = {f["path"]: f for f in session.files}
            updated[candidate.file] = {
                "path": candidate.file,
                "type": Path(candidate.file).suffix[1:],
                "bytes": len(candidate.payload),
            }
            self.files = [updated[k] for k in sorted(updated)]
        else:
            self.files = list(files(project, versions, previous=session))
        self.catalog = composition.catalog(self.doc, self.files) if self.doc.three else {}
        self.key = secrets.token_hex(16)
        self.command = {
            "key": self.key,
            "revision": self.revision,
            "target": self.target,
            "scene": self.doc.scene,
            **({"fromScene": session.doc.scene} if open_scene else {}),
            "seed": self.doc.docs["game.json"].get("seed", 1),
            "replay": args.get("replay", False),
            "count": plan["total"],
        }
        if candidate:
            self.command[candidate.kind] = candidate.command
            if candidate.kind in ("instances", "material") and session.target == "web":
                self.command["draftFiles"] = self.doc.docs

    def build(self, session):
        if session.native and session.native.spare and not self.candidate:
            try:
                return self._pack(session, reuse=True)
            except (OSError, ValueError):
                # A damaged or locked spare must never block a clean reload.
                pass
        self._pack(session)

    def _pack(self, session, *, reuse=False):
        self.work = tempfile.TemporaryDirectory(prefix="studio-reload-", dir=scratch_dir(), ignore_cleanup_errors=True)
        root = Path(self.work.name).resolve()
        try:
            locations.protect_generated(root)
            require(not root.is_relative_to(self.project.path), "临时目录不能设在当前工程中。", "protected_path")
            if reuse:
                session.native.seed(root)
            receipt = {}
            source = self.candidate.stage(root) if self.candidate else None
            stage(self.project, root, session.target, dev=True, receipt=receipt, sequence=source)
            require(receipt["versions"] == self.versions, "打包期间资源有变动，请重新检查。", "stale_resources")
            self.staged = receipt["files"]
            self.binary = root / "bin"
            for name, digest in session.program.items():
                target = self.binary / name
                shutil.copyfile(session.binary / name, target)
                require(sha256(target) == digest, "玩家程序已更改，请重新打开工作台。", "rebuild_required")
        except Exception:
            self.work.cleanup()
            raise

    def check_state(self, before, after):
        self.mismatch = self.mismatch or continuity.compare(self.preserve, before, after)
        self.raise_mismatch()

    def raise_mismatch(self):
        if self.mismatch:
            raise continuity.mismatch(self.mismatch)

    def accept(self, session, key):
        require(self.key == key and self.revision == session.revision, "候选包已过期。", "stale_resources")
        if self.management:
            # Commit the reviewed bytes only after the candidate drew a frame.
            # Rebind document readers to the actual project, never the private copy.
            session.asset_update = self.management.publish(session, self.target)
            self.project = Project.load(str(session.project.path))
            require(
                identify(self.project) == self.versions,
                "文件已写入，版本又有变化。请检查资源更新。",
                "stale_resources",
                change=session.asset_update,
            )
            self.index = SceneIndex(self.project, self.versions)
            if self.doc is not session.doc:
                self.doc = Document(self.project, self.doc.scene, scene_index=self.index)
            recent = writeback.recent(self.project, self.target, session.folder)
        elif self.candidate:
            recent = self.candidate.publish(session, self.target)
        else:
            require(identify(self.project) == self.versions, "试载期间源文件已变化，请重新检查。", "stale_resources")
            recent = writeback.recent(self.project, self.target, session.folder)
        changed = self.doc is not session.doc
        previous = session.bundle
        session.bundle, session.pending_resources = self.work, None
        session.binary, session.versions, session.stamp = self.binary, self.versions, self.target
        session.asset_index = None
        session.project, session.doc = self.project, self.doc
        session.files, session.catalog = self.files, self.catalog
        library = SceneLibrary(session, self.index)
        library.cache = self.cache
        library.views = {k: v for k, v in session.library.views.items() if k in library.names}
        session.library = library
        session.recent, session.notice = recent, ""
        session.scene_epoch += 1
        session.resource_epoch += 1
        session.runtime, session.trace, session.metrics = {}, {}, {}
        session.failed_preview = session.published = session.candidate = None
        if changed:
            dimension = "3d" if self.doc.three else "2d"
            if "fromScene" in self.command:
                session.editor_arrival = {}
                session.dimension = dimension
                session.visit(self.doc.scene, editing=True)
            elif dimension != session.dimension:
                library.views.pop(self.doc.scene, None)
                session.dimension = dimension
                session.visit(self.doc.scene, editing=True)
            if "fromScene" in self.command:
                session.reconcile(["actor"] if "actor" in self.doc.rows else [])
            elif self.candidate and self.candidate.kind == "instances":
                session.reconcile([self.candidate.id])
            else:
                session.reconcile(session.selected_ids)
        # A native player using this very bundle still has the executable
        # open. NativeHost retires that process and then frees the directory.
        if previous and previous is not getattr(session.native, "work", None):
            previous.cleanup()
