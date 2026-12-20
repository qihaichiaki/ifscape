"""One versioned operation surface for UI, CLI and an offline document."""
from __future__ import annotations

from copy import deepcopy
from pathlib import Path
import re
import secrets
import threading
import time

from toolchain.workspace import locations
from toolchain.build.identity import identify, fingerprint, verify_build
from toolchain.projects.project import Project, Problem, VERSION, build, parse_object, read_object, projects
from .document import CAMERAS, Document, require, valid_value
from . import writeback, records, comparison, composition, lighting, resources, sequences, collision
from . import collision_mesh, hierarchy, inputs, instance_assets, instance_bake, joints, prefab_export, terrain
from . import partitions, terrain_sculpt
from .scenes import SceneLibrary
from . import asset_desk, asset_import, preview_entities, thumbnails, model_swap, parenting
from . import actor_binding, actor_install, actor_play, actors, fbx_import, fbx_sources, outfit, socket_frames
from . import cloth, lighting_compare, material_compare, material_library, material_reader, pixel, textures
from .hosts import for_target
from toolchain.projects.validate import Check
from toolchain.inspection.replay import validate_replay

PROTOCOL = 1
PANELS = ("tree", "inspector", "feedback", "assets", "console", "timeline", "history")
TOOLS = ("hand", "move", "rotate", "scale", "moveXZ")
CELL_VIEW = ("camera", "mode", "solo", "clearFog", "previewCells")
READS = {
    "state",
    "document",
    "settings",
    "projects",
    "diff",
    "inspect",
    "describe",
    "materials",
    "material.read",
    "material.compare",
    "lighting.compare",
    "pixel",
    "cloth.sample",
    "material.swatches",
    "textures",
    "lighting",
    "colliders",
    "colliders.mesh",
    "joints",
    "resources.scan",
    "resources.list",
    "resources.fbx",
    "resources.actor",
    "actor.run",
    "outfit",
    "resources.why",
    "resources.moves",
    "resources.plan",
    "sequence.read",
    "instances.read",
    "input.read",
    "catalog",
    "catalog.preview",
    "catalog.thumbnails",
    "prefab.extract",
    "terrain.sources",
    "terrain.plan",
    "terrain.sample",
    "terrain.sculpt",
    "terrain.view",
    "terrain.strokes",
    "plan",
    "scenes",
    "source",
    "hierarchy",
    "feedback.list",
    "feedback.get",
    "shortcuts.get",
    "preview.get",
}
# Samples require a connected, revision-matched frame but do not advance
# the revision or need another copy of the entire scene in their reply.
SAMPLES = (
    "motion",
    "focus",
    "moveInView",
    "placeInView",
    "overhead",
    "aimLight",
    "lighting.sample",
    "sequence.sample",
    "sequence.follow",
    "input.sample",
    "input.extract",
)
TRANSPORT = (
    "play",
    "pause",
    "step",
    "stop",
    "capture",
    "pick",
    "replay",
    "drive",
    "freeze",
    "preview.limit",
    *SAMPLES,
    "interval",
    "seek",
    "mark",
    "event",
    "choose",
    "unmark",
    "feedback.save",
    "feedback.open",
    "resume",
    "compare.open",
    "compare.align",
    "compare.sound",
    "compare.close",
    "compare.takeover",
    "compare.return",
)
OPERATIONS = (
    "select",
    "tool",
    "edit",
    "compose",
    "actor.use",
    "scene.open",
    "resources.reload",
    "resources.move",
    "instances.bake",
    "material.save",
    "sequence.save",
    "input.save",
    "prefab.export",
    "terrain.create",
    "terrain.derive",
    "terrain.propose",
    "undo",
    "redo",
    "discard",
    "layout",
    "resetLayout",
    "view",
    "bookmark",
    "applyCamera",
    "save",
    "transaction",
    *TRANSPORT,
    "compare.mount",
    "feedback.decide",
    "feedback.import",
    "feedback.publish",
    "settings.change",
    "settings.open",
    "shortcuts.save",
    "preview.save",
    "collaborate",
    "open",
    "capture",
    "close",
)
SCHEMA = "ifscape.studio/1"
AUTHORING = {
    "edit",
    "compose",
    "actor.use",
    "plan",
    "outfit",
    "materials",
    "material.read",
    "material.compare",
    "lighting.compare",
    "material.save",
    "undo",
    "redo",
    "discard",
    "applyCamera",
    "save",
    "transaction",
    "sequence.save",
    "instances.bake",
    "instances.read",
    "input.save",
    "prefab.export",
    "prefab.extract",
    "terrain.plan",
    "terrain.create",
    "terrain.sculpt",
    "terrain.derive",
    "terrain.view",
    "terrain.strokes",
    "terrain.propose",
    "resources.move",
    "resources.import",
    "resources.fbx.import",
    "resources.fbx.register",
    "resources.actor.create",
    "resources.actor.entry",
}


def layout():
    return {"left": 240, "right": 310, "bottom": 222,
            "docks": {"left": ["tree"], "right": ["inspector", "feedback"],
                      "bottom": ["assets", "console", "timeline", "history"]},
            "tabs": {"left": "tree", "right": "inspector", "bottom": "assets"},
            "floating": [], "hidden": []}


def validate_layout(value):
    require(isinstance(value, dict), "布局必须为对象。")
    names = ("left", "right", "bottom")
    require(all(type(value.get(k)) in (float, int) and 60 <= value[k] <= 3000 for k in names),
            "面板尺寸无效。")
    docks = value.get("docks")
    require(isinstance(docks, dict) and set(docks) == set(names) and isinstance(value.get("tabs"), dict),
            "停靠区无效。")
    groups = [*docks.values(), value.get("floating"), value.get("hidden")]
    require(all(isinstance(group, list) and all(i in PANELS for i in group) for group in groups)
            and sorted(i for group in groups for i in group) == sorted(PANELS), "面板重复或缺失。")
    for name in names:
        require(not docks[name] or value["tabs"].get(name) in docks[name], "请指定当前面板。")
    return deepcopy(value)


def shortcut_settings(value):
    """Validate the storage format. The UI owns action defaults and binding conflicts."""
    revision, bindings = value.get("revision"), value.get("bindings")
    require(type(revision) is int and 0 <= revision < 2**53
            and isinstance(bindings, dict) and len(bindings) <= 128
            and all(isinstance(name, str) and re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_.:-]{0,63}", name)
                    and isinstance(key, str) and re.fullmatch(r"[a-zA-Z0-9_.:+-]{0,64}", key)
                    for name, key in bindings.items()),
            "快捷键设置格式无效。", "invalid_shortcuts")
    return {"v": 1, "bindings": dict(bindings), "revision": revision}


def preview_limit(value):
    require(type(value) is int and (value == 0 or 5 <= value <= 60),
            "预览上限请输入 5 至 60 的整数，0 表示自动。", "invalid_preview")
    return value


def preview_settings(value):
    revision, compact = value.get("revision"), value.get("compact")
    require(type(revision) is int and 0 <= revision < 2**53 and type(compact) is bool,
            "预览设置格式无效。", "invalid_preview")
    return {"v": 1, "revision": revision, "limit": preview_limit(value.get("limit")), "compact": compact}


def read_preference(path, validate, default):
    """Reload on bootstrap or state queries without touching the game document."""
    try:
        with path.open("rb") as f:
            raw = f.read(65537)
    except FileNotFoundError:
        return default, None
    try:
        require(len(raw) <= 65536, "个人设置文件过大。")
        value = parse_object(raw, str(path))
        require(type(value.get("v")) is int and value["v"] == 1, "个人设置版本不匹配。")
        return validate(value), None
    except Problem:
        return default, raw


def read_shortcuts(path):
    return read_preference(path, shortcut_settings, {"v": 1, "bindings": {}, "revision": 0})


def read_preview(path):
    return read_preference(path, preview_settings, {"v": 1, "limit": 0, "compact": False, "revision": 0})


