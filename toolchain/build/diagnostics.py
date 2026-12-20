"""Compact locations from compiler output. These strings never authorize file access or retries."""

from __future__ import annotations

from pathlib import Path
import re

from toolchain.projects.project import ROOT

_LIMIT = 6
_MAX_LOG = 2 * 1024 * 1024
_POSITION = r"(?P<file>.+?)\((?P<line>[1-9]\d{0,8})(?:,(?P<column>[1-9]\d{0,8}))?\)"
_SEVERITY = r"(?:(?:fatal )?error|(?:致命)?错误)"
_MSVC = re.compile(_POSITION + r"\s*:\s*" + _SEVERITY + r" (?P<code>[A-Z]+\d{3,5}):\s*(?P<message>.+)")
_DXC = re.compile(r"(?P<file>.+?):(?P<line>[1-9]\d{0,8}):(?P<column>[1-9]\d{0,8}): (?:fatal )?error:\s*(?P<message>.+)")
_LINK = re.compile(r"(?P<object>.+?):\s*" + _SEVERITY + r" (?P<code>LNK\d{4}):\s*(?P<message>.+)")


def _location(source, project):
    # A source can include #line. Never stat a path from compiler text or
    # assume a relative source belongs to the game.
    path = Path(source.replace("\\", "/"))
    if path.is_absolute() and ".." not in path.parts:
        for scope, root in (("project", project.path), ("engine", ROOT)):
            if path.is_relative_to(root):
                return dict(file=path.relative_to(root).as_posix(), scope=scope)
    return dict(file=source, scope="reported")


def _entry(line, project):
    item = _MSVC.fullmatch(line) or _DXC.fullmatch(line) or _LINK.fullmatch(line)
    if not item:
        return None
    fields = item.groupdict()
    text = fields["message"].strip()
    result = {"message": text[:320] + ("…" if len(text) > 320 else "")}
    if fields.get("code"):
        result["code"] = fields["code"]
    if "object" in fields:
        result.update(stage="link", object=fields["object"].strip())
    else:
        result.update(stage="compile", line=int(fields["line"]), **_location(fields["file"], project))
        if fields["column"]:
            result["column"] = int(fields["column"])
    return result


def summarize(project, error, log=None):
    """Prefer the first actual failure, which can be missing from a long log's tail."""
    if (
        not isinstance(error.cmd, list)
        or len(error.cmd) < 3
        or error.cmd[1] != "-C"
        or not isinstance(error.cmd[0], (str, Path))
        or Path(error.cmd[0]).stem.lower() != "ninja"
    ):
        return str(error), {}
    raw = error.output
    if not raw and log is not None:
        log.seek(0)
        raw = log.read(_MAX_LOG + 1)
    if not isinstance(raw, bytes):
        return str(error), {}
    found = []
    for line in raw[:_MAX_LOG].decode("utf-8", "replace").splitlines():
        if len(line) > 4096 or ("error" not in line and "错误" not in line):
            continue
        entry = _entry(line.strip(), project)
        if entry and entry not in found:
            found.append(entry)
            if len(found) > _LIMIT:
                break
    if not found:
        return str(error), {}
    first = found[0]
    if first["stage"] == "link":
        where = first["object"]
    else:
        column = f",{first['column']}" if "column" in first else ""
        where = f"{first['file']}({first['line']}{column})"
    message = " ".join(filter(None, (where, first.get("code"), first["message"])))
    return message, {"diagnostics": found[:_LIMIT], "moreDiagnostics": len(found) > _LIMIT or len(raw) > _MAX_LOG}
