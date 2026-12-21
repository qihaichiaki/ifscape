"""Join reviewed Markdown and starter examples to live symbols by exact name."""

from __future__ import annotations

import json
import re

from toolchain.projects.project import Problem

FENCE = re.compile(r"^```([a-z]+)[ \t]*\n(.*?)\n```[ \t]*$", re.M | re.S)
LUA = re.compile(
    r"""(?:--)?\[(?P<level>=*)\[.*?(?:\](?P=level)\]|\Z)|--[^\n]*|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'"""
    r"""|(?<![\w.:])(?:ctx|c)\.(?P<name>\w+)\s*\(|(?P<paren>[()])""",
    re.S,
)
COMMAND = re.compile(r"^\s*(?:\$\w+\s*=\s*)?(?:python\s+ifscape\.py|\.\\Ifscape\.Cli\.exe)\s+(.+)", re.I)


def lua_calls(code, file, line):
    stack = []
    last = 0
    for token in LUA.finditer(code):
        name = token["name"]
        if name or token["paren"] == "(":
            line += code.count("\n", last, token.start())
            last = token.start()
            stack.append((name, last, line))
        elif token["paren"] and stack:
            name, pos, first = stack.pop()
            if name:
                yield "lua:" + name, f"{file}:{first}", code[pos : token.end()]


def _command(text, items, at):
    command = COMMAND.match(text)
    if not command:
        return None
    words = command[1].split("|", 1)[0].split()
    if not words or words[0].startswith("-"):
        return None
    name = "cli:" + words[0]
    for sub in words[1:]:
        if sub.startswith("-") or not items.get(name, {}).get("subcommands"):
            break
        name += " " + sub
    if name not in items:
        raise Problem("guide_drift", f"Unknown command {name} in {at}.")
    options = {s for group in items[name]["options"] for s in group.split(", ")}
    for word in words:
        if re.fullmatch(r"--[a-z][\w-]*", word) and word not in options | {"--json", "--help"}:
            raise Problem("guide_drift", f"Unknown {name} option {word} in {at}.")
    return name


def _scene_ids(data):
    if not isinstance(data, dict):
        return
    if "entities" in data:
        yield "scene:scene"
    if "id" in data and any(k in data for k in ("position", "mesh", "sprite", "body3d", "body2d")):
        yield "scene:entity"
    for name in (
        "player",
        "environment",
        "camera2d",
        "camera3d",
        "ocean",
        "partition",
        "joints3d",
        "mesh",
        "light",
        "decal",
        "particles3d",
        "probe",
        "body3d",
        "sprite",
    ):
        if name in data and isinstance(data[name], (dict, list)):
            yield "scene:" + name
    for name, child in (("mesh", "materials"), ("mesh", "layers"), ("mesh", "constraints"), ("partition", "cells")):
        if isinstance(data.get(name), dict) and child in data[name]:
            yield f"scene:{name}.{child}"
    if isinstance(data.get("entities"), list):
        for entity in data["entities"]:
            yield from _scene_ids(entity)


def _link(item, bucket, at):
    rows = item.setdefault(bucket, [])
    if at not in rows:
        rows.append(at)


def _prose(items, excerpts, article, path, line, value):
    latest = None
    for i, txt in enumerate(value.splitlines()):
        text = txt.strip()
        if text.startswith("#"):
            article.setdefault("sections", []).append(text.lstrip("# "))
            continue
        if not text or text.startswith("|") or len(text) > 700:
            continue
        latest = f"{path}:{line + i}"
        excerpts[latest] = {"text": text}
        _link(article, "notes", latest)
        for name in re.findall(r"\b(?:ctx|c)\.(\w+)", text):
            if "lua:" + name in items:
                _link(items["lua:" + name], "notes", latest)
    return latest


def _example(lang, code, before=None):
    row = {"language": lang, "code": code}
    if before:
        row["before"] = before
    if lang == "powershell":
        target = re.search(r"(?:--platform|--target|-p)\s+(windows|web)\b", code)
        if target:
            row["target"] = target[1]
    return row


def markdown(items, excerpts, path, body, *, key=None):
    title = body.splitlines()[0].lstrip("# ")
    article = items[key or "doc:" + path[5:-3]] = {"title": title, "source": f"{path}:1"}
    last = 0
    for block in FENCE.finditer(body):
        before = _prose(items, excerpts, article, path, body.count("\n", 0, last) + 1, body[last : block.start()])
        last = block.end()
        line = body.count("\n", 0, block.start(2)) + 1
        lang, code = block.groups()
        at = f"{path}:{line}"
        if lang == "powershell":
            for i, text in enumerate(code.splitlines()):
                pos = f"{path}:{line + i}"
                cmd = _command(text, items, pos)
                if cmd and not text.rstrip().endswith("`"):
                    excerpts[pos] = _example(lang, text.strip(), before)
                    _link(items[cmd], "examples", pos)
                    _link(article, "examples", pos)
            continue
        if lang not in ("lua", "json", "cpp", "python"):
            continue
        excerpts[at] = _example(lang, code, before)
        _link(article, "examples", at)
        if lang == "lua":
            for name, pos, _ in lua_calls(code, path, line):
                if name not in items:
                    raise Problem("guide_drift", f"Unknown Lua call {name} in {pos}.")
                _link(items[name], "examples", at)
        if lang == "json":
            try:
                data = json.loads(code)
            except ValueError as exc:
                raise Problem("guide_drift", f"Invalid JSON example in {at}: {exc}") from exc
            player = data.get("player") if isinstance(data, dict) else None
            if isinstance(player, dict) and player.keys() & {
                "windowsRenderer", "windowsTextures", "relativeMouse", "smooth3D", "windowsMicrosoftSignedOnly"
            }:
                excerpts[at]["target"] = "windows"
            for name in _scene_ids(data):
                if name in items:
                    _link(items[name], "examples", at)
    _prose(items, excerpts, article, path, body.count("\n", 0, last) + 1, body[last:])
    article["sections"] = article.get("sections", [])[1:]


def starter(items, excerpts, path, text):
    if path.endswith(".lua"):
        if path == "templates/basic3d/assets/scripts/main.lua":
            at = f"{path}:1"
            excerpts[at] = _example("lua", text.strip())
            _link(items["lua:context"], "examples", at)
        for name, at, call in lua_calls(text, path, 1):
            if name not in items:
                raise Problem("guide_drift", f"Unknown Lua call {name} in {at}.")
            if len(call) <= 520 and at not in excerpts:
                excerpts[at] = _example("lua", call)
                _link(items[name], "examples", at)
    elif len(text.encode()) <= 1900:
        data = json.loads(text)
        at = f"{path}:1"
        excerpts[at] = _example("json", text.strip())
        if path.endswith("/game.json"):
            _link(items["scene:game"], "examples", at)
        for name in _scene_ids(data):
            if name in items:
                _link(items[name], "examples", at)
