"""Read source revisions and changes, including staged changes and untracked files."""

from dataclasses import dataclass
import os
import re
import subprocess

from toolchain.paths import ROOT

# Git diff can refresh cached file metadata even with optional locks off.
GIT = ("git", "--no-optional-locks", "-c", "diff.autoRefreshIndex=false")


def git(*args, root=ROOT):
    # Windows can drop empty variables from the native environment when
    # patch.dict restores os.environ. Keep the complete Python mapping.
    result = subprocess.run([*GIT, *args], cwd=root, capture_output=True, env=dict(os.environ))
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


@dataclass(frozen=True)
class Changes:
    files: list[str]
    staged: set[str]
    untracked: set[str]
    split: list[str]


def changes(base, *, root=ROOT):
    def names(*args):
        return set(git(*args, "-z", "--", root=root).split("\0")) - {""}

    # A single diff against the worktree loses staged edits undone on disk.
    # Keep both sides of moves, including staged deletions recreated as new files.
    diff = ("diff", "--name-only", "--no-renames", "--no-ext-diff", "--no-textconv")
    staged = names(*diff, "--cached")
    indexed = names(*diff, "--cached", base)
    new = names("ls-files", "--others", "--exclude-standard")
    working = names(*diff) | new
    return Changes(sorted(indexed | staged | working), staged, new, sorted(staged & working))


def changed(base, *, root=ROOT):
    return changes(base, root=root).files
