"""Project inventory and asset import commands."""

from __future__ import annotations

import argparse
import base64
import math
from pathlib import Path
import struct
import sys
from urllib.parse import quote

from toolchain.paths import TOOLS
from toolchain.assets.models import _metadata, check_model
from toolchain.build.package import sha256
from toolchain.projects.project import ROOT, Problem, write_json


def register(command):
    cli = command("asset", "Trace project assets, inspect models, bake lighting or build an atlas")
    actions = cli.add_subparsers(dest="action", required=True)
    from . import (
        actor,
        audit,
        batch,
        blender,
        clusters,
        fbx_register,
        gait,
        instances,
        lod,
        motion_index,
        partition,
        pmx_command,
        terrain,
        prefab,
        preflight,
        relocate,
        retarget,
        retarget_plan,
        ragdoll,
        root_motion,
        swatches,
    )

    actor.register(actions)
    audit.register(actions)
    batch.register(actions)
    clusters.register(actions)
    lod.register(actions)
    blender.register(actions)
    fbx_register.register(actions)
    gait.register(actions)
    instances.register(actions)
    motion_index.register(actions)
    partition.register(actions)
    pmx_command.register(actions)
    terrain.register(actions)
    prefab.register(actions)
    preflight.register(actions)
    relocate.register(actions)
    retarget.register(actions)
    retarget_plan.register(actions)
    ragdoll.register(actions)
    root_motion.register(actions)
    swatches.register(actions)
    for name, help_text in (
        ("model", "Inspect glTF 2.0 format, geometry, clips and skins"),
        ("ibl", "Bake an HDR, PNG or JPEG panorama to a prefiltered .ibl probe"),
        ("look", "Compile a 3D .cube for scene-linear or display sRGB grading"),
        ("unpack", "Convert a self-contained GLB to an editable glTF in a new directory"),
        ("atlas", "Assemble equal-sized frames into a row-major PNG and a sprite JSON file"),
    ):
        p = actions.add_parser(name, help=help_text, allow_abbrev=False)
        p.add_argument("--json", action="store_true", default=argparse.SUPPRESS)
        if name == "atlas":
            p.add_argument("frames", type=Path, nargs="+", help="PNG/JPEG sources in playback order")
            p.add_argument("--columns", type=int, help="default: one horizontal strip")
            p.add_argument("--fps", type=float, default=12)
            p.add_argument("--out", required=True, type=Path, help="new .png file inside project assets/")
        else:
            p.add_argument("file", type=Path)
        if name == "model":
            p.add_argument("--nodes", action="store_true", help="List active glTF branches, mesh nodes and selectors")
        if name == "look":
            p.add_argument("-o", "--out", required=True, type=Path, help="new .look volume under assets/")
            p.add_argument(
                "--space",
                choices=("srgb", "linear"),
                required=True,
                help="input and output color space of the supplied .cube",
            )
        if name == "ibl":
            p.add_argument("--out", required=True, type=Path, help="new .ibl file under assets/")
            p.add_argument("--size", type=int, default=128, help="cube face size, a power of two in 16..512")
            p.add_argument("--samples", type=int, default=192, help="16..4096 directional samples per texel")
            p.add_argument("--exposure", type=float, default=0, help="additional exposure in stops")
        if name == "unpack":
            p.add_argument("--out", required=True, type=Path, help="new directory")
            p.add_argument("--embedded", action="store_true", help="encode buffer and images as data URIs")


def check(file: Path, *, motion_only=False):
    if file.suffix.lower() not in {".gltf", ".glb"}:
        raise Problem("bad_model", "Expected a .glb or .gltf file.")
    issues = []
    asset_root = next((d for d in file.parents if d.name == "assets"), file.parent)
    check_model(
        file,
        asset_root,
        lambda pointer, message: issues.append({"path": pointer, "message": message}),
        motion_only=motion_only,
    )
    if issues:
        raise Problem("bad_model", f"{file.name} failed model validation", issues=issues)


