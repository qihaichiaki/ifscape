"""A local page lease for interactive previews. No changes to exported files."""

from __future__ import annotations

import base64
from contextlib import contextmanager
from functools import partial
import hashlib
import io
import math
from pathlib import Path
import secrets
import select
import socket
import threading
import time
from urllib.parse import unquote, urlsplit

from toolchain.projects.project import Problem
from toolchain.sessions.web import LoopbackServer, _StaticFiles
from toolchain.workspace.workspace import guard

FIRST_PAGE = 45
RECONNECT = 6
PLAYER_FILES = {"index.html", "game.js", "game.data", "game.wasm"}


class PageLease:
    """Count native tab connections. Background tabs need no JavaScript timer."""

    def __init__(self, mode="play", first=FIRST_PAGE, grace=RECONNECT, seconds=None):
        self.mode, self.first, self.grace = mode, first, grace
        self.reason = None
        self.tabs = 0
        self.pongs = 0
        self.streams = set()
        self.changed = threading.Condition()
        self.grace_until = None
        self.begin(seconds)

    def begin(self, seconds):
        # File verification and binding can take longer than a short test.
        # Count from readiness, not from process creation.
        with self.changed:
            self.first_until = time.monotonic() + self.first
            self.deadline = time.monotonic() + seconds if seconds else None

    def _current(self):
        if self.reason:
            return "stopping", None
        if self.mode == "persistent" or self.tabs:
            state, until = "running", None
        elif self.grace_until is not None:
            state, until = "grace", self.grace_until
        else:
            state, until = "waiting", self.first_until
        if self.deadline is not None:
            until = min(until, self.deadline) if until is not None else self.deadline
        return state, until

    def snapshot(self):
        with self.changed:
            state, until = self._current()
            left = None if until is None else max(0, math.ceil(until - time.monotonic()))
            return dict(state=state, tabs=self.tabs, mode=self.mode, remainingSeconds=left, reason=self.reason,
                        pongs=self.pongs)

    def handoff(self):
        """A human taking over a test must not inherit its unattended timeout."""
        with self.changed:
            if self.mode == "test":
                self.mode = "play"
                self.first, self.grace = FIRST_PAGE, RECONNECT
            self.deadline = self.grace_until = None
            self.first_until = time.monotonic() + self.first
            self.changed.notify_all()

    @contextmanager
    def connection(self, stream=None):
        with self.changed:
            if self.reason:
                raise ConnectionAbortedError()
            self.tabs += 1
            if stream is not None:
                self.streams.add(stream)
            self.grace_until = None
            self.changed.notify_all()
        try:
            yield
        finally:
            with self.changed:
                self.tabs -= 1
                self.streams.discard(stream)
                if not self.tabs:
                    self.grace_until = time.monotonic() + self.grace
                self.changed.notify_all()

    def stop(self, reason="stopped"):
        with self.changed:
            self.reason = self.reason or reason
            self.changed.notify_all()

    def finish_connections(self):
        # Tell every still-open page that this was an intentional stop, so
        # none keeps retrying when a different instance reuses the port.
        with self.changed:
            streams = tuple(self.streams)
        for stream in streams:
            try:
                stream.sendall(b"\x88\x02\x03\xe8")  # normal close, status 1000
                stream.shutdown(socket.SHUT_WR)
            except OSError:
                pass
        with self.changed:
            self.changed.wait_for(lambda: not self.streams, timeout=.3)

    def wait(self):
        with self.changed:
            while not self.reason:
                state, until = self._current()
                left = None if until is None else until - time.monotonic()
                if left is not None and left <= 0:
                    self.reason = ("timeout" if until == self.deadline else
                                   "no_page" if state == "waiting" else "last_page")
                    break
                self.changed.wait(left)
            return self.reason


# This URL identifies a *connection*, never authorizes a control operation.
# Reconnect only within the grace window. pagehide closes BFCache entries.
_SCRIPT = b"""<script>(() => {
  let socket, timer, retries = 0, leaving = false;
  function connect() {
    if (leaving || socket) return;
    const tab = socket = new WebSocket('ws://' + location.host + '/_ifscape/tab/PAGE_KEY');
    tab.onopen = () => { retries = 0; };
    tab.onclose = event => {
      if (socket !== tab) return;
      socket = null;
      if (event.code === 1000) return;
      if (!leaving && retries++ < 6) timer = setTimeout(connect, 500);
    };
  }
  addEventListener('pagehide', () => {
    leaving = true; clearTimeout(timer);
    if (socket) socket.close();
    socket = null;
  });
  addEventListener('pageshow', () => { leaving = false; connect(); });
  connect();
})();</script>"""


