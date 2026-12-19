"""One reproducible Blender export. Stage, inspect, then publish a complete GLB."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

from toolchain.build.package import sha256
from toolchain.projects.project import Problem, check_folder_name, read_object, scratch_dir, write_json
from toolchain.workspace.workspace import guard

from . import preflight


def register(actions):
    parser = actions.add_parser("blender", allow_abbrev=False,
                                help="Export a trusted .blend through a checked GLB recipe")
    parser.add_argument("recipe", type=Path)
    parser.add_argument("--blender", type=Path, required=True, help="Absolute path to the local Blender executable")
    parser.add_argument("--replace", metavar="SHA256", help="Only replace a GLB matching this previous digest")
    parser.add_argument("--json", action="store_true", default=argparse.SUPPRESS)


def _paths(recipe, spec):
    root = next((d for d in recipe.parents if (d / "game.json").is_file()), recipe.parent)
    paths = []
    for key, suffix, base in (("source", ".blend", recipe.parent), ("output", ".glb", root)):
        raw = spec.get(key, "")
        parts = raw.split("/")
        if (Path(raw).suffix.lower() != suffix or "\\" in raw or any(p in ("", ".", "..") for p in parts)
                or (key == "output" and parts[0] != "assets")):
            example = "bird.blend" if key == "source" else "assets/bird.glb"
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


def _publish(staged, target, previous):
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
    script = Path(__file__).with_name("blender_export.py").resolve()
    cmd = [binary, "--background", "--factory-startup", "--disable-autoexec",
           "--python-exit-code", "1", "--python", script, "--", folder]
    env = dict(os.environ, TEMP=str(folder), TMP=str(folder), TMPDIR=str(folder),
               BLENDER_USER_CONFIG=str(folder / "config"), BLENDER_USER_SCRIPTS=str(folder / "scripts"))
    log = folder / "blender.log"
    with log.open("wb") as stream:
        try:
            proc = subprocess.run(cmd, cwd=folder, env=env, stdin=subprocess.DEVNULL, stdout=stream,
                                  stderr=subprocess.STDOUT, check=False)
        except OSError as exc:
            raise Problem("blender_failed", f"Cannot start Blender: {exc}") from exc
    status = folder / "status.json"
    info = read_object(status) if status.is_file() else {}
    if proc.returncode or not info or "error" in info or not Path(job["destination"]).is_file():
        with log.open("rb") as stream:
            stream.seek(max(0, log.stat().st_size - 4096))
            tail = stream.read().decode("utf-8", errors="replace")
        raise Problem("blender_failed", info.get("error", "Blender did not export a model"),
                      exitCode=proc.returncode, log=tail)
    return info


def dispatch(args):
    binary = args.blender
    name = "blender.exe" if os.name == "nt" else "blender"
    if (not binary.is_absolute() or binary.name.lower() != name
            or binary.drive.startswith("\\\\") or not binary.is_file()):
        raise Problem("missing_blender", f"Specify an absolute path to a trusted local {name}.")
    path = guard(args.recipe)
    if not path.is_file():
        raise Problem("invalid_recipe", "Expected an existing export recipe.", file=str(path))
    recipe_hash = sha256(path)
    spec = preflight.recipe(path)
    source, target = _paths(path, spec)
    _check_destination(target, args.replace)
    original = sha256(source)
    with tempfile.TemporaryDirectory(prefix="ifscape-blender-", dir=scratch_dir()) as tmp:
        folder = Path(tmp)
        staged = folder / "model.glb"
        job = {"source": str(source), "destination": str(staged), "collection": spec.get("collection"),
               "animations": spec.get("animations", "actions")}
        info = _run(binary, folder, job)
        try:
            report = preflight.inspect(staged, spec)
        except Problem as exc:
            exc.details.update(file=str(target), recipe=str(path))
            raise
        if sha256(guard(path)) != recipe_hash or sha256(guard(source)) != original:
            raise Problem("changed", "The recipe or .blend changed during export. Run again.")
        _publish(staged, target, args.replace)
    return {**report, "file": str(target), "source": str(source), "sourceSha256": original,
            "recipe": str(path), "recipeSha256": recipe_hash, "blender": info}
