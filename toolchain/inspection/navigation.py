"""Bake a scene from a replay without modifying its live gameplay navigator."""

from __future__ import annotations

import json
from pathlib import Path

from toolchain.projects.project import Problem, Project, check_folder_name
from toolchain.workspace.workspace import guard_project


def validate(step, here, require):
    """Reject bad replay envelopes early. The engine checks geometry and topology."""
    names = {"op", "settings", "links", "geometry", "blockers", "routes", "inspect"}
    require(step.keys() <= names, "unknown navBake3D option", here)
    settings = step.get("settings", {})
    require(
        isinstance(settings, dict)
        and settings.keys() <= {"height", "radius", "mask", "cell", "cellHeight", "stepHeight", "slope"},
        "invalid navigation settings",
        here + "/settings",
    )
    mask = settings.get("mask", 65535)
    require(type(mask) is int and 0 <= mask <= 65535, "expected uint16", here + "/settings/mask")
    for field, limit in (("links", 32), ("blockers", 512), ("routes", 64)):
        items = step.get(field, [])
        require(
            isinstance(items, list) and len(items) <= limit and all(isinstance(v, dict) for v in items),
            f"expected up to {limit} objects",
            here + "/" + field,
        )
    if "geometry" in step:
        geometry = step["geometry"]
        require(
            isinstance(geometry, dict)
            and geometry.keys() == {"vertices", "indices"}
            and all(isinstance(a, list) and len(a) <= 786432 for a in geometry.values())
            and len(geometry["indices"]) % 3 == 0,
            "expected vertices and triangle indices",
            here + "/geometry",
        )
    page = step.get("inspect", False)
    if isinstance(page, dict):
        require(
            page.keys() <= {"first", "limit"}
            and all(type(v) is int and v >= 0 for v in page.values())
            and page.get("limit", 0) <= 2048
            and page.get("first", 0) <= 4194304,
            "bad polygon page",
            here + "/inspect",
        )
    else:
        require(isinstance(page, bool), "expected boolean or polygon page", here + "/inspect")


def destination(project: Project, filename: str) -> Path:
    """Use a fresh asset, never replace an existing project file or follow a redirected parent."""
    root = project.path / "assets"
    path = Path(filename).expanduser()
    if not path.is_absolute():
        path = (project.path if path.parts[:1] == ("assets",) else root) / path
    resolved = guard_project(path)
    if not resolved.is_relative_to(root) or resolved != path.absolute() or not resolved.name.endswith(".nav.json"):
        raise Problem("bad_navigation", "Choose a new .nav.json file under the selected project's assets folder.")
    for part in resolved.relative_to(root).parts:
        check_folder_name(part)
        if part.startswith("."):
            raise Problem("bad_navigation", "Choose a visible location under assets.")
    if len(resolved.relative_to(project.path).as_posix().encode("utf-8")) > 240:
        raise Problem("bad_navigation", "Navigation asset path is too long.")
    if resolved.exists() or resolved.is_symlink():
        raise Problem("exists", f"Choose a new navigation file: {resolved}")
    return resolved


def summary(report, output):
    """Only author a file after all replay steps and assertions succeeded."""
    nav = report.get("navigation")
    if not nav or nav.get("map", {}).get("format") != "ifscape.nav3d":
        raise Problem("missing_navigation", "Rebuild the test player to bake navigation.")
    details = nav["inspection"]
    info = {
        "frame": nav["frame"],
        "scene": nav["scene"],
        "checksum": nav["map"]["checksum"],
        "tiles": details["tiles"],
        "polygons": details["polygonCount"],
        "meshBytes": details["meshBytes"],
        "routes": [{"status": r["status"], "length": r["length"], "cost": r["cost"]} for r in nav["routes"]],
    }
    if output is not None:
        text = json.dumps(nav["map"], ensure_ascii=False, allow_nan=False, separators=(",", ":")) + "\n"
        output.parent.mkdir(parents=True, exist_ok=True)
        try:
            with output.open("x", encoding="utf-8", newline="\n") as stream:
                stream.write(text)
        except FileExistsError as exc:
            raise Problem("exists", f"Choose a new navigation file: {output}") from exc
        info.update(file=str(output), bytes=len(text.encode("utf-8")))
    return info