def describe(file: Path, *, nodes=False, motion_only=False) -> dict:
    check(file, motion_only=motion_only)
    model, _ = _metadata(file)
    primitives = [part for mesh in model.get("meshes", []) for part in mesh["primitives"]]
    triangles = 0
    for part in primitives:
        index = part.get("indices", part["attributes"]["POSITION"])
        if type(index) is not int or not 0 <= index < len(model.get("accessors", [])):
            raise Problem("bad_model", f"Invalid accessor {index}")
        accessor = model["accessors"][index]
        if not isinstance(accessor, dict) or type(accessor.get("count")) is not int:
            raise Problem("bad_model", f"Missing accessor count at {index}")
        triangles += accessor["count"] // 3
    animations = model.get("animations", [])
    if not isinstance(animations, list) or not all(isinstance(x, dict) for x in animations):
        raise Problem("bad_model", "Expected an animations array.")
    result = {
        "file": str(file),
        "bytes": file.stat().st_size,
        "sha256": sha256(file),
        "meshes": len(model.get("meshes", [])),
        "primitives": len(primitives),
        "triangles": triangles,
        "materials": len(model.get("materials", [])),
        "images": len(model.get("images", [])),
        "joints": [len(s["joints"]) for s in model.get("skins", [])],
        "animations": [a.get("name", str(i)) for i, a in enumerate(animations)],
    }
    if nodes:
        from .model_nodes import Layout

        result["nodes"] = Layout(model).describe()
    return result


def unpack(file: Path, folder: Path, embedded: bool) -> dict:
    if file.suffix.lower() != ".glb":
        raise Problem("bad_model", "unpack expects a binary GLB file.")
    check(file)
    model, length = _metadata(file)
    if not length or len(model.get("buffers", [])) != 1 or "uri" in model["buffers"][0]:
        raise Problem("bad_model", "Expected one GLB binary chunk, with no external buffers.")
    with file.open("rb") as source:
        source.seek(12)
        while True:
            header = source.read(8)
            if len(header) != 8:
                raise Problem("bad_model", "Missing BIN chunk.")
            size, kind = struct.unpack("<I4s", header)
            if kind == b"BIN\0":
                payload = source.read(size)[:model["buffers"][0]["byteLength"]]
                break
            source.seek(size, 1)
    files = {}

    def uri(name, data, mime):
        if embedded:
            return "data:" + mime + ";base64," + base64.b64encode(data).decode("ascii")
        files[name] = data
        return quote(name)

    # Preserve every byte offset, including interleaved vertex attributes. Extract
    # image copies for editing without changing mesh or animation buffer layout.
    model["buffers"][0]["uri"] = uri(file.stem + ".bin", payload, "application/octet-stream")
    for i, image in enumerate(model.get("images", [])):
        if "uri" in image:
            if not image["uri"].startswith("data:"):
                raise Problem("bad_model", "Input GLB references an external image.")
            continue
        view = model["bufferViews"][image.pop("bufferView")]
        offset, mime = view.get("byteOffset", 0), image.get("mimeType")
        if mime not in ("image/png", "image/jpeg"):
            raise Problem("bad_model", "Only PNG/JPEG images are supported.")
        name = f"image-{i}" + (".png" if mime == "image/png" else ".jpg")
        image["uri"] = uri(name, payload[offset:offset + view["byteLength"]], mime)
    if folder.exists():
        raise Problem("exists", f"Choose a new output folder: {folder}")
    folder.mkdir(parents=True)
    for name, data in files.items():
        (folder / name).write_bytes(data)
    target = folder / (file.stem + ".gltf")
    write_json(target, model)
    return {**describe(target), "embedded": embedded, "resources": list(files)}


