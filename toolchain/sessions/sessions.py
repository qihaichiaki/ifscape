"""Local, authenticated Web previews. Each instance owns its listener and its exit."""

from __future__ import annotations

import argparse
from contextlib import ExitStack, contextmanager
from datetime import datetime, timezone
import hashlib
import hmac
import http.client
import json
import os
from pathlib import Path
import queue
import re
import secrets
import subprocess
import sys
import threading
import time
from urllib.parse import urlsplit
import webbrowser

from toolchain.workspace import locations, workspace
from toolchain.sessions import windows_process
from toolchain.build.package import sha256
from toolchain.projects.project import ROOT, VERSION, Problem, Project, parse_object, read_object
from toolchain.sessions.web_preview import FIRST_PAGE, PLAYER_FILES, RECONNECT, PageLease, preview

_ID = re.compile(r"[0-9a-f]{32}")
_PUBLIC = ("id", "project", "copy", "title", "path", "site", "version", "identity", "manifest",
           "engine", "engineRevision", "engineHome",
           "port", "requestedPort", "pid", "created", "startedAt", "endedAt", "creator", "owner",
           "revision", "mode", "state", "tabs", "remainingSeconds", "reason", "firstPageSeconds",
           "graceSeconds", "testSeconds", "url", "transferredAt", "previousOwner", "pongs")
ACTIVE = frozenset({"waiting", "running", "grace"})
_TASK = re.compile(r"[\w.-]{1,64}")
_IDENTITY = ("id", "project", "copy", "path", "site", "manifest", "engineHome", "pid", "created", "port", "startedAt")


def register(command):
    root = command("session", "Manage local Web playtests from Hub or the CLI")
    commands = root.add_subparsers(dest="action", required=True)
    for action in ("start", "list", "stop", "transfer"):
        p = commands.add_parser(action, allow_abbrev=False)
        p.add_argument("--json", action="store_true", default=argparse.SUPPRESS)
        p.add_argument("--owner", required=action != "list", help="unique task name, or hub for a human")
        if action == "start":
            p.add_argument("project", help="project directory (one specific copy)")
            p.add_argument("--site", help="choose one of this project's Web exports")
            p.add_argument("--mode", choices=("test", "play", "persistent"), default="play")
            p.add_argument("--port", type=int, help="0 for a temporary port (test default), otherwise use game origin")
            p.add_argument("--first-page-seconds", type=int, default=FIRST_PAGE)
            p.add_argument("--grace-seconds", type=int, default=RECONNECT)
            p.add_argument("--serve-seconds", type=int, help="total lifetime in test mode (default 600)")
            opening = p.add_mutually_exclusive_group()
            opening.add_argument("--open", action="store_true", help="open the URL in the default browser")
            opening.add_argument("--no-open", action="store_false", dest="open", help="only return the URL (default)")
            p.set_defaults(open=False)
        elif action == "list":
            p.add_argument("--project", help="project directory, id or copy")
            p.add_argument("--id", help="one instance id")
            p.add_argument("--active", action="store_true", help="only responsive instances")
        else:
            p.add_argument("id", help="exact instance id from session list")
            p.add_argument("--revision", type=int, required=True, help="current ownership revision")
            if action == "transfer":
                p.add_argument("--to", required=True, help="new task name, or hub for a human")


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _registry():
    return workspace.guard(locations.session_registry() / "web")


def _public(record):
    # Never serialize the local proof key, including in diagnostics.
    return {name: record[name] for name in _PUBLIC if name in record}


def _created(pid):
    """Kernel creation time, independent of the process name and PID lifetime."""
    if os.name != "nt":
        try:
            os.kill(pid, 0)
            path = Path(f"/proc/{pid}/stat")
            return path.read_text().rsplit(")", 1)[1].split()[19] if path.is_file() else "live"
        except ProcessLookupError:
            return "gone"
        except (OSError, IndexError):
            return None
    state, fields = windows_process.query(pid)
    return "gone" if state == "gone" else fields.get("created")


