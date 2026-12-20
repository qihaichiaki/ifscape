"""Loopback-only Studio. One server owns one document and an opt-in CLI endpoint."""
from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import hashlib
import mimetypes
import os
from pathlib import Path
import re
import secrets
import sys
import time
from urllib.parse import parse_qs, urlsplit, unquote
import webbrowser

from toolchain.workspace import locations
from toolchain.inspection.replay import lookup
from toolchain.projects.project import Problem, Project, parse_object, read_object, VERSION
from .resources import MEDIA, media_tag
from .session import Session, PROTOCOL, require
from .hosts import for_target
from .thumbnails import Sheet
from .image_pair import Pair
from .pixel import Pixels
from .cloth import Sample as ClothSample
from .textures import TexturePage
from .fbx_import import Conversion
from . import actor_play, terrain_sculpt

STATIC = Path(__file__).resolve().parent / "frontend"
GAME = {"index.html", "game.data", "game.wasm", "game.js"}
FIRST_PAGE_SECONDS = 90


def byte_range(header, size):
    """One byte interval for HTML media. Ignore other units and multipart requests."""
    match = re.fullmatch(r"bytes=[ \t]*([0-9]*)-([0-9]*)", header.strip(), re.I | re.ASCII)
    if not size or not match or not any(match.groups()):
        return None

    def offset(text):
        # A request may contain more digits than Python permits int() to parse.
        digits = text.lstrip("0")
        return size if len(digits) > 19 else min(size, int(digits or "0"))

    first, last = match.groups()
    if not first:
        return size - offset(last), size
    return offset(first), min(size, offset(last) + 1) if last else size


def verified_slice(path, expected, size, span):
    # Validate the same bytes that are returned. Even a tail probe must not
    # accidentally start playing an external replacement before it is mounted.
    if span is None or span == (0, size):
        raw = path.read_bytes()
        return raw if len(raw) == size and hashlib.sha256(raw).hexdigest() == expected else None
    first, stop = span
    result = bytearray()
    identity = hashlib.sha256()
    position = 0
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            identity.update(chunk)
            lo, hi = max(0, first - position), min(len(chunk), stop - position)
            if lo < hi:
                result.extend(memoryview(chunk)[lo:hi])
            position += len(chunk)
    return result if position == size and identity.hexdigest() == expected else None


def error(exc):
    return {"ok": False, "v": PROTOCOL, "error": {"code": getattr(exc, "code", "studio_error"),
                                                   "message": str(exc), **getattr(exc, "details", {})}}


def browser_state(state):
    """Omit only duplicate immutable snapshots for a cooperating viewport."""
    doc = state.get("document")
    if (
        isinstance(doc, dict)
        and "values" in doc
        and doc["values"] is doc.get("source")
        and "world" in doc
        and doc["world"] is doc.get("originalWorld")
    ):
        compact = {k: v for k, v in doc.items() if k not in ("source", "originalWorld")}
        return {**state, "document": {**compact, "sharedBaseline": True}}
    return state


def cli_fields(request):
    # Never report a selection failure in place of a mutation receipt.
    fields = request.get("responseFields")
    if fields is None or request.get("op") not in (
        "state",
        "document",
        "hierarchy",
        "materials",
        "material.compare",
        "lighting.compare",
        "pixel",
        "cloth.sample",
        "material.read",
        "material.swatches",
    ):
        return None
    require(
        isinstance(fields, list) and fields and all(isinstance(p, str) for p in fields),
        "请传入要读取的 JSON Pointer 列表。",
        "bad_request",
    )
    return fields


