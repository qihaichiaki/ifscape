"""Optimistic publication and byte-exact undo for reviewed asset moves."""

from __future__ import annotations

from contextlib import suppress
import hashlib
import os
from pathlib import Path
import re
import stat
import tempfile
from threading import Lock
import time

from toolchain.build.content import ordered_map, sha256
from toolchain.build.identity import encode, fingerprint
from toolchain.projects.project import Problem, Project, read_object
from toolchain.projects.validate import validate
from toolchain.workspace import locations
from .publish import install_new
from .relocate_paths import Inputs, conflict, portable
from .relocate_refs import write_candidate


def history(inputs):
    folder = locations.location("studio") / "history" / inputs.project.copy_id
    inputs.rules.guard(folder)
    if locations.overlap(folder, inputs.project.path):
        raise Problem("bad_history", "Choose a Studio history location outside the project.")
    return folder


def _evidence(inputs, folder, name, expected):
    original = inputs.rules.guard(folder / "originals" / portable(name))
    if not original.is_file() or sha256(original) != expected:
        raise Problem("bad_receipt", "Original does not match the move receipt.", file=name)
    return original


def read_receipt(inputs, key):
    if not re.fullmatch("[a-f0-9]{64}", key):
        raise Problem("bad_receipt", "Provide a complete move receipt ID.")
    folder = history(inputs) / "moves" / key
    if not inputs.rules.guard(folder / "complete").is_file():
        raise Problem("bad_receipt", "No completed move with this ID in the current project's history.")
    saved = read_object(inputs.rules.guard(folder / "scope.json"))
    if (
        fingerprint(saved) != key
        or saved.get("project") != inputs.project.id
        or saved.get("copy") != inputs.project.copy_id
        or saved.get("version") != 1
    ):
        raise Problem("bad_receipt", "Invalid or unrelated move receipt.")
    for name, expected in saved["after"].items():
        if inputs.hashes.get(name) != expected:
            raise conflict(name)
    for name, expected in saved["before"].items():
        _evidence(inputs, folder, name, expected)
    return saved


def _copy(source, dest, *, edits=()):
    dest.parent.mkdir(parents=True, exist_ok=True)
    with dest.open("x+b") as stream:
        write_candidate(source, source.name, stream, edits)
        stream.flush()
        os.fsync(stream.fileno())
        stream.seek(0)
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _claim(source, dest):
    install_new(source, dest)
    if os.name != "nt":
        source.unlink()


