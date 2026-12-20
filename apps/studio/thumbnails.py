"""Content-addressed thumbnails, isolated from gameplay, source scripts and the editor lock."""

from __future__ import annotations

import base64
from collections import OrderedDict
from io import BytesIO
import os
from pathlib import Path
import tempfile
import threading
import time

from toolchain.build.identity import fingerprint, digest
from toolchain.projects.project import Problem, scratch_dir, write_json
from toolchain.workspace import locations
from . import composition, material_library
from .document import require
from .native import checked, prepare_files
from .thumbnail_layout import FRAME, WIDTH, HEIGHT, COLUMNS, LIMIT, picture, sheet

MAX_FILES = 96
MAX_BYTES = 96 * 1024**2
CACHE_ITEMS = 512
CACHE_BYTES = 24 * 1024**2
IDLE = 20


def describe(session):
    result = dict(
        search={"op": "catalog", "args": {"query": "skinned", "limit": 12}},
        query="source, label, file, model, material, clip, animated, skinned, terrain",
        preview={"op": "catalog.preview", "args": {"source": "<source>"}},
    )
    if supported(session):
        result["thumbnails"] = dict(
            op="catalog.thumbnails",
            args={"sources": ["<source>"]},
            limit=LIMIT,
            width=WIDTH,
            height=HEIGHT,
            format="data:image/png;base64",
            framing=["full", "detail"],
        )
    return result


def supported(session):
    # A custom C++ game's startup hooks cannot be replaced by an empty Lua script.
    return bool(
        session.native
        and session.adapter
        and session.dimension == "3d"
        and "script" in session.project.game
        and getattr(session.adapter.process, "isolated_media", False)
    )


def frame(result, size=FRAME):
    from PIL import Image

    source = result["image"]
    if isinstance(source, bytes):
        canvas = Image.frombytes("RGBA", size, source).convert("RGB")
    else:
        payload = source.removeprefix("data:image/png;base64,")
        with Image.open(BytesIO(base64.b64decode(payload))) as im:
            require(im.size == size, "预览尺寸不匹配。", "bad_frame")
            canvas = im.convert("RGB")
    return canvas


def encode(tile):
    data = BytesIO()
    tile.save(data, "PNG", compress_level=2)
    return "data:image/png;base64," + base64.b64encode(data.getvalue()).decode("ascii")


def detail_camera(tile, item):
    """Find a representative clump if a full view reduces a field to dots."""
    from PIL import Image, ImageChops

    bg = Image.new("RGB", tile.size, tile.getpixel((0, 0)))
    mask = ImageChops.difference(tile, bg).convert("L").point(lambda p: 255 if p > 14 else 0)
    coverage = mask.histogram()[255] / (WIDTH * HEIGHT)
    if not 0.001 < coverage < 0.025:
        return
    # Find a dense neighbourhood and centre the close-up on its visible pixels.
    groups = mask.resize((16, 12), Image.Resampling.BOX)
    col, row = max(((x, y) for x in range(16) for y in range(12)), key=lambda p: groups.getpixel(p))
    x, y = col * 12, row * 12
    left, top, right, bottom = mask.crop((x, y, x + 12, y + 12)).getbbox()
    a = (x + (left + right) / 2 - WIDTH / 2) / HEIGHT
    b = (HEIGHT / 2 - y - (top + bottom) / 2) / HEIGHT
    query = sheet([item])
    # A separate camera keeps neighbouring tiles independent even in close-up.
    root = query["additions"][0]
    root["position"] = list(item.nodes[0]["position"])
    query["camera3d"].update(eye=[a, b, 12], target=[a, b, 0], height=0.052)
    return query


class Sheet:
    """Resolve trusted catalogue entries under the lock. Draw outside it in the HTTP handler."""

    def __init__(self, session, args):
        require(supported(session), "当前宿主不能读取独立缩略图。", "unsupported_host")
        names = args.get("sources")
        require(
            args.keys() <= {"sources", "scene", "stamp"}
            and isinstance(names, list)
            and 0 < len(names) <= LIMIT
            and all(isinstance(name, str) for name in names),
            "请指定 1 至 12 个布景来源。",
        )
        self.bind(session, args)
        files = {f["path"]: f for f in session.files}
        library = {}

        def read_material(path):
            if path not in library:
                library[path] = material_library.load(session, path)["material"]
            return library[path]

        for source in names:
            try:
                item = session.frames.preview(composition.resolve(session, source))
                visual = picture(item, files, session.versions["resources"], self.version, read_material=read_material)
                self.rows.append(dict(source=source, key=visual.key, nodes=len(visual.nodes), size=visual.size))
                self.unique.setdefault(visual.key, visual)
            except Problem as exc:
                self.rows.append(dict(source=source, reason=str(exc), code=exc.code))

    def bind(self, session, args):
        require(
            args.get("scene", session.doc.scene) == session.doc.scene
            and args.get("stamp", session.stamp) == session.stamp,
            "布景目录已变化，请刷新。",
            "stale_resources",
        )
        if not session.gallery:
            session.gallery = Gallery()
        self.gallery = session.gallery
        self.revision = session.revision
        self.scene = session.doc.scene
        self.stamp = session.stamp
        self.project = session.project
        self.driver = session.adapter.process
        self.binary = session.binary
        self.program = session.program
        self.identity = {name: session.versions[name] for name in ("engine", "engineSha256", "codeSha256")}
        self.engine = {k: v for k, v in session.versions["resources"].items() if k.startswith("engine/shaders/")}
        self.renderer = session.project.game.get("player", {}).get("windowsRenderer", "auto")
        self.version = fingerprint([self.program, self.engine, self.renderer])
        self.rows = []
        self.unique = {}

    @staticmethod
    def generated():
        return {}

    query = staticmethod(sheet)

    def render(self):
        return self.gallery.render(self)


