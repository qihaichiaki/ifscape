"""Explain asset dependencies, duplicate bytes and real player observations."""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict, deque
from pathlib import Path

from toolchain.build.content import ordered_map, sha256
from toolchain.projects.project import Problem, Project, read_object
from toolchain.workspace.workspace import guard
from .dependencies import Dependencies


def register(actions):
    p = actions.add_parser("audit", help="Trace project assets, source bytes and observed reads", allow_abbrev=False)
    p.add_argument("project", nargs="?", help="Project id or directory, defaults to cwd")
    focus = p.add_mutually_exclusive_group()
    focus.add_argument("--why", metavar="PATH", help="Show paths to an asset, including missing dependencies")
    focus.add_argument("--scene", help="Focus on a scene path and its declared assets")
    p.add_argument("--observed", type=Path, action="append", default=[], help="Full inspect --report JSON, repeatable")
    p.add_argument("--top", type=int, default=6, help="Limit each ranked list to 1..100 rows")
    p.add_argument("--full", action="store_true", help="Include complete lists and the source reference graph")
    p.add_argument("--max-bytes", type=int, help="Fail above this uncompressed assets/ byte total")
    p.add_argument(
        "--imports",
        action="append",
        metavar="art/imports.json",
        help="verify a selected FBX import set and its source files without Blender (repeatable)",
    )
    p.add_argument("--json", action="store_true", default=argparse.SUPPRESS)


def observations(graph, reports):
    """Report only observed cache entries, without interpreting arbitrary game state."""
    observed = defaultdict(set)
    changed = set()
    checksums = {}
    for report in reports:
        doc = read_object(guard(report.absolute()))
        if doc.get("project") != graph.project.id or doc.get("ok") is not True:
            raise Problem("bad_observation", "Use a successful --report from this project.", file=str(report))
        snapshots = doc.get("snapshots", [])
        if not isinstance(snapshots, list) or not all(isinstance(row, dict) for row in snapshots):
            raise Problem("bad_observation", "Invalid snapshot list.", file=str(report))
        for state in [*(row.get("state") for row in snapshots), doc.get("final")]:
            if not isinstance(state, dict):
                raise Problem("bad_observation", "Expected a full --report with a final state.", file=str(report))
            scene, resources = state.get("scene"), state.get("resources")
            files = resources.get("files") if isinstance(resources, dict) else None
            if not isinstance(scene, str) or not isinstance(files, dict):
                raise Problem("bad_observation", "The report lacks scene or resources.files.", file=str(report))
            known = observed[scene]
            for name, size in files.items():
                if not name.startswith("assets/"):
                    continue
                if type(size) is not int or size < 0:
                    raise Problem("bad_observation", "Invalid cached asset size.", file=str(report))
                if size != graph.sizes.get(name):
                    changed.add(name)
                else:
                    known.add(name)
            # Cooked 3D textures can bypass the original byte cache entirely.
            # Only open files already enumerated by the project, never a path
            # supplied by a report. The glTF file records its embedded images.
            gpu = resources.get("gpu")
            cooked = gpu.get("cookedTextures") if isinstance(gpu, dict) else None
            sources = cooked.get("sources", {}) if isinstance(cooked, dict) else {}
            if not isinstance(sources, dict):
                raise Problem("bad_observation", "Invalid cooked texture list.", file=str(report))
            for name, digest in sources.items():
                if not name.startswith("assets/") or not isinstance(digest, str):
                    raise Problem("bad_observation", "Invalid texture origin.", file=str(report))
                container, sep, index = name.rpartition("#")
                if sep and index.isdecimal() and container.lower().endswith((".glb", ".gltf")):
                    continue
                if name in graph.assets and name not in checksums:
                    checksums[name] = sha256(graph.files[name])
                if checksums.get(name) != digest:
                    changed.add(name)
                else:
                    known.add(name)
    return observed, changed


