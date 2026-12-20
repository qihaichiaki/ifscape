"""Inspect additive scene coverage or derive an editable partition from a static set."""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import math
import os
from pathlib import Path
import tempfile

from toolchain.projects.partition import number
from toolchain.projects.prefabs import PrefabLibrary, flatten, instance
from toolchain.projects.project import Problem, Project, write_json
from toolchain.projects.validate import Check
from toolchain.workspace.workspace import policy

from .prefab import scene_file


def register(actions):
    p = actions.add_parser(
        "partition", help="Query scene cells or split static 3D hierarchies into new files", allow_abbrev=False
    )
    p.add_argument("project", nargs="?", help="Project path or name")
    p.add_argument("--scene", help="Source scenes/*.json, defaults to the project entry")
    p.add_argument(
        "--at",
        nargs=3,
        type=float,
        action="append",
        metavar=("X", "Y", "Z"),
        help="Predict occupancy at this world position (repeatable)",
    )
    p.add_argument("--cell", help="Inspect a cell by id")
    p.add_argument("--grid", type=float, help="Preview a split along X/Z using this tile size in metres")
    p.add_argument("--rebase", action="store_true", help="Recenter each split scene around the tile origin")
    p.add_argument("--root", action="append", default=[], help="Only split this named static hierarchy (repeatable)")
    p.add_argument(
        "--keep", action="append", default=[], help="Leave this hierarchy in the persistent scene (repeatable)"
    )
    p.add_argument("--follow", help="Persistent entity, default is the camera")
    p.add_argument("--padding", type=float, help="Pad cell bounds in metres around the root grid")
    p.add_argument("--load-distance", type=float, help="Distance to load outside the bounds (default 32 m)")
    p.add_argument("--out", help="Publish a split to a NEW directory scenes/<name>. Never edits game.json")
    p.add_argument("--full", action="store_true", help="List all cells and the complete qualified id mapping")
    p.add_argument("--json", action="store_true", default=argparse.SUPPRESS)


def summary(spec, points, select, full):
    load = spec.get("loadDistance", 32)
    keep = spec.get("keepDistance", load + 8)
    prepare = spec.get("prepareDistance", keep + 16)
    cells = spec["cells"]
    roots = Counter(c["scene"] for c in cells)
    result = dict(
        count=len(cells),
        sources=len(roots),
        follow=spec.get("follow", ""),
        loadDistance=load,
        keepDistance=keep,
        prepareDistance=prepare,
        prefetchMiB=spec.get("prefetchMiB", 64),
    )
    hits = []
    totals = Counter()
    for slot, row in enumerate(cells):
        origin = row.get("origin", [0] * 3)
        center = row.get("center", [0] * 3)
        size = row.get("size", [0] * 3)
        low = [a + b - r / 2 for a, b, r in zip(origin, center, size)]
        high = [a + b + r / 2 for a, b, r in zip(origin, center, size)]
        if points:
            distance = min(
                math.hypot(*(max(0, lo - x, x - hi) for lo, x, hi in zip(low, point, high))) for point in points
            )
            band = (
                "load"
                if distance <= load
                else "keep"
                if distance <= keep
                else "prepare"
                if distance <= prepare
                else "outside"
            )
            totals[band] += 1
            if band == "outside" and not full and not select:
                continue
        if select is not None and row["id"] != select:
            continue
        entry = {**row, "slot": slot, "min": low, "max": high}
        if points:
            entry.update(distance=distance, band=band)
        hits.append(entry)
    if select is not None and not hits:
        raise Problem("unknown_cell", "No such cell in this scene.", cell=select)
    hits.sort(key=lambda h: (h.get("distance", 0), h["id"]))
    result["cells"] = hits if full else hits[:24]
    if len(hits) > len(result["cells"]):
        result["omitted"] = len(hits) - len(result["cells"])
    if points:
        result["bands"] = {name: totals[name] for name in ("load", "keep", "prepare", "outside")}
    if full:
        result["instances"] = dict(sorted(roots.items()))
    return result


