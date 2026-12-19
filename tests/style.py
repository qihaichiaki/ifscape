"""Check changed first-party source with Git, Ruff and clang-format. Read-only by default."""

import argparse
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tests.support.git import GIT, changes, git, revision
from toolchain.build.toolchain import vs_root
from toolchain.paths import ROOT, TOOLS

SOURCE = {"apps", "engine", "examples", "scripts", "templates", "tests", "toolchain"}
EXCLUDE = {".local", "third_party", "userdata", "feedback", "__pycache__", "games", "dist", ".."}
CPP = {".c", ".cpp", ".h", ".hpp"}


def owned(path):
    if path in (Path("ifscape.py"), Path("CMakeLists.txt")):
        return True
    return bool(path.parts) and path.parts[0] in SOURCE and not EXCLUDE.intersection(p.casefold() for p in path.parts)


def spans(diff):
    """New files use the entire file. Ignore hunks that only remove old lines."""
    if not diff or diff.startswith("diff --git") and "\nnew file mode " in diff:
        return [None]
    ranges = []
    for first, length in re.findall(r"^@@ -[0-9,]+ \+(\d+)(?:,(\d+))? @@", diff, re.MULTILINE):
        if length != "0":
            ranges.append((int(first), int(first) + int(length or 1) - 1))
    return ranges


def formatter(name):
    if name == "ruff":
        local = TOOLS / "style/bin/ruff.exe"
        if local.is_file():
            return local
    binary = shutil.which(name)
    if binary:
        return binary
    if name == "clang-format" and (vs := vs_root()):
        binary = vs / "VC/Tools/Llvm/x64/bin/clang-format.exe"
        if binary.is_file():
            return binary
    raise ValueError(f"Missing {name}. Install it and make it available on PATH.")


def patch_ranges(name, *target):
    patch = git(
        "--literal-pathspecs",
        "diff",
        "--no-color",
        "--no-renames",
        "--no-ext-diff",
        "--no-textconv",
        "--diff-filter=d",
        "-U0",
        *target,
        "--",
        name,
        root=ROOT,
    )
    # A staged edit can be absent from the working-tree diff. Only untracked
    # files use the whole file when Git has no patch.
    return spans(patch) if patch else None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", nargs="*", help="limit to the named source files or directories")
    parser.add_argument("--base", default="HEAD", help="compare to this Git commit, including local edits")
    parser.add_argument("--fix", action="store_true", help="format changed ranges in place, then inspect git diff")
    args = parser.parse_args()
    base = revision(args.base, root=ROOT)
    scope = [Path(os.path.abspath(name)).relative_to(ROOT) for name in args.paths]
    delta = changes(base, root=ROOT)
    sources = {}
    staged = {}
    head = revision("HEAD", root=ROOT)
    for name in delta.files:
        path = Path(name)
        if scope and not any(path.is_relative_to(folder) for folder in scope):
            continue
        if not owned(path) or path.suffix not in CPP | {".py"}:
            continue
        file = ROOT / path
        if file.resolve() != file or file.is_symlink():
            raise ValueError(f"Refusing linked source: {path}")
        if name in delta.split and args.fix:
            raise ValueError(f"Staged and working versions differ for {name}. No edits made.")
        # With the same base and identical contents the normal check covers both.
        if not args.fix and name in delta.staged and (name in delta.split or head != base or not file.is_file()):
            ranges = patch_ranges(name, "--cached")
            if ranges is not None:
                staged[name] = ranges
        if not file.is_file():
            continue
        if args.fix and file.stat().st_nlink > 1:
            raise ValueError(f"Refusing hard-linked source: {path}")
        ranges = [None] if name in delta.untracked else patch_ranges(name, base)
        if ranges is not None:
            sources[name] = ranges

    names = sources.keys() | staged.keys()
    python = {name for name in names if name.endswith(".py")}
    cpp = names - python
    ruff = formatter("ruff") if python else None
    clang = formatter("clang-format") if cpp else None
    failures = 0

    def check(*command, data=None):
        nonlocal failures
        status = subprocess.run(command, cwd=ROOT, input=data).returncode
        if status:
            print(f"Failed ({status})", subprocess.list2cmdline(list(map(str, command))), file=sys.stderr)
            failures += 1

    def inspect(name, ranges, data=None):
        if name in python:
            target = [name] if data is None else ["--stdin-filename", name, "-"]
            # Ruff accepts one range at a time. Work backwards so earlier line numbers stay valid.
            for span in reversed(ranges):
                lines = [f"--range={span[0]}-{span[1] + 1}"] if span else []
                check(
                    ruff,
                    "format",
                    "--no-cache",
                    *([] if args.fix else ["--quiet", "--diff"]),
                    *lines,
                    *target,
                    data=data,
                )
            check(ruff, "check", "--no-cache", "--no-fix", "--quiet", *target, data=data)
        elif ranges:
            lines = [f"--lines={start}:{end}" for start, end in filter(None, ranges)]
            target = name if data is None else f"--assume-filename={name}"
            check(clang, *(["-i"] if args.fix else ["--dry-run", "--Werror"]), *lines, target, data=data)

    for name, ranges in sources.items():
        inspect(name, ranges)
    for name, ranges in staged.items():
        print("Checking staged version", name, flush=True)
        inspect(name, ranges, git("cat-file", "blob", ":0:" + name, root=ROOT).encode("utf-8"))
    whitespace = [*GIT, "--literal-pathspecs", "diff", "--check"]
    check(*whitespace, base, "--", *map(str, scope))
    if not args.fix and delta.staged:
        check(*whitespace, "--cached", "--", *map(str, scope))
    if args.fix:
        print("Formatted working tree only. Index unchanged. Review both diffs before committing.")
    print(f"Compared with {base[:10]}: {len(python)} Python and {len(cpp)} C/C++ files, {failures} failures")
    return int(bool(failures))


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, OSError) as error:
        sys.exit(str(error))