def _selection(args):
    # Do not infer a playable copy from a bare game id: multiple copies can
    # legitimately have the same id and originate from different revisions.
    if args.site:
        workspace.guard(args.site)
    game = workspace.playable(args.project)
    sites = {Path(info["path"]): info for info in game["webs"]}
    selected = args.site or game["web"]
    if not selected and sites:
        raise Problem("ambiguous_site", "此工程有多个 Web 版本，请选择一个后再试玩。",
                      sites=list(map(str, sites)), remedy="使用 --site 指定一个 Web 目录。")
    if not selected or workspace.guard(selected) not in sites:
        raise Problem("missing_site", "没有找到此工程副本可用的 Web 发行清单。",
                      sites=list(map(str, sites)), remedy="核对副本、清单和解压目录，或在新目录重新打包。")
    info = sites[workspace.guard(selected)]
    manifest = workspace.guard(info["manifest"])
    port = 0 if getattr(args, "mode", None) == "test" else game["port"]
    return dict(project=game["id"], copy=game["copy"], title=game["title"], path=game["path"],
                site=info["path"], manifest=str(manifest), version=info["version"], identity=info["identity"],
                digest=hashlib.sha256(manifest.read_bytes()).hexdigest(),
                requestedPort=port if args.port is None else args.port)


def _payload(spec, *, snapshot=True):
    """Validate every listed file, optionally keeping a snapshot of just the player."""
    policy = workspace.policy()
    root = policy.guard_project(spec["path"])
    game = Project(root, read_object(policy.guard_project(root / "game.json")))
    site = policy.guard_project(spec["site"])
    manifest = policy.guard_project(spec["manifest"])
    if (game.game.get("id") != spec["project"] or game.copy_id != spec["copy"] or
            not site.is_relative_to(root) or manifest != site.with_name(site.name + ".manifest.json")):
        raise Problem("wrong_site", "工程或试玩目录已改变，请刷新工程库后重试。")
    raw = manifest.read_bytes()
    info = parse_object(raw, str(manifest))
    files = info.get("files")
    if (spec["digest"] != hashlib.sha256(raw).hexdigest() or info.get("project") != spec["project"] or
            info.get("platform") != "web" or info.get("profile", "legacy") not in ("release", "legacy") or
            not isinstance(files, dict) or not PLAYER_FILES.issubset(files)):
        raise Problem("wrong_site", "Web 清单与所选工程不符。请刷新工程库并核对副本。")
    player = {}
    notices = {"NOTICE.txt", "README.md", "LICENSE", "LICENSE.txt", "LICENSE.md"}
    for name, expected in files.items():
        if (name not in PLAYER_FILES | notices and
                not re.fullmatch(r"LICENSES/[a-zA-Z0-9_.-]+\.(?:txt|md)", name)):
            raise Problem("private_site", "清单含未识别的文件，已保留原件。请核对后重新打包。")
        path = policy.guard_project(site / name)
        if not isinstance(expected, dict) or not path.is_file() or path.stat().st_size != expected.get("bytes"):
            raise Problem("site_changed", "Web 目录与清单大小不符。请检查文件或重新解压到新目录。", file=name)
        if snapshot and name in PLAYER_FILES:
            player[name] = path.read_bytes()
            digest = hashlib.sha256(player[name]).hexdigest()
        else:
            digest = sha256(path)
        if digest != expected.get("sha256"):
            raise Problem("site_changed", "文件内容与清单不符。请保留改动并在新目录打包。", file=name)
    return player


def _encode(obj):
    return json.dumps(obj, separators=(",", ":"), ensure_ascii=False).encode()


def _proof(key, raw):
    return hmac.digest(bytes.fromhex(key), raw, "sha256").hex()


def _owner(record, request):
    if record["owner"] != request["owner"] or record["revision"] != request["revision"]:
        raise Problem("ownership_changed", "负责人或控制版本已改变，已保留本次试玩。",
                      owner=record["owner"], revision=record["revision"],
                      remedy="刷新会话列表，由当前负责人确认下一步。")


