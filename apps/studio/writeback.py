"""Minimal JSON patches, stale input checks and a recoverable local save."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import stat
import tempfile
import time
import uuid

from toolchain.workspace import locations
from toolchain.build.identity import digest, fingerprint, identify
from toolchain.projects.project import Problem, parse_object, read_object


def patched(raw, original, current):
    """Preserve bytes outside changed leaves, including mixed array formatting."""
    text = raw.decode("utf-8")
    decoder = json.JSONDecoder()
    changes = []

    def skip(i):
        return re.compile(r"\s*").match(text, i).end()

    def encode(value):
        return json.dumps(value, ensure_ascii=False, allow_nan=False)

    def visit(i, a, b):
        start = skip(i)
        if (
            a == b
            or not isinstance(a, (list, dict))
            or type(a) is not type(b)
            or (isinstance(a, list) and len(a) != len(b))
        ):
            _, end = decoder.raw_decode(text, start)
            if a != b:
                changes.append((start, end, encode(b)))
            return end
        i = start + 1
        first_removed = None
        kept = False
        for n, key in enumerate(a if isinstance(a, dict) else range(len(a))):
            previous = i
            if n:
                i = skip(i) + 1
            if isinstance(a, dict):
                head = i
                _, i = decoder.raw_decode(text, skip(i))
                i = skip(i) + 1
                if key not in b:
                    # Also remove one adjacent comma. Keep all surviving
                    # entries, whitespace and number spellings byte-exact.
                    _, i = decoder.raw_decode(text, skip(i))
                    if kept:
                        changes.append((previous, i, ""))
                    elif first_removed is None:
                        first_removed = previous
                    continue
                if first_removed is not None:
                    changes.append((first_removed, head, ""))
                    first_removed = None
            i = visit(i, a[key], b[key])
            kept = True
        if isinstance(a, dict):
            if first_removed is not None:
                changes.append((first_removed, i, ""))
            extra = [k for k in b if k not in a]
            if extra:
                first = text[start + 1:skip(start + 1)]
                sep = first if "\n" in first else " "
                value = ("," + sep).join(encode(k) + ": " + encode(b[k]) for k in extra)
                changes.append((i, i, ("," + sep if kept else "") + value))
        return skip(i) + 1

    visit(0, original, current)
    for start, end, value in reversed(changes):
        text = text[:start] + value + text[end:]
    result = text.encode("utf-8")
    if parse_object(result, "edited JSON") != current:
        raise Problem("patch_error", "写回与预览内容不一致。")
    return result


def verify_file(file, expected, root):
    if (not file.is_file() or file.resolve() != file or not file.is_relative_to(root) or
            locations.linked(file) or file.stat().st_nlink != 1 or file.read_bytes() != expected):
        raise Problem("source_conflict", "工程文件已在外部修改。请保留草稿并在新会话中核对。", file=file.name)
    if not (file.stat().st_mode & stat.S_IWRITE):
        raise Problem("read_only", "源文件只读，请保留草稿并检查权限。", file=file.name)


def substitute(file, expected, payload, root):
    # Staging beside the destination keeps the final rename on one volume.
    verify_file(file, expected, root)
    with tempfile.NamedTemporaryFile(dir=file.parent, prefix=".ifscape-", delete=False) as stream:
        pending = Path(stream.name)
    try:
        with pending.open("wb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        pending.chmod(stat.S_IMODE(file.stat().st_mode))
        verify_file(file, expected, root)
        pending.replace(file)
    finally:
        pending.unlink(missing_ok=True)


def check_version(project, stamp):
    if fingerprint(identify(project)) != stamp:
        raise Problem("source_conflict", "工程、脚本或引擎已在外部修改，请在新会话中核对。")


def commit(doc, stamp, after, actor, studio_folder):
    project = doc.project
    affected = [k for k in after if after[k] != doc.raw[k]]
    if not affected:
        raise Problem("no_changes", "当前没有可写回的修改。")
    folder = studio_folder / "history" / project.copy_id
    key = str(time.time_ns()) + "-" + uuid.uuid4().hex[:8]
    receipt = {"v": 1, "id": key, "actor": actor, "before": stamp, "changes": doc.diff(),
               "files": {k: {"before": digest(doc.raw[k]), "after": digest(after[k])} for k in affected}}
    with locations.lock(folder / "write.lock"):
        for k in affected:
            verify_file(doc.files[k], doc.raw[k], project.path)
        check_version(project, stamp)
        # Keep pristine originals and scope outside the project before any replacement.
        archive = folder / key
        for k in affected:
            locations.install_bytes(archive / k, doc.raw[k])
        locations.atomic_json(archive / "scope.json", receipt)
        done = []
        try:
            identity = identify(project)
            if fingerprint(identity) != stamp:
                raise Problem("source_conflict", "工程已在外部修改。")
            for k in affected:
                substitute(doc.files[k], doc.raw[k], after[k], project.path)
                done.append(k)
                identity["resources"][k] = digest(after[k])
            receipt["after"] = fingerprint(identity)
            check_version(project, receipt["after"])
            locations.atomic_json(archive / "saved.json", receipt)
        except Exception as error:
            failed = []
            for k in reversed(done):
                try:
                    substitute(doc.files[k], after[k], doc.raw[k], project.path)
                except (OSError, Problem):
                    failed.append(k)
            if failed:
                raise Problem("rollback_conflict", "写入时源文件再次变化，已停止回滚。请核对备份。",
                              files=failed, backup=str(archive)) from error
            raise
    return identity, receipt


def recent(project, stamp, studio_folder):
    folder = studio_folder / "history" / project.copy_id
    if folder.is_dir():
        for path in sorted(folder.glob("*/saved.json"), reverse=True):
            try:
                receipt = read_object(path)
                if receipt.get("after") == stamp:
                    return receipt
            except Problem:
                continue
    return {}
