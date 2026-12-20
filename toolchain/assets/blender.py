"""Stage and inspect reproducible Blender exports before publishing any GLB."""

from __future__ import annotations

import argparse
from contextlib import contextmanager, ExitStack
from copy import deepcopy
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from threading import Lock

from toolchain.build.content import sha256
from toolchain.build.identity import digest, fingerprint
from toolchain.build.locks import build_lock, BuildBusy
from toolchain.projects.project import Problem, check_folder_name, parse_object, read_object, scratch_dir, write_json
from toolchain.workspace import locations
from toolchain.workspace.workspace import direct_policy, guard

from . import preflight
from .blender_job import invocation, prepare as _prepare


def register(actions):
    parser = actions.add_parser(
        "blender", allow_abbrev=False, help="Export a trusted .blend or binary FBX through a checked GLB recipe"
    )
    parser.add_argument("recipe", type=Path, help="A model recipe or an explicit FBX imports manifest under art/")
    parser.add_argument(
        "--imports",
        type=Path,
        metavar="MANIFEST",
        help="Use this FBX recipe's shared import set (auto: art/imports.json)",
    )
    parser.add_argument(
        "--blender", type=Path, help="Absolute path to trusted local Blender, defaults to IFSCAPE_BLENDER"
    )
    parser.add_argument(
        "--expect", dest="expected", metavar="SHA256", help="Require these exact FBX inputs from --status"
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--replace", metavar="SHA256", help="Only replace a GLB matching this previous digest")
    mode.add_argument(
        "--status", action="store_true", help="Inspect FBX inputs, takes and local changes without starting Blender"
    )
    mode.add_argument(
        "--reimport", action="store_true", help="Update changed FBX inputs only if the recorded GLB is intact"
    )
    parser.add_argument("--json", action="store_true", default=argparse.SUPPRESS)


def _paths(recipe, spec, root=None):
    motion = spec.get("fbx", {}).get("motionOnly", False)
    if motion and root is not None:
        raise Problem("invalid_recipe", "Use the CLI to import a motion library. Studio expects a visible model.")
    if root is None:
        root = next((d for d in recipe.parents if (d / "game.json").is_file()), recipe.parent)
    if motion and not recipe.is_relative_to(root / "art"):
        raise Problem("invalid_recipe", "Keep motion libraries and their recipes in a project's art directory.")
    destination = "art" if motion else "assets"
    paths = []
    for key, suffixes, base in (("source", (".blend", ".fbx"), recipe.parent), ("output", (".glb",), root)):
        raw = spec.get(key, "")
        parts = raw.split("/")
        if (
            Path(raw).suffix.lower() not in suffixes
            or "\\" in raw
            or any(p in ("", ".", "..") for p in parts)
            or (key == "output" and parts[0] != destination)
        ):
            example = ("walk.fbx" if motion else "bird.blend") if key == "source" else f"{destination}/bird.glb"
            raise Problem("invalid_recipe", f"Use a relative {key} path like {example}", path="/" + key)
        for part in parts:
            check_folder_name(part)
        paths.append(guard(base.joinpath(*parts)))
    source, output = paths
    if not source.is_file():
        raise Problem("missing_source", "Missing Blender source file", file=str(source))
    return source, output


def _check_destination(target, previous):
    guard(target)
    if previous is None:
        if target.exists():
            raise Problem("exists", "Use a new output or pass --replace with the previous GLB's SHA256.",
                          file=str(target))
        return
    if not re.fullmatch(r"[a-fA-F0-9]{64}", previous):
        raise Problem("invalid_digest", "Pass the previous GLB's SHA256 to --replace")
    if not target.is_file() or sha256(target) != previous.lower():
        raise Problem("changed", "The destination is missing or has changed. Export was not installed.",
                      file=str(target))
    if target.stat().st_nlink != 1:
        raise Problem("linked_path", "Choose a GLB without hard links.", file=str(target))
    with target.open("rb") as f:
        if f.read(4) != b"glTF":
            raise Problem("bad_model", "The destination is not a binary glTF model.", file=str(target))


def _publish(staged, target, previous, recheck=None):
    _check_destination(target, previous)
    target.parent.mkdir(parents=True, exist_ok=True)
    # Stage next to the destination for a single-volume atomic rename, even
    # when the configured scratch directory is on another drive.
    with tempfile.NamedTemporaryFile(dir=target.parent, suffix=".tmp", delete=False) as f:
        pending = Path(f.name)
        try:
            with staged.open("rb") as src:
                shutil.copyfileobj(src, f)
            f.flush()
            os.fsync(f.fileno())
        except OSError:
            f.close()
            pending.unlink(missing_ok=True)
            raise
    try:
        if recheck is not None:
            recheck(pending)
        _check_destination(target, previous)
        if previous is not None:
            os.replace(pending, target)
        elif os.name == "nt":
            pending.rename(target)  # Fails if another writer created the output.
        else:
            os.link(pending, target)
    finally:
        pending.unlink(missing_ok=True)


def _run(binary, folder, job):
    write_json(folder / "job.json", job)
    cmd, env = invocation(binary, folder, job)
    log = folder / "blender.log"
    with log.open("wb") as stream:
        try:
            proc = subprocess.run(
                cmd,
                cwd=folder,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=stream,
                stderr=subprocess.STDOUT,
                check=False,
                timeout=900,
            )
        except subprocess.TimeoutExpired as exc:
            raise Problem("blender_failed", "Blender did not finish in 15 minutes. Try a smaller source file.") from exc
        except OSError as exc:
            raise Problem("blender_failed", f"Cannot start Blender: {exc}") from exc
    status = folder / "status.json"
    info = read_object(status) if status.is_file() else {}
    jobs = job.get("batch", [job])
    if (
        proc.returncode
        or not info
        or "error" in info
        or not all(Path(x["destination"]).is_file() for x in jobs)
        or "batch" in job
        and len(info.get("batch", [])) != len(jobs)
    ):
        with log.open("rb") as stream:
            stream.seek(max(0, log.stat().st_size - 4096))
            tail = stream.read().decode("utf-8", errors="replace")
        detail = {"index": info["index"]} if type(info.get("index")) is int else {}
        raise Problem(
            "blender_failed",
            info.get("error", "Blender did not export a model"),
            exitCode=proc.returncode,
            log=tail,
            **detail,
        )
    return info





def _inspect(path, spec, source, target, inputs, job, metadata, info):
    from . import fbx

    staged = Path(job["destination"])
    try:
        report = preflight.inspect(staged, spec)
        if job.get("copyright") and report.get("copyright") != job["copyright"]:
            raise Problem(
                "blender_failed", "The export changed the original copyright notice.", path="/asset/copyright"
            )
        if metadata is not None:
            report["fbx"] = fbx.verify(staged, report, metadata, info, job["animations"])
    except Problem as exc:
        exc.details.update(file=str(target), recipe=str(path))
        raise
    return {
        **report,
        "file": str(target),
        "source": str(source),
        "sourceSha256": inputs["source"],
        "recipe": str(path),
        "recipeSha256": inputs["recipe"],
        "blender": info,
    }


@contextmanager
def _convert(binary, path, spec, source, target, inputs, images=None):
    with tempfile.TemporaryDirectory(prefix="ifscape-blender-", dir=scratch_dir()) as tmp:
        folder = Path(tmp)
        job, metadata = _prepare(folder, spec, source, inputs, images)
        info = _run(binary, folder, job)
        yield Path(job["destination"]), _inspect(path, spec, source, target, inputs, job, metadata, info)


def _install(path, target, previous, staged, output, draft, verify):
    created = False

    def recheck(pending):
        nonlocal created
        if sha256(guard(pending)) != output:
            raise Problem("changed", "The staged GLB changed after inspection. Run again.")
        if draft is not None:
            try:
                locations.install_bytes(guard(path), draft)
            except FileExistsError as exc:
                raise Problem("changed", "A recipe appeared during export. Preview it again.", file=str(path)) from exc
            created = True
        verify()

    try:
        _publish(guard(staged), target, previous, recheck)
    except Exception:
        if created and guard(path).is_file() and path.read_bytes() == draft:
            path.unlink()
        raise


def _present(callback, file, target, report, commit):
    """Keep the staged file alive until Studio accepts or rejects its player trial."""
    if callback is None:
        return commit()
    lock = Lock()
    open_for_commit = True
    result = None

    def publish():
        nonlocal result, open_for_commit
        with lock:
            if not open_for_commit:
                raise Problem("import_closed", "This FBX import is no longer waiting for approval.")
            open_for_commit = False
            result = commit()
            return result

    try:
        callback(file, target, deepcopy(report), publish)
    finally:
        with lock:
            open_for_commit = False
    if result is None:
        raise Problem("import_cancelled", "The staged GLB was not accepted. The original files were kept.")
    return result


def _status(receipt, target, inputs):
    from . import fbx

    saved = None
    if receipt.is_file():
        try:
            record = read_object(receipt)
            digest = record.pop("digest", None)
            if (
                record.get("format") == "ifscape.fbx/1"
                and fingerprint(record) == digest
                and all(isinstance(record.get(k), dict) for k in ("inputs", "fbx", "blender"))
                and isinstance(record.get("warnings"), list)
                and isinstance(record.get("output"), str)
            ):
                saved = record
        except (Problem, OSError):
            pass  # An unreadable cache never authorizes overwriting an existing file.
    current = sha256(target) if target.is_file() else None
    if saved and current == saved["output"]:
        fbx.previous_tool(inputs, saved["inputs"])
    changes, check_only = fbx.differences(saved["inputs"] if saved else {}, inputs)
    if current is None:
        state = "missing"
    elif not saved:
        state = "untracked"
    elif current != saved["output"]:
        state = "modified"
    else:
        state = "stale" if changes else "current"
    delta = {}
    if state == "stale" and check_only:
        delta["checkOnly"] = True
    if "textures" in changes:
        before = saved["inputs"].get("textures", {}) if saved else {}
        if isinstance(before, dict):
            delta["changedTextures"] = sorted(
                k for k in before.keys() | inputs["textures"].keys() if before.get(k) != inputs["textures"].get(k)
            )
    return {"status": state, "changes": changes, "sha256": current, **delta}, saved


def _preview(path, spec, source, target, binary, *, draft=None, member=None):
    from . import fbx, fbx_changes

    if member:
        inputs, images = member.item.inputs, member.item.images
        state, saved = member.state(), None
    else:
        inputs, images = fbx.dependencies(path, spec, source, binary, draft=draft)
        state, saved = _status(fbx.receipt(path, target), target, inputs)
    metadata = (
        saved["fbx"] if saved and state["status"] == "current" else fbx.prepare(source, None, spec, inputs, images)
    )
    return {
        **state,
        "file": str(target),
        "recipe": str(path),
        "source": str(source),
        "sourceSha256": inputs["source"],
        "recipeSha256": inputs["recipe"],
        "blenderReady": binary is not None,
        **(
            {"inputSha256": member.plan.stamp if member else fingerprint(inputs)}
            if binary or state.get("checkOnly")
            else {}
        ),
        **(fbx_changes.preview(spec["output"], target) if state.get("sha256") else {}),
        "fbx": metadata,
    }


def recheck(target, previous, spec):
    _check_destination(target, previous)
    report = preflight.inspect(target, spec)
    _check_destination(target, previous)
    if report["sha256"] != previous:
        raise Problem("changed", "The installed GLB changed during inspection. Run again.", file=str(target))
    return report


def _import(args, binary, path, spec, source, target, recipe_hash, draft, callback, member):
    from . import fbx

    if member:
        inputs, images = member.item.inputs, member.item.images
    else:
        inputs, images = fbx.dependencies(path, spec, source, binary, draft=recipe_hash if draft else None)
    if inputs["recipe"] != recipe_hash:
        raise Problem("changed", "The recipe changed while being read. Run again.")
    reimport = getattr(args, "reimport", False)
    if reimport:
        state, saved = (member.state(), None) if member else _status(fbx.receipt(path, target), target, inputs)
    expected = getattr(args, "expected", None)
    stamp = member.plan.stamp if member else fingerprint(inputs)
    if expected is not None and (not isinstance(expected, str) or stamp != expected.lower()):
        raise Problem("changed", "The FBX inputs changed after preview. Check --status again.")
    previous = args.replace
    if reimport:
        checking = state.get("checkOnly", False)
        if getattr(args, "check_only", False) and (not checking or draft is not None):
            raise Problem("changed", "The selected file now requires conversion. Review the inputs again.")
        if state["status"] in ("untracked", "modified"):
            raise Problem(
                "changed",
                "No matching import. Check the GLB, then use a new output or --replace SHA256.",
                file=str(target),
                **state,
            )
        previous = state["sha256"]
        if not binary and (draft is not None or not (checking or state["status"] == "current" and inputs["blender"])):
            raise Problem("missing_blender", "Set IFSCAPE_BLENDER or pass --blender before converting this FBX.")
        if (state["status"] == "current" or checking) and draft is None:
            report = recheck(target, previous, spec)
            if member:
                report.update(imports=member.plan.name, fbx=fbx.prepare(source, None, spec, inputs, images))
            else:
                report.update(fbx=saved["fbx"], blender=saved["blender"])
                report["warnings"].extend(
                    w for w in saved["warnings"] if isinstance(w, dict) and w.get("stage") == "fbx"
                )
            report.update(
                status="updated" if checking else "current",
                source=str(source),
                sourceSha256=inputs["source"],
                recipe=str(path),
                recipeSha256=inputs["recipe"],
                blenderRuns=0,
            )

            def accept():
                if member and member.plan.pending:
                    member.check()
                    member.plan.save()
                elif not member and checking:
                    latest, _ = fbx.dependencies(path, spec, source, binary)
                    fbx.previous_tool(latest, saved["inputs"])
                    _check_destination(target, previous)
                    if latest != inputs:
                        raise Problem("changed", "Inputs changed during verification. Run again.")
                    _save_receipt(path, target, inputs, report)
                return report

            if checking:
                report["checkOnly"] = True
                # A rules-only verification has no new file. Present it to
                # Studio as an unchanged mount and wait for the same approval.
                return _present(callback, None, target, report, accept)
            return accept()
    _check_destination(target, previous)
    with _convert(binary, path, spec, source, target, inputs, images) as (file, report):
        report["status"] = "updated" if previous else "created"
        if member:
            report["imports"] = member.plan.name

        def verify():
            after, _ = fbx.dependencies(path, spec, source, binary)
            if inputs != after:
                raise Problem(
                    "changed",
                    "An input changed during export. Run again.",
                    changes=sorted(k for k in inputs if inputs[k] != after[k]),
                )
            if previous and previous != report["sha256"]:
                from .fbx_changes import protect

                protect([(spec["output"], target, file)])

        def commit():
            if member:
                member.publish(file, report)
                return report
            _install(path, target, previous, file, report["sha256"], draft, verify)
            _save_receipt(path, target, inputs, report)
            return report

        return _present(callback, file, target, report, commit)


def _save_receipt(path, target, inputs, report):
    from . import fbx

    record = {
        "format": "ifscape.fbx/1",
        "inputs": inputs,
        "output": report["sha256"],
        "fbx": report["fbx"],
        "blender": report["blender"],
        "warnings": report["warnings"],
    }
    try:
        locations.atomic_json(fbx.receipt(path, target), {**record, "digest": fingerprint(record)})
    except (OSError, Problem):
        report["warnings"].append(
            {
                "path": "/output",
                "message": "GLB installed without a local receipt. "
                "Check cache permissions before the next --replace SHA256.",
            }
        )


def executable(path=None):
    """Use a trusted, explicit host path. Never search a project or the working directory."""
    binary = Path(path or os.environ.get("IFSCAPE_BLENDER", ""))
    name = "blender.exe" if os.name == "nt" else "blender"
    if (
        not binary.is_absolute()
        or binary.name.lower() != name
        or binary.drive.startswith("\\\\")
        or not binary.is_file()
    ):
        raise Problem(
            "missing_blender", f"Set IFSCAPE_BLENDER or pass --blender with an absolute path to a trusted local {name}."
        )
    return binary


def _project(project, path):
    if project is None:
        return None
    root = direct_policy().guard_project(project)
    if not path.is_relative_to(root / "art") or path.suffix.lower() != ".json":
        raise Problem("invalid_recipe", "Keep the FBX recipe in this project's art directory.")
    return root


def _draft(path, value):
    spec = preflight.requirements(path, value)
    if path.exists():
        raw = path.read_bytes()
        if fingerprint(parse_object(raw, str(path))) != fingerprint(spec):
            raise Problem("changed", "The recipe differs from the existing file. Choose a new recipe.", file=str(path))
        return spec, digest(raw), None
    # Match project.write_json, including UTF-8 and the trailing LF.
    raw = (json.dumps(value, ensure_ascii=False, allow_nan=False, indent=2) + "\n").encode()
    return spec, digest(raw), raw


def fbx_status(project: Path, recipe: Path, value: dict, binary: Path | None = None, *, imports=None):
    """Preview a Studio recipe without writing a draft or starting Blender."""
    rules = direct_policy()
    path = rules.guard_project(recipe)
    root = _project(project, path)
    if root is None:
        raise Problem("invalid_recipe", "Choose a project before previewing FBX input.")
    spec, recipe_hash, _ = _draft(path, value)
    source, target = _paths(path, spec, root)
    if source.suffix.lower() != ".fbx":
        raise Problem("invalid_recipe", "Choose a binary FBX below the recipe directory.")
    rules.guard_project(target)
    from . import fbx_member

    tool = executable(binary) if binary else None
    member = fbx_member.resolve(path, spec, tool, recipe_hash, root, imports)
    return _preview(path, spec, source, target, tool, draft=recipe_hash, member=member)


def dispatch(args, *, staged=None, draft=None):
    preview = getattr(args, "status", False)
    if preview and getattr(args, "expected", None) is not None:
        raise Problem("invalid_recipe", "Use --expect only when importing a previewed FBX.")
    # Studio has already vetted its binary. A check-only request must never
    # fall back to another program from the process environment.
    binary = executable(args.blender) if args.blender or (draft is None and os.getenv("IFSCAPE_BLENDER")) else None
    rules = direct_policy()
    path = rules.guard_project(args.recipe)
    project = _project(getattr(args, "project", None), path)
    if draft is not None:
        if project is None:
            raise Problem("invalid_recipe", "Choose a project before staging a draft.")
        spec, recipe_hash, draft = _draft(path, draft)
    else:
        if not path.is_file():
            raise Problem("invalid_recipe", "Expected an existing export recipe.", file=str(path))
        raw = path.read_bytes()
        recipe_hash = digest(raw)
        spec = parse_object(raw, str(path))
        if "imports" in spec and project is None and staged is None:
            from . import fbx_batch

            return fbx_batch.dispatch(path, recipe_hash, spec, binary, args)
        preflight.requirements(path, spec)
    imports = getattr(args, "imports", None)
    source, target = _paths(path, spec, project)
    rules.guard_project(target)
    member = None
    if source.suffix.lower() == ".fbx":
        from . import fbx_member

        member = fbx_member.resolve(path, spec, binary, recipe_hash, project, imports)
    elif imports is not None:
        raise Problem("invalid_recipe", "Use --imports with a single FBX recipe.")
    if not preview and not binary and not (source.suffix.lower() == ".fbx" and args.reimport):
        raise Problem("missing_blender", "Set IFSCAPE_BLENDER or pass --blender with a trusted absolute path.")
    if source.suffix.lower() != ".fbx":
        if (
            project is not None
            or preview
            or getattr(args, "reimport", False)
            or getattr(args, "expected", None) is not None
        ):
            raise Problem("invalid_recipe", "Incremental imports require a binary .fbx source.")
        _check_destination(target, args.replace)
        inputs = {"recipe": recipe_hash, "source": sha256(source)}
        with _convert(binary, path, spec, source, target, inputs) as (file, report):

            def verify():
                if sha256(guard(path)) != recipe_hash or sha256(guard(source)) != inputs["source"]:
                    raise Problem("changed", "The recipe or .blend changed during export. Run again.")

            _install(path, target, args.replace, file, report["sha256"], None, verify)
            return report
    if target.exists() and not target.is_file():
        raise Problem("invalid_target", "Choose a file path for the exported GLB.", file=str(target))
    if preview:
        return _preview(path, spec, source, target, binary, draft=recipe_hash, member=member)
    try:
        with ExitStack() as stack:
            if member:
                stack.enter_context(build_lock(member.plan.path))
            stack.enter_context(build_lock(target))
            return _import(args, binary, path, spec, source, target, recipe_hash, draft, staged, member)
    except BuildBusy as exc:
        raise Problem(
            "import_busy", "Another import is writing this GLB. Retry when it finishes.", file=str(target)
        ) from exc
