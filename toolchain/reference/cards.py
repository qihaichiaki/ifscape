"""Bounded, target-aware responses. Never return a sliced program as an example."""

from __future__ import annotations

import re

from toolchain.projects.project import Problem
from .catalog import encode

WINDOWS = {"--profile", "--timeline", "--budget-ms", "--renderer", "--history", "--mix-audio", "--record"}
PREFERRED = {
    "scene:mesh.materials": "docs/materials.md",
    "scene:game": "templates/basic3d/game.json",
    "scene:player": "templates/basic3d/game.json",
    "scene:scene": "templates/basic3d/scenes/main.json",
    "scene:mesh": "templates/basic3d/scenes/main.json",
    "scene:entity": "templates/basic3d/scenes/main.json",
    "scene:body3d": "docs/dynamics3d.md",
    "scene:camera3d": "templates/basic3d/scenes/main.json",
    "scene:environment": "templates/basic3d/scenes/main.json",
    "lua:character3D": "docs/character3d.md",
    "lua:animationGraph3D": "docs/animation_graph3d.md",
    "lua:context": "templates/basic3d/assets/scripts/main.lua",
    "cli:build": "docs/build.md",
    "cli:run": "docs/build.md",
    "cli:test": "docs/build.md",
    "cli:package": "docs/build.md",
    "cli:validate": "docs/build.md",
    "cli:inspect": "docs/asset-audit.md",
}


def _examples(data, key, target):
    item = data["items"][key]
    options = item.get("options", {})
    fallback = next((v.get("default") for k, v in options.items() if k.startswith(("--platform", "--target"))), None)
    rows = []
    for at in item.get("examples", []):
        ex = data["excerpts"][at]
        if ex.get("target", fallback) not in (target, None):
            continue
        if target == "web" and ex["language"] == "powershell" and WINDOWS.intersection(ex["code"].split()):
            continue
        rows.append(at)
    preferred = PREFERRED.get(key)
    if preferred:
        rows.sort(key=lambda at: not at.startswith(preferred + ":"))
    return rows


def _clip(text, limit):
    if len(text.encode()) <= limit:
        return text
    return text.encode()[: limit - 3].decode("utf-8", "ignore").rstrip() + "…"


def preview(data, key, target):
    item = data["items"][key]
    examples = _examples(data, key, target)
    row = {"id": key, "source": item["source"], "title": _clip(item["title"], 140), "examples": len(examples)}
    if "requirements" in item:
        row["requirements"] = item["requirements"]
    if "signature" in item:
        row["signature"] = item["signature"]
        if item.get("optional"):
            row["optional"] = item["optional"]
    if examples:
        row["first"] = examples[0]
    return row


def _notes(data, key, at):
    row, excerpts = data["items"][key], data["excerpts"]
    if at:
        if before := excerpts[at].get("before"):
            yield before
    yield from row.get("notes", [])
    if not at or not at.startswith("docs/") or key.startswith("doc:"):
        return
    path, line = at.rsplit(":", 1)
    article = data["items"]["doc:" + path[5:-3]]
    names = set(row.get("fields", []))
    for group in row.get("options", {}):
        names.update(group.split(", "))
    names.add(key.split(":", 1)[1].split(".")[-1])

    # Prefer nearby paragraphs explicitly discussing one of this card's keys.
    def score(pos):
        paragraph = excerpts[pos]["text"]
        words = set(re.findall(r"`([^`]+)`", paragraph))
        return (
            not bool(words & names),
            int(pos.rsplit(":", 1)[1]) < int(line),
            abs(int(pos.rsplit(":", 1)[1]) - int(line)),
        )

    for pos in sorted(article.get("notes", []), key=score):
        if excerpts[at].get("target") == "web" and "Web" not in excerpts[pos]["text"]:
            continue
        yield pos


def detail(data, key, target, number, workshop):
    item = data["items"][key]
    result = {"id": key, **{k: v for k, v in item.items() if k not in ("examples", "notes")}}
    examples = _examples(data, key, target)
    if number is not None and number > len(examples):
        raise Problem("guide_example", "Choose an available example on this card.", count=len(examples))
    result["examples"] = len(examples)
    if "options" in item:
        unsupported = WINDOWS if target == "web" else set()
        if key == "cli:studio open":
            unsupported = unsupported | ({"--hidden"} if target == "web" else {"--proposal"})
        if unsupported.intersection(item["options"]):
            result["unsupportedOptions"] = sorted(unsupported.intersection(item["options"]))
    if key == "scene:player" and target == "web":
        result["ignoredFields"] = [
            "windowsRenderer", "windowsTextures", "relativeMouse", "smooth3D", "windowsMicrosoftSignedOnly"
        ]
    at = None
    if examples:
        selected = number or 1
        at = examples[selected - 1]
        ex = data["excerpts"][at]
        code = ex["code"]
        if workshop and ex["language"] == "powershell":
            code = code.replace("python ifscape.py ", ".\\Ifscape.Cli.exe ")
        elif ex["language"] == "powershell":
            code = code.replace(".\\Ifscape.Cli.exe ", "python ifscape.py ")
        result["example"] = {"n": selected, "at": at, "language": ex["language"], "code": code}
        if len(examples) > 1:
            result["otherExamples"] = [{"n": i, "at": v} for i, v in enumerate(examples, 1) if v != at][:5]
    if key.startswith("scene:"):
        result["scope"] = "validator fields"
    elif key.startswith("lua:") and "signature" not in result and not examples:
        result["scope"] = "binding location only"
    notes = []
    for pos in dict.fromkeys(_notes(data, key, at)):
        paragraph = data["excerpts"][pos]["text"]
        notes.append({"at": pos, "text": _clip(paragraph, 620)})
        if len(notes) == 3 or len(encode(notes)) > 1200:
            break
    if notes:
        result["notes"] = notes
    if len(encode(result)) > 6144:
        result.pop("otherExamples", None)
        result.pop("notes", None)
        if len(encode(result)) > 6144 and "example" in result:
            result["example"].pop("code")
            result["example"]["seeSource"] = True
        if len(encode(result)) > 6144:
            result = {"id": key, "title": _clip(item["title"], 140), "source": item["source"], "seeSource": True}
    return result
