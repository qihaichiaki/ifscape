"""Render real game material slots in an isolated, fixed lighting rig."""

from __future__ import annotations

import argparse
import base64
from io import BytesIO
from math import ceil, isfinite, sqrt
import os
import sys
from pathlib import Path
import tempfile

from toolchain.build import identity
from toolchain.inspection import swatch
from toolchain.inspection.replay import graphics_device
from toolchain.paths import TOOLS
from toolchain.projects.project import Project, Problem, build, read_object, write_json, scratch_dir
from toolchain.sessions.player import WindowsPlayer
from toolchain.sessions.runner import png_size
from toolchain.workspace import locations
from toolchain.workspace.workspace import policy
from .materials import MAPS, problems, source_path


def register(actions):
    p = actions.add_parser(
        "swatch", allow_abbrev=False, help="Compare shared materials under fixed studio lighting on Windows"
    )
    p.add_argument("project", nargs="?", help="Project folder. Omit to render the reference set")
    p.add_argument("materials", nargs="*", help="Paths under assets/. Omit for the whole library, up to 64")
    p.add_argument(
        "--vary", nargs="+", metavar="VALUE", help="A scalar key followed by values, e.g. roughness .15 .35 .7"
    )
    p.add_argument("--angle", type=float, default=0, help="Sample rotation in degrees")
    p.add_argument("--size", type=int, default=256, help="Pixels per swatch edge")
    p.add_argument("--columns", type=int, help="Swatches in a row")
    p.add_argument("--renderer", default="auto", choices=("auto", "d3d12", "gl43"))
    p.add_argument("-j", "--jobs", type=int)
    p.add_argument("-o", "--out", required=True, help="New folder for both PNG sheets, JSON and an offline viewer")
    p.add_argument("--json", action="store_true", default=argparse.SUPPRESS)


def reference():
    return {
        "抛光黄铜": dict(color="#d7b26e", metallic=1, roughness=0.19),
        "拉丝黄铜": dict(color="#d7b26e", metallic=1, roughness=0.24, anisotropy=0.67),
        "拉丝铝": dict(color="#cddae1", metallic=1, roughness=0.26, anisotropy=0.8, anisotropyRotation=1.5708),
        "朱红烤漆": dict(color="#bd1c30", metallic=0.33, roughness=0.58, clearcoat=1, clearcoatRoughness=0.13),
        "红陶": dict(color="#bc422a", metallic=0.08, roughness=0.7),
        "铜": dict(color="#d48454", metallic=1, roughness=0.34, clearcoat=0.5, clearcoatRoughness=0.18),
        "青釉": dict(color="#00a3a3", roughness=0.37, metallic=0.15, clearcoat=1, clearcoatRoughness=0.1),
        "夜蓝烤漆": dict(color="#11213b", metallic=0.65, roughness=0.28, clearcoat=1, clearcoatRoughness=0.1),
        "白垩": dict(color="#ffffff", roughness=0.83),
        "灰卡": dict(color="#858585", roughness=0.53),
        "炭黑": dict(color="#1a1c1f", roughness=0.5),
        "抛光银": dict(color="#f1ebe7", metallic=1, roughness=0.1),
    }


def _file(project, name):
    path = policy().guard_project(project.path / name)
    if not path.is_file() or not path.is_relative_to(project.path) or path.relative_to(project.path).as_posix() != name:
        raise Problem("missing_asset", f"Missing or noncanonical asset: {name}")
    return path


def _source(project, name):
    if not source_path(name):
        raise Problem("bad_material", "Expected a path like assets/paint.material.json", file=name)
    return read_object(_file(project, name))


