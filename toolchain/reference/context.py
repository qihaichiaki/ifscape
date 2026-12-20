"""Optional project context for a guide lookup. Never execute a game or its scripts."""

from __future__ import annotations

import os
from pathlib import Path
import re
import sys

from toolchain.projects.project import ROOT, Project, Problem
from toolchain.workspace.workspace import policy, redirected
from .catalog import encode


def _calls(project, rules, name):
    """Bounded lexical hints, not a call graph. Return locations, never user code."""
    from .examples import LUA

    hits = []
    result = {"files": 0, "limited": False, "at": hits}

    def skipped():
        result["limited"] = True

    budget = 512 * 1024
    root = project.path / "assets/scripts"
    for count, (_, file, info) in enumerate(rules.project_files(root, blocked=skipped)):
        if count >= 64 or budget <= 0:
            skipped()
            break
        if file.suffix.lower() != ".lua":
            continue
        local = file.relative_to(project.path).as_posix()
        if info.st_size > budget or len(local.encode()) > 180:
            skipped()
            continue
        try:
            with rules.guard_project(file).open("rb") as stream:
                opened = os.fstat(stream.fileno())
                if redirected(opened) or not os.path.samestat(opened, info):
                    skipped()
                    continue
                raw = stream.read(budget + 1)
            budget -= len(raw)
            if len(raw) != info.st_size:
                skipped()
                continue
            code = raw.decode("utf-8-sig")
        except (OSError, UnicodeError, Problem):
            skipped()
            continue
        result["files"] += 1
        line, last = 1, 0
        for token in LUA.finditer(code):
            if token["name"] == name:
                line += code.count("\n", last, token.start())
                last = token.start()
                at = f"{local}:{line}"
                if at not in hits:
                    if len(hits) >= 4 or len(encode([*hits, at])) > 540:
                        skipped()
                        return result
                    hits.append(at)
    return result


def _argv(example, project, workshop, parse_argv):
    """Bind one path token in a simple invocation. No shell or script expansion."""
    prefix = ".\\Ifscape.Cli.exe " if workshop else "python ifscape.py "
    code = example.get("code", "")
    if not code.startswith(prefix):
        return
    words = code[len(prefix) :].split()
    markers = {"$p", "$project", "../MyGame", "..\\MyGame", ".\\MyGame"}
    indices = [i for i, word in enumerate(words) if word in markers]
    if len(indices) != 1 or any(w not in markers and not re.fullmatch(r"[-a-zA-Z0-9.]+", w) for w in words):
        return
    words[indices[0]] = str(project.path)
    try:
        parsed = parse_argv(words)
    except (Problem, ValueError):
        return
    if str(project.path) not in (getattr(parsed, "project", None), getattr(parsed, "directory", None)):
        return
    command = [str(ROOT.parent / "Ifscape.Cli.exe")] if workshop else [sys.executable, str(ROOT / "ifscape.py")]
    if len(encode(command + words)) <= 720:
        example["argv"] = command + words


def describe(path, target, players, item, workshop, parse_argv):
    rules = policy()
    project = Project.load(str(Path(path).absolute()), rules=rules)
    game = project.game

    def skipped():
        raise Problem("protected_path", "无法核对工程源码目录，检查是否含链接或受保护路径。")

    native = any(
        name.lower().endswith(".cpp") for name, _, _ in rules.project_files(project.path / "src", blocked=skipped)
    )
    lua = isinstance(game.get("script"), str)
    route = "prebuiltLua" if lua and not native and target in players else "compiler"
    if not lua and not native:
        route = "missingEntry"
    output = {"id": project.id, "lua": lua, "cpp": native, "route": route}
    for key in ("script", "scene"):
        value = game.get(key)
        if isinstance(value, str) and len(encode(value)) <= 256:
            output[key] = value
    if item and item["id"].startswith("lua:") and item["id"] != "lua:context" and lua:
        output["directCalls"] = _calls(project, rules, item["id"][4:])
    if item and item["id"] in {"cli:build", "cli:validate", "cli:test", "cli:benchmark", "cli:studio open"}:
        _argv(item.get("example", {}), project, workshop, parse_argv)
    return output
