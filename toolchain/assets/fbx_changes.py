"""Do not publish an FBX update that drops an existing, statically bound clip or node."""

from __future__ import annotations

from toolchain.projects.project import Problem, Project, read_object
from toolchain.workspace.workspace import direct_policy
from .model_bindings import Bindings, Interface
from .models import _metadata


def _references(root, targets, rules):
    from toolchain.projects.validate import Check

    # Only the scene/asset visitors are needed. Reuse the actual prefab
    # expansion, sparse overrides, collision selection and parent resolution.
    # A missing clip in an unrelated scene must not block another model's update.
    project = Project(root, read_object(rules.guard_project(root / "game.json")))
    check = Check(project)
    check.rules = rules
    check.bindings = Bindings(project, rules, targets=targets)
    for folder in ("assets", "scenes"):
        for name, file in check.inputs(folder):
            if folder == "assets" and not name.endswith(".prefab.json"):
                continue
            if any(part.startswith(".") or part == "__pycache__" for part in name.split("/")):
                continue
            check.file = name
            file = rules.guard_project(file)
            try:
                if folder == "assets":
                    check.asset(file, size=file.stat().st_size)
                else:
                    check.scene(read_object(file))
            except (Problem, RecursionError):
                # Invalid documents are diagnosed by validate. Never infer a
                # binding from raw text, including scripts and unrelated JSON.
                continue
    return check.bindings


def _root(name, target, rules):
    if name.startswith("assets/"):
        root = target.parents[len(name.split("/")) - 1]
        if rules.guard_project(root / "game.json").is_file():
            return root
    return None


def preview(name, target):
    """Show what the published model must still provide, before starting Blender."""
    rules = direct_policy()
    root = _root(name, target, rules)
    if not root:
        return {}
    refs = _references(root, {name}, rules)
    return {"bindings": refs.summary(name)}


def protect_draft(refs, name, target, staged):
    """The editor can also have a live mount or attachment absent on disk."""
    if refs.refs.get(name):
        old = Interface(_metadata(refs.rules.guard_project(target))[0])
        new = Interface(_metadata(refs.rules.guard(staged))[0])
        reject([{**row, "draft": True} for row in refs.check(name, new, old)])


def protect(replacements):
    """Check affected projects once when clip names, addressable nodes or their ancestry change."""
    rules = direct_policy()
    changes = {}
    for name, target, staged in replacements:
        root = _root(name, target, rules)
        if not root:
            continue
        source = rules.guard_project(target)
        try:
            old = Interface(_metadata(source)[0])
        except (Problem, ValueError):
            # An explicitly approved replacement can repair an unreadable GLB.
            continue
        new = Interface(_metadata(rules.guard(staged))[0])
        if new.loses(old):
            changes.setdefault(root, {})[name] = (new, old)
    for root, models in changes.items():
        refs = _references(root, models.keys(), rules)
        issues = [issue for name, (current, old) in models.items() for issue in refs.check(name, current, old)]
        reject(issues)


def reject(issues):
    if issues:
        issues.sort(key=lambda row: (row["model"], row["file"], row["path"], row["name"]))
        raise Problem(
            "fbx_bindings",
            "The original is unchanged. The replacement loses a bound animation or node. "
            "Keep the old names, or import beside the original and migrate these references before replacing it.",
            count=len(issues),
            issues=issues[:32],
        )
