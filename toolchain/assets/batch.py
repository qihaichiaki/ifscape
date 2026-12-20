"""Derive a new scene and one resident instance stream from explicitly selected static decorations."""

from __future__ import annotations

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import tempfile

from toolchain.projects.prefabs import PrefabLibrary, flatten, instance
from toolchain.projects.project import Problem, Project
from toolchain.projects.validate import Check
from toolchain.workspace.workspace import policy

from .instances import compile_instances
from .prefab import scene_file

FIELDS = {"id", "prefab", "parent", "position", "rotation", "scale", "visible", "mesh", "properties"}


def register(actions):
    p = actions.add_parser(
        "batch", help="Plan or derive an instanced scene from repeated static meshes", allow_abbrev=False
    )
    p.add_argument("project", nargs="?", help="Project path or name")
    p.add_argument("--scene", help="Source scenes/*.json, defaults to the entry scene")
    group = p.add_mutually_exclusive_group(required=True)
    group.add_argument("--prefix", help="Select authored entity IDs starting with this literal prefix")
    group.add_argument("--prefab", help="Select all authored instances of this scene prefab")
    p.add_argument("--id", required=True, help="New, distinct entity ID for the group")
    p.add_argument("--cluster-size", type=int, default=64, help="Placements per culling cluster (default 64)")
    p.add_argument("--out", help="Write NEW scenes/<name>.json and assets/instances/<name>.instances")
    p.add_argument("--full", action="store_true", help="Include packed index to original entity ID mapping")
    p.add_argument("--json", action="store_true", default=argparse.SUPPRESS)


def _paths(project, name):
    pieces = name.split("/")
    if (
        len(pieces) < 2
        or pieces[0] != "scenes"
        or not name.endswith(".json")
        or any(
            not part
            or part.startswith(".")
            or part.endswith((" ", "."))
            or any(c in part for c in '<>:"\\|?*\0')
            or os.path.isreserved(part)
            or part.casefold() in {"userdata", "feedback", "__pycache__"}
            for part in pieces
        )
    ):
        raise Problem("bad_output", "Choose a new scene under scenes/ with a .json suffix.")
    asset = "assets/instances/" + name[len("scenes/") : -5] + ".instances"
    if len(asset.encode("utf-8", "replace")) > 240:
        raise Problem("bad_output", "Shorten the output name to fit the 240-byte asset path.")
    for filename in (asset, name):
        path = policy().guard_project(project.path / filename)
        if path.resolve().relative_to(project.path).as_posix() != filename:
            raise Problem("bad_output", "Use canonical project paths.", file=filename)
        if path.exists() or path.is_symlink():
            raise Problem("exists", "Choose a new scene and placement path.", file=filename)
    return asset


def _publish(project, files):
    # Stage both complete files first. Publish geometry before the referencing
    # scene. Never replace an existing file or roll back another writer's output.
    rules = policy()
    published = []
    try:
        with tempfile.TemporaryDirectory(prefix=".ifscape-batch-", dir=project.path) as folder:
            pending = []
            for i, (name, data) in enumerate(files):
                source = Path(folder) / str(i)
                source.write_bytes(data)
                dest = rules.guard_project(project.path / name)
                dest.parent.mkdir(parents=True, exist_ok=True)
                pending.append((source, dest, name))
            for source, dest, name in pending:
                if rules.guard_project(dest).resolve().relative_to(project.path).as_posix() != name:
                    raise Problem("bad_output", "Output path changed during publication.", file=name)
                info = source.stat()
                if os.name == "nt":
                    source.rename(dest)
                else:
                    os.link(source, dest)
                published.append((dest, info))
    except (OSError, Problem, ValueError) as exc:
        for file, info in reversed(published):
            try:
                current = rules.guard_project(file).lstat()
                if os.path.samestat(current, info) and current.st_mtime_ns == info.st_mtime_ns:
                    file.unlink()
            except (OSError, Problem):
                pass
        if isinstance(exc, Problem):
            raise
        raise Problem("write_failed", "Could not publish a new placement pair.", detail=str(exc)) from exc