class _Instance:
    def __init__(self, spec):
        if not _ID.fullmatch(spec["id"]):
            raise Problem("invalid_session", "请通过 session start 启动试玩。")
        self.file = _registry() / (spec["id"] + ".json")
        self.confirmed = False
        self.lease = PageLease(spec["mode"], spec["firstPageSeconds"], spec["graceSeconds"], spec["testSeconds"])
        home = locations.home()
        receipt = workspace.guard(home / "package.json")
        revision = read_object(receipt).get("revision") if receipt.is_file() else None
        self.record = dict(spec, engine=VERSION, engineHome=str(home), engineRevision=revision,
                           pid=os.getpid(), created=_created(os.getpid()),
                           key=secrets.token_hex(32), creator=spec["owner"], revision=1, startedAt=_now())

    def save(self, ended=False, changes=None):
        record = {**self.record, **self.lease.snapshot(), **(changes or {})}
        if ended:
            record.pop("key")
            record.update(state="exited", endedAt=_now(), tabs=0, remainingSeconds=None)
        # A concurrent CLI reader can briefly hold a non-share-delete handle on Windows.
        for attempt in range(10):
            try:
                locations.atomic_json(workspace.guard(self.file), record)
                return
            except PermissionError:
                if attempt == 9:
                    raise
                time.sleep(0.01)

    def control(self, raw, signature):
        record = self.record
        if not signature.isascii() or not hmac.compare_digest(_proof(record["key"], raw), signature):
            raise ValueError()
        request = parse_object(raw, "control")
        if (any(record[k] != request.get(k) for k in ("id", "copy", "pid", "created", "port")) or
                not _ID.fullmatch(request.get("nonce", "")) or
                request.get("op") not in {"state", "stop", "transfer", "resume"}):
            raise ValueError()
        with self.lease.changed:
            try:
                action = request["op"]
                if action != "state":
                    _owner(record, request)
                    if self.lease.reason and action != "stop":
                        raise Problem("stopping", "试玩正在收尾，请等待端口释放后重试。")
                    if not self.confirmed and action != "stop":
                        raise Problem("starting", "启动尚未确认，请稍后刷新会话再试。")
                    if action == "stop":
                        self.lease.stop()
                    elif action == "transfer":
                        if request["to"] == record["owner"] or not _TASK.fullmatch(request["to"]):
                            raise Problem("bad_transfer", "请选择不同的新负责人。")
                        changes = dict(owner=request["to"], revision=record["revision"] + 1,
                                       previousOwner=request["owner"], transferredAt=_now(), testSeconds=None)
                        if self.lease.mode == "test":
                            changes.update(mode="play", firstPageSeconds=FIRST_PAGE, graceSeconds=RECONNECT)
                        # Commit ownership on disk before relinquishing control.
                        # A failed write must not strand an unlisted new owner.
                        try:
                            self.save(changes=changes)
                        except OSError as exc:
                            raise Problem("transfer_failed", "交接登记写入失败，原负责人仍有控制权。请检查目录权限。") from exc
                        record.update(changes)
                        self.lease.handoff()
                    elif action == "resume" and not self.lease.tabs:
                        # A repeated start during the grace period should allow a
                        # new page to connect, without extending the test deadline.
                        self.lease.first_until = time.monotonic() + self.lease.first
                        self.lease.grace_until = None
                        self.lease.changed.notify_all()
                reply = {"session": {**_public(record), **self.lease.snapshot()}}
                if action == "state" and not self.lease.reason and os.name == "nt":
                    # Only the authenticated listener reports its own costs.
                    # Never inspect a browser or trust a cached usage value.
                    status, usage = windows_process.query(os.getpid(), created=record["created"],
                                                          executable=sys.executable)
                    if status == "running":
                        reply["session"].update(usage)
            except Problem as exc:
                reply = {"error": {"code": exc.code, "message": str(exc), **exc.details}}
        body = _encode({**reply, "nonce": request["nonce"]})
        return body, _proof(record["key"], body)

    def _wait_for_launcher(self):
        # A suspended launcher can keep its pipe open without sending an ACK.
        # Never let it block the first-page timer, test limit or an explicit stop.
        lease = self.lease
        reply = None

        def receive():
            nonlocal reply
            try:
                # Only the initial spec uses buffered stdin. The launcher sends
                # this fixed-size ACK after receiving the ready response.
                data = os.read(sys.stdin.fileno(), 6)
            except OSError:
                data = b""
            with lease.changed:
                reply = data
                lease.changed.notify_all()

        with lease.changed:
            until = min(time.monotonic() + 5, lease.first_until, lease.deadline or float("inf"))
            threading.Thread(target=receive, daemon=True).start()
            lease.changed.wait_for(lambda: reply is not None or lease.reason, timeout=until - time.monotonic())
            self.confirmed = reply == b"start\n"
            if not self.confirmed:
                lease.stop("cancelled")

    def run(self):
        files = _payload(self.record)
        with preview(self.record["site"], self.record["requestedPort"], self.lease,
                     files=files, control=self.control) as url:
            self.record.update(url=url, port=urlsplit(url).port or 80)
            self.lease.begin(self.record["testSeconds"])
            if workspace.guard(self.file).exists():
                raise Problem("exists", "会话标识冲突，请重新启动。")
            self.save()
            try:
                _reply({"session": {**_public(self.record), **self.lease.snapshot()}})
                self._wait_for_launcher()
                self.lease.wait()
            except (KeyboardInterrupt, OSError):
                self.lease.stop("cancelled")
        self.save(ended=True)


