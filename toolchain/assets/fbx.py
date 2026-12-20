"""Gather explicitly supplied FBX dependencies and verify the conversion."""

from __future__ import annotations

import os
from pathlib import Path
import re
import shutil

from toolchain.build.content import sha256
from toolchain.build.identity import fingerprint
from toolchain.projects.project import Problem, check_folder_name
from toolchain.workspace import locations
from toolchain.workspace.workspace import direct_policy, guard

from . import fbx_binary
from .models import _metadata


def regular(path, rules):
    path = rules.guard_project(path)
    if not path.is_file():
        raise Problem("missing_source", "Missing FBX recipe input", file=str(path))
    if path.stat().st_nlink != 1:
        raise Problem("linked_path", "Choose an input without hard links", file=str(path))
    return path


def tools(binary):
    # A fresh GLB is necessary only when the converter or the FBX-to-glTF
    # checks that depend on a live Blender report change. Portable file
    # checks can run directly on a previously verified GLB.
    def signature(*files):
        return fingerprint({name: Path(__file__).with_name(name).read_text(encoding="utf-8") for name in files})

    return {
        "importer": signature("blender_job.py", "blender_export.py", "fbx.py", "fbx_binary.py"),
        "validation": signature("preflight.py", "preflight_data.py", "models.py", "materials.py"),
        "blender": sha256(binary) if binary else None,
    }


def previous_tool(inputs, old):
    """A rules-only check preserves the converter identity from an exact GLB match."""
    tool = old.get("blender")
    if inputs["blender"] is None and isinstance(tool, str) and re.fullmatch("[a-f0-9]{64}", tool):
        inputs["blender"] = tool


def differences(old, current):
    changes = [key for key, new in current.items() if old.get(key) != new]
    # The complete recipe stays in the frozen input signature and is still
    # checked on publish. The smaller settings key decides how to refresh it.
    settings = "conversion" in changes
    if settings:
        changes.remove("conversion")
        if "recipe" not in changes:
            changes.append("recipe")
    check_only = bool(changes and current["blender"]) and not settings and set(changes) <= {"recipe", "validation"}
    return changes, check_only


def dependencies(recipe, spec, source, binary, *, draft=None, toolset=None, rules=None, checksum=sha256):
    rules = rules or direct_policy()
    images = {}
    for name, value in spec.get("fbx", {}).get("textures", {}).items():
        parts = value.split("/")
        if (
            "\\" in value
            or any(p in ("", ".", "..") for p in parts)
            or "/" in name
            or "\\" in name
            or Path(value).suffix.lower() not in (".png", ".jpg", ".jpeg")
        ):
            raise Problem(
                "invalid_recipe",
                "Map each FBX image filename to a recipe-relative PNG or JPEG",
                path="/fbx/textures",
                image=name,
            )
        for part in parts:
            check_folder_name(part)
        images[name.casefold()] = regular(recipe.parent.joinpath(*parts), rules)
    identity = {
        "source": checksum(regular(source, rules)),
        "recipe": draft or checksum(regular(recipe, rules)),
        # Output ownership is checked separately. Fail closed for new options.
        "conversion": fingerprint(
            {k: v for k, v in spec.items() if k not in ("output", "budget", "sockets", "clips", "materials")}
        ),
        "textures": {name: checksum(file) for name, file in images.items()},
        **(toolset or tools(binary)),
    }
    return identity, images


def receipt(recipe, target):
    key = fingerprint([os.path.normcase(str(p)) for p in (recipe, target)])
    path = guard(locations.location("cache") / "imports" / (key + ".json"))
    locations.protect_generated(path)
    if path.exists() and (not path.is_file() or path.stat().st_nlink != 1):
        raise Problem("linked_path", "Choose an import cache without hard links.", file=str(path))
    return path


def describe(metadata):
    takes = []
    for name, timing in metadata["takes"].items():
        item = {"source": name}
        if "LocalStop" in timing:
            start, stop = timing.get("LocalStart", 0), timing["LocalStop"]
            if type(start) is not int or type(stop) is not int or stop < start:
                raise Problem("invalid_fbx", "Invalid FBX take range", take=name)
            item["duration"] = round((stop - start) / 46186158000, 6)
        takes.append(item)
    return {key: metadata[key] for key in ("version", "metersPerUnit", "axes", "importAxes")} | {
        **({"copyright": metadata["copyright"]} if metadata["copyright"] else {}),
        "joints": len(metadata["bones"]),
        "meshes": metadata["meshes"],
        "takes": takes,
        "textures": [{"name": image["name"], "embedded": "embedded" in image} for image in metadata["images"].values()],
    }