def duplicates(graph):
    # Only files of matching length need a digest. A duplicate can still be
    # intentional, or have relative dependencies in a different folder.
    counts = Counter(graph.sizes[name] for name in graph.assets)
    candidates = sorted(name for name in graph.assets if counts[graph.sizes[name]] > 1)
    groups = defaultdict(list)
    for name, digest in ordered_map(lambda path: (path, sha256(graph.files[path])), candidates):
        groups[digest].append(name)
    rows = [
        {"sha256": digest, "paths": names, "extraBytes": (len(names) - 1) * graph.sizes[names[0]]}
        for digest, names in groups.items()
        if len(names) > 1
    ]
    return sorted(rows, key=lambda row: (-row["extraBytes"], row["paths"]))


class Audit:
    def __init__(self, graph: Dependencies, observed, mismatches, *, top):
        self.g = graph
        self.observed = observed
        self.seen = set().union(*observed.values())
        self.mismatches = mismatches
        self.top = top
        self.shared = graph.reachable(graph.shared, cross_scenes=False)
        self.roots = {scene: graph.reachable([scene], cross_scenes=False) for scene in sorted(graph.scenes)}
        self.by_scene = dict(self.roots)
        for scene, children in graph.cells.items():
            # Cell contents are additional dependencies of this level. A
            # portal into a different level must still remain independent.
            self.by_scene[scene] = self.roots[scene].union(*(self.roots.get(c, set()) for c in children))
        self.frequency = Counter(name for names in self.by_scene.values() for name in names)
        self.linked = graph.reachable({"game.json", *graph.scenes, *graph.code})

    def size(self, names):
        return sum(self.g.sizes[name] for name in names)

    def ranked(self, names):
        return sorted(names, key=lambda name: (-self.g.sizes[name], name))

    def group(self, names):
        largest = self.ranked(names)[: self.top]
        return {
            "files": len(names),
            "bytes": self.size(names),
            "largest": [{"file": name, "bytes": self.g.sizes[name]} for name in largest],
        }

    def scene(self, name, *, detail=False):
        local = self.by_scene[name]
        unique = {item for item in local - self.shared if self.frequency[item] == 1}
        data = {
            "scene": name,
            "files": len(local),
            "linkedBytes": self.size(local),
            "withCommonBytes": self.size(local | self.shared),
            "exclusiveBytes": self.size(unique),
        }
        if detail:
            data.update(linked=self.group(local), common=self.group(self.shared), exclusive=self.group(unique))
        if name in self.g.cells:
            cells = self.g.cells[name]
            base = self.roots[name] | self.shared
            data["partition"] = {
                "sourceScenes": len(cells),
                "persistentBytes": self.size(base),
                "cellOnlyBytes": self.size(local - base),
            }
        if name in self.observed:
            seen = self.observed[name]
            data["observedBytes"] = self.size(seen)
            if detail:
                data.update(observed=self.group(seen), observedBeyondScene=self.group(seen - local - self.shared))
        return data

    def why(self, name):
        g = self.g
        if name not in g.files and name not in g.reverse and name not in self.mismatches:
            raise Problem("unknown_resource", "Use a project-relative file or referenced target.", target=name)
        # One shortest path per source, even when data files refer to each other.
        queue, next_edge = deque([name]), {}
        seen = {name}
        while queue:
            current = queue.popleft()
            for edge in sorted(g.reverse.get(current, ())):
                if edge.source not in seen:
                    seen.add(edge.source)
                    next_edge[edge.source] = edge
                    queue.append(edge.source)
        starts = g.scenes | g.code | {"game.json"}
        paths = []
        for source in sorted(starts.intersection(next_edge))[: self.top]:
            chain = []
            while source != name:
                edge = next_edge[source]
                chain.append(edge.json())
                source = edge.target
            paths.append(chain)
        direct = sorted(g.reverse.get(name, ()))
        return {
            "target": name,
            "bytes": g.sizes.get(name),
            "directCount": len(direct),
            "references": [e.json() for e in direct[: self.top]],
            "paths": paths,
            "common": name in self.shared,
            "scenes": [s for s, local in self.by_scene.items() if name in local],
            "observedIn": sorted(s for s, cache in self.observed.items() if name in cache),
            "sizeMismatch": name in self.mismatches,
            "hints": [e.json() for e in sorted(g.prefixes) if name.startswith(e.target)][: self.top],
        }

    def summary(self):
        g = self.g
        scenes = [self.scene(scene) for scene in self.by_scene]
        scenes.sort(key=lambda row: (-row["withCommonBytes"], row["scene"]))
        copies = duplicates(g)
        kinds = defaultdict(set)
        for name in g.assets:
            kinds[g.files[name].suffix.lower()].add(name)
        unlinked = g.assets - self.linked - self.seen
        return {
            "assets": self.group(g.assets),
            "types": [
                {"extension": ext, "files": len(names), "bytes": self.size(names)}
                for ext, names in sorted(kinds.items(), key=lambda pair: (-self.size(pair[1]), pair[0]))
            ],
            "common": self.group(self.shared),
            "sceneCount": len(scenes),
            "scenes": scenes[: self.top],
            "duplicates": {
                "groups": len(copies),
                "extraBytes": sum(row["extraBytes"] for row in copies),
                "matches": copies[: self.top],
            },
            "dynamicCount": len(g.prefixes),
            "hints": [e.json() for e in sorted(g.prefixes)[: self.top]],
            "noEvidence": self.group(unlinked),
            "caution": "Static references and observed caches are partial evidence. Do not infer safe deletions.",
        }


