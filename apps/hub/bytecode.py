"""Generate source-checked launch bytecode with the staged Windows interpreter."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import py_compile
import sys


def startup_library(root):
    # Select transitive standard library imports without running a game, CLI
    # command or code from the source archive. Other modules work from source.
    for module in (
        "argparse",
        "concurrent.futures",
        "ctypes",
        "dataclasses",
        "http.server",
        "logging",
        "secrets",
        "ssl",
        "subprocess",
        "urllib.request",
        "uuid",
        "zipfile",
    ):
        importlib.import_module(module)
    library = root / "Runtime/Lib"
    result = set()
    for module in tuple(sys.modules.values()):
        if file := getattr(module, "__file__", None):
            path = Path(file)
            if path.is_relative_to(library):
                result.add(path.relative_to(root).as_posix())
    return result


def compile_sources(root, sources):
    library = startup_library(root)
    generated = []
    for name in sorted(sources):
        if name not in library and not name.startswith(("Engine/toolchain/", "Engine/apps/cli/")):
            continue
        source = root / name
        if not name.endswith(".py") or not source.is_relative_to(root) or source.resolve() != source:
            raise ValueError(f"Invalid bytecode source: {name}")
        cache = Path(importlib.util.cache_from_source(str(source)))
        if cache.parent != source.parent / "__pycache__" or cache.resolve() != cache or cache.exists():
            raise ValueError(f"Unexpected bytecode target for {name}")
        py_compile.compile(
            str(source),
            cfile=str(cache),
            dfile=name,
            doraise=True,
            optimize=0,
            invalidation_mode=py_compile.PycInvalidationMode.CHECKED_HASH,
        )
        generated.append(cache.relative_to(root).as_posix())
    return generated


if __name__ == "__main__":
    root = Path.cwd()
    if (
        Path(sys.executable).resolve() != root / "Runtime/python.exe"
        or Path(sys.base_prefix).resolve() != root / "Runtime"
        or sys.implementation.cache_tag != "cpython-314"
        or not (sys.flags.isolated and sys.flags.no_site and sys.flags.dont_write_bytecode)
    ):
        raise SystemExit("Run with this installation's isolated CPython 3.14 runtime.")
    print(json.dumps(compile_sources(root, json.load(sys.stdin))))
