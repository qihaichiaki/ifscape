"""Read source revisions and changes, including staged changes and untracked files."""

import re
import subprocess

from toolchain.paths import ROOT


def git(*args, root=ROOT):
    result = subprocess.run(["git", *args], cwd=root, capture_output=True)
    if result.returncode:
        raise ValueError(result.stderr.decode("utf-8", "replace").strip() or "Git checkout required")
    return result.stdout.decode("utf-8")


def revision(ref, *, root=ROOT):
    if not ref.strip() or not (root / ".git").exists():
        raise ValueError("Choose a local Git revision in an Ifscape checkout.")
    commit = git("rev-parse", "--verify", "--end-of-options", ref + "^{commit}", root=root).strip()
    if not re.fullmatch("[0-9a-f]{40}", commit):
        raise ValueError("Choose a local source commit.")
    return commit


def changed(base, *, root=ROOT):
    # Report both sides of moves, including files deleted from the old module.
    tracked = git("diff", "--name-only", "--no-renames", "-z", base, "--", root=root)
    new = git("ls-files", "--others", "--exclude-standard", "-z", root=root)
    return sorted(set((tracked + new).split("\0")) - {""})