class Gallery:
    """Per-session image LRU. The worker holds only a bounded set of verified media copies."""

    def __init__(self):
        self.lock = threading.Lock()
        self.closed = False
        self.cache = OrderedDict()
        self.bytes = 0
        self.deadline = 0
        self.timer = None
        self.launches = self.draws = 0
        self.player = self.work = None
        self.loaded = {}
        self.staged = 0

    def remember(self, key, image):
        if key in self.cache:
            self.bytes -= len(self.cache.pop(key)[0])
        self.cache[key] = image
        self.bytes += len(image[0])
        while self.bytes > CACHE_BYTES or len(self.cache) > CACHE_ITEMS:
            self.bytes -= len(self.cache.popitem(last=False)[1][0])

    def release(self):
        player, self.player = self.player, None
        try:
            if player:
                player.close()
        except (OSError, Problem):
            pass
        finally:
            if self.work:
                self.work.cleanup()
                self.work = None
            self.loaded.clear()
            self.staged = 0

    def close(self):
        with self.lock:
            self.closed = True
            if self.timer:
                self.timer.cancel()
                self.timer = None
            self.release()
            self.cache.clear()
            self.bytes = 0

    def reap(self):
        # Closing a graphics context can take time. Keep that wait outside
        # the editor's request loop and never extend the lifetime on hits.
        with self.lock:
            self.timer = None
            if self.player and not self.closed:
                if time.monotonic() >= self.deadline:
                    self.release()
                else:
                    self.arm()

    def arm(self):
        if self.timer is None and self.player:
            self.timer = threading.Timer(max(0, self.deadline - time.monotonic()), self.reap)
            self.timer.daemon = True
            self.timer.start()

    def open(self, request):
        self.work = tempfile.TemporaryDirectory(prefix="studio-palette-", dir=scratch_dir(), ignore_cleanup_errors=True)
        root = Path(self.work.name).resolve()
        locations.protect_generated(root)
        require(not locations.overlap(root, request.project.path), "缩略图缓存应位于工程之外。", "protected_path")
        binary = root / "bin"
        self.data = binary / "data"
        inputs = [(request.binary / name, binary / name, digest) for name, digest in request.program.items()]
        fonts = {f"engine/{folder}font.{ext}": None for folder in ("", "playtest/") for ext in ("json", "png")}
        inputs.extend(
            (request.binary / "data" / name, self.data / name, digest)
            for name, digest in {**request.engine, **fonts}.items()
        )
        prepare_files(inputs)
        # No project script, scene, data file or preload list is executed.
        script, scene = "assets/scripts/studio.lua", "scenes/studio.json"
        write_json(
            self.data / "game.json",
            dict(
                id="palette",
                title="Ifscape",
                width=FRAME[0],
                height=FRAME[1],
                scene=scene,
                script=script,
                player={"windowsRenderer": request.renderer},
            ),
        )
        (self.data / script).parent.mkdir(parents=True)
        (self.data / script).write_text("return {update=function() end}\n", encoding="ascii")
        (self.data / "scenes").mkdir()
        write_json(self.data / scene, dict(name="Studio", entities=[]))
        hashes = {name: digest((self.data / name).read_bytes()) for name in (scene, "game.json")}
        write_json(
            self.data / "engine/playtest.json",
            dict(
                **request.identity,
                resources={**request.engine, **hashes},
                scripts={script: digest((self.data / script).read_bytes())},
            ),
        )
        self.player = request.driver.launch(
            binary, request.project, root / "control", {**os.environ, "IFSCAPE_HOME": str(root)}
        )
        try:
            self.player.ready()
            self.player.negotiate()
        except Problem as error:
            details = error.details.get("errors") or [str(error)]
            raise Problem("gallery_start", "\n".join(details)) from error
        self.launches += 1

    def stage(self, request, media, cost, *, generated=None):
        if self.player and (
            self.version != request.version
            or not self.player.running()
            or any(name in self.loaded and self.loaded[name] != value for name, value in media.items())
            or len(self.loaded.keys() | media.keys()) > MAX_FILES
            or self.staged + sum(cost[k] for k in media.keys() - self.loaded.keys()) > MAX_BYTES
        ):
            self.release()
        if not self.player:
            self.version = request.version
            try:
                self.open(request)
            except BaseException:
                self.release()
                raise
        pending = media.keys() - self.loaded.keys()
        errors = {}
        if pending:
            # A broken dependency invalidates only its consumers. Never place
            # unverified bytes in the running player's media directory.
            with tempfile.TemporaryDirectory(dir=self.work.name) as transfer:
                scratch = Path(transfer) / "media"
                for name in pending:
                    dest = self.data / name
                    try:
                        if generated and name in generated:
                            scratch.write_bytes(generated[name])
                        else:
                            prepare_files([(request.binary / "data" / name, scratch, media[name])])
                        require(scratch.stat().st_size == cost[name], "构建资源大小已变化。", "rebuild_required")
                        dest.parent.mkdir(parents=True, exist_ok=True)
                        require(
                            dest.parent.resolve() == dest.parent and not dest.exists(),
                            "独立预览的资源位置已变化。",
                            "rebuild_required",
                        )
                        scratch.replace(dest)
                    except (Problem, OSError) as exc:
                        errors[name] = exc
                        continue
                    self.loaded[name] = media[name]
                    self.staged += cost[name]
        return errors

    @staticmethod
    def error(exc):
        if isinstance(exc, Problem):
            return dict(reason=str(exc), code=exc.code)
        return dict(reason="临时预览不可用，请重新载入。", code="preview_error")

    def capture(self, query):
        value = frame(checked(self.player.preview("observe", FRAME, query=query)))
        self.draws += 1
        return value

    def draw(self, request, items, images, errors):
        if not items:
            return
        try:
            media = {k: v for picture in items for k, v in picture.media.items()}
            cost = {}
            for name in media:
                try:
                    cost[name] = (request.binary / "data" / name).lstat().st_size
                except OSError:
                    # The per-file verification below reports unavailable media.
                    cost[name] = 0
            generated = request.generated()
            for name, data in generated.items():
                media[name], cost[name] = digest(data), len(data)
            if len(media) > MAX_FILES or sum(cost.values()) > MAX_BYTES or sum(len(p.nodes) for p in items) > 64:
                raise Problem("manual_preview", "此组超出自动预览预算，请单击查看。")
            failures = self.stage(request, media, cost, generated=generated)
            if missing := failures.keys() & generated.keys():
                raise failures[min(missing)]
            if failures:
                for item in items:
                    if missing := failures.keys() & item.media.keys():
                        name = min(missing)
                        errors[item.key] = dict(self.error(failures[name]), file=name)
                items = [item for item in items if item.key not in errors]
                if not items:
                    return
            canvas = self.capture(request.query(items))
            for i, item in enumerate(items):
                x, y = (i % COLUMNS) * WIDTH, (i // COLUMNS) * HEIGHT
                tile = canvas.crop((x, y, x + WIDTH, y + HEIGHT))
                framing = "full"
                if item.spread and (query := detail_camera(tile, item)):
                    from PIL import Image, ImageOps

                    tile = ImageOps.fit(self.capture(query), tile.size, method=Image.Resampling.LANCZOS)
                    framing = "detail"
                image = (encode(tile), framing)
                images[item.key] = image
                self.remember(item.key, image)
        except (Problem, OSError, ValueError) as exc:
            # Isolate a problematic entry without stranding the other cards.
            if len(items) > 1 and getattr(exc, "code", "") in ("manual_preview", "player_error"):
                half = len(items) // 2
                self.draw(request, items[:half], images, errors)
                self.draw(request, items[half:], images, errors)
                return
            for item in items:
                errors[item.key] = self.error(exc)

    def render(self, request):
        with self.lock:
            require(not self.closed, "布景会话已关闭。", "wrong_session")
            images = {k: self.cache[k] for k in request.unique if k in self.cache}
            for key in images:
                self.cache.move_to_end(key)
            hits = len(images)
            errors = {}
            self.draw(request, [item for key, item in request.unique.items() if key not in images], images, errors)
            if hits < len(request.unique):
                self.deadline = time.monotonic() + IDLE
                self.arm()
            for row in request.rows:
                if key := row.get("key"):
                    if key in images:
                        row["image"], row["framing"] = images[key]
                    else:
                        row.update(errors[key])
            return dict(
                revision=request.revision,
                stamp=request.stamp,
                scene=request.scene,
                width=WIDTH,
                height=HEIGHT,
                items=request.rows,
                stats=dict(
                    hits=hits,
                    unique=len(request.unique),
                    entries=len(self.cache),
                    bytes=self.bytes,
                    stagedBytes=self.staged,
                    launches=self.launches,
                    draws=self.draws,
                ),
            )
