"""Scene-independent Sequence3D assets. Stage first, publish only after Web replay succeeds."""

from __future__ import annotations

import json
from pathlib import Path
import re
import time
import unicodedata
import uuid

from toolchain.build.identity import digest
from toolchain.projects.project import Problem, parse_object
from toolchain.workspace import locations
from . import writeback
from .document import CAMERAS, ENVIRONMENT, OCEAN, require

PREFIX = "assets/sequences/"
LIMIT = 512 * 1024
FIELDS = {"camera3d": CAMERAS["camera3d"], "environment": ENVIRONMENT, "ocean": OCEAN}
READ_ONLY = "此 JSON 不是可编辑的标准序列，原件已保留。请另存为新文件。"


def name(file):
    require(
        isinstance(file, str) and file.startswith(PREFIX), "请选择 assets/sequences 下的序列。", "invalid_sequence_path"
    )
    leaf = file[len(PREFIX) :]
    require(
        re.fullmatch(r"[\w-][\w .-]{0,79}\.json", leaf)
        and not leaf.lower().endswith((".json.json", ".iffeedback.json"))
        and not re.fullmatch(r"con|prn|aux|nul|com[0-9¹²³]|lpt[0-9¹²³]", leaf.split(".")[0].rstrip(), re.I),
        "请使用一个简短的 .json 文件名，包含文字、数字、空格、点、横线或下划线。",
        "invalid_sequence_path",
    )
    return leaf


def folded(part):
    return unicodedata.normalize("NFC", part).casefold()


def target(project, file):
    """Reject links, case aliases (including directory names) and short Windows aliases."""
    path = project.path
    for part in file.split("/"):
        require(not locations.linked(path), "拒绝写入链接。", "protected_path")
        child = path / part
        if path.exists():
            require(path.is_dir(), "序列目录已被文件占用。", "protected_path")
            matches = [p.name for p in path.iterdir() if folded(p.name) == folded(part)]
            require(
                matches == ([part] if child.exists() else []),
                "文件或目录名称冲突，请核对大小写和完整拼写。",
                "sequence_name_conflict",
                file=file,
            )
        path = child
    require(not locations.linked(path) and path.resolve() == path, "拒绝写入链接。", "protected_path")
    return path


def budget(value, depth=0):
    require(depth <= 8, "序列数据嵌套太深。", "sequence_limit")
    if isinstance(value, dict):
        return 1 + sum(budget(v, depth + 1) for v in value.values())
    if isinstance(value, list):
        return 1 + sum(budget(v, depth + 1) for v in value)
    require(
        isinstance(value, bool)
        or (type(value) in (int, float) and abs(value) <= 1e9)
        or (isinstance(value, str) and len(value) <= 1024 and "\0" not in value),
        "序列含无效数字、字符串或空值。",
        "invalid_sequence",
    )
    return 1


def checked(session, keys):
    # New fields unknown to this editor and non-standard wrappers are read-only.
    # The native decoder also checks both versions before the browser accepts.
    require(isinstance(keys, list) and keys, READ_ONLY, "unsupported_sequence")
    require(len(keys) <= 512 and budget(keys) <= 24000, "序列最多 512 键、24000 个值。", "sequence_limit")
    for key in keys:
        require(
            isinstance(key, dict)
            and key.keys() <= FIELDS.keys() | {"at", "ease"}
            and key.keys() & FIELDS.keys()
            and type(key.get("at")) in (float, int)
            and abs(key["at"]) <= 86400,
            READ_ONLY,
            "unsupported_sequence",
        )
        for k in key.keys() & FIELDS.keys():
            require(isinstance(key[k], dict) and key[k].keys() <= FIELDS[k].keys(), READ_ONLY, "unsupported_sequence")
        ibl = key.get("environment", {}).get("ibl", "")
        require(
            isinstance(ibl, str)
            and (
                not ibl
                or ibl.startswith("assets/")
                and ibl.lower().endswith(".ibl")
                and ibl in session.versions["resources"]
            ),
            "环境图必须使用已载入的 .ibl 路径。",
            "invalid_sequence",
        )
    raw = ("[\n  " + ",\n  ".join(json.dumps(k, ensure_ascii=False, allow_nan=False) for k in keys) + "\n]\n").encode()
    require(len(raw) <= LIMIT, "序列不得超过 512 KiB。", "sequence_limit")
    return raw