def _send(record, op="state", **fields):
    payload = {k: record[k] for k in ("id", "copy", "pid", "created", "port")}
    nonce = secrets.token_hex(16)
    raw = _encode({**payload, "op": op, "nonce": nonce, **fields})
    connection = http.client.HTTPConnection("127.0.0.1", record["port"], timeout=0.6 if op == "state" else 2)
    try:
        connection.request("POST", "/_ifscape/control", raw, {"X-Proof": _proof(record["key"], raw)})
        response = connection.getresponse()
        data = response.read(32769)
        proof = response.getheader("X-Proof", "")
        if response.status != 200 or not proof.isascii() or not hmac.compare_digest(_proof(record["key"], data), proof):
            raise ValueError()
        result = json.loads(data)
        if not isinstance(result, dict) or result.get("nonce") != nonce:
            raise ValueError()
        if "error" not in result and any(result.get("session", {}).get(k) != record[k] for k in _IDENTITY):
            raise ValueError()
    except (OSError, ValueError, http.client.HTTPException) as exc:
        raise Problem("unconfirmed", "无法确认该进程仍在负责此地址，未按端口或 PID 结束程序。",
                      remedy="刷新会话，核对负责人和启动时间后重试。") from exc
    finally:
        connection.close()
    if "error" in result:
        err = result["error"]
        raise Problem(err.pop("code"), err.pop("message"), **err)
    return result["session"]


def _load(path, policy):
    record = read_object(policy.guard(path))
    fields = ("path", "site", "manifest", "engineHome")
    for name in fields:
        if not Path(record[name]).is_absolute():
            raise ValueError()
    if Path(record["engineHome"]) != locations.home():
        # A copied installation can include the original registry and its
        # private credentials. Do not probe that installation or its listener.
        if any(policy.excluded(Path(record[name])) for name in fields):
            raise Problem("excluded", "此位置已从工作区排除。")
        return {"id": path.stem, "state": "unknown", "reason": "foreign_install",
                "title": "来自其他安装位置的试玩登记"}
    for name in fields:
        (policy.guard if name == "engineHome" else policy.guard_project)(record[name])
    if (record.get("id") != path.stem or record.get("state") not in ACTIVE | {"stopping", "exited"} or
            any(not isinstance(record.get(k), str) for k in
                ("project", "title", "startedAt", "digest", "copy", "owner", "created")) or
            type(record.get("port")) is not int or
            not 1 <= record["port"] <= 65535 or type(record.get("pid")) is not int or
            not 1 <= record["pid"] < 2**32 or type(record.get("revision")) is not int or
            not _TASK.fullmatch(record["owner"]) or
            (record.get("state") != "exited" and not re.fullmatch("[0-9a-f]{64}", record.get("key", "")))):
        raise ValueError()
    # The launch target must never be an arbitrary URL from a local file.
    record["url"] = "http://127.0.0.1" + (f":{record['port']}" if record["port"] != 80 else "") + "/"
    return record


def _observe(record):
    if record["state"] == "exited":
        return _public(record)
    stamp = _created(record["pid"])
    if stamp is not None and stamp != record["created"]:
        return dict(_public(record), state="stale", reason="process_changed", tabs=None, remainingSeconds=None)
    try:
        return _send(record)
    except Problem:
        return dict(_public(record), state="unknown", reason="unconfirmed", tabs=None, remainingSeconds=None)


