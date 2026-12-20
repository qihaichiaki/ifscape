"""Describe a release as exact bytes from a previous ZIP plus new literal bytes."""

from __future__ import annotations

from contextlib import nullcontext
import hashlib
import json
import shutil
import struct
import zipfile

from toolchain.build.content import sha256
from toolchain.build.patch_archive import (
    DIGEST,
    MAX_FILES,
    MAX_INDEX,
    MAX_PACKAGE,
    MIB,
    VERSION,
    opened,
    read_manifest,
    require,
    verify,
)
from toolchain.projects.project import parse_object

FORMAT = "ifscape.patch/1"
RECORD = struct.Struct("<qQ")  # -1 consumes the literal stream, otherwise an absolute offset into the old ZIP
LIMITS = {
    "update.json": 64 * 1024,
    "target.manifest.json": MAX_INDEX,
    "ranges.bin": 16 * MIB,
    "literals.bin": MAX_PACKAGE,
}


def _blocks(path, info):
    # Member boundaries are hints only. Headers, compressed data, extensions
    # and directory bytes all pass through the very same exact byte check.
    size = info["bytes"]
    cuts = {0, size}
    with opened(path, MAX_FILES) as archive:
        for member in archive.infolist():
            head = member.header_offset
            body = head + 30 + len(member.filename.encode("utf-8")) + len(member.extra)
            cuts.update(p for p in (head, body, body + member.compress_size) if 0 < p < size)
    digest = hashlib.sha256()
    position = 0
    with path.open("rb") as stream:
        for stop in sorted(cuts):
            while position < stop:
                data = stream.read(min(stop - position, MIB))
                require(data, "读取 ZIP 时文件缩短。", "changed_package")
                digest.update(data)
                yield position, data, (len(data), hashlib.sha256(data).digest())
                position += len(data)
        require(
            not stream.read(1) and digest.hexdigest() == info["sha256"], "制作更新时 ZIP 已变动。", "changed_package"
        )


def _append(plan, offset, size):
    if plan:
        last = len(plan) - RECORD.size
        previous, length = RECORD.unpack_from(plan, last)
        if offset == previous == -1 or (previous >= 0 and offset == previous + length):
            RECORD.pack_into(plan, last, previous, length + size)
            return
    require(len(plan) < LIMITS["ranges.bin"], "更新范围过多。请改用完整包。", "package_limit")
    plan.extend(RECORD.pack(offset, size))


def _entry(name):
    info = zipfile.ZipInfo(name)
    info.create_system = 3
    info.external_attr = 0o100644 << 16
    info.compress_type = zipfile.ZIP_DEFLATED
    return info


def generate(base, old, target, new, manifest, output):
    header = {
        "format": FORMAT,
        "project": old["project"],
        "baseVersion": old["version"],
        "baseSha256": old["sha256"],
        "targetManifestSha256": hashlib.sha256(manifest).hexdigest(),
    }
    index = {key: start for start, _, key in _blocks(base, old)}
    plan = bytearray()
    with zipfile.ZipFile(output, "x") as archive:
        archive.writestr(_entry("update.json"), json.dumps(header, sort_keys=True, separators=(",", ":")).encode())
        archive.writestr(_entry("target.manifest.json"), manifest)
        large = new["bytes"] >= zipfile.ZIP64_LIMIT // 2
        with archive.open(_entry("literals.bin"), "w", force_zip64=large) as literals:
            for _, data, key in _blocks(target, new):
                offset = index.get(key, -1)
                if offset == -1:
                    literals.write(data)
                _append(plan, offset, len(data))
        archive.writestr(_entry("ranges.bin"), plan)


def _metadata(archive):
    members = archive.infolist()
    require({m.filename for m in members} == LIMITS.keys(), "更新包缺少指定成员或包含额外文件。")
    for member in members:
        require(
            member.orig_filename == member.filename and member.file_size <= LIMITS[member.filename],
            "更新包成员名称或长度无效。",
        )
    header = parse_object(archive.read("update.json"), "update.json")
    manifest = archive.read("target.manifest.json")
    require(
        header.get("format") == FORMAT
        and isinstance(header.get("baseVersion"), str)
        and VERSION.fullmatch(header["baseVersion"])
        and isinstance(header.get("baseSha256"), str)
        and DIGEST.fullmatch(header["baseSha256"])
        and header.get("targetManifestSha256") == hashlib.sha256(manifest).hexdigest(),
        "更新版本、基准摘要或目标清单摘要不匹配。",
    )
    new = read_manifest(manifest)
    require(header.get("project") == new["project"], "更新包与目标工程不同。", "wrong_project")
    return header, manifest, new


def _check_base(base, header):
    require(
        sha256(base) == header["baseSha256"],
        "请选择制作该更新时使用的原版 ZIP，不能使用解压后重新压缩的文件。",
        "wrong_base",
        expectedSha256=header["baseSha256"],
    )
    with opened(base, MAX_FILES) as archive:
        files = {entry.filename: entry for entry in archive.infolist()}
        require(
            "data/game.json" in files
            and files["data/game.json"].file_size <= MAX_INDEX
            and header["project"] + ".exe" in files
            and parse_object(archive.read("data/game.json"), "data/game.json").get("id") == header["project"],
            "原版与目标工程不一致。",
            "wrong_project",
        )


def _write(base, archive, new, output):
    plan = archive.read("ranges.bin")
    require(plan and len(plan) % RECORD.size == 0, "更新范围记录不完整。")
    size = base.stat().st_size
    literal_size = archive.getinfo("literals.bin").file_size
    total = used = 0
    for offset, length in RECORD.iter_unpack(plan):
        require(length > 0 and (offset == -1 or 0 <= offset <= size - length), "复制范围超出原版 ZIP。")
        total += length
        if offset == -1:
            used += length
    require(total == new["bytes"] and used == literal_size, "更新长度与目标清单或差异内容不一致。")
    digest = hashlib.sha256()
    with base.open("rb") as source, archive.open("literals.bin") as literals:
        for offset, length in RECORD.iter_unpack(plan):
            if offset != -1:
                source.seek(offset)
            stream = literals if offset == -1 else source
            while length:
                block = stream.read(min(length, MIB))
                require(block, "读取原版或更新内容时文件缩短。")
                digest.update(block)
                if output is not None:
                    output.write(block)
                length -= len(block)
        require(not literals.read(1) and digest.hexdigest() == new["sha256"], "还原内容与目标 SHA-256 不一致。")
    return {"reusedBytes": total - used, "literalBytes": used, "ranges": len(plan) // RECORD.size}


def replay(base, update, stage=None):
    """With no stage, validate the entire delta against a digest-only sink."""
    with opened(update, len(LIMITS)) as archive:
        header, manifest, new = _metadata(archive)
        _check_base(base, header)
        if stage is not None:
            needed = new["bytes"] + len(manifest)
            require(shutil.disk_usage(stage).free >= needed, "还原目录空间不足。", "disk_full", requiredBytes=needed)
            path = stage / (new["project"] + "-windows.zip")
        with path.open("xb") if stage is not None else nullcontext() as output:
            result = _write(base, archive, new, output)
        if stage is not None:
            verify(path, new)
            path.with_suffix(".manifest.json").write_bytes(manifest)
        return {
            "project": new["project"],
            "platform": new["platform"],
            "profile": new["profile"],
            "baseVersion": header["baseVersion"],
            "targetVersion": new["version"],
            "baseSha256": header["baseSha256"],
            "archiveSha256": new["sha256"],
            "archiveBytes": new["bytes"],
            "manifestSha256": header["targetManifestSha256"],
            **result,
        }
