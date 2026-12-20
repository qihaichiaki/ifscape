"""Local, path-only project history. Reapply the current scope on every read."""
from pathlib import Path

from toolchain.workspace import locations, workspace
from toolchain.projects.project import Problem, Project


def history_file():
    return workspace.guard(locations.location("studio") / "hub" / "recent.json")


def _paths(path, rules):
    try:
        paths = locations.read_local_json(path, guard=rules.guard).get("paths")
    except FileNotFoundError:
        return []
    if not isinstance(paths, list) or not all(
        isinstance(p, str) and "\0" not in p and Path(p).is_absolute() for p in paths
    ):
        raise Problem("invalid_history", "最近工程记录格式不正确。请检查本机文件后重试。", file=str(path))
    return paths


def folders(path, rules=None):
    policy = rules or workspace.policy()
    paths = _paths(path, policy)
    # A failed workspace check applies to the entire list, not just one path.
    if paths:
        policy.protected()
    visible = []
    for value in paths[:32]:
        try:
            folder = policy.guard_project(value)
        except (OSError, Problem):
            continue
        if folder not in visible:
            visible.append(folder)
    return visible


def record(folder, *, remove=False, direct=False):
    path = history_file()

    def check():
        if direct:
            workspace.direct_policy().guard_project(folder)
        else:
            workspace.guard_project(folder)

    with locations.lock(path.with_suffix(".lock")):
        # Edit the stored paths, never the filtered view. An exclusion can be
        # temporary and must not cause unrelated entries to disappear.
        items = [p for p in _paths(path, workspace.policy()) if Path(p) != folder]
        check()
        if not remove:
            items.insert(0, str(folder))
            items = items[:32]
        locations.atomic_json(path, {"schema": "ifscape.recent/1", "paths": items}, recheck=check)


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
