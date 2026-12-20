"""Compare explicitly selected gameplay fields before switching a native preview."""

from __future__ import annotations

import json

from toolchain.inspection.replay import lookup, pointer
from toolchain.projects.project import Problem
from .document import require

_MISSING = object()


def _valid(path):
    try:
        return pointer(path) and len(path.encode("utf-8")) <= 1024
    except UnicodeError:
        return False


def selection(args, target):
    if "preserve" not in args:
        return ()
    require(
        target == "windows" and args.get("replay") is True,
        "核对玩法状态需要在 Windows 工作台开启 replay。",
        "invalid_preserve",
    )
    paths = args["preserve"]
    require(
        isinstance(paths, list) and 1 <= len(paths) <= 32 and all(map(_valid, paths)) and len(set(paths)) == len(paths),
        "preserve 需要 1 到 32 个不重复的 JSON Pointer，每项不超过 1024 字节。",
        "invalid_preserve",
    )
    return tuple(dict.fromkeys(("/playtest/ticks", "/scene", "/frame", *paths)))


def _value(tree, path):
    try:
        return lookup(tree, path)
    except Problem as exc:
        if exc.code != "missing_field":
            raise
        return _MISSING


def _small(value):
    # Report one leaf only. Don't send an entire inventory, entity or save.
    if value is _MISSING:
        return {"missing": True}
    if isinstance(value, dict):
        return {"keys": len(value)}
    if isinstance(value, list):
        return {"items": len(value)}
    if isinstance(value, str) and len(value) > 96:
        return {"preview": value[:96], "length": len(value)}
    return value


def _difference(path, a, b):
    if a is not _MISSING and type(a) is type(b):
        if isinstance(a, dict):
            for key in a:
                child = key.replace("~", "~0").replace("/", "~1")
                change = _difference(f"{path}/{child}", a[key], b.get(key, _MISSING))
                if change:
                    return change
            for key in b:
                if key not in a:
                    child = key.replace("~", "~0").replace("/", "~1")
                    return _difference(f"{path}/{child}", _MISSING, b[key])
            return None
        if isinstance(a, list):
            for i in range(max(len(a), len(b))):
                change = _difference(f"{path}/{i}", a[i] if i < len(a) else _MISSING, b[i] if i < len(b) else _MISSING)
                if change:
                    return change
            return None
        if a == b:
            return None
    return {"path": path[:2048], "before": _small(a), "after": _small(b), "keptPrevious": True}


def compare(paths, before, after):
    for path in paths:
        change = _difference(path, _value(before, path), _value(after, path))
        if change:
            return change


def mismatch(change):
    def show(key):
        if change[key] == {"missing": True}:
            return "（缺失）"
        return json.dumps(change[key], ensure_ascii=False, separators=(",", ":"))

    message = f"已保留原玩家。重播未通过状态核对，{show('path')} 原值为 {show('before')}，候选值为 {show('after')}。"
    return Problem("state_mismatch", message, **change)
