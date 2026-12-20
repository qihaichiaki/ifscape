"""Bounded, browser-supplied media copies. An import never receives a local source path."""

from __future__ import annotations

import base64
import hashlib
from mmap import ACCESS_READ, mmap
from pathlib import Path
import secrets
import shutil
import tempfile

from toolchain.assets.models import _metadata
from toolchain.assets.publish import publish
from toolchain.assets.relocate_paths import Inputs, asset
from toolchain.assets.relocate_store import history
from toolchain.build.content import sha256
from toolchain.projects.project import Problem, scratch_dir
from toolchain.workspace import locations
from . import asset_desk, writeback
from .document import require

FORMATS = {".png", ".jpg", ".jpeg", ".glb", ".wav", ".ogg"}
CHUNK = 3 * 1024**2
BUDGET = 512 * 1024**2


def destinations(rows):
    require(isinstance(rows, list) and 1 <= len(rows) <= 64, "一次可选择 1 到 64 个文件。", "bad_import")
    total = 0
    names = {}
    paths = {}
    for item in rows:
        require(isinstance(item, dict) and item.keys() == {"file", "bytes"}, "请指定文件名和字节数。", "bad_import")
        name, size = asset(item["file"]), item["bytes"]
        require(
            Path(name).suffix.lower() in FORMATS, "请选择 GLB、PNG、JPEG、WAV 或 Ogg Vorbis。", "bad_import", file=name
        )
        require(type(size) is int and size > 0, "不能导入空文件。", "bad_import", file=name)
        total += size
        require(total <= BUDGET, "每批最多导入 512 MiB。", "bad_import")
        parts = name.split("/")
        for i in range(1, len(parts) + 1):
            key = "/".join(parts[:i])
            old = paths.get(key.casefold())
            directory = i < len(parts)
            require(old is None or (directory and old == (key, True)), "文件名重复或目录冲突。", "exists", file=name)
            paths[key.casefold()] = key, directory
        names[name] = size
    return names


def check_media(file, name):
    """Reject linkable GLBs before any code tries resolving a URI."""
    ext = file.suffix.lower()
    if ext == ".glb":
        try:
            model, _ = _metadata(file)
            require(model.get("meshes"), "缺少可见网格。", "bad_import")
            for group in ("images", "buffers"):
                for item in model.get(group, []):
                    if "uri" in item and not item["uri"].startswith("data:"):
                        raise Problem("external_media", "请导出包含纹理和缓冲区的独立 GLB。", file=name)
        except (Problem, AttributeError, TypeError, ValueError) as exc:
            if isinstance(exc, Problem) and exc.code == "external_media":
                raise
            raise Problem("bad_import", "无法读取 GLB 2.0 模型。请检查网格和嵌入资源。", file=name) from exc
    elif ext in (".png", ".jpg", ".jpeg"):
        from PIL import Image

        try:
            with Image.open(file, formats=["PNG" if ext == ".png" else "JPEG"]) as image:
                image.verify()
            with Image.open(file) as image:
                image.load()
        except (OSError, SyntaxError, ValueError, Image.DecompressionBombError) as exc:
            raise Problem("bad_import", "图片已损坏，或内容与扩展名不符。", file=name) from exc


