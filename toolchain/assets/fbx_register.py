"""Register a verified FBX model for teammates without rewriting any source or runtime asset."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import tempfile

from toolchain.build.identity import digest, fingerprint
from toolchain.build.locks import build_lock, BuildBusy
from toolchain.projects.project import Problem, parse_object, scratch_dir
from toolchain.projects.writeback import substitute, verify_file
from toolchain.workspace import locations
from toolchain.workspace.workspace import direct_policy

from . import blender, fbx, fbx_batch, fbx_member


def register(actions):
    parser = actions.add_parser(
        "fbx-register",
        allow_abbrev=False,
        help="Preview recording a verified FBX import in a project manifest. No Blender or model changes.",
    )
    parser.add_argument("recipe", type=Path, help="A previously imported FBX recipe under art/")
    parser.add_argument(
        "--imports", type=Path, metavar="MANIFEST", help="Project JSON manifest, defaults to art/imports.json"
    )
    parser.add_argument("--apply", metavar="PLAN_HASH", help="Commit only a matching registration preview")
    parser.add_argument("--json", action="store_true", default=argparse.SUPPRESS)


def _append(raw, key, names):
    if raw is None:
        return (json.dumps({"imports": [key]}, ensure_ascii=False, indent=2) + "\n").encode()
    # The validated manifest contains one array of strings. Insert one token
    # after the last entry, keeping the hand-authored bytes and line endings.
    if key in names:
        return raw
    close = raw.rindex(b"]")
    head = raw[:close].rstrip()
    whitespace = re.match(rb"\s*", raw[raw.index(b"[") + 1 :]).group()
    prefix = b"," if names else b""
    indent = whitespace if b"\n" in whitespace else (b" " if names else b"")
    updated = head + prefix + indent + json.dumps(key, ensure_ascii=False).encode() + raw[len(head) :]
    if parse_object(updated, "imports") != {"imports": [*names, key]}:
        raise Problem("invalid_recipe", "Could not preserve the original imports list.")
    return updated


def _confirm(item, old):
    """Preserve the converter actually used, even when it isn't installed here."""
    error = Problem(
        "unverified_import",
        "Register a current model on the workstation that imported it. Check asset blender RECIPE --status first.",
        recipe=item.key,
        status=item.state,
        changes=item.changes,
    )
    if item.state != "current" or not item.before:
        raise error
    blender._check_destination(item.target, item.before)
    if old is None:
        _, local = blender._status(fbx.receipt(item.path, item.target), item.target, item.inputs)
        if not local or local["output"] != item.before:
            raise error
        signature = local["inputs"]
    else:
        if not isinstance(old, dict) or not isinstance(old.get("inputs"), dict):
            raise error
        signature = old["inputs"]
    tool = signature.get("blender")
    if not isinstance(tool, str) or not re.fullmatch("[a-f0-9]{64}", tool):
        raise error
    item.inputs["blender"] = tool
    if old is not None:
        if item.record() != old:
            raise error
    elif signature != item.inputs:
        raise error