def dispatch(args):
    if not 1 <= args.top <= 100 or (args.max_bytes is not None and args.max_bytes < 0):
        raise Problem("usage", "Use --top 1..100 and a non-negative --max-bytes.")
    project = Project.load(args.project)
    try:
        graph = Dependencies(project)
    except (OSError, ValueError) as exc:
        raise Problem("invalid_inventory", str(exc)) from exc
    observed, mismatches = observations(graph, args.observed)
    top = None if args.full else args.top
    audit = Audit(graph, observed, mismatches, top=top)
    missing = sorted(e for e in graph.references if e.target not in graph.files)
    output = {
        "action": "audit",
        "schema": "ifscape.asset-audit/1",
        "project": project.id,
        "missingCount": len(missing),
        "missing": [edge.json() for edge in missing[:top]],
        "issueCount": len(graph.issues),
        "issues": graph.issues[:top],
    }
    if args.why is not None:
        output["why"] = audit.why(args.why)
    elif args.scene is not None:
        if args.scene not in graph.scenes:
            raise Problem("unknown_scene", "Use a scenes/*.json path from this project.", scene=args.scene)
        output["scene"] = audit.scene(args.scene, detail=True)
    else:
        output.update(audit.summary())
    if observed:
        output["runtime"] = {
            "reports": len(args.observed),
            "matchedBy": "projectId+path+bytes",
            "observed": audit.group(audit.seen),
            "observedOnly": audit.group(audit.seen - audit.linked),
            "mismatchCount": len(mismatches),
            "mismatches": sorted(mismatches)[:top],
            "unknownScenes": sorted(set(observed) - graph.scenes)[:top],
        }
    if args.full:
        output["files"] = graph.sizes
        output["edges"] = [e.json() for e in sorted(graph.references)]
        if observed:
            output["runtime"]["scenes"] = {s: sorted(cache) for s, cache in sorted(observed.items())}
    if args.max_bytes is not None:
        actual = audit.size(graph.assets)
        output.update(
            ok=actual <= args.max_bytes,
            budget={"maxBytes": args.max_bytes, "actualBytes": actual, "overBytes": max(0, actual - args.max_bytes)},
        )
    if getattr(args, "imports", None):
        from .import_audit import ImportAudit

        review = ImportAudit(project, args.imports)
        output["imports"] = review.report(audit=audit, top=top)
        output["ok"] = output.get("ok", True) and not review.issues
        if args.why:
            source = review.outputs.get(args.why.casefold())
            if source and source["output"] == args.why:
                output["why"]["import"] = source
    return output
