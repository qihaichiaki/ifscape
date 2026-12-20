"""Inspect, stage and reverse project assets using the SDK's reference graph."""

from __future__ import annotations

from pathlib import Path
import re
import shutil
import tempfile

from toolchain.assets.audit import Audit
from toolchain.assets.dependencies import Dependencies
from toolchain.assets.relocate import Plan
from toolchain.assets.relocate_paths import conflict
from toolchain.assets.relocate_refs import write_candidate
from toolchain.assets.relocate_store import history
from toolchain.build.content import sha256
from toolchain.build.identity import fingerprint, identify
from toolchain.projects.project import Project, Problem, read_object, scratch_dir
from toolchain.projects.validate import validate
from toolchain.workspace import locations
from toolchain.workspace.workspace import policy

from . import resources
from .document import require


def describe():
    return {
        "list": {"op": "resources.list", "args": {"folder": "assets", "query": "", "limit": 50}},
        "usage": {"op": "resources.why", "args": {"file": "assets/wall.glb"}},
        "reload": {
            "op": "resources.reload",
            "args": {"target": "<target from resources.scan>", "replay": True},
            "direct": {
                "stamp": "<mounted stamp>",
                "changed": {"assets/scripts/main.lua": "<SHA-256 of the bytes written>"},
                "replay": True,
            },
            "changes": "Instead of target, provide every changed path (up to 32). Mark deleted or renamed old paths null.",
            "windows": "Add preserve (1–32 JSON Pointers such as /state) to reject replay changes at the current tick.",
        },
        "move": {"op": "resources.plan", "args": {"source": "assets/wall.glb", "target": "assets/kit/wall.glb"}},
        "undo": {"op": "resources.plan", "args": {"undo": "<receipt from resources.moves>"}},
        "apply": "Send the same intent, stamp and planHash to resources.move in a connected Studio session.",
        "history": "If resetHistory lists scenes, review them and pass resetHistory=true. Move receipts are separate.",
        "scope": "Saved files only. Save the scene draft before moving any asset.",
    }


def page(args):
    start, count = args.get("offset", 0), args.get("limit", 30)
    require(type(start) is int and start >= 0 and type(count) is int and 1 <= count <= 100, "请核对分页范围。")
    return slice(start, start + count)


def current(session):
    project = Project.load(str(session.project.path))
    require(
        identify(project) == session.versions,
        "工程已有外部修改，请先检查资源更新。",
        "source_conflict",
    )
    return project


def listing(session, args):
    require(args.keys() <= {"folder", "query", "offset", "limit"}, "请选择目录和分页范围。")
    folder, query = args.get("folder", "assets"), args.get("query", "")
    require(
        isinstance(query, str) and isinstance(folder, str) and (folder == "assets" or folder.startswith("assets/")),
        "请选择工程资源目录。",
    )
    selection = page(args)
    prefix = folder + "/"
    terms = query.casefold().split()
    found = {}
    for group in ("resources", "scripts"):
        for name in session.versions[group]:
            if not name.startswith(prefix):
                continue
            if terms:
                if not all(term in name.casefold() for term in terms):
                    continue
                path = name
            else:
                path = prefix + name[len(prefix) :].partition("/")[0]
            if path not in found:
                found[path] = dict(file=path, directory=path != name, count=0)
            found[path]["count"] += 1
    keys = sorted(found, key=lambda key: (not found[key]["directory"], key.casefold()))
    return dict(
        items=[found[key] for key in keys[selection]], total=len(keys), folder=folder, revision=session.revision
    )