def _placement(row):
    label = row["id"]
    if (
        row.keys() - FIELDS
        or row.get("properties")
        or not row.get("visible", True)
        or not row.get("mesh")
        or row["mesh"].get("instances")
    ):
        raise Problem("not_decoration", "Select visible mesh leaves without gameplay data or children.", entity=label)
    mesh = row["mesh"].copy()
    position = {k: row[k] for k in ("position", "rotation", "scale") if k in row}
    color = mesh.get("color")
    if isinstance(color, str):
        rgb = color.lstrip("#")
        if len(rgb) == 8 and rgb[6:].lower() != "ff":
            raise Problem("not_decoration", "Use opaque tints.", entity=label)
        position["color"] = rgb[:6]
        del mesh["color"]
    # A floating-point tint is retained on the shared mesh, never rounded to bytes.
    return mesh, position


def dispatch(args):
    if not (args.prefix or args.prefab) or not args.id.strip() or any(c in args.id for c in "/\\\0"):
        raise Problem("usage", "Use a nonempty selection and a new group ID without path separators.")
    project = Project.load(args.project)
    name, doc = scene_file(project, args.scene)
    library = PrefabLibrary(project)
    check = Check(project)
    check.file = name
    check.scene(doc, library=library)
    if check.issues:
        raise Problem("invalid_scene", "Repair the source scene first.", issues=check.issues[:16])
    recipes = library.resolve(doc.get("prefabs", {}))
    children = set()
    ids = []
    rows = []
    shared, parent = None, ""
    kept = []
    insert = 0
    for item in doc["entities"]:
        row = instance(recipes, item)
        for _, source in flatten(row):
            if source["id"] == args.id:
                raise Problem("duplicate_id", "Choose an unused group ID.", entity=args.id)
            if source.get("parent"):
                children.add(source["parent"])
        matches = item["id"].startswith(args.prefix) if args.prefix else item.get("prefab") == args.prefab
        if not matches:
            kept.append(item)
            continue
        mesh, placement = _placement(row)
        if shared is None:
            shared, parent, insert = mesh, row.get("parent", ""), len(kept)
        if parent != row.get("parent", "") or mesh != shared:
            raise Problem(
                "inconsistent_mesh",
                "Use the same parent, mesh and material settings throughout.",
                first=ids[0],
                entity=row["id"],
            )
        ids.append(row["id"])
        rows.append(placement)
    if len(rows) < 2:
        raise Problem("no_batch", "Select at least two authored decorations.", matches=len(rows))
    follow = doc.get("partition", {}).get("follow")
    for key in ids:
        if key in children or key == follow:
            raise Problem("referenced_entity", "Keep scene parents and partition followers as entities.", entity=key)

    asset = _paths(project, args.out) if args.out is not None else "assets/instances/preview.instances"
    mesh = {**shared, "instances": asset}
    check.instances("/mesh", mesh, planned=True)
    for model in check.instance_selections:
        check.file = model
        path = policy().guard_project(project.path / model)
        check.asset(path, size=path.stat().st_size)
    if check.issues:
        raise Problem("not_decoration", "Use a rigid opaque or cutout model.", issues=check.issues[:16])
    order = [] if args.full else None
    try:
        packed = compile_instances(rows, args.cluster_size, order=order)
    except ValueError as exc:
        raise Problem("bad_instances", str(exc)) from exc
    root = dict(id=args.id, mesh=mesh)
    if parent:
        root["parent"] = parent
    kept.insert(insert, root)
    count = len(rows)
    report = dict(
        schema="ifscape.batch/1",
        project=project.id,
        scene=name,
        id=args.id,
        parent=parent,
        count=count,
        clusterSize=args.cluster_size,
        clusters=(count + args.cluster_size - 1) // args.cluster_size,
        entitiesBefore=len(doc["entities"]),
        entitiesAfter=len(kept),
        model=shared["model"],
        fileBytes=len(packed),
        gpuBytes=count * 64,
        sha256=sha256(packed).hexdigest(),
        exampleIds=ids[:6],
        warning="The derived scene replaces these entity IDs. Check scripts and tracks that use them.",
    )
    if order is not None:
        report["packedIds"] = [ids[i] for i in order]
    if args.out is not None:
        data = json.dumps({**doc, "entities": kept}, ensure_ascii=False, allow_nan=False, indent=2) + "\n"
        _publish(project, [(asset, packed), (args.out, data.encode())])
        report.update(output=args.out, asset=asset)
    return report
