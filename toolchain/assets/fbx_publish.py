"""Convert bounded groups of FBX files and install only a fully inspected set."""

from __future__ import annotations

from pathlib import Path
import shutil
import tempfile

from toolchain.build.content import sha256
from toolchain.projects.project import Problem, scratch_dir

from . import blender, fbx
from .fbx_batch import context


def _groups(items):
    batch, size = [], 0
    for item in items:
        cost = item.source.stat().st_size + sum(p.stat().st_size for p in item.images.values())
        if batch and (len(batch) >= 16 or size + cost > 192 * 1024**2):
            yield batch
            batch, size = [], 0
        batch.append(item)
        size += cost
    if batch:
        yield batch


def convert(plan, folder):
    count = 0
    for group in _groups(it for it in plan.dirty if not it.check_only):
        count += 1
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            work = Path(tmp)
            jobs = []
            for index, item in enumerate(group):
                with context(item.key):
                    dest = work / str(index)
                    dest.mkdir()
                    jobs.append(blender._prepare(dest, item.spec, item.source, item.inputs, item.images))
            try:
                result = blender._run(plan.binary, work, {"batch": [job for job, _ in jobs]})
            except Problem as exc:
                index = exc.details.pop("index", None)
                if type(index) is int and 0 <= index < len(group):
                    exc.details["recipe"] = group[index].key
                else:
                    exc.details["recipes"] = [item.key for item in group]
                raise
            for index, (item, (job, metadata), info) in enumerate(zip(group, jobs, result["batch"], strict=True)):
                with context(item.key):
                    item.report = blender._inspect(
                        item.path, item.spec, item.source, item.target, item.inputs, job, metadata, info
                    )
                    item.staged = folder / f"new-{count}-{index}.glb"
                    Path(job["destination"]).rename(item.staged)
    return count


def _rollback(done):
    failures = []
    for item, backup in reversed(done):
        try:
            if backup:
                if sha256(backup) != item.before:
                    raise Problem("changed", "The import backup changed.")
                blender._publish(backup, item.target, item.report["sha256"])
            else:
                blender._check_destination(item.target, item.report["sha256"])
                item.target.unlink()
        except (Problem, OSError):
            row = {"file": str(item.target)}
            if backup:
                recovery = Path(tempfile.mkdtemp(prefix="ifscape-fbx-recovery-", dir=scratch_dir())) / item.target.name
                backup.rename(recovery)
                row["original"] = str(recovery)
            failures.append(row)
    if failures:
        raise Problem(
            "import_recovery",
            "Some outputs changed again during rollback. Review file and original "
            "before restoring any GLB. The import lock was not committed.",
            files=failures,
        )


def commit(plan, folder):
    from .fbx_changes import protect

    protect(
        (item.spec["output"], item.target, item.staged)
        for item in plan.dirty
        if item.before and item.before != item.report["sha256"]
    )
    done = []
    try:
        for index, item in enumerate(plan.dirty):
            with context(item.key):
                if item.before == item.report["sha256"]:
                    continue  # A changed input did not change the actual GLB bytes.
                backup = None
                if item.before:
                    backup = folder / f"old-{index}.glb"
                    shutil.copyfile(plan.rules.guard_project(item.target), backup)
                    if sha256(backup) != item.before:
                        raise Problem("changed", "An output changed during import.", file=str(item.target))

                def verify(pending):
                    current, _ = fbx.dependencies(
                        item.path, item.spec, item.source, plan.binary, rules=plan.rules, toolset=plan.tools
                    )
                    if current != item.inputs or sha256(pending) != item.report["sha256"]:
                        raise Problem("changed", "The staged model or a source file changed during import.")

                blender._publish(item.staged, item.target, item.before, verify)
                done.append((item, backup))
        for item in plan.dirty:
            blender._check_destination(item.target, item.report["sha256"])
        with context(plan.name):
            plan.save()
    except (Exception, KeyboardInterrupt):
        _rollback(done)
        raise
    for item in plan.dirty:
        if not item.check_only:
            blender._save_receipt(item.path, item.target, item.inputs, item.report)
