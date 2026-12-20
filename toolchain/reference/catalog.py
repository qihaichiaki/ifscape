"""One deterministic input set in the checkout and in an extracted workshop."""

from __future__ import annotations

from collections import Counter
from hashlib import sha256
import json
import re

from toolchain.projects.project import (
    BUNDLED_EXAMPLES,
    ROOT,
    TEMPLATE_REQUIREMENTS,
    TEMPLATE_STEMS,
    VERSION,
    Problem,
    read_object,
)
from toolchain.workspace.locations import linked

INDEX = "toolchain/reference/guide.json"
FORMAT = "ifscape.guide/1"


def _safe(path):
    if any(linked(p) for p in reversed((ROOT / path).parents) if p != ROOT and p.is_relative_to(ROOT)):
        raise Problem("guide_drift", f"Linked input directory for {path}.")
    file = ROOT / path
    if linked(file) or (file.is_file() and file.stat().st_nlink != 1):
        raise Problem("guide_drift", f"Linked guide input: {path}.")
    return file


def _paths(folder, pattern):
    base = _safe(folder)
    if base.is_dir():
        for file in sorted(base.glob(pattern)):
            yield file.relative_to(ROOT).as_posix()


def encode(doc):
    return (json.dumps(doc, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(",", ":")) + "\n").encode()


def build(parser_factory):
    from .examples import markdown, starter
    from .scene import fields
    from .symbols import commands, lua

    inputs = {}

    def read(path):
        try:
            value = _safe(path).read_text(encoding="utf-8-sig")
        except OSError as exc:
            raise Problem("guide_drift", f"Missing or unreadable guide input: {path}.") from exc
        inputs[path] = sha256(value.encode()).hexdigest()
        return value

    for folder in ("apps/cli", "toolchain/reference"):
        for path in _paths(folder, "*.py"):
            read(path)
    items = dict(commands(parser_factory()))
    items.update(lua(read))
    items.update(fields(read))
    excerpts = {}
    for path in _paths("docs", "*.md"):
        if re.fullmatch(r"docs/[a-z][a-z0-9_-]*\.md", path):
            markdown(items, excerpts, path, read(path))
    for family, names in (("templates", TEMPLATE_STEMS), ("examples", BUNDLED_EXAMPLES)):
        for name in names:
            base = f"{family}/{name}"
            readme = base + "/README.md"
            if family == "templates" and _safe(readme).is_file():
                key = "doc:template/" + name
                markdown(items, excerpts, readme, read(readme), key=key)
                if requirements := TEMPLATE_REQUIREMENTS.get(name):
                    items[key]["requirements"] = requirements
            for path in (
                base + "/game.json",
                *_paths(base + "/scenes", "*.json"),
                *_paths(base + "/assets/scripts", "*.lua"),
            ):
                starter(items, excerpts, path, read(path))
    # Template examples also appear on Lua and scene cards. Avoid suggesting
    # an incompatible project to someone targeting a different platform.
    for at, excerpt in excerpts.items():
        if at.startswith("templates/") and "code" in excerpt:
            requirements = TEMPLATE_REQUIREMENTS.get(at.split("/", 2)[1], {})
            if "platform" in requirements:
                excerpt["target"] = requirements["platform"]
    if not any(k.startswith("doc:") for k in items) or not excerpts:
        raise Problem("guide_drift", "Offline reference needs engine docs and starter examples.")
    return {"format": FORMAT, "version": VERSION, "inputs": inputs, "items": items, "excerpts": excerpts}


def bundle(parser_factory):
    """Called only by the packager's isolated, staged Python runtime."""
    if not _safe("Studio.json").is_file():
        raise Problem("guide_drift", "Generate the guide only in a newly extracted workbench.")
    payload = encode(build(parser_factory))
    with _safe(INDEX).open("xb") as output:
        output.write(payload)


def load(parser_factory, *, check=False):
    kit = ROOT.parent
    installed = ROOT.name == "Engine" and (kit / "Ifscape.Cli.exe").is_file()
    if not installed:
        return build(parser_factory), None
    try:
        package = read_object(kit / "package.json")
        raw = _safe(INDEX).read_bytes()
        if package["version"] != VERSION or sha256(raw).hexdigest() != package["sha256"]["Engine/" + INDEX]:
            raise ValueError("version or file checksum mismatch")
        data = json.loads(raw)
        if (
            data["format"] != FORMAT
            or data["version"] != VERSION
            or not isinstance(package.get("luaPlayers"), list)
            or any(p not in ("windows", "web") for p in package["luaPlayers"])
        ):
            raise ValueError("unsupported index version")
    except (KeyError, TypeError, OSError, Problem, ValueError) as exc:
        raise Problem("guide_drift", f"离线参考与工作包不匹配，请在新目录解压完整工作包。{exc}", file=INDEX) from exc
    if check:
        current = build(parser_factory)
        if current != data:
            files = sorted(
                k
                for k in current["inputs"].keys() | data["inputs"]
                if current["inputs"].get(k) != data["inputs"].get(k)
            )
            symbols = sorted(
                k for k in current["items"].keys() | data["items"] if current["items"].get(k) != data["items"].get(k)
            )
            raise Problem(
                "guide_drift",
                "工作包与离线参考不一致。请还原完整工作包或重新构建。",
                files=files[:8],
                symbols=symbols[:8],
            )
    return data, package


def summary(data):
    items = data["items"]
    return {
        "format": FORMAT,
        "fingerprint": sha256(encode(data)).hexdigest(),
        "sources": len(data["inputs"]),
        "counts": dict(Counter(k.split(":", 1)[0] for k in items)),
        "examples": sum("code" in x for x in data["excerpts"].values()),
        "luaWithExample": sum(bool(item.get("examples")) for k, item in items.items() if k.startswith("lua:")),
    }
