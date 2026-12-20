"""Derive an independent game from one explicitly selected, saved project."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import stat
import tempfile

from toolchain.build.content import ordered_map, sha256
from toolchain.projects.json_patch import patched
from toolchain.projects.project import (
    ID,
    PROJECT_NOTICES,
    Problem,
    Project,
    _destination,
    _publish,
    _short_name,
    check_folder_name,
    check_id,
    parse_object,
)
from toolchain.workspace import locations, workspace
from toolchain.workspace.inventory import private

# No arbitrary whole-tree copies. In particular, neither a Git checkout nor
# Studio's history, feedback, exported players and local settings are inputs.
FOLDERS = {"assets", "scenes", "src", "tests", "art", "docs", "licenses"}
FILES = {
    "game.json",
    "cover.png",
    "README.md",
    "PLAY.md",
    "SOURCE.md",
    ".gitattributes",
    ".gitignore",
    *PROJECT_NOTICES,
}
CREDITS = re.compile(
    r"(?:authors|attribution|copying|credits|licences?|licenses?|notices?|third[-_ ]party(?:[-_ ]notices)?)(?:\.(?:md|txt))?",
    re.I,
)


def _changed(file=""):
    return Problem("source_changed", "工程或预演条件已变化。请保存修改，再用 --preview 重新核对。", file=file)


def _inputs(root, rules, without_art):
    """Enumerate only authoring roots. Leave private names out of diagnostics."""
    names, folders, omitted, hidden = {}, [], [], 0
    pending = [root]
    while pending:
        folder = pending.pop()
        items = sorted(rules.guard_project(folder).iterdir(), key=lambda p: p.name)
        if (
            folder != root
            and any(p.name.lower() == "game.json" for p in items)
            and any(p.name.lower() in ("assets", "scenes", "src") for p in items)
        ):
            raise Problem("nested_project", "创作目录中含有另一份游戏工程，请先将工程分开。", file=str(folder))
        for path in items:
            part = path.name
            top = folder == root
            if private(path) or part == "__pycache__" or (part.startswith(".") and not (top and part in FILES)):
                hidden += 1
                continue
            is_folder = part in FOLDERS or part == "LICENSES"
            if top and ((part == "art" and without_art) or not (is_folder or part in FILES or CREDITS.fullmatch(part))):
                if rules.excluded(path):
                    hidden += 1
                else:
                    omitted.append({"path": part, "reason": "without_art" if part == "art" else "outside_scope"})
                continue
            info = rules.guard_project(path).lstat()
            name = path.relative_to(root).as_posix()
            if stat.S_ISDIR(info.st_mode) and (not top or is_folder):
                folders.append(name)
                pending.append(path)
            elif stat.S_ISREG(info.st_mode) and (not top or not is_folder):
                names[name] = info.st_size
            else:
                raise Problem("invalid_input", "工程输入不是预期的普通文件或目录。", file=name)
    return names, folders, omitted, hidden


def _save(rules, candidate, original):
    check_id(candidate)
    if candidate == original:
        raise Problem("id_conflict", "新游戏必须使用独立的存档 ID。请省略 --id 自动分配。", id=candidate)
    path = rules.guard(locations.location("saves") / candidate)
    if path.exists():
        raise Problem("id_conflict", "此 ID 已有本地存档位置。请重新预演或省略 --id。", id=candidate, path=str(path))
    return path


def _identity(rules, game, title, requested, expect):
    if expect is not None:
        name, _, digest = expect.partition(":")
        if not ID.fullmatch(name) or not re.fullmatch("[0-9a-f]{64}", digest):
            raise Problem("usage", "--expect requires the token returned by --preview.")
        if requested is not None and name != requested:
            raise _changed()
        requested = name
    if requested is not None:
        return requested, _save(rules, requested, game.id)
    # An independent random suffix avoids searching other projects, examples,
    # or paths in recent history. Check the actual saves directory as well.
    stem = _short_name(title)
    if not stem or not stem[0].isalpha():
        stem = "game"
    for _ in range(24):
        name = stem + "_" + secrets.token_hex(8)
        try:
            return name, _save(rules, name, game.id)
        except Problem as exc:
            if exc.code != "id_conflict":
                raise
    raise Problem("id_conflict", "未能分配独立的存档 ID，请重试。")


def _hashes(root, rules, names):
    return dict(ordered_map(lambda name: (name, sha256(rules.guard_project(root / name))), list(names)))


def _overview(names, delta):
    groups = {}
    for key, size in names.items():
        base = key.split("/")[0]
        row = groups.setdefault(base, {"path": base, "files": 0, "bytes": 0})
        row["files"] += 1
        row["bytes"] += size + (delta if key == "game.json" else 0)
    return sorted(groups.values(), key=lambda row: row["path"])


def _copy(root, pending, rules, folders, names, descriptor):
    pending.mkdir()
    for name in folders:
        rules.guard_project(pending / name).mkdir()

    def copy(name):
        file = rules.guard_project(pending / name)
        with file.open("xb") as output:
            if name == "game.json":
                output.write(descriptor)
            else:
                with rules.guard_project(root / name).open("rb") as source:
                    shutil.copyfileobj(source, output, 1024 * 1024)

    ordered_map(copy, list(names))


def _install(pending, dest, check, folders, names):
    if os.name == "nt":
        _publish(pending, dest, recheck=check, direct=True)
    else:
        # POSIX rename can replace an empty directory. Claim a new directory
        # exclusively and publish its descriptor last, without replacing files.
        check()
        dest.mkdir()
        for name in folders:
            (dest / name).mkdir()
        for name in (*sorted(set(names) - {"game.json"}), "game.json"):
            os.link(pending / name, dest / name)


def fork_project(source, target, title=None, name=None, *, without_art=False, preview=False, expect=None):
    """An explicit path is never resolved by ID. A preview is entirely read-only."""
    rules = workspace.direct_policy()
    root = rules.guard_project(source)
    if root.name.lower() == "game.json" and root.is_file():
        root = root.parent
    header = rules.guard_project(root / "game.json")
    if not header.is_file():
        raise Problem("no_project", "--from 需要已保存的工程目录或 game.json，不按 ID 搜索。", path=str(root))
    raw = header.read_bytes()
    game = Project(root, parse_object(raw, str(header)))
    check_id(game.game.get("id"))
    check_folder_name(Path(target).name)
    dest = _destination(rules, locations.game_library() / target if ID.fullmatch(target) else target)
    if locations.overlap(root, dest):
        raise Problem("overlap", "请选择原工程以外的独立位置。", path=str(dest))
    if dest.exists():
        raise Problem("exists", "目标位置已存在，请换名称或位置。", path=str(dest))
    locations.protect_generated(dest)
    title = dest.name if title is None else title
    if not title.strip():
        raise Problem("invalid_title", "请输入新作品名称。")
    name, save = _identity(rules, game, title, name, expect)
    current = dict(game.game, id=name, title=title)
    data = patched(raw, game.game, current)
    snapshot = _inputs(root, rules, without_art)
    names, folders, omitted, hidden = snapshot
    hashes = _hashes(root, rules, names)
    if hashes.get("game.json") != hashlib.sha256(raw).hexdigest():
        raise _changed("game.json")
    for ref in (current.get("scene"), *([current["script"]] if "script" in current else [])):
        if not isinstance(ref, str) or ref not in names:
            raise Problem("missing_entry", "找不到可复制的启动场景或脚本，请先运行 validate。", file=ref)
    delta = len(data) - len(raw)
    result = {
        "id": name,
        "project": name,
        "title": title,
        "path": str(dest),
        "copy": Project(dest, current).copy_id,
        "savePath": str(save),
        "source": {"id": game.id, "title": game.game.get("title"), "copy": game.copy_id, "path": str(root)},
        "files": len(names),
        "bytes": sum(names.values()) + delta,
        "included": _overview(names, delta),
        "omitted": omitted,
        "ignored": hidden,
        "withoutArt": without_art,
    }
    plan = json.dumps([result, folders, hashes], sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    token = name + ":" + hashlib.sha256(plan.encode("utf-8")).hexdigest()
    if expect is not None and token != expect:
        raise _changed()
    if preview:
        return dict(result, preview=True, token=token)

    def recheck():
        fresh = workspace.direct_policy()
        if os.name != "nt":
            _destination(fresh, dest)
            locations.protect_generated(dest)
        if _inputs(root, fresh, without_art) != snapshot or _hashes(root, fresh, names) != hashes:
            raise _changed()
        # Validate the files that will actually be renamed, including edits,
        # added links or a stale descriptor after a Windows sharing retry.
        staged, subdirs, extra, private_count = _inputs(pending, fresh, False)
        if (
            set(staged) != set(expected)
            or subdirs != folders
            or extra
            or private_count
            or _hashes(pending, fresh, staged) != expected
        ):
            raise Problem("staging_changed", "创建中的文件发生变化。请检查目标位置后重试。")
        if _save(fresh, name, game.id) != save:
            raise _changed()

    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".ifscape-new-", dir=dest.parent) as temp:
            pending = Path(temp) / "project"
            _copy(root, pending, rules, folders, names, data)
            expected = {**hashes, "game.json": hashlib.sha256(data).hexdigest()}
            from toolchain.projects.validate import Check

            check = Check(Project(pending, current))
            check.manifest()
            if check.issues:
                raise Problem("invalid_manifest", "入口配置不完整，请先核对原工程。", issues=check.issues)
            _install(pending, dest, recheck, folders, names)
    except FileExistsError as exc:
        raise Problem("exists", "目标位置已被占用，请换名称或位置。", path=str(dest)) from exc
    except OSError as exc:
        raise Problem(
            "create_failed", "无法建立新工程，请检查路径、权限与可用空间。", path=str(dest), reason=str(exc)
        ) from exc
    return dict(result, preview=False, token=token)
