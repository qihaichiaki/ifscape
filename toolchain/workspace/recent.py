"""Local, path-only project history. Reapply the current scope on every read."""
from pathlib import Path

from toolchain.workspace import locations, workspace
from toolchain.projects.project import Problem, Project, read_object


def history_file():
    return workspace.guard(locations.location("studio") / "hub" / "recent.json")


def folders(path, rules=None):
    paths = read_object(path).get("paths") if path.is_file() else []
    if not isinstance(paths, list) or not all(isinstance(p, str) and Path(p).is_absolute() for p in paths):
        raise Problem("invalid_history", "最近工程记录格式不正确。请检查本机文件后重试。", file=str(path))
    policy = rules or workspace.policy()
    visible = []
    for value in paths[:32]:
        try:
            folder = policy.guard_project(value)
        except (OSError, Problem):
            continue
        if folder not in visible:
            visible.append(folder)
    return visible


def record(folder, *, remove=False):
    path = history_file()
    with locations.lock(path.with_suffix(".lock")):
        items = [p for p in folders(path) if p != folder]
        if not remove:
            items.insert(0, folder)
        locations.atomic_json(path, {"schema": "ifscape.recent/1", "paths": list(map(str, items[:32]))})


def known_ids(rules):
    """A recent project need not be inside the current workspace or library."""
    try:
        locations_seen = folders(history_file(), rules)
    except (OSError, Problem):
        return set()
    ids = set()
    for folder in locations_seen:
        try:
            ids.add(Project.load(str(folder), rules=rules).id)
        except (OSError, Problem):
            continue
    return ids
