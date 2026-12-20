"""Check additive scene cells without visiting any path outside the project."""

from __future__ import annotations

from toolchain.projects.project import Problem


def number(value):
    return type(value) in (int, float) and -3.4e38 <= value <= 3.4e38


def cell_id(value):
    return isinstance(value, str) and value not in ("", ".", "..") and not any(c in value for c in "/\\\0")


def check_partition(check, value, locations):
    base = "/partition"

    def fields(obj, where, allowed):
        if not isinstance(obj, dict):
            check.issue(where, "expected an object")
            return False
        for key in obj.keys() - allowed:
            check.issue(where + "/" + key, f"unknown partition field {key!r}")
        return True

    if not fields(value, base, {"cells", "follow", "loadDistance", "keepDistance", "prepareDistance", "prefetchMiB"}):
        return
    memory = value.get("prefetchMiB", 64)
    if type(memory) is not int or not 0 <= memory <= 512:
        check.issue(base + "/prefetchMiB", "expected an integer from 0 to 512")
    follow = value.get("follow", "")
    if not isinstance(follow, str) or (follow and follow not in locations):
        check.issue(base + "/follow", "expected the id of a persistent scene entity")
    distances = []
    for key, gap in (("loadDistance", 32), ("keepDistance", 8), ("prepareDistance", 16)):
        previous = distances[-1] if distances else 0
        raw = value.get(key, previous + gap)
        if not number(raw) or raw < previous:
            check.issue(base + "/" + key, "expected 0 <= loadDistance <= keepDistance <= prepareDistance")
            raw = previous
        distances.append(raw)
    cells = value.get("cells")
    if not isinstance(cells, list):
        check.issue(base + "/cells", "expected an array")
        return
    names = set()
    references = {}
    for index, row in enumerate(cells):
        path = f"{base}/cells/{index}"
        if not fields(row, path, {"id", "scene", "origin", "size", "center"}):
            continue
        name = row.get("id")
        if not cell_id(name) or name in names:
            check.issue(path + "/id", "expected a unique cell name without slashes")
        else:
            names.add(name)
        for key in ("origin", "center", "size"):
            vector = row.get(key, [0, 0, 0])
            if (
                not isinstance(vector, list)
                or len(vector) != 3
                or not all(map(number, vector))
                or (key == "size" and min(vector) < 0)
            ):
                check.issue(f"{path}/{key}", "expected three finite coordinates, nonnegative for size")
        scene = row.get("scene")
        where = path + "/scene"
        if (
            not isinstance(scene, str)
            or not scene.startswith("scenes/")
            or not scene.endswith(".json")
            or len(scene.encode("utf-8")) > 240
            or any(not part or part.endswith((" ", ".")) for part in scene.split("/"))
        ):
            check.issue(where, "expected a scenes/*.json file")
            continue
        if scene not in references:
            before = len(check.issues)
            check.reference(where, scene, "scenes/")
            if len(check.issues) != before:
                continue
            try:
                references[scene] = scene == check.file or check.has_partition(scene)
            except (OSError, Problem, RecursionError) as exc:
                check.issue(where, str(exc))
                continue
        if references[scene]:
            check.issue(where, f"{scene} must be a standalone scene without a nested partition")
    for full, path in locations.items():
        if "/" in full and full.partition("/")[0] in names:
            check.issue(path + "/id", f"persistent entity {full!r} uses a reserved cell prefix")
    check.partitions.append(
        dict(
            scene=check.file,
            cells=len(cells),
            sources=len(references),
            loadDistance=distances[0],
            keepDistance=distances[1],
            prepareDistance=distances[2],
            prefetchMiB=memory,
            follow=follow,
        )
    )
