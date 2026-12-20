"""Bounded readers for trusted, locally built Windows release packages."""

from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
import re
import stat
import struct
import zipfile
import zlib

from toolchain.build.archive import member_info, member_name
from toolchain.build.content import sha256
from toolchain.projects.project import PROJECT_NOTICES, Problem, check_id, parse_object
from toolchain.workspace import workspace

MIB = 1024**2
MAX_FILE = 512 * MIB
MAX_PACKAGE = 256 * 1024**3
MAX_FILES = 131072
MAX_INDEX = 64 * MIB
DIGEST = re.compile("[0-9a-f]{64}")
VERSION = re.compile("[0-9]{1,8}[.][0-9]{1,8}[.][0-9]{1,8}")


def require(condition, message, code="invalid_patch", **details):
    if not condition:
        raise Problem(code, message, **details)


def regular(value, suffix, limit):
    path = workspace.direct_policy().guard(value, project=True)
    require(
        path.name.lower().endswith(suffix) and path.is_file(),
        f"请选择本地 {suffix} 文件。",
        "missing_file",
        file=str(path),
    )
    size = path.stat().st_size
    require(0 < size <= limit, "文件为空或超过更新工具的大小上限。", "package_limit", file=str(path), maximum=limit)
    return path


def read_manifest(raw):
    data = parse_object(raw, "release manifest")
    require(
        data.get("platform") == "windows" and data.get("profile") == "release",
        "只支持 Windows 正式发行包，请勿使用开发版、测试宿主或 Web 包。",
        "unsupported_package",
    )
    project = check_id(data.get("project"))
    require(
        isinstance(data.get("version"), str)
        and VERSION.fullmatch(data["version"])
        and type(data.get("bytes")) is int
        and 0 < data["bytes"] <= MAX_PACKAGE
        and all(isinstance(data.get(k), str) and DIGEST.fullmatch(data[k]) for k in ("identity", "sha256")),
        "请检查正式版的版本、大小与摘要。",
        "invalid_manifest",
    )
    files = data.get("files")
    required = {project + ".exe", "data/game.json", "README.md", "LICENSES/README.md"}
    require(
        isinstance(files, dict) and len(files) <= MAX_FILES and required <= files.keys(),
        "清单缺少玩家、工程说明或第三方许可，或文件数超出上限。",
        "invalid_manifest",
    )
    total = 0
    for name, info in files.items():
        require(
            isinstance(info, dict)
            and type(info.get("bytes")) is int
            and 0 <= info["bytes"] <= MAX_FILE
            and isinstance(info.get("sha256"), str)
            and DIGEST.fullmatch(info["sha256"]),
            "发行清单中的文件长度或摘要无效。",
            "invalid_manifest",
            file=name[:256],
        )
        total += info["bytes"]
    require(total <= MAX_PACKAGE, "展开后的游戏超出更新工具上限。", "package_limit", maximum=MAX_PACKAGE)
    return data


def release(value):
    path = regular(value, ".zip", MAX_PACKAGE)
    sidecar = regular(path.with_suffix(".manifest.json"), ".manifest.json", MAX_INDEX)
    with sidecar.open("rb") as stream:
        raw = stream.read(MAX_INDEX + 1)
    require(len(raw) <= MAX_INDEX, "发行清单已变动。", "changed_package")
    return path, raw, read_manifest(raw)


def _directory(stream, maximum):
    # Bound the central directory before ZipFile allocates one object per
    # member. Ifscape writes single-volume, comment-free ZIP or ZIP64 files.
    end = stream.seek(0, 2)
    stream.seek(max(0, end - 98))
    tail = stream.read(98)
    require(len(tail) >= 22 and tail[-22:-18] == b"PK\x05\x06" and tail[-2:] == b"\0\0", "缺少完整的 ZIP 结束记录。")
    size = end - 22
    disk, directory, local, count, length, start = struct.unpack_from("<HHHHII", tail, len(tail) - 18)
    if tail[-42:-38] == b"PK\x06\x07":
        require(len(tail) == 98 and tail[:12] == struct.pack("<4sQ", b"PK\x06\x06", 44), "无法读取 ZIP64 目录。")
        size = end - 98
        require(struct.unpack_from("<IQI", tail, 60) == (0, size, 1), "ZIP64 目录位置无效。")
        disk, directory, local, count, length, start = struct.unpack_from("<IIQQQQ", tail, 16)
    require(
        disk == directory == 0 and 0 < count == local <= maximum and length <= MAX_INDEX and start + length == size,
        "ZIP 目录、文件数或分卷信息无效。",
        "invalid_archive",
    )
    return count


@contextmanager
def opened(path, maximum):
    try:
        with path.open("rb") as stream:
            count = _directory(stream, maximum)
            with zipfile.ZipFile(stream) as archive:
                require(len(archive.infolist()) == count, "ZIP 文件数量与目录不符。")
                for info in archive.infolist():
                    require(
                        not info.is_dir()
                        and not info.flag_bits & ~0x800
                        and stat.S_IFMT(info.external_attr >> 16) in (0, stat.S_IFREG)
                        and info.compress_type in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED),
                        "更新仅支持普通、未加密的发行文件。",
                        "invalid_archive",
                    )
                yield archive
    except (ValueError, EOFError, zipfile.BadZipFile, NotImplementedError, zlib.error, struct.error) as exc:
        raise Problem("invalid_archive", f"归档检查失败。{exc}", file=str(path)) from exc


def verify(path: Path, manifest):
    """Check the complete ZIP plus the actual contents of each member, never extract."""
    project = manifest["project"]
    require(
        path.stat().st_size == manifest["bytes"] and sha256(path) == manifest["sha256"],
        "ZIP 与发行清单的大小或 SHA-256 不一致。",
        "changed_package",
        file=str(path),
    )
    names = set()
    anchors = {project + ".exe", "README.md", *PROJECT_NOTICES}
    with opened(path, MAX_FILES) as archive:
        files = manifest["files"]
        paths = {name.casefold() for name in files}
        require(len(archive.infolist()) == len(files), "ZIP 和发行清单的文件数量不同。", "changed_package")
        for entry in archive.infolist():
            name = member_name(entry, names, path.name)
            require(
                (name in anchors or name.startswith(("data/", "LICENSES/")))
                and not name.casefold().startswith("data/engine/playtest")
                and all(name[:i].casefold() not in paths for i, char in enumerate(name) if char == "/")
                and all(not re.search(r'[<>"|?*\x00-\x1f]', part) and not _device(part) for part in name.split("/")),
                "发现开发文件或不可移植的发行路径。",
                "invalid_archive",
                file=name[:256],
            )
            expected = files.get(name)
            require(
                expected and entry.file_size == expected["bytes"] and member_info(archive, entry) == expected,
                "发行内容与清单不一致。",
                "changed_package",
                file=name[:256],
            )
        require(files["data/game.json"]["bytes"] <= MAX_INDEX, "game.json 过大。", "package_limit")
        game = parse_object(archive.read("data/game.json"), "data/game.json")
        require(game.get("id") == project, "玩家中的工程 ID 与发行清单不一致。", "wrong_project")


def _device(part):
    return re.fullmatch(r"con|prn|aux|nul|com[0-9¹²³]|lpt[0-9¹²³]|conin\$|conout\$", part.split(".")[0].rstrip(), re.I)