def load(path):
    require(path.stat().st_size <= LIMIT, "JSON 超过 512 KiB，只能外部编辑。", "sequence_limit")
    with path.open("rb") as stream:
        raw = stream.read(LIMIT + 1)
    require(len(raw) <= LIMIT, "JSON 已变动。", "source_conflict")
    # Share the project's duplicate-key and finite-number checks for array roots.
    wrapper = parse_object(b'{"data":' + raw + b"}", path.name)
    require(len(wrapper) == 1, READ_ONLY, "unsupported_sequence")
    return raw, wrapper["data"]


def read(session, args):
    file = args.get("file")
    meta = {"revision": session.revision, "stamp": session.stamp}
    mounted = session.versions["resources"]
    if "file" not in args:
        names = sorted(
            k for k in mounted if k.startswith(PREFIX) and k.endswith(".json") and "/" not in k[len(PREFIX) :]
        )
        offset = args.get("offset", 0)
        require(type(offset) is int and offset >= 0, "分页参数无效。")
        return {**meta, "total": len(names), "files": names[offset : offset + 100]}
    require(args.get("kind", "sequence") in ("sequence", "path"), "请选择 sequence 或 path。", "invalid_sequence")
    path_mode = args.get("kind") == "path"
    if not path_mode:
        name(file)
    require(
        isinstance(file, str) and file.startswith("assets/") and file.endswith(".json") and file in mounted,
        "找不到已载入的 JSON，请核对路径或检查资源更新。",
        "missing_resource",
    )
    path = target(session.project, file)
    require(path.is_file(), "JSON 已被移走，请检查资源更新。", "source_conflict")
    raw, data = load(path)
    require(digest(raw) == mounted[file], "JSON 已在外部修改，请检查资源更新。", "source_conflict")
    if path_mode:
        points = data.get("points") if isinstance(data, dict) else data
        require(
            isinstance(points, list) and 2 <= len(points) <= 128 and budget(data) <= 2048,
            "请选择含 2 到 128 个点的路径。",
            "invalid_sequence_path",
        )
    else:
        checked(session, data)
    return {**meta, "file": file, "source": mounted[file], "path" if path_mode else "keys": data}


def sample(session, args):
    data = dict(args)
    if "file" in data:
        require("path" not in data and "keys" not in data, "请选择文件或直接传入数据。")
        key = "path" if data.get("kind") == "path" else "keys"
        data[key] = read(session, data)[key]
        data.pop("kind", None)
        data.pop("file")
    if "keys" in data:
        checked(session, data["keys"])
    other = {k: v for k, v in data.items() if k != "keys"}
    require(budget(other) <= 4096, "序列采样参数过大。", "sequence_limit")
    return data


class Draft:
    def __init__(self, session, args, actor):
        require(
            args.keys() <= {"file", "source", "stamp", "keys", "scene", "generation", "ticks"},
            "保存请求中有未知参数。",
            "invalid_sequence",
        )
        require(args.get("stamp") == session.stamp, "工程版本已改变。", "source_conflict")
        self.file = args.get("file")
        self.leaf = name(self.file)
        self.actor = actor
        self.before = session.versions["resources"].get(self.file)
        self.raw = None
        self.previous = None
        path = target(session.project, self.file)
        require(
            "source" in args and args["source"] == self.before and path.exists() == (self.before is not None),
            "目标版本不符。新建请传 source: null，更新前请先读取原序列。",
            "source_conflict",
        )
        if self.before:
            self.raw, self.previous = load(path)
            require(digest(self.raw) == self.before, "序列已在外部修改。", "source_conflict")
            writeback.verify_file(path, self.raw, session.project.path)
            checked(session, self.previous)
        self.keys = args.get("keys")
        self.payload = checked(session, self.keys)
        self.after = digest(self.payload)
        self.command = {
            "file": self.file,
            "source": self.after,
            "keys": self.keys,
            "previous": self.previous,
            "local": actor == "ui",
            "expected": {k: args[k] for k in ("scene", "generation", "ticks") if k in args},
        }

    def stage(self, root: Path):
        path = root / ".sequence" / self.leaf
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
            "sequence": self.file,
        }
        with locations.lock(folder / "write.lock"):
            writeback.check_version(project, session.stamp)
            archive = folder / key
            if self.raw is not None:
                locations.install_bytes(archive / self.file, self.raw)
            locations.atomic_json(archive / "scope.json", receipt)
            path = target(project, self.file)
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
