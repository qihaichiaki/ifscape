"""Write only the selected project's player metadata and presentation files."""

from __future__ import annotations

import re
import time

from toolchain.build.identity import digest, fingerprint
from toolchain.projects.project import Problem, Project, check_id, parse_object, read_object
from toolchain.projects.writeback import substitute, verify_file
from toolchain.workspace import locations, workspace

GAME = "game.json"
ICON = "assets/icon.ico"
COVER = "cover.png"
FILES = (COVER, ICON, GAME)
LIMIT = 16 * 1024**2


def read(path, maximum=LIMIT):
    if not path.is_file():
        raise Problem("missing_file", "请选择普通文件。", file=str(path))
    with path.open("rb") as stream:
        data = stream.read(maximum + 1)
    if len(data) > maximum:
        raise Problem("file_limit", f"文件超过 {maximum // 1024**2} MiB，请缩小后重试。", file=str(path))
    return data


def hashes(files):
    return {name: digest(value) if value is not None else None for name, value in files.items()}


def conflict():
    return Problem("source_conflict", "作品设置已变化，请重新加载并核对后再保存。")


class Snapshot:
    def __init__(self, path):
        self.rules = workspace.direct_policy()
        root = self.rules.guard_project(path)
        self.root = root.parent if root.name.lower() == GAME and root.is_file() else root
        if not self.file(GAME).is_file():
            raise Problem("no_project", "请指定工程文件夹或 game.json，不按 ID 查找。", path=str(root))
        self.before = self.current()
        game = parse_object(self.before[GAME], str(self.root / GAME))
        self.project = Project(self.root, game)
        self.owner = {"project": check_id(game.get("id")), "copy": self.project.copy_id}
        self.hashes = hashes(self.before)
        self.revision = fingerprint({**self.owner, "files": self.hashes})
        self.history = self.rules.guard(locations.location("studio") / "history" / self.project.copy_id)
        if locations.overlap(self.history, self.root):
            raise Problem("overlap", "工作台历史目录必须在工程外。")
        self.records = self.rules.guard(self.history / "player")

    def file(self, name):
        return self.rules.guard_project(self.root / name)

    def current(self):
        result = {}
        for name in FILES:
            file = self.file(name)
            result[name] = read(file, 4 * LIMIT if name == GAME else LIMIT) if file.exists() else None
        return result

    def last(self):
        latest = self.rules.guard(self.records / "last.json")
        if latest.is_file():
            try:
                record = read_object(latest)
                if record.get("after") == self.hashes:
                    return record["receipt"]
            except (OSError, KeyError, Problem):
                pass
        return None

    def restore(self, key):
        if not re.fullmatch("[0-9a-f]{64}", key):
            raise Problem("bad_receipt", "请填写完整的设置保存记录 ID。")
        folder = self.records / key
        scope = read_object(self.rules.guard(folder / "scope.json"))
        if (
            fingerprint(scope) != key
            or scope.get("owner") != self.owner
            or scope.get("v") != 1
            or not self.rules.guard(folder / "complete").is_file()
        ):
            raise Problem("bad_receipt", "保存记录无效或不属于这份工程。")
        if scope.get("after") != self.hashes:
            raise conflict()
        result = dict(self.before)
        for name in FILES:
            expected = scope["before"][name]
            if expected != self.hashes[name]:
                result[name] = None if expected is None else read(self.rules.guard(folder / name), 4 * LIMIT)
        if hashes(result) != scope["before"] or result[GAME] is None:
            raise Problem("bad_receipt", "保存记录的原稿已变化，请手动核对备份。", path=str(folder))
        return result

    def _replace(self, name, original, target):
        file = self.file(name)
        if original is None:
            locations.install_bytes(file, target)
        elif target is None:
            # Only an exact, backed-up image introduced by a previous edit can be removed.
            verify_file(file, original, self.root)
            file.unlink()
        else:
            substitute(file, original, target, self.root)

    def commit(self, after):
        changed = [name for name in FILES if after[name] != self.before[name]]
        scope = {"v": 1, "owner": self.owner, "at": time.time_ns(), "before": self.hashes, "after": hashes(after)}
        receipt = fingerprint(scope)
        folder = self.rules.guard(self.records / receipt)
        with locations.lock(self.rules.guard(self.history / "write.lock")):
            if self.current() != self.before:
                raise conflict()
            folder.mkdir(parents=True)
            for name in changed:
                if self.before[name] is not None:
                    backup = self.rules.guard(folder / name)
                    locations.install_bytes(backup, self.before[name])
                    if read(backup, 4 * LIMIT) != self.before[name]:
                        raise Problem("backup_failed", "原稿备份校验失败，未更改工程。", file=name)
            locations.atomic_json(self.rules.guard(folder / "scope.json"), scope)
            done = []
            try:
                for name in changed:
                    self._replace(name, self.before[name], after[name])
                    done.append(name)
                if self.current() != after:
                    raise conflict()
                locations.install_bytes(self.rules.guard(folder / "complete"), b"1\n")
                locations.atomic_json(
                    self.rules.guard(self.records / "last.json"), {"receipt": receipt, "after": scope["after"]}
                )
            except Exception as exc:
                failed = []
                for name in reversed(done):
                    try:
                        self._replace(name, after[name], self.before[name])
                    except (OSError, Problem):
                        failed.append(name)
                if failed:
                    raise Problem(
                        "rollback_conflict",
                        "写入中有文件再次变化，已停止覆盖。请保留现状并与备份中的同名原稿核对。",
                        path=str(folder),
                        files=failed,
                    ) from exc
                raise
        return {"receipt": receipt, "backup": str(folder)}