def usage(session, args):
    require(args.keys() <= {"file", "offset", "limit"}, "请选择文件和分页范围。")
    file = args.get("file")
    require(
        isinstance(file, str)
        and file.startswith("assets/")
        and (file in session.versions["resources"] or file in session.versions["scripts"]),
        "请选择已挂载的资源。",
        "missing_resource",
    )
    selection = page(args)
    # The read-only browser describes the mounted version. Keep only the
    # current graph. Every move, by contrast, rebuilds the SDK's disk plan.
    entry = getattr(session, "asset_index", None)
    version = session.project.copy_id, session.stamp
    if not entry or entry[0] != version:
        graph = Dependencies(session.project)
        current(session)
        session.asset_index = version, Audit(graph, {}, {}, top=20)
    audit = session.asset_index[1]
    graph = audit.g
    why = audit.why(file)
    refs = sorted(graph.reverse[file])
    dependencies = sorted(edge for edge in graph.references if edge.source == file)
    owners = {}

    def row(edge):
        result = edge.json()
        match = re.match(r"/entities/(\d+)(?:/|$)", edge.at)
        if match and edge.source in graph.scenes:
            if edge.source not in owners:
                source = policy().guard_project(session.project.path / edge.source)
                require(
                    sha256(source) == session.versions["resources"][edge.source],
                    "场景文件已变化。请先检查资源更新。",
                    "source_conflict",
                )
                owners[edge.source] = read_object(source)["entities"]
            entities = owners[edge.source]
            index = int(match[1])
            if index < len(entities):
                result["entity"] = entities[index]["id"]
        return result

    why.update(
        references=[row(edge) for edge in refs[selection]],
        dependencies=[edge.json() for edge in dependencies[selection]],
        dependencyCount=len(dependencies),
        sceneCount=len(why["scenes"]),
        scenes=why["scenes"][selection],
        draft=bool(session.doc.overrides),
        issues=graph.issues[selection],
        issueCount=len(graph.issues),
        revision=session.revision,
        stamp=session.stamp,
    )
    return why


def moves(session, args):
    """Index bounded summaries. The SDK verifies all bytes again before an undo."""
    require(args.keys() <= {"limit", "offset"}, "请指定分页范围。")
    selection = page(args)
    root = locations.location("studio") / "history" / session.project.copy_id / "moves"
    rules = policy()
    rules.guard(root)
    require(not locations.overlap(root, session.project.path), "请将工作台历史放在工程目录之外。", "bad_history")
    rows = []
    if root.is_dir():
        for folder in root.iterdir():
            if not re.fullmatch("[0-9a-f]{64}", folder.name):
                continue
            try:
                file = rules.guard(folder / "complete")
                if file.is_file():
                    rows.append((file.stat().st_mtime_ns, folder.name))
            except (OSError, Problem):
                continue
    items = []
    for _, receipt in sorted(rows, reverse=True)[selection]:
        try:
            scope = read_object(rules.guard(root / receipt / "scope.json"))
            if (
                fingerprint(scope) != receipt
                or scope.get("project") != session.project.id
                or scope.get("copy") != session.project.copy_id
            ):
                continue
            source, target = next(iter(scope["moves"].items()))
            items.append(
                dict(
                    receipt=receipt,
                    source=source,
                    target=target,
                    count=len(scope["moves"]),
                    created=scope["created"] // 1_000_000,
                )
            )
        except (KeyError, AttributeError, TypeError, StopIteration, OSError, Problem):
            continue
    return dict(items=items, total=len(rows), revision=session.revision)


def intent(session, args):
    source, target, undo = (args.get(key) for key in ("source", "target", "undo"))
    if "undo" in args:
        require(isinstance(undo, str) and "source" not in args and "target" not in args, "请单独指定撤销回执。")
    else:
        require(isinstance(source, str) and isinstance(target, str), "请指定资源原路径与新路径。")
    return Plan(current(session), source, target, undo=undo)


def reset_scenes(session, plan):
    """Keep unrelated actions, including those in other open scene documents."""
    changed = plan.moves.keys() | plan.edits.keys()
    return sorted(
        doc.scene
        for doc in [session.doc, *session.library.cache.values()]
        if (doc.undo or doc.redo)
        and (changed.intersection(doc.source_hashes) or resources.used_in_history(doc, plan.moves.keys()))
    )