def choose(start):
    try:
        import tkinter as tk
        from tkinter import filedialog
    except ImportError as exc:
        raise Problem("picker_unavailable", "本机没有目录选择器。请将目录路径粘贴到输入框。") from exc
    root = tk.Tk()
    root.withdraw()
    try:
        root.attributes("-topmost", True)
        value = filedialog.askdirectory(parent=root, title="选择本机目录", initialdir=start or None)
        return {"path": str(Path(value)) if value else ""}
    finally:
        root.destroy()


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def handle_one_request(self):
        try:
            super().handle_one_request()
        except ConnectionError:
            # Closing or reloading a tab can abort a persistent loopback connection.
            self.close_connection = True

    def log_message(self, *args):
        pass

    def reply(self, out, kind="application/json", status=200, headers=None):
        frame = b""
        if isinstance(out, dict):
            if isinstance(out.get("image"), bytes) and "previewFrame" in out:
                frame = out.pop("image")
            out = json.dumps(out, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()
            if frame:
                kind = "application/octet-stream"
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(out) + len(frame)))
        if frame:
            self.send_header("Ifscape-Frame-Offset", str(len(out)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("X-Frame-Options", "SAMEORIGIN")
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        try:
            self.wfile.write(out)
            if frame:
                self.wfile.write(frame)
        except (ConnectionError, OSError):
            pass

    def route(self):
        app = self.server
        path = unquote(urlsplit(self.path).path)
        if self.headers.get("Host") != app.host or self.headers.get("Origin") not in (None, "http://" + app.host):
            return None
        return path[len(app.prefix):] if path.startswith(app.prefix) else None

    def do_GET(self):
        path = self.route()
        if path is None:
            return self.send_error(404)
        session = self.server.session
        try:
            candidate = session.candidate
            pending = session.pending_resources
            if candidate and path.startswith("proposal/"+candidate.key+"/"):
                name = path.split("/",2)[2] or "index.html"
                if name.startswith("resource/"):
                    return self.media(candidate, name[9:])
                if name not in GAME:
                    return self.send_error(404)
                file = candidate.binary / name
            elif pending and path.startswith("reload/" + pending.key + "/game/"):
                if not session.adapter or session.adapter.process:
                    return self.send_error(404)
                name = path.split("/", 3)[3] or "index.html"
                if name not in GAME:
                    return self.send_error(404)
                file = pending.binary / name
            elif path.startswith("game/"):
                if not session.adapter or session.adapter.process:
                    return self.send_error(404)
                name = path[5:] or 'index.html'
                if name not in GAME:
                    return self.send_error(404)
                file = session.binary / name
            elif path.startswith("resource/"):
                name = path[9:]
                if not any(x["path"] == name and "." + x["type"] in MEDIA for x in session.files):
                    return self.send_error(404)
                return self.media(session, name)
            else:
                path = path or "index.html"
                file = STATIC / path
                if (not file.resolve().is_relative_to(STATIC) or file.suffix not in (".css", ".html", ".js", ".svg")
                        or not file.is_file()):
                    return self.send_error(404)
            types = {".js": "text/javascript", ".wasm": "application/wasm", ".css": "text/css",
                     ".html": "text/html; charset=utf-8", ".data": "application/octet-stream"}
            self.reply(file.read_bytes(), types.get(file.suffix) or mimetypes.guess_type(str(file))[0] or
                       "application/octet-stream")
        except (OSError, ValueError):
            self.send_error(404)

    def media(self, source, name):
        expected = source.versions["resources"].get(name)
        suffix = Path(name).suffix.lower()
        if not expected or not name.startswith("assets/") or suffix not in MEDIA:
            return self.send_error(404)
        version = parse_qs(urlsplit(self.path).query, keep_blank_values=True, max_num_fields=8).get("v")
        if version is not None and version != [media_tag(expected)]:
            return self.send_error(409)
        # Match the mounted player while the source is being replaced in an
        # external tool. Some portable builds retain only the packed data.
        for root in (source.binary / "data", source.binary.parent / "staging/data", source.project.path):
            path = root / name
            if not path.resolve().is_relative_to(root.resolve()) or locations.linked(path) or not path.is_file():
                continue
            size, span, headers = path.stat().st_size, None, {}
            kind = {".wav": "audio/wav", ".ogg": "audio/ogg"}.get(suffix)
            if kind:
                etag = f'"{expected}"'
                headers = {"Accept-Ranges": "bytes", "ETag": etag}
                if self.headers.get("If-Range", etag) == etag:
                    span = byte_range(",".join(self.headers.get_all("Range", [])), size)
            raw = verified_slice(path, expected, size, span)
            if raw is None:
                continue
            if span is None:
                return self.reply(raw, kind or mimetypes.guess_type(name)[0], headers=headers)
            start, stop = span
            if start >= stop:
                headers["Content-Range"] = f"bytes */{size}"
                return self.reply(b"", kind, 416, headers)
            headers["Content-Range"] = f"bytes {start}-{stop - 1}/{size}"
            return self.reply(raw, kind, 206, headers)
        return self.send_error(409)

    def do_POST(self):
        path = self.route()
        app = self.server
        if path not in {"bootstrap", "ui", "cli", "sync", "choose", "leave"}:
            return self.send_error(404)
        session = app.session
        try:
            length = int(self.headers.get("Content-Length", 0))
            require(0 < length <= 56 * 1024 * 1024 and self.headers.get_content_type() == "application/json",
                    "需要 JSON 请求。", "bad_request")
            data = parse_object(self.rfile.read(length), "studio")
            client = data.get("clientId")
            viewport = path != "cli" and self.headers.get("Ifscape-Document") == "viewport-v2"
            native_view = viewport and session.native is not None
            fields = None
            if path != "cli":
                require(isinstance(client, str) and 8 <= len(client) <= 64, "打开工作台后再操作。", "no_viewport")
                if path not in ("bootstrap", "sync", "leave"):
                    require(client == session.client, "另一窗口已接管会话。", "replaced_window")
            if path == "bootstrap":
                with session.lock:
                    if session.client != client:
                        actor_play.close(session)
                        terrain_sculpt.release(session, owner="ui")
                        session.metrics.pop("preview", None)
                        session.last_sample = 0
                    session.client = client
                    session.last_browser = time.monotonic()
                    app.left = None
                    result = {
                        **session.state(True, native_view=native_view),
                        "draft": session.draft,
                        "launch": app.launch,
                        "savedFiles": {} if native_view else session.library.bootstrap(),
                    }
                    app.launch = None
            elif path == "sync":
                result = session.sync(data, native_view=native_view)
            elif path == "leave":
                if client == session.client:
                    app.left = time.monotonic()
                result = {}
            elif path == "choose":
                result = choose(data.get("path"))
            else:
                # Serialize permission checks, project switches and registration.
                # Never hold the lock while waiting for a browser command to finish.
                with session.lock:
                    require(not session.closed, "本机会话已结束。", "no_session")
                    if path == "cli":
                        require(session.shared, "当前会话没有开启协作。", "private_session")
                        fields = cli_fields(data)
                    result = session.request(
                        data, "cli" if path == "cli" else "ui", native_view=native_view, fields=fields
                    )
                    if data["op"] in ("open", "collaborate", "close"):
                        app.register()
                if isinstance(result, (Sheet, TexturePage, Pair, Pixels, ClothSample)):
                    result = result.render()
                elif isinstance(result, Conversion):
                    result = result.run()
                elif "pending" in result:
                    result = session.wait(result["pending"])
            if viewport:
                if path in ("bootstrap", "ui"):
                    result = browser_state(result)
                elif path == "sync" and result.get("state"):
                    result = {**result, "state": browser_state(result["state"])}
            reply = {"ok": True, "v": PROTOCOL, **result}
            if fields:
                reply = {
                    "ok": True,
                    "v": PROTOCOL,
                    "projected": True,
                    "selected": {p: lookup(reply, p) for p in fields},
                }
            self.reply(reply)
        except (Problem, OSError, KeyError, ValueError, TypeError, IndexError, RecursionError) as exc:
            self.reply(error(exc))


class StudioServer(ThreadingHTTPServer):
    daemon_threads = True
    block_on_close = False
    request_queue_size = 40
    allow_reuse_address = False

    def __init__(self, session, port):
        super().__init__(("127.0.0.1", port), Handler)
        self.session = session
        self.host = f"127.0.0.1:{self.server_port}"
        self.prefix = "/" + secrets.token_hex(20) + "/"
        self.url = "http://" + self.host + self.prefix
        self.launch = None
        self.registry = locations.session_registry() / (session.id + ".json")
        self.registered = False
        self.left = None
        self.timeout = .25

    def register(self):
        session = self.session
        if session.closed:
            session.shared = False
        if not session.shared and not self.registered:
            return
        try:
            require(not locations.linked(self.registry.parent) and not locations.linked(self.registry),
                    "协作目录和登记文件不能是链接。", "linked_output")
            if session.shared:
                locations.atomic_json(self.registry, {"session": session.id, "copy": session.project.copy_id,
                    "port": self.server_port, "prefix": self.prefix, "pid": os.getpid(), "v": PROTOCOL})
                self.registered = True
            else:
                self.registry.unlink(missing_ok=True)
                self.registered = False
        except (OSError, Problem) as exc:
            # A failed opt-in must never leave an undiscoverable, shared session.
            session.shared = False
            raise Problem("session_registry", "协作已关闭，请检查引擎目录下的 .ifscape-sessions 文件夹是否可写。") from exc

    def run(self, emit, args):
        self.register()
        session = self.session
        try:
            opened = False if args.no_open else webbrowser.open(self.url)
            serving = time.monotonic()
            emit({"ok": True, "action": "open", "url": self.url, "opened": opened,
                  "firstPageSeconds": min(args.serve_seconds or FIRST_PAGE_SECONDS, FIRST_PAGE_SECONDS),
                  **session.state(), "startupMs": round((time.monotonic() - args.begin) * 1000, 2)})
            while not session.closed:
                self.handle_request()
                now = time.monotonic()
                # A launcher may use --no-open and dispatch the URL itself.
                # Count from the prepared server, never from the start of a build.
                if not session.last_browser and now - serving > FIRST_PAGE_SECONDS:
                    break
                if self.left and now - self.left > 6 and session.last_browser <= self.left:
                    break
                if session.last_browser and now - session.last_browser > 240:
                    break
                if args.serve_seconds and now - serving > args.serve_seconds:
                    break
        except KeyboardInterrupt:
            pass
        finally:
            with session.lock:
                session.closed = True
                session.release_resources()
                self.register()


def check_component():
    lock = read_object(STATIC.parent / "frontend.lock.json")
    require(lock.get("version") == VERSION and lock.get("schema") == 1,
            f"工作台和引擎版本不同。请安装配套的 Studio {VERSION}。", "studio_version")
    receipt = STATIC.parents[2] / "Studio.json"
    if receipt.is_file():
        info = read_object(receipt)
        require(info.get("version") == VERSION and info.get("component") == "Studio",
                "请检查 Studio.json 并重新解压匹配的工作台。", "studio_version")
        for name in lock["entries"]:
            path = STATIC / name
            require(path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest()
                    == info["files"].get("apps/studio/frontend/" + name),
                    f"工作台文件不完整或已变更，请重新安装后再试。{name}", "studio_incomplete")


def start(args, emit):
    args.begin = time.monotonic()
    target = getattr(args, "target", "windows")
    adapter = for_target(target)
    require("hidden" in adapter.features or not getattr(args, "hidden", False), "当前播放器不支持 --hidden。", "usage")
    require(
        "compare" in adapter.features or not args.proposal,
        "双工程并排复验暂时需要 --target web。",
        "unsupported_target",
    )
    require(0 <= args.port <= 65535 and (args.jobs is None or 0 < args.jobs <= 128),
            "检查端口和编译并发数。", "usage")
    require(args.serve_seconds is None or args.serve_seconds > 0, "服务总时长必须为正整数秒。", "usage")
    require(not args.proposal or args.feedback, "指定提案工程时请同时给出 --feedback。", "usage")
    check_component()
    project = Project.load(args.project)
    if not getattr(args, "json", False):
        player = adapter.label
        print(
            f"若境 Studio {VERSION}    {project.game['title']}\n"
            + (f"正在检查 {player} 玩家…" if args.no_build else f"正在准备 {player} 玩家，首次编译需要几分钟。")
            + "\n进入工作台后请保留这个窗口。在「文件」中关闭工作台即可退出。",
            file=sys.stderr,
            flush=True,
        )
    session = Session(project, args)
    with StudioServer(session, args.port) as server:
        if args.feedback:
            server.launch = {"ref":args.feedback,"project":args.proposal}
        server.run(emit, args)