class Transaction:
    def __init__(self, plan, work, archive):
        self.plan, self.work, self.archive = plan, work, archive
        self.inputs = plan.inputs
        self.before = {}
        self.after = {}
        self.pending = {}
        self.done = []
        self.parents = []
        self.keep = False
        self.owned = {}
        self.folder = work.lstat()

    def cleanup(self):
        # A late edit to a held original or an unexpected file in our staging
        # folder must survive. Never sweep the project directory recursively.
        if self.keep:
            return self.work
        try:
            root = self.inputs.rules.guard_project(self.work)
            if not os.path.samestat(root.lstat(), self.folder):
                return self.work
            for file, (info, digest) in self.owned.items():
                path = self.inputs.rules.guard_project(file)
                if path.exists() and os.path.samestat(info, path.lstat()) and sha256(path) == digest:
                    path.unlink()
            root.rmdir()
        except (OSError, Problem):
            return self.work

    def prepare(self):
        plan, inputs = self.plan, self.inputs
        names = sorted(plan.moves.keys() | plan.edits.keys())
        prepared = Lock()

        def stage(row):
            i, name = row
            file = inputs.checked(name, writable=True)
            target = plan.moves.get(name, name)
            original = inputs.rules.guard(self.archive / "originals" / name)
            expected = inputs.hashes[name]
            if _copy(file, original) != expected:
                raise conflict(name)
            pending = inputs.rules.guard_project(self.work / f"new-{i}")
            if plan.undo:
                expected = plan.saved["before"][target]
                saved = _evidence(inputs, self.archive.parent / plan.undo, target, expected)
                after = _copy(saved, pending)
            else:
                after = _copy(inputs.rules.guard(original), pending, edits=plan.edits.get(name))
            if os.name != "nt":
                pending.chmod(stat.S_IMODE(file.stat().st_mode))
            info = pending.lstat()
            with prepared:
                self.owned[pending] = (info, after)
                self.pending[target] = pending
                self.before[name] = inputs.hashes[name]
                self.after[target] = after
            # Reopen by path before publishing. The data we will rename must
            # still be the files just flushed, including their archived copies.
            if (
                sha256(inputs.rules.guard(original)) != inputs.hashes[name]
                or sha256(inputs.rules.guard_project(pending)) != after
                or ((plan.undo or name not in plan.edits) and after != expected)
            ):
                raise conflict(name)

        # Parallelize only small independent files in the private staging
        # areas. Large model headers and all publication stay sequential.
        if all(inputs.sizes[name] <= 512 * 1024 for name in names):
            ordered_map(stage, list(enumerate(names)))
        else:
            for row in enumerate(names):
                stage(row)

        scope = dict(
            version=1,
            project=inputs.project.id,
            copy=inputs.project.copy_id,
            created=time.time_ns(),
            moves=plan.moves,
            edits=plan.edits,
            before=self.before,
            after=self.after,
        )
        self.key = fingerprint(scope)
        locations.install_bytes(inputs.rules.guard(self.archive / "scope.json"), encode(scope))
        dest = self.archive.parent / self.key
        self.archive.rename(dest)
        self.archive = dest

    def publish(self, name):
        inputs = self.inputs
        step = {"name": name}
        self.done.append(step)
        if name in self.before:
            source = inputs.checked(name, writable=True)
            previous = inputs.rules.guard_project(self.work / f"old-{len(self.done)}")
            source.rename(previous)
            step["original"] = previous
            self.owned[previous] = (previous.lstat(), self.before[name])
            if sha256(inputs.rules.guard_project(previous)) != self.before[name]:
                raise conflict(name)
        if name in self.after:
            dest = inputs.checked(name, absent=True)
            missing = []
            for parent in dest.parents:
                if parent.exists():
                    break
                missing.append(parent)
            for parent in reversed(missing):
                inputs.rules.guard_project(parent).mkdir()
                self.parents.append(parent)
            pending = inputs.rules.guard_project(self.pending[name])
            info = pending.stat()
            _claim(pending, inputs.checked(name, absent=True))
            step["installed"] = info
            self.owned.pop(pending)

    def rollback(self):
        problems = []
        for i, step in enumerate(reversed(self.done)):
            name = step["name"]
            try:
                if "installed" in step:
                    dest = self.inputs.checked(name)
                    info = step["installed"]
                    if not os.path.samestat(dest.lstat(), info) or sha256(dest) != self.after[name]:
                        raise conflict(name)
                    hold = self.inputs.rules.guard_project(self.work / f"withdrawn-{i}")
                    dest.rename(hold)
                    if not os.path.samestat(hold.lstat(), info) or sha256(hold) != self.after[name]:
                        _claim(hold, self.inputs.checked(name, absent=True))
                        raise conflict(name)
                    self.owned[hold] = (info, self.after[name])
                if "original" in step:
                    previous = self.inputs.rules.guard_project(step["original"])
                    _claim(previous, self.inputs.checked(name, absent=True))
                    self.owned.pop(previous)
            except (Problem, OSError, ValueError):
                problems.append(name)
        for parent in reversed(self.parents):
            with suppress(Problem, OSError):
                self.inputs.rules.guard_project(parent).rmdir()
        return problems

    def run(self):
        self.prepare()
        root = self.inputs.project.path
        if Inputs(Project.load(str(root))).hashes != self.inputs.hashes:
            raise conflict("project")
        try:
            # New assets first. References never point to a retired source.
            for group in (
                self.after.keys() - self.before.keys(),
                self.before.keys() & self.after.keys(),
                self.before.keys() - self.after.keys(),
            ):
                for name in sorted(group):
                    self.publish(name)
            current = Project.load(str(root))
            report = validate(current)
            if not report["ok"]:
                raise Problem("invalid_move", "The moved project did not validate.", issues=report["issues"][:12])
            expected = {k: v for k, v in self.inputs.hashes.items() if k not in self.before}
            expected.update(self.after)
            if Inputs(Project.load(str(root))).hashes != expected:
                raise conflict("project")
            locations.install_bytes(self.inputs.rules.guard(self.archive / "complete"), b"1\n")
        except BaseException as exc:
            self.keep = True
            problems = self.rollback()
            if problems:
                raise Problem(
                    "rollback_conflict",
                    "Another edit prevented rollback. Keep both directories and compare originals.",
                    files=problems,
                    backup=str(self.archive),
                    recovery=str(self.work),
                ) from exc
            self.keep = False
            raise
        return {"receipt": self.key, "backup": str(self.archive), "validated": True}


def commit(plan):
    folder = history(plan.inputs)
    with locations.lock(plan.inputs.rules.guard(folder / "write.lock")):
        archive = plan.inputs.rules.guard(folder / "moves")
        archive.mkdir(parents=True, exist_ok=True)
        private = Path(tempfile.mkdtemp(prefix="preparing-", dir=archive))
        work = Path(tempfile.mkdtemp(prefix=".ifscape-move-", dir=plan.inputs.project.path))
        tx = Transaction(plan, work, private)
        try:
            result = tx.run()
        except PermissionError as exc:
            raise Problem(
                "move_failed",
                "Close any locked files, check permissions and preview again.",
                file=exc.filename,
                backup=str(tx.archive),
            ) from exc
        finally:
            retained = tx.cleanup()
        if retained:
            result["recovery"] = str(retained)
        return result
