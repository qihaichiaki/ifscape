"""Explicit FBX import sets and their project-relative, versionable receipts."""

from __future__ import annotations

from collections import Counter
from contextlib import contextmanager, ExitStack
from dataclasses import dataclass
from functools import cache
import json
from pathlib import Path
import tempfile
import time

from toolchain.build.content import sha256
from toolchain.build.identity import digest, fingerprint
from toolchain.build.locks import BuildBusy, build_lock
from toolchain.projects.project import Problem, check_folder_name, parse_object, scratch_dir
from toolchain.projects.writeback import substitute
from toolchain.workspace import locations
from toolchain.workspace.workspace import direct_policy

from . import blender, fbx, preflight

FORMAT = "ifscape.fbx-set/1"


@contextmanager
def context(name):
    try:
        yield
    except Problem as exc:
        exc.details.setdefault("recipe", name)
        raise
    except OSError as exc:
        raise Problem("fbx_io", str(exc), recipe=name) from exc


@dataclass
class Item:
    key: str
    path: Path
    spec: dict
    source: Path
    target: Path
    inputs: dict
    images: dict
    before: str | None
    state: str
    changes: list
    textures: list
    check_only: bool
    report: dict | None = None
    staged: Path | None = None

    @property
    def dirty(self):
        return self.state in ("missing", "stale")

    def record(self):
        # Physical JSON whitespace and path prefixes may differ after a checkout.
        return {
            "output": self.spec["output"],
            "inputs": {**self.inputs, "recipe": fingerprint(self.spec)},
            "sha256": self.report["sha256"] if self.report else self.before,
        }


def lock_entries(file, value, manifest):
    doc = parse_object(value, str(file))
    signature = doc.pop("digest", None)
    if (
        doc.get("format") != FORMAT
        or doc.get("manifest") != manifest
        or not isinstance(doc.get("entries"), dict)
        or fingerprint(doc) != signature
    ):
        raise Problem(
            "invalid_import_lock", "Restore the import lock from source control or use a new manifest.", file=str(file)
        )
    return doc["entries"]


def _state(path, target, spec, inputs, before, entry, *, registered_only=False):
    if before is None:
        return "missing", [], [], False
    bound = isinstance(entry, dict) and entry.get("output") == spec["output"]
    if bound and entry.get("sha256") == before and isinstance(entry.get("inputs"), dict):
        old = entry["inputs"]
        fbx.previous_tool(inputs, old)
        current = {**inputs, "recipe": fingerprint(spec)}
        if registered_only and not current["blender"]:
            return "untracked", [], [], False
    elif registered_only:
        # A local cache cannot authorize a delivery on behalf of the team.
        return "modified" if bound else "untracked", [], [], False
    else:
        # An explicit single-file import on this machine can establish new ownership.
        _, saved = blender._status(fbx.receipt(path, target), target, inputs)
        if not saved or saved["output"] != before:
            return "modified" if bound else "untracked", [], [], False
        old, current = saved["inputs"], inputs
    changes, check_only = fbx.differences(old, current)
    textures = []
    prior, files = old.get("textures"), current["textures"]
    if "textures" in changes and isinstance(prior, dict):
        textures = sorted(key for key in prior.keys() | files.keys() if prior.get(key) != files.get(key))
    return "stale" if changes else "current", changes, textures, check_only


def manifest_names(doc):
    names = doc.get("imports")
    if (
        set(doc) != {"imports"}
        or not isinstance(names, list)
        or not 1 <= len(names) <= 1024
        or not all(isinstance(k, str) for k in names)
    ):
        raise Problem("invalid_recipe", "Use one imports array with 1..1024 relative FBX recipe names.")
    paths = set()
    for key in names:
        with context(key):
            parts = key.split("/")
            if (
                any(c in key for c in "\\*?")
                or not key.lower().endswith(".json")
                or any(p in (".", "..", "") for p in parts)
            ):
                raise Problem("invalid_recipe", "Choose a relative JSON recipe below the manifest directory.")
            for part in parts:
                check_folder_name(part)
            if key.casefold() in paths:
                raise Problem("invalid_recipe", "Each entry must name a different FBX recipe.")
            paths.add(key.casefold())
    return names


