"""Read-only diagnostics for registered Windows development players."""
from __future__ import annotations

import os
from pathlib import Path
import re
import time

from toolchain.workspace import locations, workspace
from toolchain.sessions import windows_process
from toolchain.build.identity import fingerprint
from toolchain.build.package import sha256
from toolchain.projects.project import Problem, Project, VERSION, check_id, read_object

_SCHEMA = "ifscape.live/1"
_HIDDEN = {"excluded", "linked_path", "protected_path"}
_VARIANTS = ("windows", "windows-dev")


def _binding(project, directory, dev, record, evidence):
    # Detect edits and copies, including a reused mailbox from a different
    # installation. This local checksum does not confer any authority.
    return fingerprint([os.path.normcase(str(locations.home())), os.path.normcase(str(directory)),
                        os.path.normcase(str(project.path)), project.id, dev, record, evidence])


def registration(project, directory, dev, record):
    """Augment the local registration only. Older controllers ignore this field."""
    executable = directory / "bin" / (project.id + ".exe")
    _, info = windows_process.query(record["pid"], executable=executable)
    evidence = {"schema": _SCHEMA, "version": VERSION, "created": info.get("created")}
    evidence["checksum"] = _binding(project, directory, dev, record, evidence)
    return {**record, "diagnostic": evidence}


def _result(row, state, reason, message, **fields):
    return {**row, "state": state, "reason": reason, "message": message, **fields}


def _metadata(path, limit=512 * 1024):
    # A damaged file in an old build should not exhaust the Hub process.
    if path.stat().st_size > limit:
        raise Problem("large_record", "登记大小异常。")
    return read_object(path)


def build_root(rules):
    return rules.guard_project(locations.location("build"))


def candidates(rules, root):
    if root.is_dir():
        # Do not recursively glob the build tree. In particular, never follow
        # a workspace alias or read the contents of a live mailbox here.
        for parent in sorted(root.iterdir()):
            if not re.fullmatch(r"[a-z][a-z0-9_]{0,47}(?:-[0-9a-f]{12})?", parent.name):
                continue
            for variant in _VARIANTS:
                try:
                    directory = rules.guard_project(parent / variant)
                    if directory.is_dir():
                        yield directory
                except (Problem, OSError):
                    continue


