"""Run CLI tests and re-create current template art in temporary directories, keeping digest evidence."""

from __future__ import annotations

import argparse
from collections import Counter
import hashlib
from importlib.metadata import version
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.support.host import ROOT, require
from tests.support.package_support import VERSION, GAMES, now
from toolchain.paths import TOOLS
from toolchain.build.package import sha256
from toolchain.projects.project import scratch_dir, write_json


class Cases(unittest.TextTestResult):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.passed = []

    def addSuccess(self, test):
        self.passed.append(test.id())
        super().addSuccess(test)


def regenerate(name):
    project = ROOT / "examples" / name
    target = project / "assets"
    paths = sorted(p for p in target.rglob("*") if p.is_file() and not p.name.startswith(".")
                   and (name == "vale" or p.suffix in (".png", ".wav", ".glb", ".ico")))
    flags = ["--check"]
    if name == "vale":
        paths.append(project / "scenes/main.json")
        flags.append("--scene")
    if name == "tidal":
        paths.append(project / "scenes/garden.json")
    start = time.perf_counter()
    result = subprocess.run([sys.executable, str(project / "art/generate.py"), *flags],
                            cwd=ROOT, capture_output=True, encoding="utf-8", timeout=300)
    require(result.returncode == 0, result.stderr + result.stdout[-1500:])
    report = json.loads(result.stdout.splitlines()[-1])
    require(report["ok"] and not report["mismatch"] and report["files"] == len(paths), report)
    manifest = {p.relative_to(project).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}
    report.update(seconds=round(time.perf_counter() - start, 3), byType=dict(Counter(p.suffix for p in paths)),
                  sourceFiles=manifest)
    print(name, report["files"], "files,", report["byType"], flush=True)
    return report


def template_art():
    """Never run a writing generator against the checkout."""
    source = ROOT / "templates/2d"
    with tempfile.TemporaryDirectory(dir=scratch_dir(), prefix="art-") as temp:
        project = Path(temp) / "2d"
        script = project / "art/rebuild.py"
        script.parent.mkdir(parents=True)
        shutil.copyfile(source / "art/rebuild.py", script)
        env = dict(os.environ, PYTHONPATH=str(TOOLS / "python"))
        subprocess.run([sys.executable, "-B", script], cwd=project, check=True, env=env, timeout=60)
        inputs = {p.name: sha256(p) for p in (source / "assets").glob("*.png")}
        outputs = {p.name: sha256(p) for p in (project / "assets").glob("*.png")}
        require(inputs == outputs and inputs, f"2D starter art mismatch: {outputs}")
        print("2d", len(outputs), "reproduced images", flush=True)
        return {"files": len(outputs), "sourceFiles": outputs}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reports", type=Path, default=ROOT / ".local/reports/local/release")
    parser.add_argument("--art-only", action="store_true", help="only recreate art and write art.json")
    parser.add_argument("--samples", action="store_true", help="also reproduce the four optional prototype games")
    args = parser.parse_args()
    temp = str(scratch_dir())
    os.environ.update(TEMP=temp, TMP=temp, TMPDIR=temp, PYTHONUTF8="1")
    result = {"version": VERSION, "startedUtc": now(), "python": platform.python_version(),
              "tools": {k: version(k) for k in ("Pillow", "numpy", "playwright")}}
    if not args.art_only:
        tests = unittest.defaultTestLoader.discover(str(ROOT / "tests/cli"))
        outcome = unittest.TextTestRunner(resultclass=Cases, verbosity=1).run(tests)
        require(
            outcome.wasSuccessful() and outcome.testsRun > 0 and outcome.testsRun == len(outcome.passed),
            "Some CLI tests failed or were skipped",
        )
        result["cli"] = {"tests": outcome.testsRun, "passed": outcome.passed}
    result["art"] = {"2d": template_art()}
    if args.samples:
        result["art"].update({name: regenerate(name) for name in (*GAMES, "skyway", "tidal")})
    result.update(finishedUtc=now(), ok=True)
    write_json(args.reports / ("art.json" if args.art_only else "tooling.json"), result)


if __name__ == "__main__":
    main()