def static(nodes):
    if not any(
        any(k in n for k in ("mesh", "light", "particles3d", "decal", "probe", "body3d", "acousticZone", "emitter3d"))
        for n in nodes
    ):
        return False
    return all(
        "sprite" not in n
        and "body2d" not in n
        and n.get("body3d", {}).get("type", "static") == "static"
        and not n.get("mesh", {}).get("animation")
        for n in nodes
    )


def groups(scene, library):
    recipes = library.resolve(scene.get("prefabs", {}))
    nodes = {e["id"]: e for item in scene["entities"] for _, e in flatten(instance(recipes, item))}
    roots = {}
    for name, node in nodes.items():
        path = []
        current = name
        while current not in roots and nodes[current].get("parent"):
            path.append(current)
            current = nodes[current]["parent"]
        root = roots.setdefault(current, current)
        for key in path:
            roots[key] = root
    members = defaultdict(list)
    for key, node in nodes.items():
        members[roots[key]].append(node)
    return nodes, roots, members


def split(args, scene, library):
    grid = args.grid
    padding = 0 if args.padding is None else args.padding
    distance = 32 if args.load_distance is None else args.load_distance
    if (
        not all(map(number, (grid, padding, distance)))
        or not 0.1 <= grid <= 1e7
        or not 0 <= padding <= 1e7
        or not 0 <= distance <= 1e7
    ):
        raise Problem("bad_grid", "Use 0.1..10000000 for --grid and 0..10000000 for padding and distance.")
    if "partition" in scene:
        raise Problem("bad_grid", "Choose a standalone scene to split.")
    nodes, roots, members = groups(scene, library)
    for key in args.root + args.keep + ([args.follow] if args.follow else []):
        if key not in nodes:
            raise Problem("unknown_entity", "Unknown scene entity.", entity=key)
    requested = {roots[k] for k in args.root}
    stay = {roots[k] for k in args.keep}
    # Keep both sides of authored joint frames together. A static endpoint
    # must not unload independently of its persistent dynamic partner.
    for joint in scene.get("joints3d", ()):
        stay.update((roots[joint["a"]], roots[joint["b"]]))
    if args.follow:
        stay.add(roots[args.follow])
    chosen = {}
    bins = defaultdict(list)
    for key, group in members.items():
        if requested and key not in requested:
            continue
        if key in stay or not static(group):
            if key in requested:
                raise Problem(
                    "bad_grid",
                    "Requested hierarchy must be static, 3D and independent of --keep and --follow.",
                    entity=key,
                )
            continue
        if not requested and any(e.get("properties") for e in group):
            continue
        x, y, z = nodes[key].get("position", [0, 0, 0])
        i, j = math.floor(x / grid), math.floor(z / grid)
        if max(abs(i), abs(j)) > 2**30:
            raise Problem("bad_grid", "World position exceeds supported tile range.", entity=key)
        chosen[key] = (i, j)
        bins[i, j].append(y)
    if not chosen:
        raise Problem("empty_split", "No eligible hierarchy. Try --root with a static 3D entity.")
    documents = {}
    folder = args.out or "scenes/<new>"
    catalog = []
    tiles = {}
    for (i, j), heights in sorted(bins.items()):
        label = f"cell_{i}_{j}"
        floor, ceiling = min(heights), max(heights)
        x, z = (i + 0.5) * grid, (j + 0.5) * grid
        # Leave authored floats unchanged unless local coordinates were
        # explicitly requested. Subtracting the cell center then re-adding it
        # in the player can shift a wall or the lip of a step by a few ulps.
        origin = [x, 0, z] if args.rebase else [0, 0, 0]
        row = dict(
            id=label,
            scene=f"{folder}/{label}.json",
            origin=origin,
            size=[grid + 2 * padding, ceiling - floor + 2 * padding, grid + 2 * padding],
            center=[x - origin[0], (floor + ceiling) * 0.5, z - origin[2]],
        )
        if len(row["scene"].encode("utf-8")) > 240:
            raise Problem("bad_output", "Choose a shorter output directory name.")
        tiles[i, j] = row
        catalog.append(row)
        documents[label + ".json"] = dict(name=label, entities=[])
    persistent = {**scene, "entities": [], "partition": dict(cells=catalog, loadDistance=distance)}
    if args.follow:
        persistent["partition"]["follow"] = args.follow
    documents["main.json"] = persistent
    mapping = {}
    prefixes = {c["id"] for c in catalog}
    for name, key in roots.items():
        if key in chosen:
            mapping[name] = tiles[chosen[key]]["id"] + "/" + name
        elif "/" in name and name.partition("/")[0] in prefixes:
            raise Problem("bad_grid", "A persistent id already uses a generated cell prefix.", entity=name)
    for item in scene["entities"]:
        name = item["id"]
        key = roots[name]
        if key not in chosen:
            persistent["entities"].append(item)
            continue
        cell = tiles[chosen[key]]
        target = documents[cell["id"] + ".json"]
        if args.rebase and key == name:
            local = [v - o for v, o in zip(nodes[key].get("position", [0, 0, 0]), cell["origin"])]
            item = {**item, "position": local}
        target["entities"].append(item)
        if "prefab" in item:
            f = item["prefab"]
            target.setdefault("prefabs", {})[f] = scene["prefabs"][f]
    return documents, mapping, len(chosen)


