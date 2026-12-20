"""Install dependent generated assets before their scene, without replacing files."""

import os
from pathlib import Path
import tempfile

from toolchain.projects.project import Problem
from toolchain.workspace.workspace import policy


def install_new(source, dest):
    """Atomically claim an unused path on the same volume, even against another writer."""
    if os.name == "nt":
        source.rename(dest)
    else:
        os.link(source, dest)


def publish(project, files, *, check=None):
    # Stage all complete files first. Publish geometry before the referencing
    # scene. Never replace an existing file or roll back another writer's output.
    rules = policy()
    published = []
    try:
        with tempfile.TemporaryDirectory(prefix=".ifscape-asset-", dir=project.path) as folder:
            pending = []
            for i, (name, data) in enumerate(files):
                source = Path(folder) / str(i)
                source.write_bytes(data)
                dest = rules.guard_project(project.path / name)
                pending.append((source, dest, name))
            if check:
                check()
            for source, dest, name in pending:
                if rules.guard_project(dest).resolve().relative_to(project.path).as_posix() != name:
                    raise Problem("bad_output", "Output path changed during publication.", file=name)
                dest.parent.mkdir(parents=True, exist_ok=True)
                info = source.stat()
                install_new(source, dest)
                published.append((dest, info))
    except (OSError, Problem, ValueError) as exc:
        for file, info in reversed(published):
            try:
                current = rules.guard_project(file).lstat()
                if os.path.samestat(current, info) and current.st_mtime_ns == info.st_mtime_ns:
                    file.unlink()
            except (OSError, Problem):
                pass
        if isinstance(exc, Problem):
            raise
        raise Problem("write_failed", "Could not install the derived assets and scene.", detail=str(exc)) from exc
