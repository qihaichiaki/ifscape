"""Mounted JSON assets share one bounded reader, conflict check, archive and atomic publish."""

from pathlib import Path
import re
import time
import unicodedata
import uuid

from toolchain.build.identity import digest
from toolchain.projects.project import Problem, parse_object
from toolchain.workspace import locations
from . import writeback
from .document import require

LIMIT = 512 * 1024
PREFIX = {"sequence": "assets/sequences/", "input": "assets/inputs/"}


def budget(value, depth=0, kind="sequence"):
    require(depth <= 8, "轨道数据嵌套太深。", f"{kind}_limit")
    if isinstance(value, dict):
        return 1 + sum(budget(v, depth + 1, kind) for v in value.values())
    if isinstance(value, list):
        return 1 + sum(budget(v, depth + 1, kind) for v in value)
    require(
        isinstance(value, bool)
        or (type(value) in (int, float) and abs(value) <= 1e9)
        or (isinstance(value, str) and len(value) <= 1024 and "\0" not in value),
        "轨道含无效数字、字符串或空值。",
        f"invalid_{kind}",
    )
    return 1


def name(file, kind):
    if kind == "material":
        from toolchain.assets.relocate_paths import asset

        require(asset(file).endswith(".material.json"), "请选择 assets/ 下的 .material.json。", "invalid_material_path")
        return file[len("assets/") :]
    prefix = PREFIX[kind]
    require(
        isinstance(file, str) and file.startswith(prefix), f"请选择 {prefix} 下的 JSON。", f"invalid_{kind}_path"
    )
    leaf = file[len(prefix) :]
    require(
        re.fullmatch(r"[\w-][\w .-]{0,79}\.json", leaf)
        and not leaf.lower().endswith((".json.json", ".iffeedback.json"))
        and not re.fullmatch(r"con|prn|aux|nul|com[0-9¹²³]|lpt[0-9¹²³]", leaf.split(".")[0].rstrip(), re.I),
        "请使用一个简短的 .json 文件名，包含文字、数字、空格、点、横线或下划线。",
        f"invalid_{kind}_path",
    )
    return leaf


def folded(part):
    return unicodedata.normalize("NFC", part).casefold()


def target(project, file, kind):
    """Reject links, case aliases (including directory names) and short Windows aliases."""
    path = project.path
    for part in file.split("/"):
        require(not locations.linked(path), "拒绝写入链接。", "protected_path")
        child = path / part
        if path.exists():
            require(path.is_dir(), "资源目录已被文件占用。", "protected_path")
            matches = [p.name for p in path.iterdir() if folded(p.name) == folded(part)]
            require(
                matches == ([part] if child.exists() else []),
                "文件或目录名称冲突，请核对大小写和完整拼写。",
                f"{kind}_name_conflict",
                file=file,
            )
        path = child
    require(not locations.linked(path) and path.resolve() == path, "拒绝写入链接。", "protected_path")
    return path


def load(path, kind):
    require(path.stat().st_size <= LIMIT, "JSON 超过 512 KiB，只能外部编辑。", f"{kind}_limit")
    with path.open("rb") as stream:
        raw = stream.read(LIMIT + 1)
    require(len(raw) <= LIMIT, "JSON 已变动。", "source_conflict")
    # Share the project's duplicate-key and finite-number checks for array roots.
    wrapper = parse_object(b'{"data":' + raw + b"}", path.name)
    require(len(wrapper) == 1, "JSON 格式无效，原件已保留。", f"unsupported_{kind}")
    return raw, wrapper["data"]