def _records(instance=None):
    policy = workspace.policy()
    root = _registry()
    if instance:
        paths = [root / (instance + ".json")]
    else:
        # glob silently turns a permission error into an empty registry. An
        # unreadable registry must not make the process budget look complete.
        try:
            paths = list(root.iterdir())
        except FileNotFoundError:
            return
    for path in paths:
        if path.suffix.lower() != ".json" or not _ID.fullmatch(path.stem):
            continue
        try:
            if policy.guard(path).is_file():
                yield _load(path, policy)
        except Problem as exc:
            if exc.code in ("excluded", "linked_path", "protected_path"):
                continue
            yield {"id": path.stem, "state": "unknown", "reason": "invalid_record"}
        except (ValueError, TypeError, KeyError, OSError):
            yield {"id": path.stem, "state": "unknown", "reason": "invalid_record"}


def snapshot(project=None, *, instance=None, owner=None, active=False):
    """Read this installation's current, authenticated Web session view."""
    selected = None
    if project:
        selected = workspace.guard(project)
        if selected.name.lower() == "game.json":
            selected = selected.parent
    rows = []
    for record in _records(instance):
        if selected and project not in (record.get("project"), record.get("copy")) and (
                "path" not in record or selected != Path(record["path"])):
            continue
        if active and record["state"] == "exited":
            continue
        row = _observe(record) if "pid" in record else record
        if (owner and owner != row.get("owner")) or (active and row["state"] not in ACTIVE):
            continue
        rows.append(row)
    rows.sort(key=lambda r: (r["state"] != "exited", r.get("startedAt", "")), reverse=True)
    return {"sessions": rows, **windows_process.summary(rows, ACTIVE)}


def _operate(args):
    record = next(_records(args.id), None)
    if record and record.get("reason") == "foreign_install":
        raise Problem("foreign_install", "这条登记来自其他安装位置，当前工作包不能操作该试玩。",
                      remedy="请原负责人在启动时的工作包位置核对并停止或移交。")
    if not record or "pid" not in record:
        raise Problem("no_session", "未找到可核对的会话，请刷新列表并检查当前工作包。")
    request = {"owner": args.owner, "revision": args.revision}
    current = _observe(record)
    if current["state"] in {"stale", "unknown"}:
        raise Problem("unconfirmed", "无法确认实例身份，已保留现场。请检查工作包、工程和启动时间。",
                      state=current["state"])
    if args.action == "transfer" and (current.get("previousOwner") == args.owner and
                                     current["owner"] == args.to and current["revision"] == args.revision + 1):
        return {"session": current, "reused": True}
    _owner(current, request)
    if args.action == "transfer":
        if current["state"] not in ACTIVE or args.owner == args.to:
            raise Problem("bad_transfer", "请选择仍在运行的会话和不同的新负责人。")
        return {"session": _send(record, "transfer", to=args.to, **request)}
    if current["state"] == "exited":
        return {"session": current, "reused": True}
    try:
        _send(record, "stop", **request)
    except Problem as exc:
        # A concurrent normal exit can close the connection during the stop.
        # Only its own matching receipt may confirm that the operation finished.
        if exc.code != "unconfirmed":
            raise
    end = time.monotonic() + 4
    while time.monotonic() < end:
        final = next(_records(args.id), {})
        if final.get("state") == "exited" and all(final[k] == record[k] for k in _IDENTITY):
            _owner(final, request)
            stamp = _created(record["pid"])
            if stamp is not None and stamp != record["created"]:
                return {"session": _public(final)}
        time.sleep(0.025)
    raise Problem("stop_pending", "停止请求已发送，尚未确认进程退出。请刷新此会话，不要按端口结束进程。")


def _reply(result):
    sys.stdout.buffer.write(_encode(result) + b"\n")
    sys.stdout.buffer.flush()


