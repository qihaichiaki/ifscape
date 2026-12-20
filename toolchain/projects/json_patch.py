"""Preserve untouched UTF-8 source when patching parsed project JSON."""

from __future__ import annotations

from array import array
import json
import re

from toolchain.projects.project import Problem, parse_object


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