def prepare(source, folder, spec, inputs, images):
    options = spec.get("fbx", {})
    staged = folder / "model.fbx" if folder else None
    meta = fbx_binary.stage(source, staged, options, inputs["source"])
    if options.get("motionOnly"):
        if meta["meshes"] or not meta["takes"] or not meta["bones"]:
            raise Problem(
                "fbx_motion", "Use a skeleton-only FBX with takes and no mesh for a motion library.", fbx=describe(meta)
            )
    elif not meta["meshes"] and meta["takes"] and meta["bones"]:
        raise Problem(
            "fbx_motion",
            "This FBX has motion but no mesh. Set fbx.motionOnly to true, output to "
            "art/motions.glb and use asset retarget to transfer the actions to a visible character.",
            fbx=describe(meta),
        )
    required = {name for name, row in meta["images"].items() if "embedded" not in row}
    missing = [meta["images"][k]["name"] for k in sorted(required - images.keys())]
    unused = sorted(images.keys() - required)
    if missing or unused:
        raise Problem(
            "fbx_textures",
            "List exactly the external FBX images in fbx.textures. "
            "Use the FBX filename as key and a recipe-relative PNG/JPEG as value.",
            path="/fbx/textures",
            missing=missing,
            unused=unused,
            fbx=describe(meta),
        )
    if not folder:
        return describe(meta)
    for key, original in images.items():
        path = folder / meta["images"][key]["file"]
        shutil.copyfile(original, path)
        if sha256(path) != inputs["textures"][key]:
            raise Problem("changed", "The texture changed during staging. Run again.", file=str(original))
    job = {
        "source": str(staged),
        "fbx": {
            "scale": options.get("scale", 1),
            "rename": options.get("rename", {}),
            "images": {item["file"]: item["name"] for item in meta["images"].values()},
        },
    }
    return meta, job


def verify(file, report, meta, info, animations):
    data = info["fbx"]
    doc, _ = _metadata(file)
    nodes = doc.get("nodes", [])
    roots = doc["scenes"][doc.get("scene", 0)].get("nodes", [])
    names = sorted(nodes[i].get("name", str(i)) for i in roots)
    summary = describe(meta)
    summary["roots"] = names
    problems = []

    def issue(path, message, *, warning=False, **details):
        if warning:
            details["stage"] = "fbx"
        (report["warnings"] if warning else problems).append(dict(path=path, message=message, **details))

    if names != data["roots"]:
        issue("/scenes", "Scene roots changed during export", expected=data["roots"], actual=names, warning=True)
    joints = {name for skin in report["skinJoints"] for name in skin}
    missing = set(meta["bones"]) - joints
    if missing:
        issue(
            "/skins",
            "Some FBX bones are absent from GLB skins. Check the bind pose and sockets.",
            missing=sorted(missing)[:32],
            count=len(missing),
            warning=bool(joints),
        )
    for rig in data["rigs"]:
        if lost := sorted(set(rig["roots"]) - joints):
            issue("/skins", "Missing armature roots", armature=rig["name"], missing=lost)
    for item in summary["textures"]:
        if item["name"] not in data["textures"]:
            issue("/images", "FBX image was not loaded", image=item["name"])
    if len(data["textures"]) > report["images"]:
        issue(
            "/images",
            "Fewer GLB images than FBX textures. Check channel packing and material connections.",
            expected=len(data["textures"]),
            actual=report["images"],
            warning=bool(report["images"]),
        )
    if animations != "none":
        takes = {a["source"]: a for a in summary["takes"]}
        if absent := sorted(takes.keys() - {a["source"] for a in data["actions"]}):
            issue(
                "/animations",
                "Some FBX takes were not imported. Check track names, keyframes and layers.",
                missing=absent,
            )
        clips = {clip["name"]: clip["duration"] for clip in report["clips"]}
        for item in data["actions"]:
            source, name = item["source"], item["name"]
            expected = takes.get(source, {}).get("duration", item["duration"])
            if name not in clips:
                issue("/animations", "Imported take was dropped during GLB export", source=source, name=name)
            elif abs(clips[name] - expected) > 0.001:
                issue(
                    "/animations",
                    "Animation length changed in seconds. Check the timeline and sampling rate.",
                    source=source,
                    name=name,
                    expected=expected,
                    actual=clips[name],
                    warning=abs(clips[name] - expected) <= 1 / info["fps"] + 0.001,
                )
    if problems:
        raise Problem(
            "fbx_conversion",
            "FBX conversion lost required data. The previous GLB was kept.",
            issues=problems,
            warnings=report["warnings"],
            fbx=summary,
        )
    return summary