def atlas(frames: list[Path], out: Path, columns: int | None, fps: float) -> dict:
    if out.suffix.lower() != ".png" or not any(d.name == "assets" for d in out.parents):
        raise Problem("bad_atlas", "Specify a new file like <project>/assets/actors/bird.png.")
    meta = out.with_suffix(".sprite.json")
    if out.exists() or meta.exists():
        raise Problem("exists", "The image or its sprite description already exists.")
    columns = len(frames) if columns is None else columns
    if not frames or not 1 <= columns <= len(frames) or not math.isfinite(fps) or fps < 0:
        raise Problem("bad_atlas", "Use 1..frameCount columns and a non-negative frame rate.")
    sys.path.insert(0, str(TOOLS / "python"))
    try:
        from PIL import Image
    except ImportError as exc:
        raise Problem("missing_pillow", "Install the project Python tools first.") from exc
    rows = (len(frames) + columns - 1) // columns
    with Image.open(frames[0]) as first:
        w, h = first.size
    if w * columns > 4096 or h * rows > 4096:
        raise Problem("bad_atlas", "Atlas exceeds 4096 pixels. Change columns or split the animation.")
    sheet = Image.new("RGBA", (w * columns, h * rows))
    for i, path in enumerate(frames):
        with Image.open(path) as frame:
            if frame.format not in {"PNG", "JPEG"} or frame.size != (w, h):
                raise Problem("bad_atlas", f"Expected a {w}x{h} PNG or JPEG: {path}")
            sheet.paste(frame.convert("RGBA"), (w * (i % columns), h * (i // columns)))
    root = next(d for d in out.parents if d.name == "assets")
    sprite = {"texture": out.relative_to(root.parent).as_posix(), "columns": columns,
              "rows": rows, "frames": len(frames), "fps": fps, "size": [w, h]}
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("xb") as stream:
        sheet.save(stream, format="PNG")
    write_json(meta, sprite)
    return {"file": str(out), "metadata": str(meta), "sprite": sprite, "sha256": sha256(out)}


def dispatch(args):
    if args.action == "pmx":
        from . import pmx_command

        return pmx_command.dispatch(args)
    if args.action == "swatch":
        from . import swatches

        return swatches.dispatch(args)
    if args.action == "actor":
        from . import actor

        return actor.dispatch(args)
    if args.action == "move":
        from . import relocate

        return relocate.dispatch(args)
    if args.action == "batch":
        from . import batch

        return batch.dispatch(args)
    if args.action == "lod":
        from . import lod

        return lod.dispatch(args)
    if args.action == "clusters":
        from . import clusters

        return clusters.dispatch(args)
    if args.action == "instances":
        from . import instances

        return instances.dispatch(args)
    if args.action == "look":
        from . import look

        return look.dispatch(args)
    if args.action == "partition":
        from . import partition

        return partition.dispatch(args)
    if args.action == "terrain":
        from . import terrain

        return terrain.dispatch(args)
    if args.action == "prefab":
        from . import prefab

        return prefab.dispatch(args)
    if args.action == "audit":
        from . import audit

        return audit.dispatch(args)
    if args.action == "gait":
        from . import gait

        return gait.dispatch(args)
    if args.action == "motion-index":
        from . import motion_index

        return motion_index.dispatch(args)
    if args.action == "root-motion":
        from . import root_motion

        return root_motion.dispatch(args)
    if args.action == "retarget-plan":
        from . import retarget_plan

        return retarget_plan.dispatch(args)
    if args.action == "ragdoll":
        from . import ragdoll

        return ragdoll.dispatch(args)
    if args.action == "retarget":
        from . import retarget
        return retarget.dispatch(args)
    if args.action == "blender":
        from . import blender
        return blender.dispatch(args)
    if args.action == "fbx-register":
        from . import fbx_register

        return fbx_register.dispatch(args)
    if args.action == "preflight":
        from . import preflight
        return preflight.dispatch(args)
    if args.action == "ibl":
        out = args.out.absolute()
        if out.suffix != ".ibl" or not any(d.name == "assets" for d in out.parents):
            raise Problem("bad_probe", "Specify a new file like <project>/assets/sky.ibl.")
        if out.exists():
            raise Problem("exists", f"Use a new file for the light probe: {out}")
        sys.path.insert(0, str(TOOLS / "python"))
        from .iblfile import inspect_probe
        try:
            from .ibl import bake_file
            bake_file(args.file, out, args.size, args.samples, args.exposure)
        except ImportError as exc:
            raise Problem("missing_tools", "Baking needs the Python art tools (NumPy and Pillow).") from exc
        except (ValueError, OSError) as exc:
            raise Problem("bad_probe", str(exc)) from exc
        return {"file": str(out), **inspect_probe(out), "sha256": sha256(out)}
    if args.action == "model":
        return describe(args.file.resolve(), nodes=args.nodes)
    if args.action == "unpack":
        return unpack(args.file.resolve(), args.out.absolute(), args.embedded)
    return atlas(args.frames, args.out.absolute(), args.columns, args.fps)