def _samples(args, project):
    if project:
        names = args.materials or sorted(
            n for n, _, _ in policy().project_files(project.path / "assets") if n.endswith(".material.json")
        )
        if not 1 <= len(names) <= 64:
            raise Problem("bad_material", "Choose 1..64 assets/*.material.json files.", count=len(names))
        values = [(name, _source(project, name)) for name in names]
    else:
        values = list(reference().items())
    variants = [{}]
    if args.vary:
        field, *items = args.vary
        if not items or len(items) * len(values) > 64:
            raise Problem("usage", "Supply a numeric field and values such that the total is at most 64.")
        try:
            variants = [{field: float(x)} for x in items]
        except ValueError as exc:
            raise Problem("usage", "Expected numeric material values.") from exc
    result = []
    for name, slot in values:
        for key, error in problems(slot, library=True):
            raise Problem("bad_material", f"{name}#/{key}: {error}")
        for variant in variants:
            settings = {**slot, **variant}
            for key, error in problems(variant, library=True):
                raise Problem("bad_material", f"--vary {key}: {error}")
            result.append({"name": name, "settings": settings, "override": variant})
    return result


def _media(project, samples):
    # Stage only declared textures. Remapping to content keys isolates
    # case aliases, executable names and even conflicts with the rig itself.
    by_path = {}
    media = swatch.assets()
    slots = []
    for sample in samples:
        slot = sample["settings"].copy()
        for key in MAPS:
            name = slot.get(key)
            if not name:
                continue
            if name not in by_path:
                file = _file(project, name)
                data = file.read_bytes()
                digest = identity.digest(data)
                target = "assets/samples/" + digest + file.suffix.lower()
                media[target] = data
                by_path[name] = (target, digest)
            slot[key] = by_path[name][0]
        slots.append(slot)
    return slots, media, {k: v for k, (_, v) in by_path.items()}