def _launch(spec):
    child = subprocess.Popen([sys.executable, "-B", "-s", "-X", "utf8", "-m", "toolchain.sessions.sessions"],
                             cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), start_new_session=os.name != "nt")
    ready = queue.Queue()

    def receive():
        # The reading thread owns the stream. Closing it from the caller on
        # timeout would block on readline's lock and defeat the startup limit.
        try:
            with child.stdout:
                ready.put(child.stdout.readline())
        except OSError:
            ready.put(b"")

    threading.Thread(target=receive, daemon=True).start()
    try:
        child.stdin.write(_encode(spec) + b"\n")
        child.stdin.flush()
        try:
            line = ready.get(timeout=30)
        except queue.Empty as exc:
            raise Problem("startup_timeout", "启动超时，已取消未确认的服务。请核对试玩清单后重试。") from exc
        if not line:
            raise Problem("startup_failed", "服务未能启动，请确认工作包完整并检查目录权限。")
        result = parse_object(line, "preview")
        if "error" in result:
            err = result["error"]
            raise Problem(err.pop("code"), err.pop("message"), **err)
        child.stdin.write(b"start\n")
        child.stdin.flush()
        return result["session"]
    finally:
        child.stdin.close()


@contextmanager
def _start_gate():
    # Serialize the short find-or-start transaction across Hub and the CLI.
    # A simultaneous click should reuse the first launch, not fail or race it.
    path = workspace.guard(_registry() / "start.lock")
    until = time.monotonic() + 2
    with ExitStack() as stack:
        while True:
            try:
                stack.enter_context(locations.lock(path))
                break
            except Problem as exc:
                if exc.code != "busy":
                    raise
                if time.monotonic() >= until:
                    raise Problem("session_busy", "另一场试玩正在启动，请稍后刷新会话列表再重试。") from exc
                time.sleep(.025)
        yield


def _start(args):
    if (args.port is not None and not 0 <= args.port <= 65535 or
            not 1 <= args.first_page_seconds <= 3600 or not 1 <= args.grace_seconds <= 3600 or
            args.serve_seconds is not None and (args.mode != "test" or not 1 <= args.serve_seconds <= 86400)):
        raise Problem("usage", "端口范围 0–65535，连接和重连时间 1–3600 秒，测试总时限 1–86400 秒。")
    spec = _selection(args)
    spec.update(id=secrets.token_hex(16), owner=args.owner, mode=args.mode,
                firstPageSeconds=args.first_page_seconds, graceSeconds=args.grace_seconds,
                testSeconds=(args.serve_seconds or 600) if args.mode == "test" else None)
    with _start_gate():
        for record in _records():
            if ("pid" not in record or record["state"] == "exited" or
                    Path(record["site"]) != Path(spec["site"]) or any(
                        record.get(k) != spec[k] for k in ("copy", "project", "requestedPort", "owner", "mode"))):
                continue
            state = _observe(record)
            if state["state"] == "stale":
                continue
            if state["state"] not in ACTIVE or record["digest"] != spec["digest"]:
                raise Problem("session_busy", "原试玩状态或文件已改变，请先刷新会话列表。")
            # The current browser keeps its snapshot. Verify a new launch
            # request against disk even if the export still has the same size.
            _payload(spec, snapshot=False)
            session = _send(record, "resume", owner=args.owner, revision=state["revision"])
            reused = True
            break
        else:
            session = _launch(spec)
            reused = False
    opened = False
    if args.open:
        try:
            opened = bool(webbrowser.open(session["url"]))
        except (OSError, webbrowser.Error):
            pass
    return {"session": session, "reused": reused, "opened": opened,
            **({"remedy": "浏览器未能打开，请复制会话地址。"} if args.open and not opened else {})}


def dispatch(args):
    if (getattr(args, "id", None) is not None and not _ID.fullmatch(args.id) or
            any(value is not None and not _TASK.fullmatch(value)
                for value in (args.owner, getattr(args, "to", None)))):
        raise Problem("usage", "请选择有效实例。负责人为 1–64 个字母、汉字、数字、点、横线或下划线。")
    if args.action == "list":
        result = snapshot(args.project, instance=args.id, owner=args.owner, active=args.active)
    else:
        result = _start(args) if args.action == "start" else _operate(args)
    return {"v": 1, "action": args.action, **result}


if __name__ == "__main__":
    try:
        _Instance(parse_object(sys.stdin.buffer.readline(), "preview")).run()
    except Problem as exc:
        _reply({"error": {"code": exc.code, "message": str(exc), **exc.details}})
    except (OSError, ValueError) as exc:
        _reply({"error": {"code": "preview_failed", "message": str(exc), "remedy": "检查 Web 目录和工作包写入权限。"}})
