"""Minimal JSON patches, stale input checks and a recoverable local save."""
from __future__ import annotations

from array import array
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


def insertions(original, current):
    """Added IDs before each surviving row and at the end, in document order."""
    before, group = {}, []
    for key in current:
        if key in original:
            before[key] = group
            group = []
        else:
            group.append(key)
    if list(before) != [k for k in original if k in current]:
        raise Problem("patch_error", "已有对象的顺序已变化。")
    return before, group


class RowOffsets:
    """Character offsets in one immutable JSON source. Never follow a saved revision."""

    def __init__(self, raw):
        self.raw = raw
        self.ends = None


def patched(raw, original, current, *, offsets=None):
    """Preserve bytes outside changed leaves, including mixed array formatting."""
    text = raw.decode("utf-8")
    decoder = json.JSONDecoder()
    changes = []
    indexed = offsets is not None and offsets.raw is raw
    ends = offsets.ends if indexed else None
    record = array("Q") if indexed and ends is None else None

    def skip(i):
        return re.compile(r"\s*").match(text, i).end()

    def encode(value):
        return json.dumps(value, ensure_ascii=False, allow_nan=False)

    def visit(i, a, b, *, root=False, rows=False):
        start = skip(i)
        if rows:
            # Continuous inspector edits keep the authored order. Jump to the
            # few touched rows in the original text, then check the entire
            # output below. Structural edits use the regular insertion path.
            if ends and len(ends) == len(a) == len(b) and all(x is y or x["id"] == y["id"] for x, y in zip(a, b)):
                for n, (left, right) in enumerate(zip(a, b)):
                    if left is not right and left != right:
                        visit(skip(ends[n - 1]) + 1 if n else start + 1, left, right)
                return skip(ends[-1]) + 1
            # Match scene rows by stable ID. A removal must never reformat
            # every later entity or copy its fields into its neighbour.
            a = {obj["id"]: obj for obj in a}
            b = {obj["id"]: obj for obj in b}
            before, tail = insertions(a, b)
        if (
            (a == b and not (rows and record is not None))
            or not isinstance(a, (list, dict))
            or type(a) is not type(b)
            or (isinstance(a, list) and len(a) != len(b))
        ):
            _, end = decoder.raw_decode(text, start)
            if a != b:
                changes.append((start, end, encode(b)))
            return end
        i = start + 1
        first = text[i : skip(i)]
        sep = first if "\n" in first else " "
        first_removed = None
        kept = False
        for n, key in enumerate(a if isinstance(a, dict) else range(len(a))):
            previous = i
            if n:
                i = skip(i) + 1
            if isinstance(a, dict):
                head = i
                if not rows:
                    _, i = decoder.raw_decode(text, skip(i))
                    i = skip(i) + 1
                if key not in b:
                    # Also remove one adjacent comma. Keep all surviving
                    # entries, whitespace and number spellings byte-exact.
                    _, i = decoder.raw_decode(text, skip(i))
                    if rows and record is not None:
                        record.append(i)
                    if kept:
                        changes.append((previous, i, ""))
                    elif first_removed is None:
                        first_removed = previous
                    continue
                if first_removed is not None:
                    changes.append((first_removed, head, ""))
                    first_removed = None
                if rows and before[key]:
                    value = "".join(encode(b[new]) + "," + sep for new in before[key])
                    changes.append((skip(i), skip(i), value))
            i = visit(
                i,
                a[key],
                b[key],
                rows=root
                and key == "entities"
                and isinstance(a[key], list)
                and isinstance(b[key], list)
                and all(isinstance(e, dict) and isinstance(e.get("id"), str) for e in a[key] + b[key]),
            )
            if rows and record is not None:
                record.append(i)
            kept = True
        if isinstance(a, dict):
            if first_removed is not None:
                changes.append((first_removed, i, ""))
            extra = tail if rows else [k for k in b if k not in a]
            if extra:
                prefix, suffix = ("," + sep if kept else ""), ""
                if rows and not kept and "\n" in text:
                    newline = "\r\n" if "\r\n" in text else "\n"
                    indent = re.compile(r"[ \t]*").match(text, text.rfind("\n", 0, start) + 1).group()
                    sep = prefix = newline + indent + "  "
                    if "\n" not in text[i : skip(i)]:
                        suffix = newline + indent
                value = ("," + sep).join(encode(b[k]) if rows else encode(k) + ": " + encode(b[k]) for k in extra)
                changes.append((i, i, prefix + value + suffix))
        return skip(i) + 1

    visit(0, original, current, root=True)
    cursor = 0
    chunks = []
    for start, end, value in changes:
        chunks.extend((text[cursor:start], value))
        cursor = end
    chunks.append(text[cursor:])
    result = "".join(chunks).encode("utf-8")
    if parse_object(result, "edited JSON") != current:
        raise Problem("patch_error", "写回与预览内容不一致。")
    if record and len(record) == len(original["entities"]):
        offsets.ends = record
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