def _differences(frames, count, size, columns, stride):
    """Compare final display codes against the first variant of each material."""
    sys.path.insert(0, str(TOOLS / "python"))
    try:
        import numpy as np
        from PIL import Image
    except ImportError as exc:
        raise Problem("missing_tools", "Install NumPy and Pillow to measure rendered variants.") from exc
    finally:
        sys.path.pop(0)
    result = [dict(sample=i + 1, reference=i - i % stride + 1) for i in range(count)]
    for name, raw in frames.items():
        with Image.open(BytesIO(raw)) as image:
            data = np.asarray(image.convert("RGB"))

        def tile(i):
            x, y = (i % columns) * size, (i // columns) * size
            return data[y : y + size, x : x + size]

        for i, row in enumerate(result):
            if i % stride == 0:
                prior = tile(i).astype("i2")
            error = np.abs(tile(i) - prior)
            row[name] = dict(
                mean=round(float(error.mean()), 5),
                peak=int(error.max()),
                changed=int(np.count_nonzero(error.max(axis=-1) > 2)),
            )
    return result


def _stage(root, project, media, width, height, args):
    # Build a first-party no-op Lua player. The inspected project may
    # contain C++ or Lua, broken scripts, or no playable scene at all.
    directory = project.build_dir("windows", None, dev=True)
    binary = build(project, "windows", directory, clean=False, no_build=False, quiet=True, jobs=args.jobs, dev=True)
    receipt = read_object(directory / ".ifscape-identity.json")
    executable = project.id + ".exe"
    files = {executable: receipt["program"][executable], **receipt["files"]}
    for name, digest in files.items():
        if name != executable and not (
            name.startswith("data/engine/")
            or name in ("data/game.json", "data/assets/scripts/inspect.lua", "data/scenes/studio.json")
        ):
            raise Problem("unexpected_file", "Unexpected input in the inspection player.", file=name)
        if any(p in ("", ".", "..") or p.endswith((" ", ".")) for p in name.split("/")) or ":" in name or "\\" in name:
            raise Problem("bad_path", "Invalid inspection file.")
        raw = (binary / name).read_bytes()
        if identity.digest(raw) != digest:
            raise Problem("stale_build", "Inspection player changed during the preview.")
        dest = root / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        with dest.open("xb") as stream:
            stream.write(raw)
    data = root / "data"
    doc = read_object(data / "engine/playtest.json")
    write_json(
        data / "game.json", dict(project.game, width=width, height=height, player={"windowsRenderer": args.renderer})
    )
    doc["resources"]["game.json"] = identity.digest((data / "game.json").read_bytes())
    for name, raw in media.items():
        (data / name).parent.mkdir(parents=True, exist_ok=True)
        with (data / name).open("xb") as stream:
            stream.write(raw)
        doc["resources"][name] = identity.digest(raw)
    write_json(data / "engine/playtest.json", doc)
    return root / executable


def _render(args, slots, media, columns, rows):
    project = Project.load(str(Path(swatch.__file__).with_name("swatches")))
    frames = {}
    width, height = columns * args.size, rows * args.size
    with tempfile.TemporaryDirectory(prefix="material-view-", dir=scratch_dir()) as work:
        root = Path(work).resolve()
        locations.protect_generated(root)
        exe = _stage(root / "bin", project, media, width, height, args)
        player = WindowsPlayer.launch(
            exe, root / "session", paused=True, hidden=True, env={**os.environ, "IFSCAPE_HOME": str(root)}
        )
        try:
            player.ready()
            player.negotiate()
            device = graphics_device(player.request({"op": "inspect"}).get("final"))
            if not device or args.renderer != "auto" and args.renderer != device.get("path"):
                raise Problem(
                    "renderer_mismatch", "The preview player did not select the requested renderer.", device=device
                )
            for shape in swatch.SHAPES:
                query = swatch.sheet(slots, columns=columns, rows=rows, shape=shape, angle=args.angle)
                reply = player.session("observe", query=query)
                if not reply.get("ok") or "image" not in reply:
                    raise Problem("preview_failed", "Could not render material swatches.", errors=reply.get("errors"))
                raw = base64.b64decode(reply["image"].removeprefix("data:image/png;base64,"), validate=True)
                if png_size(raw) != (width, height):
                    raise Problem(
                        "bad_frame", "Unexpected inspection dimensions.", expected=[width, height], actual=png_size(raw)
                    )
                frames[shape] = raw
        finally:
            player.close()
    return frames, device


def dispatch(args):
    project = Project.load(args.project) if args.project else None
    out = policy().guard_project(args.out)
    locations.protect_generated(out)
    if out.exists() or project and any(locations.overlap(out, project.path / f) for f in ("assets", "scenes", "src")):
        raise Problem("bad_output", "Choose a new folder outside game inputs for the swatches.")
    samples = _samples(args, project)
    if not isfinite(args.angle) or args.jobs is not None and args.jobs < 1:
        raise Problem("usage", "Use a finite rotation and a positive job count.")
    columns = args.columns if args.columns is not None else ceil(sqrt(len(samples)))
    if not 1 <= columns <= len(samples) or not 64 <= args.size <= 2048:
        raise Problem("usage", "Choose 1..count columns and a cell size of 64..2048.")
    rows = ceil(len(samples) / columns)
    if max(columns, rows) * args.size > 4096 or columns * rows * args.size**2 > 9_000_000 or columns * rows > 64:
        raise Problem("usage", "Choose a smaller grid (maximum 64 cells, 4096 per side, 9 megapixels).")
    slots, media, images = _media(project, samples)
    frames, device = _render(args, slots, media, columns, rows)
    report = dict(
        schema="ifscape.swatches/1",
        project=project.id if project else None,
        rig=swatch.VERSION,
        device=device,
        columns=columns,
        rows=rows,
        size=args.size,
        angle=args.angle,
        samples=samples,
        images=images,
        frames={k: identity.digest(v) for k, v in frames.items()},
    )
    if args.vary:
        report["differences"] = _differences(frames, len(samples), args.size, columns, len(args.vary) - 1)
    page = Path(swatch.__file__).with_name("swatches.html").read_bytes()
    content = identity.encode(dict(report, png={k: base64.b64encode(v).decode("ascii") for k, v in frames.items()}))
    page = page.replace(b"__SWATCH_DATA__", content.replace(b"<", b"\\u003c"))
    out.mkdir(parents=True)
    for name, raw in frames.items():
        locations.install_bytes(out / (name + ".png"), raw)
    locations.install_bytes(out / "palette.json", identity.encode(report))
    locations.install_bytes(out / "index.html", page)
    return dict(
        action="swatch",
        out=str(out),
        index=str(out / "index.html"),
        count=len(samples),
        device=device,
        width=columns * args.size,
        height=rows * args.size,
        frames=report["frames"],
        **({"differences": report["differences"]} if args.vary else {}),
    )
