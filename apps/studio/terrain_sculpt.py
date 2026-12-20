"""A complete stroke list describes the draft. Reuse is an acceleration only."""

from base64 import b64encode
from copy import deepcopy
from uuid import uuid4

from toolchain.build.identity import fingerprint
from toolchain.projects.project import Problem
from toolchain.workspace import locations

from . import terrain
from .document import require
from .terrain_tiles import Grid, output_paths


def scope(session):
    return session.stamp, session.doc.scene, session.doc.content, session.scene_epoch


class Draft:
    def __init__(self, session, recipe):
        self.key = uuid4().hex
        self.scope = scope(session)
        self.grid = Grid(session, recipe)
        self.colors = [
            "#" + bytes(int(x + 0.5) for x in layer[0].mean(axis=(0, 1))).hex() for layer in self.grid.surface.channels
        ]
        self.suggestion = terrain.available(session.project, self.grid.base[7:])
        self.ticket = self.viewport = None
        self.owner = "cli"
        self.strokes = []
        self.layout = False
        self.batch = None
        self.offer = self.camera = self.out = None

    @property
    def basis(self):
        return fingerprint([self.key, self.ticket])

    def close(self):
        if self.viewport:
            self.viewport.close()
            self.viewport = None

    def raster(self, strokes):
        self.grid.editor.set(strokes)
        self.grid.contacts.update()
        if self.viewport:
            self.viewport.invalidate(self.grid.editor.updated)

    def draw(self, strokes, replant=None):
        groves = self.grid.groves
        self.raster(strokes)
        try:
            groves.update(groves.chosen if replant is None else replant, strokes)
        except Exception:
            # A strict scatter recipe may have no legal sites after sculpting.
            # Keep both the last accepted raster and its exact placement streams.
            self.raster(self.strokes)
            raise

    def plan(self, session, args, *, write=False):
        grid = self.grid
        require(args.get("recipe", grid.recipe) == grid.recipe, "源配方不一致，请重新载入。", "stale_preview")
        out = args.get("out", self.out or self.suggestion)
        output_paths(session.project, out)
        strokes = args.get("strokes", [])
        follow = grid.contacts.selection(args.get("follow", grid.contacts.chosen))
        replant = grid.groves.selection(args.get("replant", grid.groves.chosen))
        ticket = fingerprint(
            [
                session.stamp,
                grid.entry,
                session.doc.content,
                grid.recipe,
                grid.spec,
                grid.signature,
                grid.stamp,
                strokes,
                follow,
                replant,
                grid.groves.signature,
                out,
            ]
        )
        if write:
            require(args.get("ticket") == ticket, "来源或笔迹已变化，请重新试算。", "stale_preview")
        if "proposal" in args:
            require(
                self.offer
                and self.offer["id"] == args["proposal"]
                and strokes == self.offer["strokes"]
                and follow == grid.contacts.chosen
                and replant == grid.groves.chosen,
                "笔迹提案已变化，请重新打开。",
                "stale_proposal",
            )
        self.draw(strokes, replant)
        grid.contacts.chosen = follow
        if ticket != self.ticket or "proposal" in args:
            self.offer = None
        self.ticket, self.out, self.strokes = ticket, out, deepcopy(strokes)
        return out


def release(session, *, owner=None):
    draft = getattr(session, "terrain_draft", None)
    if draft and (owner is None or draft.owner == owner):
        session.terrain_draft = None
        draft.close()


def notice(session):
    current = getattr(session, "terrain_draft", None)
    if current and current.offer and current.scope == scope(session):
        return {"terrainOffer": {k: v for k, v in current.offer.items() if k != "strokes"}}
    return {}


def active(session):
    current = getattr(session, "terrain_draft", None)
    require(
        current and not current.layout and current.owner == "ui" and current.scope == scope(session),
        "请先在工作台打开雕刻地形。",
        "no_terrain_draft",
    )
    return current


def read(session, args):
    current = active(session)
    surface = current.grid.surface
    plan = dict(scene=current.grid.entry, recipe=current.grid.recipe, strokes=deepcopy(current.strokes))
    if current.grid.contacts.chosen:
        plan["follow"] = current.grid.contacts.chosen.copy()
    if current.grid.groves.chosen:
        plan["replant"] = current.grid.groves.chosen.copy()
    response = dict(
        revision=session.revision,
        basis=current.basis,
        plan=plan,
        out=current.out,
        size=surface.size,
        origin=surface.origin,
        step=surface.step,
        layers=surface.layers,
        camera3d=current.camera,
        groves=current.grid.groves.report(),
        **notice(session),
    )
    if "samples" in args:
        response["samples"] = terrain.samples(surface, args["samples"])
    if "contacts" in args:
        from .terrain_contacts import page_args

        response["contacts"] = current.grid.contacts.page(*page_args(args))
    if "proposal" in args:
        require(current.offer and current.offer["id"] == args["proposal"], "笔迹提案已过期。", "stale_proposal")
        response["suggested"] = dict(plan, strokes=deepcopy(current.offer["strokes"]))
    return response