class Transfer:
    """One ordered stream per editor, with at most one chunk in a request."""

    def __init__(self, session, args):
        require(args.keys() == {"action", "files", "stamp"}, "请核对导入清单。", "bad_import")
        require(args["stamp"] == session.stamp, "工程已变化，请重新选择文件。", "stale_resources")
        self.sizes = destinations(args["files"])
        self.inputs = Inputs(asset_desk.current(session))
        used = {k.casefold() for k in self.inputs}
        for name in self.sizes:
            require(name.casefold() not in used, "目标文件已存在。", "exists", file=name)
            self.inputs.checked(name, absent=True)
        self.client = session.client
        self.stamp = session.stamp
        self.token = secrets.token_hex(16)
        self.files = list(self.sizes)
        self.index = self.offset = 0
        self.hashes = {}
        self.hasher = hashlib.sha256()
        self.work = tempfile.TemporaryDirectory(prefix="studio-import-", dir=scratch_dir(), ignore_cleanup_errors=True)
        self.root = Path(self.work.name).resolve()
        locations.protect_generated(self.root)
        require(not locations.overlap(self.root, session.project.path), "临时目录不能与工程重叠。", "protected_path")

    def path(self, i):
        return self.inputs.rules.guard(self.root / str(i))

    def write(self, args):
        require(
            args.keys() == {"action", "token", "index", "offset", "data"}
            and type(args["index"]) is int
            and args["index"] == self.index < len(self.files)
            and type(args["offset"]) is int
            and args["offset"] == self.offset,
            "文件片段顺序有误，请重新导入。",
            "wrong_chunk",
        )
        name = self.files[self.index]
        text = args["data"]
        left = self.sizes[name] - self.offset
        require(isinstance(text, str) and 0 < len(text) <= 4 * (CHUNK // 3), "文件片段过大或为空。", "bad_chunk")
        try:
            data = base64.b64decode(text, validate=True)
        except ValueError as exc:
            raise Problem("bad_chunk", "无法解码导入片段。", file=name) from exc
        require(0 < len(data) <= left, "片段大小与文件不符。", "bad_chunk", file=name)
        path = self.path(self.index)
        with path.open("xb" if not self.offset else "r+b") as stream:
            require(stream.seek(0, 2) == self.offset, "临时文件已变化，请重新导入。", "bad_chunk", file=name)
            stream.write(data)
        self.hasher.update(data)
        self.offset += len(data)
        if len(data) == left:
            self.hashes[name] = self.hasher.hexdigest()
            self.hasher = hashlib.sha256()
            self.offset = 0
            self.index += 1
        return dict(index=self.index, offset=self.offset)


def release(session):
    if session.upload:
        session.upload.work.cleanup()
        session.upload = None


def active(session, args):
    item = session.upload
    require(
        item and item.client == session.client and item.token == args.get("token"),
        "导入已经结束或被另一窗口接管。",
        "unknown_import",
    )
    return item


def upload(session, args):
    action = args.get("action")
    if action == "begin":
        release(session)
        item = session.upload = Transfer(session, args)
        return dict(token=item.token, chunk=CHUNK)
    if action == "cancel" and not session.upload:
        return {"cancelled": False}
    item = active(session, args)
    if action == "cancel":
        release(session)
        return {"cancelled": True}
    require(action == "write" and item.stamp == session.stamp, "工程已经变化，请重新导入。", "stale_resources")
    return item.write(args)


class Import(asset_desk.Proposal):
    reset = ()

    def __init__(self, session, args):
        require(args.keys() == {"token"}, "请确认当前的导入清单。", "bad_import")
        self.item = item = active(session, args)
        require(item.stamp == session.stamp, "工程已经变化，请重新导入。", "stale_resources")
        require(item.index == len(item.files), "文件尚未传输完成。", "incomplete_import")
        self.inputs = item.inputs

    def snapshot(self, root):
        super().snapshot(root)
        for i, name in enumerate(self.item.files):
            dest = root / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            with self.item.path(i).open("rb") as source, dest.open("xb") as output:
                shutil.copyfileobj(source, output)
            require(sha256(dest) == self.item.hashes[name], "导入副本已变化。", "bad_import", file=name)
            check_media(dest, name)

    def prepare(self, session):
        try:
            pending = super().prepare(session)
        finally:
            release(session)
        resources = {**session.versions["resources"], **self.item.hashes}
        if pending.versions != {**session.versions, "resources": resources}:
            pending.work.cleanup()
            raise Problem("source_conflict", "工程已发生变化，请先检查资源更新。")
        # Both development targets retain unpacked, unconverted media. Publish
        # these same bytes only after the candidate player has accepted them.
        root = pending.binary if session.target == "windows" else pending.binary.parent / "staging"
        self.data = root / "data"
        pending.preload = self.item.files
        return pending

    def payload(self):
        for name in self.item.files:
            path = self.inputs.rules.guard(self.data / name)
            with path.open("rb") as reader, mmap(reader.fileno(), 0, access=ACCESS_READ) as raw:
                require(
                    hashlib.sha256(raw).hexdigest() == self.item.hashes[name],
                    "素材在试载时有变化，请重新导入。",
                    "bad_import",
                    file=name,
                )
                yield name, raw

    def publish(self, session, target):
        def check():
            writeback.check_version(session.project, self.item.stamp)
            for name in self.item.files:
                self.inputs.checked(name, absent=True)

        lock = self.inputs.rules.guard(history(self.inputs) / "write.lock")
        with locations.lock(lock):
            publish(session.project, self.payload(), check=check)
        return dict(kind="import", count=len(self.item.files), files=self.item.files, stamp=target)