class _Preview(_StaticFiles):
    protocol_version = "HTTP/1.1"
    timeout = 20

    def handle_one_request(self):
        try:
            super().handle_one_request()
        except (OSError, ValueError):
            self.close_connection = True

    def _local(self):
        return self.headers.get("Host") == self.server.host

    def end_headers(self):
        self.send_header("X-Frame-Options", "SAMEORIGIN")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Referrer-Policy", "no-referrer")
        super().end_headers()

    def do_POST(self):
        # Management is isolated from normal browser requests. Only the CLI can
        # authenticate the request, even if a game knows this endpoint exists.
        if (not self._local() or self.headers.get("Origin") is not None or
                self.path != "/_ifscape/control" or not self.server.control):
            return self.send_error(404)
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 4096 or "Transfer-Encoding" in self.headers:
                raise ValueError()
            raw, signature = self.server.control(self.rfile.read(size), self.headers.get("X-Proof", ""))
        except (ValueError, Problem):
            return self.send_error(403)
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("X-Proof", signature)
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        if self.path == "/_ifscape/tab/" + self.server.tab_key:
            return self._tab()
        return super().do_GET()

    def _tab(self):
        """RFC 6455 control frames only. No application messages from the page."""
        key = self.headers.get("Sec-WebSocket-Key", "")
        if (not self._local() or self.headers.get("Origin") != "http://" + self.server.host or
                self.headers.get("Upgrade", "").lower() != "websocket" or
                "upgrade" not in self.headers.get("Connection", "").lower() or
                self.headers.get("Sec-WebSocket-Version") != "13"):
            return self.send_error(403)
        try:
            if len(base64.b64decode(key, validate=True)) != 16:
                raise ValueError()
        except ValueError:
            return self.send_error(400)
        accept = hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest()
        self.close_connection = True
        self.send_response(101)
        self.send_header("Upgrade", "websocket")
        self.send_header("Connection", "Upgrade")
        self.send_header("Sec-WebSocket-Accept", base64.b64encode(accept).decode())
        self.end_headers()
        with self.server.lease.connection(self.connection):
            # A native pong still arrives for a throttled or background page.
            # Closing the TCP connection (including a crash) breaks the read.
            while not self.server.lease.reason:
                if not select.select([self.connection], [], [], 15)[0]:
                    self.wfile.write(b"\x89\x00")
                head = self.rfile.read(2)
                if len(head) != 2 or head[0] not in (0x88, 0x89, 0x8a) or not 128 <= head[1] <= 253:
                    return
                length = head[1] & 127
                masked = self.rfile.read(4 + length)
                if len(masked) != 4 + length:
                    return
                if head[0] == 0x88:
                    if not self.server.lease.reason:
                        self.wfile.write(b"\x88\x00")
                    return
                if head[0] == 0x89:
                    body = bytes(x ^ masked[i % 4] for i, x in enumerate(masked[4:]))
                    self.wfile.write(bytes((0x8a, length)) + body)
                if head[0] == 0x8a:
                    with self.server.lease.changed:
                        self.server.lease.pongs += 1

    def send_head(self):
        if not self._local() or self.headers.get("Origin") not in (None, "http://" + self.server.host):
            return self.send_error(403)
        try:
            if self.server.files is not None:
                # A managed session serves only these verified bytes, even if
                # a file is later edited or a private directory appears nearby.
                name = unquote(urlsplit(self.path).path).removeprefix("/") or "index.html"
                if name not in PLAYER_FILES:
                    return self.send_error(404)
                guard(Path(self.directory) / name)
                raw = self.server.files[name]
            else:
                target = self.target()
                if (target.suffix.lower() not in (".html", ".htm") or not target.is_file() or
                        (not unquote(urlsplit(self.path).path).endswith("/") and
                         Path(self.translate_path(self.path)).is_dir())):
                    return super().send_head()
                name, raw = target.name, target.read_bytes()
            if name.lower().endswith((".html", ".htm")):
                script = _SCRIPT.replace(b"PAGE_KEY", self.server.tab_key.encode())
                pos = raw.lower().find(b"</head>")
                raw = raw + script if pos < 0 else raw[:pos] + script + raw[pos:]
        except (OSError, ValueError, Problem):
            return self.send_error(403)
        self.send_response(200)
        self.send_header("Content-Type", self.guess_type(name))
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        return io.BytesIO(raw)


@contextmanager
def preview(folder, port, lease, *, files=None, control=None, protected=()):
    handler = partial(_Preview, directory=str(guard(folder)))
    try:
        app = LoopbackServer(("127.0.0.1", port), handler)
    except OSError as exc:
        raise Problem("port_unavailable", f"本机端口 {port} 不可用。请检查已有试玩或其他程序，保留原存档地址。",
                      port=port, remedy="查询正在运行的会话，确认原地址释放后再试。") from exc
    with app:
        app.host = "127.0.0.1" + (f":{app.server_port}" if app.server_port != 80 else "")
        app.lease, app.files, app.control = lease, files, control
        app.protected = protected
        app.tab_key = secrets.token_hex(16)
        worker = threading.Thread(target=app.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        worker.start()
        try:
            yield f"http://{app.host}/"
        finally:
            lease.stop()
            app.shutdown()
            worker.join()
            lease.finish_connections()