def _diagnose(rules, row, directory, selector, selected_path, explicit):
    guard = rules.guard_project
    current = guard(directory / "live" / "current.json")
    if not current.is_file():
        return None
    marker = guard(directory / ".ifscape-source.json")
    if not marker.is_file():
        return _result(row, "stale", "missing_source", "构建缺少来源标记，无法确认所属副本。")
    source = _metadata(marker)
    if not isinstance(source.get("project"), str) or not Path(source["project"]).is_absolute():
        return _result(row, "modified", "bad_source", "无法识别工程副本路径。")
    path = guard(source["project"])
    if (source.get("platform") != "windows" or source.get("release", False) is not False or
            type(source.get("dev", False)) is not bool):
        return _result(row, "modified", "wrong_build", "构建来源与 Windows 开发玩家不符。")
    project = Project(path, {"id": check_id(source.get("id"))})
    dev = source.get("dev", False)
    if selector and selector not in (project.id, project.copy_id) and selected_path != path:
        return None
    row.update(path=str(path), title=path.name, project=project.id, copy=project.copy_id, dev=dev)
    original = _metadata(current)
    record = dict(original)
    token, pid = record.get("session"), record.get("pid")
    if (not isinstance(token, str) or not re.fullmatch("[0-9a-f]{32}", token)
            or type(pid) is not int or not 0 < pid < 2**32):
        return _result(row, "modified", "invalid_registration", "登记字段不完整，未查询进程。")
    if "diagnostic" not in record:
        return _result(row, "legacy", "no_evidence", "旧登记缺少进程创建时间，未按 PID 判断。")
    if not explicit and (directory.parent.name != project.workspace or
                         directory.name != ("windows-dev" if dev else "windows")):
        return _result(row, "modified", "moved_build", "目录与来源副本不一致，请核对构建位置。")
    evidence = record.pop("diagnostic")
    if not isinstance(evidence, dict) or evidence.get("schema") != _SCHEMA:
        return _result(row, "unknown", "unsupported_record", "登记版本无法识别，请核对启动工作包。")
    evidence = dict(evidence)
    checksum = evidence.pop("checksum", None)
    if checksum != _binding(project, directory, dev, record, evidence):
        return _result(row, "modified", "registration_changed", "启动登记、工程副本或所属安装已变化。")
    created = evidence.get("created")
    if not isinstance(created, str) or not re.fullmatch("[0-9]{1,20}", created):
        return _result(row, "unknown", "no_created", "启动时未能确认进程创建时间。")
    if evidence.get("version") != VERSION:
        return _result(row, "stale", "engine_changed", "启动版本与本安装不同，请核对原工作包。")
    row.update(version=VERSION)
    home = guard(directory / ".ifscape-engine.json")
    descriptor = guard(path / "game.json")
    if not home.is_file() or not descriptor.is_file():
        return _result(row, "stale", "missing_project", "工程或关联安装标记缺失，请核对原目录。")
    engine = _metadata(home).get("home")
    if not isinstance(engine, str) or not Path(engine).is_absolute() or guard(engine) != locations.home():
        return _result(row, "modified", "wrong_engine", "构建所属工作包已变化。")
    game = _metadata(descriptor, 8 * 1024 * 1024)
    if game.get("id") != project.id:
        return _result(row, "modified", "wrong_project", "当前工程 ID 与启动登记不符。")
    if isinstance(game.get("title"), str) and game["title"].strip():
        row.update(title=game["title"])

    folder = directory / "live" / token
    ready = guard(folder / "ready.json")
    stopped = guard(folder / "stopped.json")
    if not ready.is_file():
        if guard(folder / "failed.json").is_file():
            return _result(row, "stale", "startup_failed", "玩家未能启动，请由原任务检查构建。")
        if windows_process.query(pid, created=created)[0] in {"gone", "pid_reused"}:
            return _result(row, "stale", "missing_ready", "原进程已消失，未见就绪回执。")
        return _result(row, "unknown", "not_ready", "尚无玩家就绪回执，请稍后刷新。")
    if _metadata(ready) != {"pid": pid, "version": VERSION}:
        return _result(row, "modified", "wrong_receipt", "玩家回执与启动登记不符。")
    executable = guard(directory / "bin" / (project.id + ".exe"))
    state, usage = windows_process.query(pid, created=created, executable=executable)
    if state in {"gone", "pid_reused"}:
        if stopped.is_file():
            stats = _metadata(stopped)
            counters = ("liveBytes", "liveFiles", "decodedBytes", "gpuObjects", "luaBytes", "luaVMs")
            if stats.get("sessionActive") is not False or any(stats.get(k) != 0 for k in counters):
                return _result(row, "unknown", "release_incomplete", "退出回执未能确认资源释放。")
            return _result(row, "exited", "released", "玩家已正常释放资源并退出。")
        return _result(row, "stale", state, "原进程已消失或进程号被复用，未见退出回执。")
    if state == "image_changed":
        return _result(row, "modified", state, "进程映像路径与构建文件不符。")
    if state != "running" or stopped.is_file():
        return _result(row, "unknown", "unconfirmed", "正在退出或无法核实进程，请稍后刷新。")
    # Only check the executable of a matching live instance. Never hash the SDK,
    # the project tree, the contents of recordings, or old stopped builds.
    manifest = guard(directory / ".ifscape-identity.json")
    if not executable.is_file() or not manifest.is_file():
        return _result(row, "stale", "missing_binary", "缺少开发玩家或构建清单。")
    identity = _metadata(manifest, 16 * 1024 * 1024)
    if (identity.get("profile") != ("dev" if dev else "test") or
            not isinstance(identity.get("program"), dict) or
            identity["program"].get(executable.name) != sha256(executable)):
        return _result(row, "modified", "binary_changed", "开发玩家与构建清单不符。")
    if (guard(stopped).is_file() or _metadata(guard(current)) != original or
            _metadata(guard(marker)) != source):
        return _result(row, "unknown", "changing", "登记正在切换，请稍后刷新。")
    return _result(row, "running", "verified", "已核对副本、启动时间和开发玩家。",
                   pid=pid, startedAt=windows_process.started_at(created), **usage)


def snapshot(project=None, build_dir=None):
    """Read only this installation's configured builds or one explicit build."""
    start = time.monotonic()
    rules = workspace.policy()
    selected = rules.guard_project(project) if project is not None else None
    if selected and selected.name.lower() == "game.json":
        selected = selected.parent
    explicit = build_dir is not None
    root = rules.guard_project(build_dir) if explicit else build_root(rules)
    if explicit and not root.is_dir():
        raise Problem("missing_build", "请指定包含 Windows 开发构建的目录。")
    rows = []
    for directory in ([root] if explicit else candidates(rules, root)):
        row = {"buildDir": str(directory)}
        try:
            row = _diagnose(rules, row, directory, project, selected, explicit)
        except (Problem, OSError, ValueError, OverflowError, RecursionError) as exc:
            # Bad records and protected paths must never disclose a mailbox
            # token, recording name, error payload or stale private location.
            if ((isinstance(exc, Problem) and exc.code in _HIDDEN) or
                    (selected and "project" not in row)):
                continue
            row = _result(row, "unknown", "unreadable", "登记无法读取，请用原工作包核对构建。")
        if row and (not selected or "project" in row):
            rows.append(row)
    rows.sort(key=lambda row: (row["state"] != "running", row["buildDir"].casefold()))
    return dict(live=rows, buildRoot=str(root), explicit=explicit, **windows_process.summary(rows, {"running"}),
                elapsedMs=round((time.monotonic() - start) * 1000))