def preview(session, args):
    require(args.keys() <= {"source", "target", "undo", "offset", "limit"}, "请提供移动路径或撤销回执。")
    selection = page(args)
    plan = intent(session, args)
    summary = plan.report(full=True)
    for key in ("moves", "references", "blockers"):
        summary[key] = summary[key][selection]
    return dict(
        plan=summary,
        stamp=session.stamp,
        revision=session.revision,
        draft=bool(session.doc.overrides),
        resetHistory=reset_scenes(session, plan),
    )


class Proposal:
    """Run the regular resource reload on a private copy before touching originals."""

    plan = None

    def snapshot(self, root: Path):
        plan, inputs = self.plan, self.inputs
        moves = plan.moves if plan else {}
        edits = plan.edits if plan else {}
        restore = history(inputs) / "moves" / plan.undo / "originals" if plan and plan.undo else None
        for name in inputs:
            # Authoring recipes are checked by the SDK. They never enter a game pack.
            if name.startswith("art/"):
                continue
            target = moves.get(name, name)
            dest = root / target
            dest.parent.mkdir(parents=True, exist_ok=True)
            source = inputs.path(name)
            changes = edits.get(name)
            expected = inputs.hashes[name]
            if restore and (name in moves or changes):
                source = inputs.rules.guard(restore / target)
                expected = plan.saved["before"][target]
                changes = None
            # Verify the exact bytes the player will run, including scripts.
            # Rewrite only a verified, private copy of any mutable source.
            private = root / ".rewrite" if changes else dest
            with source.open("rb") as reader, private.open("xb") as output:
                shutil.copyfileobj(reader, output)
            if sha256(private) != expected:
                raise conflict(name)
            if changes:
                with dest.open("xb") as stream:
                    write_candidate(private, name, stream, changes)
                private.unlink()

    def prepare(self, session):
        with tempfile.TemporaryDirectory(prefix="studio-assets-", dir=scratch_dir()) as name:
            root = Path(name).resolve()
            locations.protect_generated(root)
            require(not locations.overlap(root, session.project.path), "临时目录不能与当前工程重叠。", "protected_path")
            self.snapshot(root)
            trial = Project.load(str(root))
            try:
                pending = resources.Pending(
                    session,
                    {"resetHistory": True},
                    preview=trial,
                    reset=self.reset,
                    open_scene=getattr(self, "open_scene", None),
                )
            except Problem as exc:
                if exc.code == "invalid_resources":
                    # A stale scene elsewhere in the game can also block a
                    # new model. Do not blame the conversion for old errors.
                    original = validate(session.project)["issues"]
                    issues = exc.details.get("issues", [])
                    if issues and all(issue in original for issue in issues):
                        raise Problem(
                            "existing_issues", "以下问题在原工程中已存在。请先修复并刷新资源。", issues=issues
                        ) from exc
                raise
            pending.management = self
            pending.command["assetOperation"] = True
            pending.build(session)
        return pending


class Move(Proposal):
    def __init__(self, session, args):
        require(
            args.keys() <= {"source", "target", "undo", "stamp", "planHash", "resetHistory"},
            "请按预演结果提交移动或撤销请求。",
        )
        require(args.get("stamp") == session.stamp, "请重新预演本次移动。", "stale_plan")
        require(not session.doc.overrides, "请先保存场景草稿，再移动文件。", "unsaved_changes")
        self.plan = plan = intent(session, args)
        self.inputs = plan.inputs
        require(plan.hash == args.get("planHash"), "资源或引用已变化，请重新预演。", "stale_plan")
        require(not plan.blocked, "请先处理阻塞引用。", "move_blocked", blockers=plan.blocked[:20])
        self.reset = reset_scenes(session, plan)
        require(
            not self.reset or args.get("resetHistory") is True,
            "请确认重置受影响场景的撤销历史。",
            "history_reset_required",
            scenes=self.reset,
        )
        self.args = args

    def publish(self, session, target):
        # Never trust edits or file lists supplied by a browser. Validate both
        # the GUI's hash and a fresh SDK plan after the private game has opened.
        result = intent(session, self.args).apply(self.plan.hash)
        return {**result, "kind": "move", "count": len(self.plan.moves), "stamp": target}
