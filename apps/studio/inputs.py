"""Bounded data exchange for the player's InputTrack parser and the Studio controller desk."""

import json

from . import track_assets
from .document import require


def checked(session, recording):
    # Studio writes only portable control data. Do not overwrite a wrapper
    # containing private metadata (or arbitrarily strip its fields).
    wrapped = isinstance(recording, dict)
    require(
        isinstance(recording, list) or (wrapped and recording.keys() <= {"steps", "initial"}),
        "原文件包含未知数据。请用新文件保存输入轨道。",
        "unsupported_input",
    )
    steps = recording.get("steps") if wrapped else recording
    initial = recording.get("initial", []) if wrapped else []
    require(isinstance(steps, list) and steps and isinstance(initial, list), "需要有效的输入轨道。", "invalid_input")
    require(
        len(steps) + len(initial) <= 8192 and track_assets.budget(recording, kind="input") <= 30000,
        "请缩短片段。每条输入轨道最多 8192 条指令、30000 个值。",
        "input_limit",
    )
    raw = (json.dumps(recording, ensure_ascii=False, allow_nan=False, separators=(",", ":")) + "\n").encode()
    require(len(raw) <= track_assets.LIMIT, "输入轨道不得超过 512 KiB。", "input_limit")
    return raw


def read(session, args):
    require(
        args.keys() <= ({"file"} if "file" in args else {"offset"}),
        "列出轨道时只传 offset，读取一条轨道时只传 file。",
        "invalid_input",
    )
    meta, data = track_assets.read(session, args, "input")
    if "file" not in meta:
        return meta
    checked(session, data)
    return {**meta, "recording": data}


def prepare(session, args, extract=False):
    data = dict(args)
    if not extract:
        if "file" in data:
            require("recording" not in data, "请选择文件或直接传入轨道。", "invalid_input")
            data["recording"] = read(session, {"file": data.pop("file")})["recording"]
        else:
            checked(session, data.get("recording"))
    options = {k: v for k, v in data.items() if extract or k != "recording"}
    require(track_assets.budget(options, kind="input") <= 256, "取样参数过多。", "input_limit")
    return data


def draft(session, args, actor):
    return track_assets.Draft(session, args, actor, "input", "recording", checked)
