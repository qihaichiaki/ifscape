"""A complete stroke list describes the draft. Reuse is an acceleration only."""

from base64 import b64encode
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

    def close(self):
        if self.viewport:
            self.viewport.close()
            self.viewport = None

    def plan(self, session, args, *, write=False):
        grid = self.grid
        require(args.get("recipe", grid.recipe) == grid.recipe, "源配方不一致，请重新载入。", "stale_preview")
        out = args.get("out", self.suggestion)
        output_paths(session.project, out)
        strokes = args.get("strokes", [])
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
                out,
            ]
        )
        if write:
            require(args.get("ticket") == ticket, "来源或笔迹已变化，请重新试算。", "stale_preview")
        grid.editor.set(strokes)
        if self.viewport:
            self.viewport.invalidate(grid.editor.updated)
        self.ticket = ticket
        return out


def release(session):
    draft = getattr(session, "terrain_draft", None)
    if draft:
        session.terrain_draft = None
        draft.close()


def acquire(session, args):
    require(not session.doc.overrides, "请先保存或放弃当前场景草稿。", "unsaved")
    require(not session.interval and not session.draft, "请先结束反馈回看。", "review_active")
    current = getattr(session, "terrain_draft", None)
    if current and current.scope != scope(session):
        release(session)
        current = None
    if "draft" in args:
        require(current and current.key == args["draft"], "笔刷预览已失效，请重新载入。", "stale_preview")
        return current
    return Draft(session, args.get("recipe"))


def sculpt(session, args):
    keep = args.get("keep", False)
    require(type(keep) is bool and type(args.get("preview", False)) is bool, "请检查预览选项。")
    try:
        draft = acquire(session, args)
        grid = draft.grid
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
        )
        if args.get("preview"):
            report["image"] = "data:image/png;base64," + b64encode(s.preview()).decode("ascii")
        if keep or "draft" in args:
            if "draft" not in args:
                release(session)
                session.terrain_draft = draft
            report["draft"] = draft.key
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
        found = bool(current and current.key == args.get("draft"))
        if found:
            release(session)
        return {"released": found}
    require(
        session.native and session.native.content == session.doc.content and session.native.player,
        "请在 Windows 工作台中打开当前场景。",
        "unsupported_host",
    )
    if "draft" not in args:
        return still(session, args)
    current = acquire(session, args)
    require(args.get("ticket") == current.ticket and not session.requests, "请等待最新画面。", "stale_preview")
    return render(current, args, raw=actor == "ui")


def render(current, args, *, raw):
    if not current.viewport:
        from .terrain_view import Viewport

        current.viewport = Viewport(current.grid)
    try:
        result = current.viewport.frame(args, raw=raw)
        if not raw and "image" in result:
            result.update(png=result.pop("image"), imageWidth=result["width"], imageHeight=result["height"])
        return result
    except (OSError, ValueError) as exc:
        raise Problem("terrain_view", str(exc)) from exc


def derive(session, args):
    require(not session.requests and not session.pending_resources, "请先完成当前播放或资源更新。", "viewport_busy")
    require(
        isinstance(args.get("ticket"), str) and isinstance(args.get("out"), str),
        "请先试算并提供新场景目录。",
        "stale_preview",
    )
    folder = session.folder / "history" / session.project.copy_id
    try:
        draft = acquire(session, args)
        out = draft.plan(session, args, write=True)
        grid = draft.grid
        require(grid.editor.authored, "没有改变地形的笔迹。", "no_changes")
        with locations.lock(folder / "write.lock"):
            output = grid.publish(out)
    except (OSError, ValueError) as exc:
        raise Problem("invalid_terrain", str(exc)) from exc
    release(session)
    result = terrain.created(session, output, output["recipe"])
    result["terrain"].update(rebuilt=len(grid.editor.dirty), reused=len(grid.tiles) - len(grid.editor.dirty))
    return result