def propose(session, args, actor):
    current = active(session)
    require(args.get("basis") == current.basis, "创作者已更新笔迹，请先重新读取 terrain.strokes。", "stale_proposal")
    if actor == "ui" and isinstance(args.get("dismiss"), str):
        require(current.offer and args["dismiss"] == current.offer["id"], "笔迹提案已过期。", "stale_proposal")
        current.offer = None
        return dict(revision=session.revision, dismissed=True)
    require(("append" in args) != ("strokes" in args), "请选择 append 追加笔迹，或用 strokes 提议完整方案。")
    label = args.get("label", "协作提案")
    require(
        isinstance(label, str) and 1 <= len(label.strip()) and len(label) <= 100 and label.isprintable(),
        "标题限 100 个可显示字符。",
    )
    rows = args.get("append", args.get("strokes"))
    require(isinstance(rows, list), "请传入笔迹数组。")
    add = "append" in args
    candidate = current.strokes + rows if add else rows
    # Only validate. The artist's draft and native player stay untouched.
    from toolchain.assets.terrain_edit import strokes

    strokes(current.grid.surface, candidate)
    require(candidate != current.strokes, "笔迹没有变化。", "no_changes")
    key = fingerprint([current.basis, candidate, label])
    require(
        not current.offer or current.offer["id"] in (key, args.get("supersede")),
        "尚有未审阅的提案。请读取其编号，明确传 supersede 再替换。",
        "offer_conflict",
    )
    current.offer = dict(
        id=key,
        basis=current.basis,
        label=label,
        append=add,
        count=len(rows),
        total=len(candidate),
        strokes=deepcopy(candidate),
    )
    return dict(revision=session.revision, **notice(session))


def acquire(session, args, actor="cli"):
    require(not session.doc.overrides, "请先保存或放弃当前场景草稿。", "unsaved")
    require(not session.interval and not session.draft, "请先结束反馈回看。", "review_active")
    current = getattr(session, "terrain_draft", None)
    if current and current.scope != scope(session):
        release(session)
        current = None
    if "draft" in args:
        require(current and current.key == args["draft"], "笔刷预览已失效，请重新载入。", "stale_preview")
        require(current.owner == actor, "请通过笔迹提案协作。", "draft_busy")
        require(not current.layout, "散布预览不能作为雕刻草稿。", "draft_busy")
        return current
    require(
        not args.get("keep") or actor == "ui" or not current or current.owner != "ui",
        "美术正在绘制，请用 terrain.strokes 读取并通过 terrain.propose 提议。",
        "draft_busy",
    )
    draft = Draft(session, args.get("recipe"))
    draft.owner = actor
    return draft