def read(session, args, kind, *, path_mode=False):
    prefix = PREFIX[kind]
    file = args.get("file")
    meta = {"revision": session.revision, "stamp": session.stamp}
    mounted = session.versions["resources"]
    if "file" not in args:
        names = sorted(
            k for k in mounted if k.startswith(prefix) and k.endswith(".json") and "/" not in k[len(prefix) :]
        )
        offset = args.get("offset", 0)
        require(type(offset) is int and offset >= 0, "分页参数无效。")
        return {**meta, "total": len(names), "files": names[offset : offset + 100]}, None
    if not path_mode:
        name(file, kind)
    require(
        isinstance(file, str) and file.startswith("assets/") and file.endswith(".json") and file in mounted,
        "找不到已载入的 JSON，请核对路径或检查资源更新。",
        "missing_resource",
    )
    path = target(session.project, file, kind)
    require(path.is_file(), "JSON 已被移走，请检查资源更新。", "source_conflict")
    raw, data = load(path, kind)
    require(digest(raw) == mounted[file], "JSON 已在外部修改，请检查资源更新。", "source_conflict")
    return {**meta, "file": file, "source": mounted[file]}, data


class Draft:
    def __init__(self, session, args, actor, kind, field, checked):
        self.kind = kind
        require(
            args.keys() <= {"file", "source", "stamp", field, "scene", "generation", "ticks"},
            "保存请求中有未知参数。",
            f"invalid_{kind}",
        )
        require(args.get("stamp") == session.stamp, "工程版本已改变。", "source_conflict")
        self.file = args.get("file")
        self.leaf = name(self.file, kind)
        self.actor = actor
        self.before = session.versions["resources"].get(self.file)
        self.raw = None
        self.previous = None
        path = target(session.project, self.file, kind)
        require(
            "source" in args and args["source"] == self.before and path.exists() == (self.before is not None),
            "目标版本不符。新建请传 source: null，更新前请先读取原文件。",
            "source_conflict",
        )
        if self.before:
            self.raw, self.previous = load(path, kind)
            require(digest(self.raw) == self.before, "JSON 已在外部修改。", "source_conflict")
            writeback.verify_file(path, self.raw, session.project.path)
            checked(session, self.previous)
        data = args.get(field)
        self.payload = checked(session, data)
        self.after = digest(self.payload)
        self.command = {
            "file": self.file,
            "source": self.after,
            field: data,
            "previous": self.previous,
            "local": actor == "ui",
            "expected": {k: args[k] for k in ("scene", "generation", "ticks") if k in args},
        }

    def stage(self, root: Path):
        path = root / ("." + self.kind) / self.leaf
        locations.install_bytes(path, self.payload)
        return path

    def publish(self, session, stamp):
        project = session.project
        folder = session.folder / "history" / project.copy_id
        key = str(time.time_ns()) + "-" + uuid.uuid4().hex[:8]
        receipt = {
            "v": 1,
            "id": key,
            "actor": self.actor,
            "before": session.stamp,
            "after": stamp,
            "files": {self.file: {"before": self.before, "after": self.after}},
            self.kind: self.file,
        }
        with locations.lock(folder / "write.lock"):
            writeback.check_version(project, session.stamp)
            archive = folder / key
            if self.raw is not None:
                locations.install_bytes(archive / self.file, self.raw)
            locations.atomic_json(archive / "scope.json", receipt)
            path = target(project, self.file, self.kind)
            if self.raw is None:
                try:
                    locations.install_bytes(path, self.payload)
                except FileExistsError as exc:
                    raise Problem("source_conflict", "同名资产已存在，请重新选择名称。") from exc
            else:
                writeback.substitute(path, self.raw, self.payload, project.path)
            try:
                writeback.check_version(project, stamp)
                locations.atomic_json(archive / "saved.json", receipt)
            except Exception:
                try:
                    if self.raw is None:
                        writeback.verify_file(path, self.payload, project.path)
                        path.unlink()
                    else:
                        writeback.substitute(path, self.payload, self.raw, project.path)
                except (OSError, Problem) as exc:
                    raise Problem(
                        "rollback_conflict", "写入期间原件再次变化。请核对备份。", backup=str(archive)
                    ) from exc
                raise
        return receipt
