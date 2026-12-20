"""Explain a production hierarchy or extract it without writing back to its scene."""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import json
import os

from toolchain.projects.prefabs import PrefabLibrary, flatten, instance, origins, source_path
from toolchain.projects.project import Problem, Project, read_object
from toolchain.projects.validate import Check
from toolchain.workspace.workspace import policy


def register(actions):
    parser = actions.add_parser("prefab", help="Inspect or extract a named entity hierarchy", allow_abbrev=False)
    parser.add_argument("project", nargs="?", help="Project path or name")
    parser.add_argument("--scene", help="A scenes/*.json path, defaults to the project entry scene")
    focus = parser.add_mutually_exclusive_group()
    focus.add_argument("--entity", help="Show effective values, contributing files and a reusable subtree")
    focus.add_argument("--name", help="Show one resolved scene prefab")
    parser.add_argument("--out", help="Write a new project-relative assets/*.prefab.json from --entity or --name")
    parser.add_argument(
        "--keep-placement", action="store_true", help="Retain the extracted root's local position and rotation"
    )
    parser.add_argument("--json", action="store_true", default=argparse.SUPPRESS)


def scene_file(project, name):
    path = name or project.game.get("scene")
    if not (
        isinstance(path, str)
        and path.startswith("scenes/")
        and path.endswith(".json")
        and not any(c in path for c in ":\\\0")
        and all(part and not part.startswith(".") for part in path.split("/"))
    ):
        raise Problem("unknown_scene", "Expected a scenes/*.json path.")
    file = policy().guard(project.path / path).resolve()
    if not file.is_relative_to(project.path) or not file.is_file() or file.relative_to(project.path).as_posix() != path:
        raise Problem("unknown_scene", "Missing or non-canonical scene.", scene=path)
    return path, read_object(file)


def write_asset(project, name, tree):
    if not source_path(name) or any(
        os.path.isreserved(x) or x.lower() in {"feedback", "userdata"} for x in name.split("/")
    ):
        raise Problem("bad_output", "Use a new project-relative assets/*.prefab.json file.")
    path = policy().guard(project.path / name)
    if not path.resolve().is_relative_to(project.path / "assets"):
        raise Problem("bad_output", "Prefab destination leaves the project.")
    payload = json.dumps(tree, ensure_ascii=False, allow_nan=False, indent=2) + "\n"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path = policy().guard(path)
        if path.resolve().relative_to(project.path).as_posix() != name:
            raise Problem("bad_output", "Use the canonical path spelling.")
        with path.open("x", encoding="utf-8", newline="\n") as out:
            out.write(payload)
    except FileExistsError as exc:
        raise Problem("exists", "The prefab already exists. Choose another path.", file=name) from exc
    except OSError as exc:
        raise Problem("write_failed", str(exc), file=name) from exc


def extract(parts, root, keep):
    if root not in parts:
        raise Problem("unknown_entity", "Choose an entity authored in the scene.", entity=root)
    underneath = defaultdict(list)
    for key, (_, _, row) in parts.items():
        if parent := row.get("parent"):
            underneath[parent].append(key)
    mapping = {}

    def collect(key, new_id, depth):
        if depth > 32 or len(mapping) >= 4096:
            raise Problem("bad_prefab", "Hierarchy exceeds 32 levels or 4096 nodes.")
        mapping[key] = new_id
        result = {k: v for k, v in parts[key][2].items() if k not in {"id", "parent", "prefab"}}
        if not depth:
            # A socket belongs to the external parent. Keep every internal
            # socket when exporting a whole character with its props.
            result.pop("parentNode", None)
        if not depth and not keep:
            result.pop("position", None)
            result.pop("rotation", None)
        children = {}
        for old in sorted(underneath[key]):
            label = old.rsplit("/", 1)[-1]
            if not label or label in children:
                raise Problem("ambiguous_child", "Use distinct child names within each parent.", entity=key, child=old)
            children[label] = collect(old, new_id + "/" + label, depth + 1)
        if children:
            result["children"] = children
        return result

    return collect(root, root, 0), mapping


def dispatch(args):
    if (args.keep_placement and args.entity is None) or (
        args.out is not None and args.entity is None and args.name is None
    ):
        raise Problem("usage", "--keep-placement requires --entity. --out requires --entity or --name.")
    project = Project.load(args.project)
    file, scene = scene_file(project, args.scene)
    library = PrefabLibrary(project)
    check = Check(project)
    check.file = file
    check.scene(scene, library=library)
    if check.issues:
        raise Problem("invalid_scene", "Repair the scene before extracting a prefab.", issues=check.issues[:16])
    templates = library.resolve(scene.get("prefabs", {}))
    uses = Counter(row["prefab"] for row in scene["entities"] if "prefab" in row)
    out = {
        "schema": "ifscape.prefab/1",
        "action": "prefab",
        "project": project.id,
        "scene": file,
        "sources": sorted(library.files),
        "instances": sum(uses.values()),
    }
    if args.name is not None:
        if args.name not in templates:
            raise Problem("unknown_prefab", "Unknown prefab name.", name=args.name)
        tree = {k: v for k, v in templates[args.name].items() if k not in {"id", "parent", "parentNode"}}
        out["name"] = args.name
    elif args.entity is not None:
        parts = {
            row["id"]: (index, path, row)
            for index, item in enumerate(scene["entities"])
            for path, row in flatten(instance(templates, item))
        }
        tree, mapping = extract(parts, args.entity, args.keep_placement)
        index, path, row = parts[args.entity]
        out.update(
            entity=args.entity,
            effective=row,
            origins=origins(scene, file, index, library, path),
            idMap=mapping,
            rootPlacement={k: row[k] for k in ("position", "rotation", "parent", "parentNode") if k in row},
        )
    else:
        out["prefabs"] = [
            {
                "name": name,
                "nodes": sum(1 for _ in flatten(value)),
                "instances": uses[name],
                "source": scene["prefabs"][name].get("source"),
            }
            for name, value in sorted(templates.items())
        ]
        return out
    # Round-trip the exported shape through exactly the same rules as an authored template.
    baked = library.resolve({"extracted": tree})["extracted"]
    out["nodes"] = sum(1 for _ in flatten(baked))
    if args.out is not None:
        write_asset(project, args.out, baked)
        out.update(file=args.out, declaration={"source": args.out})
    else:
        out["template"] = baked
    return out
