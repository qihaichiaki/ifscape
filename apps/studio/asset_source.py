"""Check a mounted asset on disk before an on-demand editor read."""

from toolchain.build.package import sha256
from toolchain.workspace.workspace import guard_project
from .document import require


def mounted(session, name, *, limit=None):
    expected = session.versions["resources"].get(name)
    require(name.startswith("assets/") and expected, "请选择已加载的工程资源。", "missing_resource", file=name)
    file = guard_project(session.project.path / name)
    require(
        file.is_file()
        and file.resolve() == file
        and (limit is None or file.stat().st_size <= limit)
        and sha256(file) == expected,
        "文件已更改，请检查资源更新。",
        "source_conflict",
        file=name,
    )
    return file, expected