class Registration:
    def __init__(self, recipe, imports=None, *, project=None):
        rules = direct_policy()
        self.recipe = fbx.regular(rules.guard_project(recipe), rules)
        self.root, self.path, key = fbx_member.location(self.recipe, project, imports, creating=True)
        self.raw = fbx.regular(self.path, rules).read_bytes() if self.path.exists() else None
        doc = parse_object(self.raw, str(self.path)) if self.raw is not None else {"imports": []}
        names = [] if doc == {"imports": []} else fbx_batch.manifest_names(doc)
        values = names if key in names else [*names, key]
        self.plan = plan = fbx_batch.Plan(self.path, digest(self.raw or b""), {"imports": values}, None, member=key)
        if plan.root != self.root or plan.items[0].path != self.recipe:
            raise Problem("invalid_recipe", "Keep the model and import set in the same project.")
        if plan.raw is not None:
            fbx.regular(plan.lock, rules)
            if (
                self.raw is None
                or not set(plan.old) <= set(names)
                or any(not isinstance(value, dict) for value in plan.old.values())
            ):
                raise Problem(
                    "invalid_import_lock", "Restore the import manifest or review detached recipes before registration."
                )
        self.item = item = plan.items[0]
        for file in (self.recipe, self.path, plan.lock, item.source, item.target, *item.images.values()):
            # Preserve the actual case in the repository, even on Windows.
            real = file.resolve()
            if (
                not real.is_relative_to(self.root)
                or real.relative_to(self.root).as_posix() != file.relative_to(self.root).as_posix()
            ):
                raise Problem(
                    "bad_path", "Use the exact project filename and letter case before registration.", file=str(file)
                )
        fbx_member.ownership(plan, values, item)
        _confirm(item, plan.old.get(key))
        self.after = _append(self.raw, key, names)
        self.actions = []
        if self.after != self.raw:
            self.actions.append({"file": plan.name, "action": "create" if self.raw is None else "append"})
        if key not in plan.old:
            self.actions.append(
                {
                    "file": plan.lock.relative_to(self.root).as_posix(),
                    "action": "create" if plan.raw is None else "update",
                }
            )
        self.count = len(values)
        self.hash = fingerprint(["ifscape.fbx-register/1", os.path.normcase(str(self.root)), plan.stamp, item.record()])

    def report(self, *, preview=True):
        return {
            "preview": preview,
            "planHash": self.hash,
            "status": "pending" if preview and self.actions else "registered",
            "recipe": self.recipe.relative_to(self.root).as_posix(),
            "output": self.item.spec["output"],
            "source": self.item.source.relative_to(self.root).as_posix(),
            "textures": len(self.item.images),
            "sha256": self.item.before,
            "imports": self.plan.name,
            "count": self.count,
            "files": self.actions,
        }

    def _restore(self, installed):
        try:
            if not os.path.samestat(installed, self.path.lstat()):
                raise Problem("changed", "A different author replaced this manifest.")
            if self.raw is None:
                verify_file(self.path, self.after, self.root)
                self.path.unlink()
            else:
                substitute(self.path, self.after, self.raw, self.root)
        except (OSError, Problem) as exc:
            details = {"file": self.plan.name}
            if self.raw is not None:
                backup = Path(tempfile.mkdtemp(dir=scratch_dir(), prefix="ifscape-import-list-")) / self.path.name
                backup.write_bytes(self.raw)
                details["original"] = str(backup)
            raise Problem(
                "import_recovery",
                "The manifest changed again during rollback. Compare it with the original before updating its lock.",
                **details,
            ) from exc

    def _commit(self):
        changed = self.raw != self.after
        if changed:
            if self.raw is None:
                locations.install_bytes(self.plan.rules.guard_project(self.path), self.after)
            else:
                substitute(self.path, self.raw, self.after, self.root)
            installed = self.path.lstat()
        try:
            # Verify the GLB and its source inputs again after the manifest
            # edit. Publish the generated lock last, retaining all other entries.
            current = Registration(self.recipe, self.path, project=self.root)
            if (
                current.raw != self.after
                or current.plan.raw != self.plan.raw
                or current.item.inputs != self.item.inputs
                or current.item.before != self.item.before
            ):
                raise Problem("changed", "FBX inputs or registrations changed. Preview again.")
            current.plan.save()
        except (Exception, KeyboardInterrupt):
            if changed:
                self._restore(installed)
            raise

    def apply(self, token):
        if token != self.hash:
            raise Problem("stale_plan", "The project or its import set changed. Preview registration again.")
        if self.actions:
            try:
                with build_lock(self.path), build_lock(self.item.target):
                    self._commit()
            except BuildBusy as exc:
                raise Problem("import_busy", "An import is running. Retry after it finishes.") from exc
            except FileExistsError as exc:
                raise Problem("changed", "The manifest or lock appeared. Preview registration again.") from exc
        return self.report(preview=False)


def dispatch(args):
    plan = Registration(args.recipe, args.imports)
    return plan.report() if args.apply is None else plan.apply(args.apply)
