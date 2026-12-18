"""Run the source CLI and check its exit status and single-document JSON contract."""

import subprocess
import sys

from toolchain.paths import ROOT
from toolchain.projects.project import parse_object


def cli(*args, cwd=None, engine=ROOT, env=None, expected=0, stdin=None, timeout=1800):
    command = [sys.executable, "-B", str(engine / "ifscape.py"), "--json", *map(str, args)]
    result = subprocess.run(
        command, cwd=cwd or engine, env=env, capture_output=True, input=stdin, encoding="utf-8", timeout=timeout
    )
    if result.returncode != expected or len(result.stdout.splitlines()) != 1:
        raise AssertionError(
            f"{args!r}: expected exit {expected} and one JSON line, got {result.returncode}\n"
            f"{result.stdout[-4000:]}\n{result.stderr[-2000:]}"
        )
    data = parse_object(result.stdout, str(args[0]))
    if data.get("ok") is not (expected == 0):
        raise AssertionError(f"{args!r}: exit {expected} disagrees with CLI result {result.stdout[-2000:]}")
    return data