class Plan:
    def __init__(self, path, raw_hash, doc, binary, *, member=None, audit_project=None, resources=None):
        names = manifest_names(doc)
        self.path = path
        self.raw_hash = raw_hash
        self.member = member
        self.binary = binary
        self.rules = direct_policy()
        self.root = next((d for d in path.parents if (d / "game.json").is_file()), None)
        if not self.root or not path.is_relative_to(self.root / "art") or path.suffix.lower() != ".json":
            raise Problem("invalid_recipe", "Put the import manifest under the project's art directory.")
        if audit_project is not None and self.root != audit_project.path:
            raise Problem("invalid_recipe", "Select an import manifest owned by this project.", file=str(path))
        self.name = path.relative_to(self.root).as_posix()
        self.lock = self.rules.guard_project(path.with_suffix(".lock.json"))
        self.raw = self.lock.read_bytes() if self.lock.exists() else None
        self.old = lock_entries(self.lock, self.raw, self.name) if self.raw is not None else {}
        self.tools = fbx.tools(binary)
        self.items = []
        outputs = set()
        checksum = cache(sha256)  # Bounded to one snapshot. Shared textures are read once per scan.
        if member is not None and member not in names:
            raise Problem("invalid_recipe", "Select a recipe listed in this imports manifest.", recipe=member)
        for key in names if member is None else [member]:
            with context(key):
                recipe = fbx.regular(path.parent / key, self.rules)
                if recipe in (self.lock, self.path):
                    raise Problem("invalid_recipe", "Each entry must name a different FBX recipe.")
                raw = recipe.read_bytes()
                spec = preflight.requirements(recipe, parse_object(raw, str(recipe)))
                source, target = blender._paths(recipe, spec)
                self.rules.guard_project(target)
                if source.suffix.lower() != ".fbx" or target != self.root / spec["output"]:
                    raise Problem("invalid_recipe", "Use FBX recipes from the same game.")
                destination = spec["output"].casefold()
                if destination in outputs:
                    raise Problem("invalid_recipe", "Two recipes target the same GLB.", file=str(target))
                outputs.add(destination)
                if target.exists() and not target.is_file():
                    raise Problem("invalid_target", "Expected a regular GLB destination.", file=str(target))
                inputs, images = fbx.dependencies(
                    recipe,
                    spec,
                    source,
                    binary,
                    draft=digest(raw),
                    toolset=self.tools,
                    rules=self.rules,
                    checksum=checksum,
                )
                before = None
                if target.exists():
                    if target.stat().st_nlink != 1:
                        raise Problem("linked_path", "Choose an output without hard links.", file=str(target))
                    # A package has just hashed every asset against the live
                    # project and its matching build. Reuse that pass once.
                    if audit_project is not None and resources is not None and spec["output"].startswith("assets/"):
                        before = resources.get(spec["output"])
                    else:
                        before = checksum(target)
                state = _state(
                    recipe, target, spec, inputs, before, self.old.get(key), registered_only=audit_project is not None
                )
                self.items.append(Item(key, recipe, spec, source, target, inputs, images, before, *state))
        self.dirty = [item for item in self.items if item.dirty]
        self.check_only = (
            bool(self.dirty)
            and all(item.check_only for item in self.dirty)
            and all(item.inputs["blender"] for item in self.items)
        )
        self.conflicts = [item.key for item in self.items if item.state in ("modified", "untracked")]
        self.detached = sorted(self.old.keys() - set(names)) if member is None else []
        # A local single-file import may already have converted the right model.
        # Its portable receipt still has to be published, even if no GLB changes.
        self.pending = bool(self.dirty or self.detached) or any(
            not isinstance(entry := self.old.get(item.key), dict)
            or entry.get("sha256") != item.before
            or entry.get("output") != item.spec["output"]
            for item in self.items
        )
        self.stamp = fingerprint(
            [
                self.name,
                raw_hash,
                digest(self.raw) if self.raw else None,
                [(it.key, it.inputs, it.before, it.state) for it in self.items],
            ]
        )

    def records(self):
        changed = {item.key: item.record() for item in self.items}
        return self.old | changed if self.member is not None else changed

    def save(self):
        if sha256(self.rules.guard_project(self.path)) != self.raw_hash:
            raise Problem("changed", "The import manifest changed during conversion. Check --status again.")
        records = self.records()
        if records == self.old:
            return
        body = {"format": FORMAT, "manifest": self.name, "entries": records}
        raw = (
            json.dumps({**body, "digest": fingerprint(body)}, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
        ).encode()
        path = self.rules.guard_project(self.lock)
        if self.raw is None:
            locations.install_bytes(path, raw)
        else:
            substitute(path, self.raw, raw, self.root)

    def response(self, preview, groups=0):
        states = Counter()
        changes = []
        for item in self.items:
            state = item.state
            if item.report:
                state = "updated" if item.before else "created"
            states[state] += 1
            if state != "current" and len(changes) < 24:
                row = {"recipe": item.key, "status": state, "changes": item.changes}
                if item.check_only:
                    row["checkOnly"] = True
                if item.textures:
                    row["changedTextures"] = item.textures[:12]
                if item.report:
                    row.update(sha256=item.report["sha256"], warnings=len(item.report["warnings"]))
                changes.append(row)
        status = "blocked" if self.conflicts else ("stale" if preview else "updated") if self.pending else "current"
        return {
            "status": status,
            "file": str(self.path),
            "lock": str(self.lock),
            "blenderReady": bool(self.binary),
            "summary": {"total": len(self.items), **states, "detached": len(self.detached)},
            "changes": changes,
            "detached": self.detached[:24],
            "blenderRuns": groups,
            **({"checkOnly": True} if self.check_only and not self.conflicts else {}),
            **({"inputSha256": self.stamp} if preview and (self.binary or self.check_only) else {}),
        }


def dispatch(path, raw_hash, doc, binary, args):
    if not (args.status or args.reimport) or args.replace or getattr(args, "imports", None):
        raise Problem(
            "invalid_recipe",
            "Use --status or --reimport for an FBX imports manifest. "
            "Adopt an existing output separately on its individual recipe.",
        )
    start = time.perf_counter()
    plan = Plan(path, raw_hash, doc, binary)
    if args.status:
        for item in plan.dirty:
            if item.check_only:
                continue
            with context(item.key):
                fbx.prepare(item.source, None, item.spec, item.inputs, item.images)
        return plan.response(True)
    if args.expected is not None and args.expected.lower() != plan.stamp:
        raise Problem("changed", "The import set changed after preview. Check --status again.")
    if plan.conflicts:
        raise Problem(
            "changed",
            "Review modified or untracked GLBs before reimporting. Use --replace SHA256 on individual recipes only.",
            recipes=plan.conflicts[:24],
        )
    if not plan.pending:
        return plan.response(False)
    if not binary and not plan.check_only:
        raise Problem("missing_blender", "Set IFSCAPE_BLENDER or pass --blender before refreshing this import set.")
    from .fbx_publish import commit, convert

    try:
        with ExitStack() as stack:
            stack.enter_context(build_lock(path))
            for item in plan.dirty:
                stack.enter_context(build_lock(item.target))
            folder = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix="ifscape-fbx-", dir=scratch_dir())))
            checked = time.perf_counter()
            # Reject invalid contracts before starting any expensive Blender
            # work, even when another item earlier in the set needs conversion.
            for item in plan.dirty:
                if item.check_only:
                    with context(item.key):
                        item.report = blender.recheck(item.target, item.before, item.spec)
            reviewed = time.perf_counter()
            groups = convert(plan, folder)
            exported = time.perf_counter()
            if (
                sha256(plan.rules.guard_project(path)) != raw_hash
                or Plan(path, raw_hash, doc, binary).stamp != plan.stamp
            ):
                raise Problem("changed", "Inputs, outputs or the lock changed during conversion. Run --status again.")
            commit(plan, folder)
    except BuildBusy as exc:
        raise Problem("import_busy", "Another export is using a selected destination. Retry when it finishes.") from exc
    finished = time.perf_counter()
    return {
        **plan.response(False, groups),
        "timing": {
            "inspectMs": round((checked - start) * 1000, 2),
            "recheckMs": round((reviewed - checked) * 1000, 2),
            "convertMs": round((exported - reviewed) * 1000, 2),
            "publishMs": round((finished - exported) * 1000, 2),
        },
    }
