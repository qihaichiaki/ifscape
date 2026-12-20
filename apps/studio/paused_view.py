"""Bind explicit observations to a single held player state and authoring revision."""

from dataclasses import dataclass
from pathlib import Path
from hashlib import sha256
import tempfile
from typing import Callable

from toolchain.projects.project import scratch_dir
from toolchain.workspace import locations
from .document import require

FRAME_FIELDS = ("scene", "generation", "frame", "ticks", "seed")
FRAME_ARGS = {
    "view",
    "camera3d",
    "hidden",
    "previewCells",
    "clearFog",
    "timeOffset",
    "stamp",
    "content",
    "scene",
    "generation",
    "frame",
    "ticks",
    "image",
}


@dataclass
class View:
    size: tuple
    entities: dict
    query: dict
    draw: Callable
    report: dict
    environment: dict
    cloth: dict | None = None


def hidden_ids(view, entities):
    """Apply the scene observer's parent visibility, layer and solo rules."""
    if not (view["hidden"] or view["hiddenLayers"] or view["solo"]):
        return []
    hidden, layers = set(view["hidden"]), set(view["hiddenLayers"])
    solo = set(view["solo"]) & entities.keys()

    def parents(key):
        while key := entities.get(key, {}).get("parent"):
            yield key

    keep = set(solo)
    for key in solo:
        keep.update(parents(key))
    for key, entity in entities.items():
        if (entity.get("sprite") or {}).get("layer") in layers:
            hidden.add(key)
        if solo and key not in keep and not any(p in solo for p in parents(key)):
            hidden.add(key)
    return [key for key in entities if key in hidden or any(p in hidden for p in parents(key))]


def hash_rgb(image):
    h = sha256()
    for y in range(0, image.height, 256):
        h.update(image.crop((0, y, image.width, min(image.height, y + 256))).tobytes())
    return h.hexdigest()


def prepare(session, args, *, allow_game_scene=False):
    require(session.native and session.doc.three, "请使用原生 3D 播放器。", "unsupported_host")
    host = session.native
    require(args.get("stamp", session.stamp) == session.stamp, "素材已更新，请重新读取。", "source_conflict")
    require(args.get("content", session.doc.content) == session.doc.content, "场景草稿已改变。", "stale_frame")
    require(not session.pending_resources and not session.requests, "工程正忙，请稍后再取样。", "viewport_busy")
    require(host.content == session.doc.content, "请先载入当前场景草稿。", "preview_pending")
    state = host.status()
    require(state.get("paused") and not state.get("primed"), "请先暂停试玩再取样。", "not_paused")
    require(state["scene"] == args.get("scene", state["scene"]), "现场场景已改变。", "wrong_scene", live=state["scene"])
    require(allow_game_scene or state["scene"] == session.doc.scene, "请打开当前画面的场景源文件。", "wrong_scene")
    identity = {key: state.get(key) for key in FRAME_FIELDS}
    for key in ("ticks", "generation", "frame"):
        if key in args:
            require(
                type(args[key]) is int and args[key] == identity[key],
                "场次或步数已改变。",
                "stale_frame",
                current=identity,
            )
    current = session.native_sample
    if current and current[1] == session.sample_scope() and current[2] == identity["ticks"]:
        world = current[3]
    else:
        world = session.runtime
    if not world.get("entities") or any(world.get(k) != identity[k] for k in ("scene", "generation", "frame")):
        world = host.inspect()
    entities = world["entities"]
    view = args.get("view", "game" if not session.args or session.view["mode"] == "game" else "scene")
    require(view in ("game", "scene"), "请指定有效的取景方式与输出图。")
    camera = world.get("camera3d", session.editor_camera) if view == "game" else session.editor_camera
    if "camera3d" in args:
        require(isinstance(args["camera3d"], dict), "请提供 3D 取景参数。")
        camera = session.camera_value({**camera, **args["camera3d"]})
    hidden = args.get("hidden")
    if "hidden" not in args:
        hidden = hidden_ids(session.view, entities) if view == "scene" else []
    require(isinstance(hidden, list) and all(isinstance(k, str) for k in hidden), "请指定要隐藏的实体列表。")
    offset = args.get("timeOffset", 0)
    require(type(offset) in (int, float) and 0 <= offset <= 60, "动态预览时间应为 0～60 秒。")
    query = {"hidden": hidden}
    if offset:
        query["timeOffset"] = offset
    if view == "scene" or "camera3d" in args:
        query["camera3d"] = camera
    descriptor = getattr(getattr(host, "player", None), "descriptor", None)
    features = descriptor.get("observe", ()) if isinstance(descriptor, dict) else ()
    for option, feature in (("previewCells", "cells"), ("clearFog", "clearFog")):
        if option in args:
            require(view == "scene" and type(args[option]) is bool, "请在场景视角使用布尔值 previewCells 或 clearFog。")
            require(not args[option] or feature in features, "播放器未提供该场景观察功能。", "unsupported_host")
    if view == "scene":
        if (
            "cells" in features
            and world.get("partition")
            and not session.view["solo"]
            and args.get("previewCells", session.view.get("previewCells", True))
        ):
            query["cells"] = "camera"
        if "clearFog" in features and args.get("clearFog", session.view.get("clearFog", False)):
            query["clearFog"] = True

    def draw(request, *, pixels=None, game=False):
        if pixels is not None:
            result = host.observe_pixels(request, pixels, game=game)
        else:
            result = host.observe(request, raw="point" not in request)
        observed = result["session"]
        require(
            observed.get("paused") and all(observed.get(k) == value for k, value in identity.items()),
            "取样期间画面有变化，请重新比较。",
            "stale_frame",
        )
        return result

    size = tuple(session.doc.docs["game.json"][key] for key in ("width", "height"))
    return View(
        size,
        entities,
        query,
        draw,
        dict(
            **identity,
            revision=session.revision,
            stamp=session.stamp,
            content=session.doc.content,
            view=view,
            camera3d=camera,
            timeOffset=offset,
            hidden=hidden,
            **({"clearFog": True} if query.get("clearFog") else {}),
        ),
        world.get("environment") or session.doc.current["environment"],
        world.get("cloth3d"),
    )


