"""Discover command declarations and the actual Lua binding surface.

Only the straight-through C++ call shape below is turned into parameter
names. Overloads, grouped dispatch and local transformations keep their
binding location and independent usage examples.
"""

from __future__ import annotations

import argparse
from pathlib import Path
import re

from toolchain.projects.project import ROOT, Problem


def commands():
    from apps.cli.app import parser

    def visit(node, path, description=""):
        branches = next((a for a in node._actions if isinstance(a, argparse._SubParsersAction)), None)
        if path:
            formatter = argparse.HelpFormatter(node.prog, width=16384)
            formatter.add_usage(node.usage, node._actions, node._mutually_exclusive_groups, prefix="")
            options = {}
            for a in node._actions:
                if a is branches or a.dest in ("help", "json") or a.help == argparse.SUPPRESS:
                    continue
                key = ", ".join(a.option_strings) or a.metavar or a.dest
                item = options[key] = {}
                if a.help:
                    item["help"] = a.help
                if a.choices:
                    item["values"] = list(a.choices)
                if a.default not in (None, argparse.SUPPRESS) and isinstance(a.default, (str, bool, float, int)):
                    if isinstance(a.default, str) and Path(a.default).is_absolute():
                        if Path(a.default).is_relative_to(ROOT):
                            item["engineRelativeDefault"] = Path(a.default).relative_to(ROOT).as_posix()
                    else:
                        item["default"] = a.default
            name = " ".join(path)
            yield (
                "cli:" + name,
                {
                    "source": f"ifscape {name} --help",
                    "title": description or node.description or name,
                    "usage": formatter.format_help().strip(),
                    "options": options,
                    **({"subcommands": list(branches.choices)} if branches else {}),
                },
            )
        if branches:
            descriptions = {a.dest: a.help for a in branches._choices_actions}
            for name, sub in branches.choices.items():
                yield from visit(sub, [*path, name], descriptions.get(name))

    yield from visit(parser(), [])


SCRIPT = "engine/src/scripting/script.cpp"
DIRECT = re.compile(r"\s*\)\s*return\s+result\(\s*(script[23]d::|animations\.)(\w+)\((.*?)\)\s*\)\s*;", re.S)
# Exactly one Lua position per C++ formal argument, no implicit defaults.
ARG = re.compile(
    r"\s*(?:str|json|num|scalar|optionalData|xyz\(json)\((\d+)\)(?:,false\))?"
    r'|\s*resource\((\d+),\s*"assets/",\s*\{"\.json"\}\)'
)


def _arguments(name, dispatch, headers):
    direct = DIRECT.match(dispatch)
    if not direct:
        return {}
    prefix, function, args = direct.groups()
    header = "script2d" if prefix == "script2d::" else "script3d"
    file, text = headers[header]
    found = list(re.finditer(rf"\bJson\s+{function}\(([^()]*)\);", text))
    if len(found) != 1:
        return {}
    declaration = found[0]
    params = [s.strip() for s in declaration[1].split(",")]
    if args.lstrip().startswith("c,"):
        if not params[0].startswith(("const Context&", "Context&")):
            return {}
        args, params = args.split(",", 1)[1], params[1:]
    names, optional = [], []
    for index, parameter in enumerate(params, 1):
        arg = ARG.match(args)
        var = re.search(r"\s(\w+)$", parameter)
        if not arg or not var or int(arg[1] or arg[2]) != index:
            return {}
        names.append(var[1])
        if "optionalData" in arg[0]:
            optional.append(var[1])
        elif optional:
            return {}
        args = args[arg.end() :].strip()
        if index < len(params):
            if not args.startswith(","):
                return {}
            args = args[1:]
    if args:
        return {}
    return {
        "signature": f"c.{name}({', '.join(names)})",
        "declaration": f"{file}:{text.count(chr(10), 0, declaration.start()) + 1}",
        **({"optional": optional} if optional else {}),
    }


def lua(read):
    source = read(SCRIPT)
    headers = {}
    for name in ("script2d", "script3d"):
        path = f"engine/src/scripting/{name}.hpp"
        headers[name] = path, read(path)
    try:
        api = source.index("int api()")
        start = source.index("void context()", api)
        end = source.index("lua_pushstring(L, name)", start)
        invoke = source.index("int invoke()", end)
    except ValueError as exc:
        raise Problem("guide_drift", f"Cannot locate the Lua dispatch or registry in {SCRIPT}.") from exc
    names = re.findall(r'"(\w+)"', source[start:end])
    dispatch = {}
    for match in re.compile(r'\bop\s*==\s*"(\w+)"').finditer(source, api, start):
        dispatch.setdefault(match[1], match)
    if not names or set(names) != dispatch.keys() or len(names) != len(set(names)):
        raise Problem(
            "guide_drift",
            f"Lua registry and dispatch differ in {SCRIPT}.",
            unregistered=sorted(dispatch.keys() - set(names)),
            unhandled=sorted(set(names) - dispatch.keys()),
        )
    for name in names:
        match = dispatch[name]
        yield (
            "lua:" + name,
            {
                "source": f"{SCRIPT}:{source.count(chr(10), 0, match.start()) + 1}",
                "title": "c." + name,
                **_arguments(name, source[match.end() : start], headers),
            },
        )
    hooks = re.search(r'check\(\s*(name\s*==\s*"\w+"(?:\s*\|\|\s*name\s*==\s*"\w+")*)\s*,\s*"unknown Lua hook', source)
    fields = re.findall(r'lua_setfield\(\s*L,\s*-2,\s*"([a-z]\w+)"\)', source[end:invoke])
    required = re.findall(r'check\(\s*hooks\.contains\("(\w+)"\)', source)
    if not hooks or not fields or not required:
        raise Problem("guide_drift", f"Cannot discover Lua callbacks and fields in {SCRIPT}.")
    yield (
        "lua:context",
        {
            "source": f"{SCRIPT}:{source.count(chr(10), 0, start) + 1}",
            "title": "Lua 上下文与回调",
            "fields": fields,
            "hooks": re.findall(r'"(\w+)"', hooks[1]),
            "requiredHooks": required,
            "callbacks": f"{SCRIPT}:{source.count(chr(10), 0, hooks.start()) + 1}",
        },
    )