def sculpt(session, args, actor):
    keep = args.get("keep", False)
    require(type(keep) is bool and type(args.get("preview", False)) is bool, "请检查预览选项。")
    try:
        draft = acquire(session, args, actor)
        grid = draft.grid
        from .terrain_contacts import page_args

        page = page_args(args)
        s = grid.surface
        results = grid.editor
        points = args.get("samples", [])
        if points != []:
            # Reject out-of-range samples before changing a retained draft.
            terrain.samples(s, points)
        out = draft.plan(session, args)
        report = dict(
            revision=session.revision,
            ticket=draft.ticket,
            scene=grid.entry,
            recipe=grid.recipe,
            indexed=grid.indexed,
            out=out,
            layers=s.layers,
            colors=draft.colors,
            origin=s.origin,
            size=s.size,
            step=s.step,
            tiles=[s.cols // s.tile, s.rows // s.tile],
            tile=s.tile,
            partitioned=grid.partitioned,
            samples=terrain.samples(s, points),
            dirty=sorted(results.dirty),
            updated=sorted(results.updated),
            globalUnit=results.global_unit,
            authored=len(results.authored),
            changed=[n for _, _, n in results.history],
            contacts=grid.contacts.page(*page),
            groves=grid.groves.report(),
        )
        if args.get("preview"):
            report["image"] = "data:image/png;base64," + b64encode(s.preview()).decode("ascii")
        if keep or "draft" in args:
            if "draft" not in args:
                release(session)
                session.terrain_draft = draft
            report["draft"] = draft.key
            report["basis"] = draft.basis
        return report
    except (OSError, ValueError) as exc:
        raise Problem("invalid_terrain", str(exc)) from exc


def still(session, args):
    """CLI one-shot. Do not replace a creator's retained brush state."""
    require("draft" not in args and not args.get("release"), "单次预览请提供完整笔迹。")
    draft = acquire(session, args)
    try:
        out = draft.plan(session, args)
        frame = render(draft, args, raw=False)
        frame.update(ticket=draft.ticket, recipe=draft.grid.recipe, out=out, dirty=sorted(draft.grid.editor.dirty))
        return frame
    finally:
        draft.close()


def view(session, args, actor):
    current = getattr(session, "terrain_draft", None)
    if args.get("release") is True:
        found = bool(current and current.key == args.get("draft") and current.owner == actor)
        if found:
            release(session)
        return {"released": found}
    require(
        session.native and session.native.content == session.doc.content and session.native.player,
        "请在 Windows 工作台中打开当前场景。",
        "unsupported_host",
    )
    if "copy" in args:
        return scatter_view(session, args, actor)
    if "draft" not in args:
        return still(session, args)
    current = acquire(session, args, actor)
    require(args.get("ticket") == current.ticket and not session.requests, "请等待最新画面。", "stale_preview")
    if "proposal" in args:
        require(
            actor == "ui" and current.offer and current.offer["id"] == args["proposal"],
            "笔迹提案已变化，请重新打开。",
            "stale_proposal",
        )
        require(not args.get("original") and "point" not in args, "请在当前镜头对照提案。")
        # Requests run under the session lock. Reverse only the affected raster
        # patches, including when the renderer refuses a proposed frame.
        try:
            current.draw(current.offer["strokes"])
            return render(current, args, raw=True)
        finally:
            current.draw(current.strokes)
    return render(current, args, raw=actor == "ui")


def scatter_view(session, args, actor):
    """Review a host-scene brush without loading gameplay cells or replacing an artist's terrain."""
    from .terrain_placement import placement

    keep = args.get("keep", False)
    require(type(keep) is bool and (not keep or actor == "ui"), "请仅在画布内保留散布预览。")
    require(not session.requests and not session.interval and not session.draft, "请先结束现场回看。", "viewport_busy")
    current = getattr(session, "terrain_draft", None)
    if "draft" in args:
        require(
            keep
            and current
            and current.layout
            and current.key == args["draft"]
            and current.owner == actor
            and current.scope == scope(session),
            "场景已变化，请重新打开散布画布。",
            "stale_preview",
        )
        return render(current, args, raw=True, placement=placement(current, args))
    if keep:
        require(
            not current or current.scope != scope(session) or current.layout, "请先关闭当前地形草稿。", "draft_busy"
        )
    draft = Draft(session, args.get("recipe"))
    draft.layout = True
    draft.owner = actor
    try:
        frame = render(draft, args, raw=actor == "ui", placement=placement(draft, args))
        if keep:
            release(session)
            session.terrain_draft = draft
            frame["draft"] = draft.key
        return frame
    finally:
        if draft is not getattr(session, "terrain_draft", None):
            draft.close()


def render(current, args, *, raw, placement=None):
    if not current.viewport:
        from .terrain_view import Viewport

        current.viewport = Viewport(current.grid)
    try:
        result = current.viewport.frame(args, raw=raw, placement=placement)
        if "point" not in args:
            current.camera = result["camera3d"]
        if not raw and "image" in result:
            result.update(png=result.pop("image"), imageWidth=result["width"], imageHeight=result["height"])
        return result
    except (OSError, ValueError) as exc:
        raise Problem("terrain_view", str(exc)) from exc


def derive(session, args, actor):
    require(not session.requests and not session.pending_resources, "请先完成当前播放或资源更新。", "viewport_busy")
    current = getattr(session, "terrain_draft", None)
    require(
        not current or current.owner != "ui" or actor == "ui" or current.scope != scope(session),
        "当前笔迹尚未结束，请先通过 terrain.propose 协作。",
        "draft_busy",
    )
    require(
        isinstance(args.get("ticket"), str) and isinstance(args.get("out"), str),
        "请先试算并提供新场景目录。",
        "stale_preview",
    )
    folder = session.folder / "history" / session.project.copy_id
    try:
        draft = acquire(session, args, actor)
        out = draft.plan(session, args, write=True)
        grid = draft.grid
        require(grid.editor.authored, "没有改变地形的笔迹。", "no_changes")
        with locations.lock(folder / "write.lock"):
            output = grid.publish(out, strokes=draft.strokes)
    except (OSError, ValueError) as exc:
        raise Problem("invalid_terrain", str(exc)) from exc
    if draft is getattr(session, "terrain_draft", None):
        release(session)
    result = terrain.created(session, output, output["recipe"])
    result["terrain"].update(
        rebuilt=len(grid.editor.dirty),
        reused=len(grid.tiles) - len(grid.editor.dirty),
        strokes=output["recipe"].removesuffix("terrain.json") + "strokes.json",
        groves=grid.groves.report(),
    )
    return result