def publish(project, name, documents):
    parts = name.split("/")
    if (
        len(parts) != 2
        or parts[0] != "scenes"
        or not parts[1]
        or parts[1].startswith(".")
        or parts[1].endswith((" ", "."))
        or any(c in parts[1] for c in '<>:"\\|?*\0')
        or os.path.isreserved(parts[1])
        or parts[1].casefold() in {"userdata", "feedback", "__pycache__"}
    ):
        raise Problem("bad_output", "Choose a new project-relative directory scenes/<name>.")
    rules = policy()
    dest = rules.guard_project(project.path / name)
    if dest.parent != project.path / "scenes":
        raise Problem("bad_output", "Unexpected partition destination.")
    if dest.exists() or dest.is_symlink():
        raise Problem("exists", "Partition output already exists.", path=name)
    try:
        # Publish a complete set in one same-volume Windows rename. Nothing
        # points to this directory from the game until the author chooses it.
        with tempfile.TemporaryDirectory(prefix=".ifscape-cells-", dir=dest.parent) as temp:
            pending = Path(temp) / "world"
            for file, data in documents.items():
                write_json(pending / file, data)
            if rules.guard_project(dest) != dest or dest.exists() or dest.is_symlink():
                raise Problem("exists", "Partition output already exists.", path=name)
            pending.rename(dest)
    except OSError as exc:
        raise Problem("write_failed", "Could not publish scene cells.", path=name, detail=str(exc)) from exc


def dispatch(args):
    project = Project.load(args.project)
    name, scene = scene_file(project, args.scene)
    library = PrefabLibrary(project)
    check = Check(project)
    check.file = name
    check.scene(scene, library=library)
    if check.issues:
        raise Problem("invalid_scene", "Repair scene errors before planning cells.", issues=check.issues[:16])
    if args.at and any(not all(map(number, pt)) for pt in args.at):
        raise Problem("bad_position", "Use finite world coordinates for --at.")
    out = dict(schema="ifscape.partition/1", action="partition", project=project.id, scene=name)
    if args.grid is None:
        if (
            args.root
            or args.keep
            or args.rebase
            or any(x is not None for x in (args.out, args.follow, args.padding, args.load_distance))
        ):
            raise Problem("usage", "Splitting and publishing require --grid.")
        if "partition" not in scene:
            raise Problem("no_partition", "No partition. Preview static cells with --grid.")
        return {**out, **summary(scene["partition"], args.at, args.cell, args.full)}
    documents, ids, moved = split(args, scene, library)
    out.update(summary(documents["main.json"]["partition"], args.at, args.cell, args.full))
    out.update(
        movedRoots=moved,
        movedNodes=len(ids),
        persistentRoots=sum(not e.get("parent") for e in documents["main.json"]["entities"]),
        grid=args.grid,
        rebased=args.rebase,
        preview=args.out is None,
    )
    if args.full:
        out["idMap"] = ids
    if args.out is not None:
        publish(project, args.out, documents)
        out.update(entry=args.out + "/main.json", files=len(documents))
    return out
