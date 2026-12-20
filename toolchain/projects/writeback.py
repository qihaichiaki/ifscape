"""Replace one verified source file without rewriting a stale or linked copy."""

from __future__ import annotations

import os
from pathlib import Path
import stat
import tempfile

from toolchain.projects.project import Problem
from toolchain.workspace import locations


def verify_file(file, expected, root):
    if (
        not file.is_file()
        or file.resolve() != file
        or not file.is_relative_to(root)
        or locations.linked(file)
        or file.stat().st_nlink != 1
        or file.read_bytes() != expected
    ):
        raise Problem("source_conflict", "工程文件已在外部修改。请保留草稿并在新会话中核对。", file=file.name)
    if not (file.stat().st_mode & stat.S_IWRITE):
        raise Problem("read_only", "源文件只读，请保留草稿并检查权限。", file=file.name)


def substitute(file, expected, payload, root):
    # Staging beside the destination keeps the final rename on one volume.
    verify_file(file, expected, root)
    with tempfile.NamedTemporaryFile(dir=file.parent, prefix=".ifscape-", delete=False) as stream:
        pending = Path(stream.name)
    try:
        with pending.open("wb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        pending.chmod(stat.S_IMODE(file.stat().st_mode))
        verify_file(file, expected, root)
        pending.replace(file)
    finally:
        pending.unlink(missing_ok=True)