def save_preference(path, value, read, label):
    # Different project sessions may edit the same personal settings.
    with locations.lock(path.with_suffix(".json.lock")):
        current, invalid = read(path)
        require(value["revision"] == current["revision"],
                f"{label}已在另一会话修改，请重新打开设置。", "stale_" + path.stem,
                current=current["revision"])
        if invalid is not None:
            require(len(invalid) <= 65536, f"请先备份并移走过大的{label}文件。", "invalid_" + path.stem)
            locations.install_bytes(path.with_name(f"{path.stem}-{time.time_ns()}.bak"), invalid)
        value["revision"] += 1
        locations.atomic_json(path, value)
        return value


def project_host(project, args):
    target = getattr(args, "target", "windows")
    folder = project.build_dir(target, args.build_dir, True)
    binary = build(project, target, folder, clean=False, no_build=args.no_build, quiet=True, jobs=args.jobs, dev=True)
    versions = identify(project)
    verify_build(project, folder, target, versions)
    return binary, versions


class Session:
    def __init__(self, project, args=None, *, session_id=None):
        self.id = session_id or secrets.token_hex(12)
        self.revision = 0
        self.lock = threading.RLock()
        self.args = args
        self.target = getattr(args, "target", "windows") if args else None
        self.blender = fbx_sources.installed() if self.target == "windows" else None
        self.fbx_review = None
        self.fbx_registration = None
        self.actor_review = None
        self.converting = False
        self.adapter = for_target(self.target) if args else None
        self.native = None
        self.native_sample = None
        self.frames = socket_frames.Provider(self)
        self.shared = bool(args and args.collaborate)
        # Capture all personal locations from one revision. Opening another project
        # or refreshing the page keeps this process and its in-flight drafts alive.
        paths = locations.resolve()
        self.active_paths = {k: paths[k] for k in ("data", *locations.PERSISTENT)}
        self.folder = self.active_paths["studio"]
        self.preferences = self.folder / "layout.json"
        self.shortcut_file = self.folder / "shortcuts.json"
        self.preview_file = self.folder / "preview.json"
        self.layout = layout()
        self.notice = ""
        self.closed = False
        self.client = None
        self.last_sample = 0
        self.last_browser = 0
        self.runtime = {}
        self.trace = {}
        self.requests = {}
        self.latest = 0
        self.pending_resources = self.bundle = self.upload = self.gallery = None
        self.resource_epoch = 0
        if self.preferences.exists():
            try:
                self.layout = validate_layout(read_object(self.preferences)["layout"])
            except (KeyError, TypeError, Problem):
                self.notice = "个人布局无法读取，已使用默认布局。"
        self.load(project)

    def load(self, project):
        document = Document(project)
        binary, versions = project_host(project, self.args) if self.args else (None, identify(project))
        require(document.sources_match(versions), "打开过程中场景或预制件已在外部更改。", "source_conflict")
        self.program = resources.program(binary, self.adapter.programs(project)) if self.adapter else {}
        self.release_resources()
        self.fbx_review = None
        self.fbx_registration = None
        self.project, self.doc, self.binary, self.versions = project, document, binary, versions
        self.textures = textures.Thumbnails()
        if binary and self.adapter.process:
            from .native import NativeHost

            self.native = NativeHost(self, self.adapter.process)
        self.library = SceneLibrary(self)
        self.route = self.doc.scene
        self.editor_arrival = {}
        self.scene_epoch = 0
        self.stamp = fingerprint(versions)
        self.recent = writeback.recent(project, self.stamp, self.folder)
        self.asset_update = self.asset_index = None
        self.metrics = {}
        self.bookmarks = []
        self.runtime = {}
        self.trace = {}
        self.failed_preview = None
        self.published = None
        self.direct_revision = None
        self.remote_edit = None
        self.draft = None
        self.interval = None
        self.candidate = None
        self.tool = "move"
        self.selected_ids = []
        self.camera = {}
        self.mode = "scene"
        self.dimension = "3d" if document.three else "2d"
        self.view = {
            "mode": self.mode,
            "camera": self.camera,
            "space": "world",
            "grid": True,
            "snap": False,
            "axes": True,
            "colliders": False,
            "frustum": False,
            "topMap": False,
            "clearFog": False,
            "previewCells": True,
            "hidden": [],
            "hiddenLayers": [],
            "lightIcons": False,
            "solo": [],
        }
        self.default_view = deepcopy(self.view)
        self.cell_frame = None
        self.files = list(resources.files(project, versions))
        self.catalog = composition.catalog(document, self.files) if self.dimension == "3d" else {}
        self.recovery = self.folder / "workspaces" / (project.copy_id + ".json")
        if self.args and self.recovery.is_file():
            try:
                saved = read_object(self.recovery)
                if saved.get("project") == str(project.path) and saved.get("stamp") == self.stamp:
                    self.open_scene({"scene": saved.get("scene", self.doc.scene)})
                    views = saved.get("views", {})
                    if isinstance(views, dict):
                        self.library.views = {
                            k: v
                            for k, v in list(views.items())[-24:]
                            if k in self.library.names and isinstance(v, dict)
                        }
                    self.view = self.checked_view(saved["view"])
                    self.cell_frame = self.checked_cell_frame(saved)
                    self.bookmarks = [self.checked_bookmark(b) for b in saved.get("bookmarks", [])[:24]]
                    self.tool = self.checked_tool(saved.get("tool", "move"))
                    if saved.get("changes"):
                        self.doc.edit(
                            {"changes": saved["changes"], "label": "恢复上次未保存修改"}, "recovery", recovery=True
                        )
                        if actor_binding.SLOT in self.doc.patch:
                            self.catalog = composition.catalog(self.doc, self.files)
                        self.notice = "已恢复未保存的修改。"
                    ids = saved.get("selectedIds", [saved.get("selection", "")])
                    self.select({"ids": [key for key in ids if key in self.doc.current["entities"]]})
                else:
                    self.notice = "工程内容已变化，上次会话仅供核对。"
            except (Problem, TypeError, KeyError):
                self.notice = "上次会话不适用于当前内容，未载入。"

    def remember(self):
        views = self.library.views
        views.pop(self.route, None)
        views[self.route] = {
            "view": self.view,
            "cellFrame": self.cell_frame,
            "selection": self.selection,
            "selectedIds": self.selected_ids,
            "tool": self.tool,
            "bookmarks": self.bookmarks,
        }
        if len(views) > 24:
            del views[next(k for k in views if k != self.doc.scene)]

    def checked_tool(self, name):
        require(name in TOOLS, "工具不存在。")
        require(name != "moveXZ" or self.dimension == "3d", "等高拖动仅用于三维场景。", "wrong_scene")
        return name

    def visit(self, path, *, editing=False):
        """Navigation state belongs to a scene. Never retarget a draft on a runtime transition."""
        mode = self.view["mode"]
        self.route = path
        self.view = deepcopy(self.default_view)
        self.cell_frame = None
        self.tool, self.selected_ids, self.bookmarks = "move", [], []
        saved = self.library.views.get(path)
        if saved:
            try:
                view = self.checked_view(saved["view"])
                bookmarks = [self.checked_bookmark(b) for b in saved["bookmarks"][:24]]
                self.checked_tool(saved["tool"])
                valid = self.doc.current["entities"] if path == self.doc.scene else self.runtime.get("entities", {})
                self.select({"ids": [key for key in saved["selectedIds"] if key in valid]})
                self.view, self.tool, self.bookmarks = view, saved["tool"], bookmarks
                self.cell_frame = self.checked_cell_frame(saved)
            except (KeyError, TypeError, Problem):
                self.notice = "已重置不适用于此场景的视图。"
        if not editing:
            self.view = {**self.view, "mode": mode}

    def open_scene(self, args):
        require(not self.doc.overrides, "请先保存或放弃当前场景的修改。", "unsaved", scene=self.doc.scene)
        require(not self.requests, "请等当前播放操作完成。", "viewport_busy")
        path = args.get("scene")
        target = self.library.get(path)
        arrival = args.get("arrival", {})
        validate_replay(self.project, {"arrival": arrival, "steps": []}, "scene.open")
        key = args.get("id")
        if key is not None:
            require(
                isinstance(key, str) and key in target.current["entities"], "该场景没有这个对象。", "unknown_entity"
            )
        self.remember()
        terrain_sculpt.release(self)
        self.library.activate(target)
        # A launch parameter belongs to this session, not to a saved scene
        # or to the personal settings restored by the next Studio process.
        self.editor_arrival = deepcopy(arrival)
        self.scene_epoch += 1
        self.dimension = "3d" if self.doc.three else "2d"
        self.catalog = composition.catalog(self.doc, self.files) if self.doc.three else {}
        self.runtime, self.trace = {}, {}
        self.native_sample = None
        self.failed_preview = self.interval = self.draft = None
        self.visit(path, editing=True)
        if key is not None:
            self.select({"id": key})

    @property
    def editor_camera(self):
        key = "camera" + self.dimension
        default = self.doc.current[key]
        if self.route != self.doc.scene:
            default = self.runtime.get(key, default)
        return self.view["camera"] or default

    def persist(self):
        if not self.args:
            return
        self.remember()
        views = self.library.views
        data = {
            "project": str(self.project.path),
            "stamp": self.stamp,
            "scene": self.doc.scene,
            "changes": self.doc.diff(),
            "views": {k: v for k, v in views.items() if k != self.doc.scene},
            **views[self.doc.scene],
        }
        if self.recovery.exists():
            old = read_object(self.recovery)
            if old.get("stamp") != self.stamp and old.get("changes"):
                backup = self.recovery.with_name(self.project.copy_id + "-" + fingerprint(old)[:12] + ".json")
                if not backup.exists():
                    locations.install_bytes(backup, self.recovery.read_bytes())
        locations.atomic_json(self.recovery, data)

    def host_info(self):
        if self.adapter is None:
            return None
        player = self.native.player if self.native else None
        info = self.adapter.describe(player.descriptor if player and player.running() else None)
        if self.native and self.dimension == "3d":
            info["features"].extend(("material.compare", "cloth.sample"))
            if "script" in self.project.game:
                info["features"].append("actor.run")
            temporal = self.runtime.get("resources", {}).get("gpu", {}).get("stage", {}).get("temporal", {})
            if temporal.get("inputSize") and temporal.get("outputSize"):
                info["features"].append("lighting.compare")
            if pixel.supported(info.get("session")):
                info["features"].append("pixel")
        if thumbnails.supported(self):
            info["features"].append("catalog.thumbnails")
            info["features"].append("material.swatches")
        return info

    def state(self, full=False, *, native_view=False, fields=None):
        self.frames.bind()
        r = self.runtime
        try:
            shortcuts, invalid = read_shortcuts(self.shortcut_file)
        except OSError:
            shortcuts, invalid = {"v": 1, "bindings": {}, "revision": 0}, b""
        notice = self.notice
        if invalid is not None:
            notice += "快捷键设置无法读取，已使用默认键位。"
        try:
            preview, invalid = read_preview(self.preview_file)
        except OSError:
            preview, invalid = {"v": 1, "limit": 0, "compact": False, "revision": 0}, b""
        if invalid is not None:
            notice += "预览设置无法读取，已使用自动帧率。"
        result = {
            "v": PROTOCOL,
            "schema": SCHEMA,
            "session": self.id,
            "revision": self.revision,
            "version": VERSION,
            "target": self.target,
            "host": self.host_info(),
            "stamp": self.stamp,
            "project": self.project.id,
            "title": self.project.game["title"],
            "path": str(self.project.path),
            "copy": self.project.copy_id,
            "scene": self.route,
            "editorScene": self.doc.scene,
            "entryScene": self.project.game["scene"],
            **({"editorArrival": self.editor_arrival} if self.editor_arrival else {}),
            "sceneEpoch": self.scene_epoch,
            "resourceEpoch": self.resource_epoch,
            "generation": r.get("generation"),
            "ticks": r.get("ticks", 0),
            "frame": r.get("frame"),
            "selection": self.selection,
            "selectedIds": self.selected_ids,
            "dimension": self.dimension,
            "tool": self.tool,
            "gameCamera": r.get("camera" + self.dimension, self.doc.current["camera" + self.dimension]),
            "editorCamera": self.editor_camera,
            "cellFocus": self.cell_frame and self.cell_frame["id"],
            "view": self.view,
            "bookmarks": self.bookmarks,
            "collaborate": self.shared,
            "dirty": bool(self.doc.overrides),
            "changes": self.doc.diff(),
            "playing": (self.interval or r).get("playing", False),
            "notice": notice,
            "shortcuts": shortcuts,
            "preview": preview,
            "connected": time.monotonic() - self.last_browser < 5,
            "content": self.doc.content,
            "runtimeContent": r.get("content"),
            "previewError": self.preview_error,
            "lastSave": self.recent,
            **(
                {"assetUpdate": self.asset_update}
                if self.asset_update and self.asset_update["stamp"] == self.stamp
                else {}
            ),
            "interval": self.interval,
        }
        if full:
            metrics = self.metrics
            sample = metrics.get("preview")
            if not result["connected"] and isinstance(sample, dict) and sample.get("state") == "running":
                # A crashed tab cannot send a final sample. Don't advertise its
                # last measured rate as a live reading during the reconnect grace.
                metrics = {**metrics, "preview": {**sample, "state": "offline", "fps": None,
                           "intervalMs": None, "stepsPerSecond": None}}
            result.update(
                document=self.doc.packet(native_view=native_view, fields=fields, prefix="/document"),
                layout=self.layout,
                assets=self.files,
                scenes=self.library.names,
                catalog=[{k: v for k, v in entry.items() if k != "row"} for entry in self.catalog.values()],
                **({} if native_view else {"runtime": r}),
                trace=self.trace,
                metrics=metrics,
            )
        return result

    def settings(self, result):
        """Report both this server's effective values and next-launch preferences."""
        for key, path in self.active_paths.items():
            row = result["paths"][key]
            pending = Path(row["path"]) != path
            row.update(active=str(path), pending=pending,
                       activeWritable=locations.writable(path)[0] if pending else row["writable"])
        return result

    def draft_base(self):
        return {
            "content": self.doc.content,
            "stamp": self.stamp,
            "sceneEpoch": self.scene_epoch,
            "resourceEpoch": self.resource_epoch,
        }

    def request(self, data, actor="cli", *, native_view=False, fields=None):
        """Mutations require the exact document revision and copy the caller observed."""
        with self.lock:
            self.frames.bind()
            require(isinstance(data, dict) and type(data.get("v")) is int and data["v"] == PROTOCOL,
                    "请求协议版本不匹配。", "protocol_version", supported=PROTOCOL)
            op, a = data.get("op"), data.get("args", {})
            require(isinstance(op, str) and isinstance(a, dict), "需要操作名和参数。", "bad_request")
            require(data.get("session") == self.id and data.get("copy") == self.project.copy_id,
                    "会话或工程副本已切换。", "wrong_session", session=self.id, copy=self.project.copy_id)
            if op == "describe":
                reads = READS if thumbnails.supported(self) else READS - {"catalog.thumbnails", "material.swatches"}
                if self.args and not self.native:
                    reads = reads - {"terrain.view"}
                shared_brush = self.native and self.dimension == "3d"
                if not shared_brush:
                    reads = reads - {"terrain.strokes"}
                can_compare = self.dimension == "3d" and (self.native or not self.args)
                host = self.host_info()
                if not can_compare or "script" not in self.project.game:
                    reads = reads - {"actor.run"}
                can_sample = self.dimension == "3d" and (not self.args or "pixel" in (host or {}).get("features", []))
                if not can_sample:
                    reads = reads - {"pixel"}
                can_scale = can_compare and (not self.args or "lighting.compare" in (host or {}).get("features", []))
                if not can_scale:
                    reads = reads - {"lighting.compare"}
                return {
                    "v": PROTOCOL,
                    "host": host,
                    "reads": sorted(reads if can_compare else reads - {"material.compare", "cloth.sample"}),
                    "hierarchy": {**hierarchy.describe(), "arrange": parenting.describe()},
                    "resources": {**asset_desk.describe(), "fbx": fbx_sources.describe(), "actor": actors.describe()},
                    "operations": [key for key in OPERATIONS if key != "terrain.propose" or shared_brush],
                    **(
                        {
                            "arrays": composition.describe(),
                            "sequence.follow": {
                                "op": "sequence.follow",
                                "args": {
                                    "id": "actor",
                                    "node": "Head",
                                    "replay": {"start": 0, "end": 120},
                                    "stride": 6,
                                    "smooth": 9,
                                },
                                "usage": "暂停后，用同一场景内最多 600 步录制生成跟拍轨。省略 node 跟随模型原点。"
                                "result.generated 可用于 sequence.sample 和 sequence.save。",
                            },
                            "placeInView": {
                                "op": "placeInView",
                                "args": {
                                    "source": "assets/tower.glb",
                                    "point": [640, 430],
                                    "view": "scene",
                                    "fit": 0.32,
                                },
                                "usage": "暂停后将模型或预制件的底面中心落在设计像素命中的表面。可按 game 镜头、"
                                "用 ignore 忽略网格、snap 吸附。可选 id、motion、heading 度、lift 米、ratio 倍率或 fit "
                                "包围盒占画面最大比例。也可在 items 中传 1 到 64 项，共用 view 和 image:true 的整组 png。"
                                "检查 hit、target、projection。分区表面另报 cell 与保存位置 destination，新增对象常驻宿主。"
                                "用返回的 revision 提交 compose {add:result.add}。",
                            },
                            "cellPreview": {
                                "op": "view",
                                "args": {"previewCells": True, "clearFog": False},
                                "frame": {"frameCell": "<分区 id>"},
                                "back": {"frameCell": None},
                                "usage": "暂停后的场景镜头可补入附近分区，或临时隐藏雾。先查 host.session.observe 中的 cells、clearFog。"
                                "单独传 frameCell 跳到本场景分区的世界边界，连续跳转后传 null 回到出发构图。"
                                "pick 的 result.cells.extra 列出只读来源，skipped 为省略数量；result.cell.preview 为 true 表示补入分区。"
                                "使用 source 检查原件，切到子场景后再编辑。",
                            },
                            "moveInView": {
                                "op": "moveInView",
                                "args": {"view": "scene", "from": [320, 180], "to": [350, 210], "snap": False},
                                "usage": "暂停后按设计像素拾取并试算等高拖动。view 可为 scene 或 game。"
                                "默认只移命中对象，可传 ids 约束命中并整体移动。"
                                "核对 result.hit、delta，再用返回的 revision 提交 edit {changes:result.changes}。",
                            },
                            "overhead": {
                                "op": "overhead",
                                "args": {"ids": ["courier"], "y": 0.9, "offset": [1, 0]},
                                "usage": "暂停后查看物体 XZ 投影和镜头在世界高度 y 的截面。"
                                "可选 offset [X,Z] 试算等高偏移，axis 限制 x 或 z，snap 按 0.25 米吸附。",
                            },
                            "catalog": {**thumbnails.describe(self), "replace": model_swap.describe()},
                            "outfit": outfit.describe(),
                            "materials": {
                                **material_reader.describe(),
                                "library": material_library.describe(thumbnails.supported(self)),
                                **({"compare": material_compare.describe()} if can_compare else {}),
                            },
                            "lighting": {
                                **lighting.describe(),
                                **({"compare": lighting_compare.describe()} if can_scale else {}),
                            },
                            **({"pixel": pixel.describe()} if can_sample else {}),
                            **({"cloth": cloth.describe()} if can_compare else {}),
                            "joints": joints.describe(),
                            "terrain": terrain.describe(),
                        }
                        if self.dimension == "3d"
                        else {}
                    ),
                    "request": {
                        "v": PROTOCOL,
                        "session": self.id,
                        "copy": self.project.copy_id,
                        "base": self.revision,
                        "op": "select",
                        "args": {"id": ""},
                    },
                }
            if op == "state":
                state = self.state(bool(a.get("full")), native_view=native_view, fields=fields)
                if self.native and self.runtime.get("playing"):
                    status = self.native.status()
                    state["player"] = status
                    if status["running"]:
                        state.update(frame=status["frame"], ticks=status["ticks"], playing=not status["paused"])
                        if a.get("full") and not native_view:
                            frame = self.native.inspect()
                            state.update(
                                runtime=frame, frame=frame["frame"], ticks=frame["ticks"], playing=frame["playing"]
                            )
                return state
            if op == "player" and actor == "ui" and self.native:
                require(
                    a.get("content") == self.doc.content and a.get("stamp") == self.stamp,
                    "播放器对应的草稿已更新。",
                    "stale_revision",
                )
                if a.get("kind") == "snapshot":
                    return preview_entities.snapshot(self, a)
                request = preview_entities.prepare(self, a)
                result = self.native.command(request)
                if a.get("kind") == "mount":
                    self.frames.mounted(result)
                if a.get("kind") in ("mount", "play", "stop", "hold", "step", "drive", "seek"):
                    result["host"] = self.host_info()
                    if a.get("reference") is True and "final" in result:
                        # Keep only the last inspected world, not a history of
                        # frames. Publishing it still requires a fresh UI sync.
                        preview_entities.remember(self, request, result)
                return result
            if op == "sequence.read":
                return sequences.read(self, a)
            if op == "input.read":
                return inputs.read(self, a)
            if op == "colliders.mesh":
                return collision_mesh.inspect_mesh(self, a)
            if op == "resources.scan":
                return resources.scan(self, a)
            if op == "resources.list":
                return asset_desk.listing(self, a)
            if op == "resources.fbx":
                return fbx_sources.review(self, a, ui=actor == "ui")
            if op == "resources.actor":
                if a.keys() == {"entry"}:
                    return actor_binding.plan(self, a["entry"])[0]
                return actors.review(self, a, ui=actor == "ui")
            if op == "outfit":
                return outfit.plan(self, a)
            if op == "actor.run":
                if a.get("action") != "close":
                    require(
                        data.get("base", self.revision) == self.revision, "场景已变化，请重新选点。", "stale_revision"
                    )
                if a == {"action": "receipt"}:
                    return actor_install.review(self)
                return actor_play.run(self, a, actor == "ui")
            if op == "resources.why":
                return asset_desk.usage(self, a)
            if op == "resources.moves":
                return asset_desk.moves(self, a)
            if op == "resources.plan":
                return asset_desk.preview(self, a)
            if op == "scenes":
                return self.library.list(a)
            if op == "hierarchy":
                return hierarchy.listing(self, a)
            if op == "source":
                # A running native player may have streamed the cell out
                # since the browser's last paused snapshot.
                sample = self.native.inspect() if a.get("id") and self.native and self.runtime.get("playing") else None
                return self.library.source(a, sample=sample)
            if (
                op in AUTHORING
                or op in ("document", "catalog", "catalog.preview", "lighting", "diff")
                or (op in ("colliders", "joints") and a.get("scope", "draft") == "draft")
            ):
                requested = a.get("scene", self.doc.scene)
                if not self.args and requested != self.doc.scene:
                    require(op in READS or data.get("base") == self.revision, "请刷新后再操作。", "stale_revision")
                    self.open_scene({"scene": requested})
                require(requested == self.doc.scene, "请先打开目标场景。", "wrong_scene", editor=self.doc.scene)
            if op in AUTHORING:
                require(
                    self.route == self.doc.scene and data.get("liveScene", self.route) == self.doc.scene,
                    "现场与编辑场景不同。请先打开现场源文件，或停止播放回到编辑场景。",
                    "wrong_scene",
                    editor=self.doc.scene,
                    live=self.route,
                )
            if op in AUTHORING or op in ("select", "view", "bookmark"):
                require(
                    data.get("editorScene", self.doc.scene) == self.doc.scene
                    and data.get("liveScene", self.route) == self.route,
                    "现场已切换，请重新选择。",
                    "wrong_scene",
                    editor=self.doc.scene,
                    live=self.route,
                )
            if op == "document":
                return self.doc.packet(fields=fields)
            if op == "catalog":
                return composition.listing(self, a)
            if op == "catalog.thumbnails":
                return thumbnails.Sheet(self, a)
            if op == "catalog.preview":
                source = a.get("source")
                if isinstance(source, str) and source.startswith("assets/") and source.endswith(".instances"):
                    entry = instance_assets.inspect(self, source, a.get("model"), a.get("lodModel"))
                else:
                    entry = self.frames.preview(composition.resolve(self, source))
                if "motion" in a:
                    entry = composition.opening_pose(self, entry, a["motion"])
                return {"revision": self.revision, "item": {k: v for k, v in entry.items() if k != "row"}}
            if op == "prefab.extract":
                return prefab_export.prepare(self, a)
            if op == "terrain.sources":
                return terrain.sources(self, a)
            if op == "terrain.plan":
                return terrain.forecast(self, a, actor)
            if op == "terrain.sample":
                return terrain.sample(self, a)
            if op == "terrain.sculpt":
                return terrain_sculpt.sculpt(self, a, actor)
            if op == "terrain.view":
                return terrain_sculpt.view(self, a, actor)
            if op == "terrain.strokes":
                return terrain_sculpt.read(self, a)
            if op == "lighting":
                return lighting.listing(self, a)
            if op == "colliders":
                return collision.listing(self, a)
            if op == "joints":
                return joints.listing(self, a)
            if op == "instances.read":
                return instance_bake.read(self, a)
            if op == "plan":
                if parenting.ACTIONS.intersection(a):
                    plan, patch = parenting.prepare(self, a)
                    self.doc.materialize(patch)
                    return plan
                if "replace" in a:
                    return model_swap.prepare(self, a, preview=actor == "ui")[0]
                query = dict(a)
                options = query.pop("instances", None)
                plan = composition.plan(self, query, preview=actor == "ui")
                if "instances" in a:
                    plan["instanceDraft"] = instance_bake.proposal(self, plan, query.get("copy"), options)
                if not plan["additions"] and plan.get("pattern", {}).get("kind") == "scatter":
                    if actor == "ui":
                        del plan["additions"]
                        plan.update(visuals=[], bodies={}, visualCount=0)
                    return plan
                candidate = self.doc.materialize(
                    self.doc.composed(
                        plan["additions"], plan["removals"], plan["declarations"], plan.get("jointAdditions")
                    )
                )
                if actor == "ui" and plan["additions"]:
                    composition.preview(self.doc, candidate, plan)
                return plan
            if op == "materials":
                return material_reader.inspect(self, a)
            if op == "material.read":
                return material_library.read(self, a)
            if op in ("material.compare", "lighting.compare", "pixel", "cloth.sample"):
                if "base" in data:
                    require(
                        type(data["base"]) is int and data["base"] == self.revision,
                        "场景版本已改变。",
                        "stale_revision",
                        current=self.revision,
                    )
                sampler = {
                    "cloth.sample": cloth,
                    "pixel": pixel,
                    "lighting.compare": lighting_compare,
                    "material.compare": material_compare,
                }
                return sampler[op].sample(self, a)
            if op == "material.swatches":
                from .material_swatches import Swatches

                return Swatches(self, a)
            if op == "textures":
                page = textures.TexturePage(self, a)
                return page if self.args else page.render()
            if op == "inspect":
                return {
                    "revision": self.revision,
                    "runtime": self.native.inspect() if self.native and self.runtime.get("playing") else self.runtime,
                    "trace": self.trace,
                    "previewError": self.preview_error,
                }
            if op == "feedback.list":
                return records.listing(self)
            if op == "feedback.get":
                return records.get(self, a.get("ref"))
            if op == "projects":
                return projects()
            if op == "settings":
                return self.settings(locations.describe())
            if op == "shortcuts.get":
                return read_shortcuts(self.shortcut_file)[0]
            if op == "preview.get":
                return read_preview(self.preview_file)[0]
            if actor == "ui" and op == "trial.source":
                require(
                    data.get("base") == self.revision and a.get("stamp") == self.stamp,
                    "现场已变化，请重新取样。",
                    "stale_revision",
                )
                return {"files": self.library.bootstrap()}
            if op == "diff":
                return {"revision": self.revision, "changes": self.doc.diff(), "hashes": self.doc.hashes}
            if actor == "ui" and op == "resources.upload":
                return asset_import.upload(self, a)
            accept = actor == "ui" and op == "resources.accept"
            importing = actor == "ui" and op in (
                "resources.import",
                "resources.fbx.import",
                "resources.actor.create",
                "resources.actor.entry",
            )
            registering = actor == "ui" and op == "resources.fbx.register"
            require(accept or importing or registering or op in OPERATIONS, "未知操作。", "unknown_operation", op=op)
            switching = any(task["op"] == "resources.reload" for task, _, _ in self.requests.values())
            require(accept or not switching or op == "close", "资源正在试载，请稍候。", "viewport_busy")
            if op not in ("capture", "close"):
                require(type(data.get("base")) is int and data["base"] == self.revision,
                        "已有新修改，请刷新后再操作。", "stale_revision", current=self.revision)
            if op == "terrain.propose":
                return terrain_sculpt.propose(self, a, actor)
            if op == "resources.reload":
                return self.reload_resources(a)
            if op == "resources.move":
                return self.reload_resources(a, management=asset_desk.Move)
            if importing and op == "resources.fbx.import":
                return fbx_import.Conversion(self, a)
            if importing and op == "resources.actor.create":
                return self.reload_resources(a, management=actors.Create)
            if importing and op == "resources.actor.entry":
                return self.reload_resources(a, management=actor_install.Switch)
            if registering:
                return fbx_sources.register(self, a)
            if importing:
                return self.reload_resources(a, management=asset_import.Import)
            if op == "instances.bake":
                return self.reload_resources({"replay": False}, instance_bake.Candidate(self, a, actor))
            if op == "material.save":
                require(self.doc.three, "材质需要 3D 场景。", "wrong_scene")
                return self.reload_resources({"replay": False}, material_library.Draft(self, a, actor))
            if op == "sequence.save":
                require(self.doc.three, "序列需要 3D 场景。", "wrong_scene")
                return self.reload_resources({"replay": True}, sequences.draft(self, a, actor))
            if op == "input.save":
                return self.reload_resources({"replay": True}, inputs.draft(self, a, actor))
            if op in ("input.sample", "input.extract"):
                a = inputs.prepare(self, a, extract=op == "input.extract")
            if op in ("sequence.sample", "focus"):
                a = sequences.sample(self, a)
            if op == "drive":
                validate_replay(self.project, a, "drive")
                require(len(a["steps"]) <= 250000 and all(item["op"] in ("key", "mouse", "pad", "advance", "clear")
                        for item in a["steps"]), "只接受键鼠、手柄和推进操作。", "unsupported_input")
                require(sum(item.get("frames", 0) for item in a["steps"]) <= 216000, "输入超过一小时。")
            if op == "preview.limit":
                preview_limit(a.get("limit"))
            if op in TRANSPORT:
                require(not self.requests, "上一条播放操作还未完成。", "viewport_busy")
                result = self.send_command(op, a)
                if op not in ("capture", "pick", "preview.limit", *SAMPLES):
                    actor_play.close(self)
                    self.revision += 1
                return result
            if op == "close":
                self.closed = True
                return {"closed": True}
            if op == "shortcuts.save":
                require(actor == "ui", "请在本机工作台更改快捷键。", "local_only")
                save_preference(self.shortcut_file, shortcut_settings(a), read_shortcuts, "快捷键")
                return self.state(True, native_view=native_view)
            if op == "preview.save":
                require(actor == "ui", "请在工作台保存个人偏好。临时调帧请用 preview.limit。", "local_only")
                return save_preference(self.preview_file, preview_settings(a), read_preview, "预览设置")
            if op in ("settings.change", "settings.open"):
                # Directory settings have their own revision. Inspecting or changing
                # them must not advance the document revision or touch recovery files.
                require(actor == "ui", "请在本机设置中操作目录。", "local_only")
                key = a.get("key")
                if op == "settings.open":
                    active = self.active_paths.get(key) if a.get("active") else None
                    return locations.open_path(key, active=active, revision=a.get("revision"))
                require(type(a.get("revision")) is int and type(a.get("preview", False)) is bool,
                        "请刷新设置后再操作。", "stale_settings")
                changed = locations.change(key, a.get("path"), revision=a["revision"],
                                           preview=a.get("preview", False))
                return {"settings": self.settings(changed)}
            # A matching base revision was checked above. The explicit draft
            # identity also guards against a replaced scene or resource bundle.
            previous = None
            identity = data.get("draftBase")
            if (
                actor == "ui"
                and (op == "edit" or native_view and op in ("undo", "redo", "discard"))
                and isinstance(identity, dict)
                and type(identity.get("sceneEpoch")) is int
                and type(identity.get("resourceEpoch")) is int
                and identity == self.draft_base()
            ):
                previous = self.doc.current["entities"]
            elif actor == "cli" and self.native and self.client and op in ("edit", "undo", "redo", "discard"):
                identity = self.draft_base()
                previous = self.doc.current["entities"]
            before = self.doc.patch
            extra = self.modify(op, a, actor)
            self.remote_edit = None
            if op in ("actor.use", "undo", "redo", "discard") and before.get(actor_binding.SLOT) != self.doc.patch.get(
                actor_binding.SLOT
            ):
                # Entity IDs can stay identical while inheritance, models, skeletons
                # and placement cards change. A field delta cannot describe that.
                previous = None
                self.catalog = composition.catalog(self.doc, self.files)
                self.scene_epoch += 1
            if op in ("edit", "undo", "redo", "discard", "transaction") and (
                before.get("/partition", self) is not self.doc.patch.get("/partition", self)
            ):
                # The same qualified ID may now refer to a different file.
                # Drop stale runtime selections before returning the new graph.
                previous = None
                self.reconcile(self.selected_ids)
            actor_play.close(self)
            self.revision += 1
            try:
                self.persist()
            except (OSError, Problem) as exc:
                self.notice = f"个人设置未保存，修改仍在本会话。{exc}"
            # The browser has the exact base revision. A navigation gesture
            # never changes the document, layout, resources or runtime.
            if actor == "ui" and data.get("navigation") is True and op in ("select", "view", "tool", "bookmark"):
                if native_view:
                    self.direct_revision = self.client, self.revision
                return {"navigation": self.navigation()}
            if previous is not None:
                patch = self.doc.edit_packet(previous, native_view=native_view or actor == "cli")
                if patch is not None and actor == "ui":
                    if native_view:
                        self.direct_revision = self.client, self.revision
                    return {**self.state(), "editPatch": patch, **(extra or {})}
                if patch is not None and len(patch["values"]["entities"]) + len(patch["world"]) <= 4096:
                    # Retain one bounded delta, never a previous world or a
                    # patch chain. The CLI still receives its usual receipt.
                    self.remote_edit = self.client, self.revision, identity, patch
            return {**self.state(full=actor == "ui", native_view=native_view), **(extra or {})}

    def navigation(self):
        return {
            "copy": self.project.copy_id,
            "revision": self.revision,
            "notice": self.notice,
            "scene": self.route,
            "selection": self.selection,
            "selectedIds": self.selected_ids,
            "tool": self.tool,
            "view": self.view,
            "bookmarks": self.bookmarks,
            "editorCamera": self.editor_camera,
            "cellFocus": self.cell_frame and self.cell_frame["id"],
        }

    def checked_cell_frame(self, saved):
        frame = saved.get("cellFrame")
        if self.dimension != "3d" or not isinstance(frame, dict) or not isinstance(frame.get("id"), str):
            return None
        previous = frame.get("previous")
        if not isinstance(previous, dict) or set(previous) != set(CELL_VIEW):
            return None
        try:
            self.checked_view(previous)
        except Problem:
            return None
        return {"id": frame["id"], "previous": previous}

    def frame_cell(self, key):
        require(
            self.dimension == "3d" and self.route == self.doc.scene and not self.runtime.get("playing"),
            "请暂停试玩并返回三维宿主场景。",
            "wrong_scene",
        )
        if key is None:
            require(self.cell_frame, "尚未从分区取景，没有可以返回的构图。")
            self.view = self.checked_view(self.cell_frame["previous"])
            self.cell_frame = None
            return
        require(isinstance(key, str) and key, "请指定分区名称。")
        if self.args:
            session = self.host_info().get("session") or {}
            require("cells" in session.get("observe", ()), "当前宿主不支持分区取景。", "unsupported_host")
        cells = self.doc.docs[self.doc.scene].get("partition", {}).get("cells", ())
        row = next((c for c in cells if c["id"] == key), None)
        require(row, "当前场景中没有这个分区。", "unknown_cell", cell=key)
        game = self.doc.docs["game.json"]
        camera, distance = partitions.frame_cell(row, self.editor_camera, game["width"] / game["height"])
        previous = self.cell_frame["previous"] if self.cell_frame else {k: self.view[k] for k in CELL_VIEW}
        self.view = self.checked_view(
            dict(
                camera=camera,
                mode="scene" if self.view["mode"] == "game" else self.view["mode"],
                solo=[],
                previewCells=True,
                clearFog=previous["clearFog"] or distance > self.doc.current["environment"]["fogStart"],
            )
        )
        self.cell_frame = {"id": key, "previous": previous}

    def camera_value(self, camera):
        camera_key = "camera" + self.dimension
        defaults = self.doc.current[camera_key]
        require(isinstance(camera, dict) and set(camera) <= set(CAMERAS[camera_key]) and
                all(valid_value(v, defaults[k]) for k, v in camera.items()), "相机类型或数值无效。")
        value = {**defaults, **camera}
        check = Check(self.project)
        check.file = "observer"
        check.view({camera_key: value})
        require(not check.issues, "镜头无效。", issues=check.issues)
        return value

    def checked_view(self, a):
        require(isinstance(a, dict) and set(a) <= set(self.view), "不支持的视图设置。")
        view = {**self.view, **a}
        require(
            view["mode"] in ("scene", "game", "split")
            and view["space"] in ("local", "world")
            and isinstance(view["camera"], dict)
            and isinstance(view["hidden"], list)
            and all(isinstance(i, str) for i in view["hidden"])
            and isinstance(view["solo"], list)
            and len(view["solo"]) <= 64
            and all(isinstance(i, str) and i for i in view["solo"])
            and (not view["solo"] or self.dimension == "3d")
            and isinstance(view["hiddenLayers"], list)
            and all(type(i) is int for i in view["hiddenLayers"])
            and (not view["topMap"] or self.dimension == "3d")
            and all(
                type(view[k]) is bool
                for k in (
                    "grid",
                    "snap",
                    "axes",
                    "colliders",
                    "frustum",
                    "lightIcons",
                    "topMap",
                    "clearFog",
                    "previewCells",
                )
            ),
            "视图参数无效。",
        )
        if view["camera"]:
            view["camera"] = self.camera_value(view["camera"])
        return view

    def checked_bookmark(self, a):
        require(isinstance(a, dict) and isinstance(a.get("name"), str) and 0 < len(a["name"].strip()) <= 60,
                "请为书签取一个短名称。")
        return {"name": a["name"].strip(), "camera": self.camera_value(a.get("camera", self.view["camera"]))}

    @property
    def preview_error(self):
        if self.failed_preview and self.failed_preview["content"] == self.doc.content:
            return self.failed_preview["message"]
        return None

    def save(self, a, actor):
        require(a.get("stamp") == self.stamp and a.get("content") == self.doc.content,
                "写入范围已变更。重新查看差异后再保存。", "source_conflict")
        if self.args:
            require(not self.preview_error, "请先修复草稿预览。", "preview_failed", reason=self.preview_error)
            require(self.runtime.get("content") == self.doc.content, "请等预览生效或修复错误。", "preview_pending")
        self.versions, self.recent = self.doc.save(self.stamp, actor, self.folder)
        self.library.index.bind(self.versions)
        self.library.updated.update(self.recent["files"])
        self.stamp = self.recent["after"]
        self.asset_index = None
        self.notice = ""
        return {"saved": self.recent}

    @property
    def selection(self):
        return self.selected_ids[-1] if self.selected_ids else ""

    def select(self, args):
        if "ids" in args:
            ids = args["ids"]
            require(
                "id" not in args
                and isinstance(ids, list)
                and len(ids) <= 64
                and all(isinstance(key, str) and key for key in ids)
                and len(set(ids)) == len(ids),
                "请选取至多 64 个不同的场景对象。",
            )
            require(self.dimension == "3d" or len(ids) <= 1, "仅三维场景支持多选。")
        else:
            key = args.get("id")
            require(isinstance(key, str), "找不到对象。", "unknown_entity")
            ids = [key] if key else []
        for key in ids:
            require(
                self.route == self.doc.scene
                and key in self.doc.current["entities"]
                or len(ids) == 1
                and key in self.runtime.get("entities", {}),
                "多选仅支持场景对象。" if len(ids) > 1 else "找不到对象。",
                "unknown_entity",
                id=key,
            )
        self.selected_ids = list(ids)

    def reconcile(self, selected):
        entities = self.doc.current["entities"]
        self.selected_ids = [key for key in selected if key in entities]
        for flag in ("hidden", "solo"):
            self.view[flag] = [
                key
                for key in self.view[flag]
                if key in entities or self.doc.instances.owner(key) not in self.doc.origins
            ]
        # Keep the result of a placement visible, even after duplicating
        # an isolated object. Never change individual visibility settings.
        if self.view["solo"] and any(key not in self.view["solo"] for key in self.selected_ids):
            self.view["solo"] = []

    def compose(self, args, actor):
        if parenting.ACTIONS.intersection(args):
            return parenting.apply(self, args, actor)
        if "replace" in args:
            return model_swap.apply(self, args, actor)
        plan = composition.plan(self, args)
        pattern = plan.get("pattern", {})
        if pattern.get("kind") == "scatter":
            require(
                pattern["copies"] and not (pattern["strict"] and pattern["shortfall"]),
                "符合条件的落点不足。请扩大范围、减小间距或放宽约束。",
                "scatter_shortfall",
                pattern=pattern,
            )
        if plan.get("jointRemovals"):
            require(
                args["remove"].get("joints") is True,
                "对象有关联关节。请核对 plan 的 jointRemovals 后传 remove.joints=true。",
                "has_joints",
                joints=plan["jointRemovals"],
            )
        patch = self.doc.composed(plan["additions"], plan["removals"], plan["declarations"], plan.get("jointAdditions"))
        self.doc.record(patch, plan["label"], actor)
        self.doc.undo[-1].selection = (self.selected_ids, plan["selectedIds"])
        self.reconcile(plan["selectedIds"])
        return {
            "created": [row["id"] for row in plan["additions"]],
            "removed": plan["removals"],
            "declarations": plan["declarations"],
            **({"createdJoints": [row["id"] for row in plan["jointAdditions"]]} if plan.get("jointAdditions") else {}),
            **({"removedJoints": plan["jointRemovals"]} if plan.get("jointRemovals") else {}),
            **({"pattern": plan["pattern"]} if "pattern" in plan else {}),
        }

    def modify(self, op, a, actor):
        if op == "scene.open":
            published = actor == "ui" and self.published and a.get("receipt") == self.published
            require(
                published
                or not self.interval
                or self.interval.get("id")
                or not self.draft
                or not (self.draft.get("note") or self.interval.get("markers") or self.interval.get("events")),
                "请先保存带标注的回看，或主动结束回看。",
                "unsaved_interval",
            )
            self.open_scene(a)
        elif op == "resources.accept":
            require(self.pending_resources, "候选包已过期。", "stale_resources")
            if self.native:
                self.native.accept_candidate(a.get("key"))
            else:
                self.pending_resources.accept(self, a.get("key"))
        elif op == "select":
            self.select(a)
        elif op == "tool":
            self.tool = self.checked_tool(a.get("name"))
        elif op == "edit":
            self.doc.edit(a, actor)
        elif op == "compose":
            return self.compose(a, actor)
        elif op == "actor.use":
            return actor_binding.apply(self, a, actor)
        elif op in ("undo", "redo"):
            action = self.doc.travel(op == "undo")
            if action.selection:
                self.reconcile(action.selection[0 if op == "undo" else 1])
            elif any(
                self.doc.instances.owner(key) in self.doc.origins and key not in self.doc.current["entities"]
                for key in self.selected_ids
            ):
                self.reconcile(self.selected_ids)
        elif op == "discard":
            self.doc.record(self.doc.persisted, "放弃临时修改", actor)
            self.reconcile(self.selected_ids)
        elif op == "view":
            if "frameCell" in a:
                require(len(a) == 1, "分区取景请单独传入 frameCell。")
                self.frame_cell(a["frameCell"])
            else:
                self.view = self.checked_view(a)
        elif op == "bookmark":
            value = self.checked_bookmark(a)
            others = [b for b in self.bookmarks if b["name"] != value["name"]]
            require(a.get("remove") or len(others) < 24, "最多保留 24 个镜头。")
            self.bookmarks = others if a.get("remove") else [*others, value]
        elif op == "applyCamera":
            key = "camera" + self.dimension
            self.doc.edit({"label": "应用观察镜头", "changes": [
                {"path": f"/{key}/{k}", "value": v} for k, v in self.camera_value(self.view["camera"]).items()
                if k in CAMERAS[key]]}, actor)
        elif op in ("compare.mount","feedback.decide"):
            require(actor == "ui" and self.args, "需要在本地工作台确认。", "local_only")
            if op == "feedback.decide":
                return comparison.decide(self, a)
            require("compare" in self.adapter.features, "双工程并排复验请使用 --target web。", "unsupported_target")
            return comparison.mount(self, a)
        elif op == "feedback.import":
            return records.import_file(self, a.get("text"))
        elif op == "feedback.publish":
            require(actor == "ui", "请通过 feedback.save 保存当前画面。", "local_only")
            result = records.publish(self, a)
            self.published = result["receipt"]["id"]
            return result
        elif op == "save":
            return self.save(a, actor)
        elif op == "prefab.export":
            return prefab_export.prepare(self, a, write=True)
        elif op == "terrain.create":
            return terrain.create(self, a)
        elif op == "terrain.derive":
            return terrain_sculpt.derive(self, a, actor)
        elif op == "transaction":
            require(not self.args, "在线操作请先预览再保存。")
            require(a.get("stamp") == self.stamp, "工程版本已变更。", "source_conflict")
            if "compose" in a:
                require(isinstance(a["compose"], dict) and "changes" not in a, "请指定一批布景操作。")
                self.compose(a["compose"], actor)
            else:
                self.doc.edit(a, actor)
            if a.get("save") is True:
                return self.save(a, actor)
        elif op in ("layout", "resetLayout"):
            value = validate_layout(a) if op == "layout" else layout()
            locations.atomic_json(self.preferences, {"v": PROTOCOL, "layout": value})
            self.layout = value
        elif op == "collaborate":
            require(actor == "ui" and type(a.get("enabled")) is bool, "请在本机界面设置协作。", "local_only")
            self.shared = a["enabled"]
        elif op == "open":
            require(not self.doc.overrides, "请先保存或放弃当前修改。", "unsaved")
            require(isinstance(a.get("project"), str) and a["project"], "请指定工程。")
            require(self.args and not self.args.build_dir, "指定独立构建目录时，请另开会话。")
            self.load(Project.load(a["project"]))
        else:
            raise Problem("unknown_operation", "未知操作。", op=op)

    def release_resources(self):
        terrain_sculpt.release(self)
        actor_play.close(self)
        if self.gallery:
            self.gallery.close()
            self.gallery = None
        asset_import.release(self)
        self.terrain_plan = None
        self.native_sample = None
        if self.native:
            self.native.close()
            self.native = None
        if self.pending_resources:
            self.pending_resources.work.cleanup()
            self.pending_resources = None
        if self.bundle:
            self.bundle.cleanup()
            self.bundle = None

    def reload_resources(self, args, candidate=None, *, management=None):
        require(not self.requests, "请等当前播放操作完成。", "viewport_busy")
        require(not self.interval and not self.draft, "请先结束反馈回看。", "review_active")
        require(self.route == self.doc.scene, "请先回到编辑场景或打开现场源文件。", "wrong_scene")
        # Reserve the viewport before packing. The session lock keeps sync
        # from receiving this command until all files have been verified.
        task = self.send_command("resources.reload", {})
        try:
            if management:
                pending = management(self, args).prepare(self)
            else:
                pending = resources.Pending(self, args, candidate)
                pending.build(self)
            self.pending_resources = pending
            self.requests[task["pending"]][0]["args"] = pending.command
        except Exception:
            del self.requests[task["pending"]]
            raise
        return task

    def send_command(self, op, a):
        require(self.args and time.monotonic() - self.last_browser < 5, "编辑器画面未连接。", "no_viewport")
        self.latest += 1
        task = {"id": self.latest, "op": op, "args": a}
        if op in SAMPLES:
            task["revision"] = self.revision
        flag = threading.Event()
        self.requests[self.latest] = (task, flag, {})
        return {"pending": self.latest, "revision": self.revision}

    def wait(self, serial):
        with self.lock:
            task, flag, reply = self.requests[serial]
        try:
            require(flag.wait(1200 if task["op"] == "compare.open" else 90), "等待画面处理超时。请检查页面。", "viewport_timeout")
            if task["op"] == "resources.reload" and self.pending_resources:
                # Only forward the server's bounded difference. The browser
                # acknowledges commands with a display string, not state.
                self.pending_resources.raise_mismatch()
            require(reply.get("ok"), reply.get("message", "执行失败。"), reply.get("code") or "viewport_error")
            if task["op"] in SAMPLES:
                require(self.revision == task["revision"], "现场已变化，请重新取样。", "stale_revision")
                return {"revision": self.revision, "stamp": self.stamp, "result": reply["result"]}
            return {**self.state(), "result": reply.get("result")}
        finally:
            with self.lock:
                self.requests.pop(serial, None)
                if task["op"] == "resources.reload" and self.pending_resources:
                    if self.native:
                        self.native.discard_candidate()
                    self.pending_resources.work.cleanup()
                    self.pending_resources = None

    def sample_scope(self):
        return self.client, self.project.copy_id, self.scene_epoch, self.resource_epoch, self.stamp, self.doc.content

    def native_runtime(self, ref):
        if not self.native_sample or not self.native or not isinstance(ref, dict):
            return None
        key, scope, ticks, world = self.native_sample
        if (
            ref.get("id") != key
            or self.sample_scope() != scope
            or ref.get("content") != self.doc.content
            or type(ref.get("ticks")) is not int
            or ref["ticks"] != ticks
            or type(ref.get("playing")) is not bool
        ):
            return None
        return {**world, "content": self.doc.content, "ticks": ticks, "playing": ref["playing"]}

    def refresh(self, data, native_view):
        pending, self.remote_edit = self.remote_edit, None
        if native_view and pending:
            client, revision, base, patch = pending
            if (
                client == self.client
                and self.revision == revision
                and data.get("copy") == self.project.copy_id
                and data.get("epoch") == self.scene_epoch
                and type(data.get("revision")) is int
                and data["revision"] == revision - 1
                and data.get("draftBase") == base
                and self.draft_base() == {**base, "content": patch["content"]}
            ):
                return {**self.state(), "editPatch": patch}
        return self.state(True, native_view=native_view)

    def sync(self, data, *, native_view=False):
        with self.lock:
            if data.get("clientId") != self.client:
                return {"superseded": True}
            self.last_browser = time.monotonic()
            refresh = data.get("revision") != self.revision or data.get("copy") != self.project.copy_id
            if data.get("copy") == self.project.copy_id and data.get("epoch", self.scene_epoch) == self.scene_epoch:
                sample = data.get("sample", self.last_sample + 1)
                fresh = type(sample) is int and sample > self.last_sample
                if fresh and "runtimeRef" in data:
                    runtime = self.native_runtime(data["runtimeRef"])
                    if runtime is None:
                        # A newer inspection can overtake the browser. Retry
                        # this same sample in full before acknowledging any CLI
                        # command, or advancing the sample counter.
                        return {"resendRuntime": True}
                    data = {**data, "runtime": runtime}
                # A lightweight heartbeat can arrive ahead of the larger
                # preview packet that authorizes a save. Only a newer sample
                # may supersede it, not an empty poll.
                if fresh and any(k in data for k in ("runtime", "trace", "previewError")):
                    self.last_sample = sample
                failure = data.get("previewError")
                if (
                    fresh
                    and isinstance(failure, dict)
                    and failure.get("content") == self.doc.content
                    and isinstance(failure.get("message"), str)
                    and failure["message"]
                ):
                    self.failed_preview = {"content": self.doc.content, "message": failure["message"][:4096]}
                elif (
                    fresh
                    and isinstance(data.get("runtime"), dict)
                    and data["runtime"].get("content") == self.doc.content
                ):
                    self.failed_preview = None
                    self.runtime = data["runtime"]
                    path = self.runtime.get("scene", self.doc.scene)
                    if isinstance(path, str) and path != self.route:
                        self.remember()
                        self.visit(path)
                if fresh and isinstance(data.get("trace"), dict) and data["trace"].get("content") == self.doc.content:
                    self.trace = data["trace"]
                if isinstance(data.get("metrics"), dict):
                    self.metrics = data["metrics"]
                if "interval" in data:
                    self.interval = data["interval"]
                if "draft" in data:
                    self.draft = data["draft"]
                for item in data.get("done", []):
                    match = self.requests.get(item["id"])
                    if match:
                        match[2].update(item)
                        match[1].set()
                if native_view and self.direct_revision == (self.client, self.revision):
                    # A heartbeat queued behind an edit can race its small
                    # direct reply. Give that reply one poll to arrive. Any
                    # second miss, other writer or pending CLI work must get
                    # the current state without waiting for another edit.
                    self.direct_revision = None
                    revision = data.get("revision")
                    if type(revision) is int and revision == self.revision - 1 and not self.requests:
                        refresh = False
            return {
                "revision": self.revision,
                "state": self.refresh(data, native_view) if refresh else None,
                "navigation": self.navigation() if data.get("route", self.route) != self.route else None,
                "commands": [task for task, flag, _ in self.requests.values() if not flag.is_set()],
                **terrain_sculpt.notice(self),
                "closed": self.closed,
            }