def offline(session, request, args):
    """A CLI-only entry. Neither a scene nor a remote request can supply executable or build paths."""
    from . import resources
    from .hosts import for_target
    from .native import NativeHost
    from .session import project_host

    options = request.get("args", {})
    require(isinstance(options, dict), "请传入试算参数。")
    options = dict(options)
    recording = options.pop("recording", None)
    if request["op"] == "actor.run":
        require(recording is None, "试跑角色请传 steps 作为输入。", "invalid_script")
        scene = options.pop("scene", session.doc.scene)
        if scene != session.doc.scene:
            session.open_scene({"scene": scene})
        if options.get("action") in ("plan", "receipt"):
            return session.request({**request, "args": options})
    if isinstance(recording, dict) and "scene" in recording:
        options.setdefault("scene", recording["scene"])
    if options.get("scene", session.doc.scene) != session.doc.scene:
        session.open_scene({"scene": options["scene"]})
    require(session.doc.three, "请指定 3D 场景。", "wrong_scene")
    session.adapter = for_target("windows")
    host = NativeHost(session, session.adapter.process)
    if recording is not None:
        require(isinstance(recording, dict), "请传入纯输入录制。", "invalid_script")
        recording = host.validate({"scene": session.doc.scene, **recording})
    binary, versions = project_host(session.project, args)
    require(versions == session.versions, "构建期间项目有变动，请重新比较。", "source_conflict")
    session.binary = binary
    session.program = resources.program(binary, session.adapter.programs(session.project))
    with tempfile.TemporaryDirectory(prefix="studio-view-", dir=scratch_dir(), ignore_cleanup_errors=True) as temp:
        root = Path(temp).resolve()
        locations.protect_generated(root)
        require(not locations.overlap(root, session.project.path), "试算目录须独立于项目。", "protected_path")
        session.active_paths = {name: root / name for name in session.active_paths}
        session.native = host
        try:
            if request["op"] == "terrain.view":
                from .terrain_sculpt import still

                require(recording is None, "地形画面按场景开局载入。", "invalid_script")
                host.prepare(session)
                host.stage(session, session.doc.preview())
                return still(session, options)
            if request["op"] == "actor.run":
                # The private movement scene is the only entry to run.
                # Never boot the project's own script as a side effect.
                return session.request({**request, "args": options})
            reply = host.mount(session, recording=recording, raw=True)
            session.runtime = reply["final"]
            result = session.request({**request, "args": options})
        finally:
            session.release_resources()
    return result.render()
