"""Bake HDR scene lighting from a real Windows replay, before post processing."""
from pathlib import Path
import math
import sys
import tempfile

from toolchain.assets.iblfile import SIZES, inspect_probe
from toolchain.assets.irradiance import check_grid, inspect_field, preview_field
from toolchain.build.package import sha256
from toolchain.inspection.replay import compose
from toolchain.paths import TOOLS
from toolchain.projects.project import Problem, scratch_dir
from toolchain.sessions.runner import _native, check_outputs
from toolchain.workspace.workspace import policy


def plan(args, project):
    """Check every source and destination before compiling or starting the player."""
    grid = args.grid
    sizes = (16, 32, 64) if grid else SIZES
    size = args.size if args.size is not None else (16 if grid else 128)
    if size not in sizes or not -24 <= args.exposure <= 24:
        raise Problem("usage", f"Use a cube size from {sizes} and an exposure within +/-24.")
    if grid:
        if args.at is None or args.spacing is None or args.samples is not None:
            raise Problem("usage", "Use --grid with --at and --spacing. GGX --samples applies to .ibl only.")
        try:
            check_grid(grid, args.at, args.spacing)
        except ValueError as exc:
            raise Problem("usage", str(exc)) from exc
    elif args.spacing is not None or args.bounces is not None:
        raise Problem("usage", "--spacing and --bounces require --grid.")
    if args.at is not None and not all(math.isfinite(x) and abs(x) <= 1.e7 for x in args.at):
        raise Problem("usage", "Use a finite position in the range +/-10 million metres.")
    if args.anchor == "" or any(not x for x in args.exclude):
        raise Problem("usage", "Use non-empty entity names.")
    root = project.path / "assets"
    rules = policy()
    out = Path(args.out).expanduser()
    if not out.is_absolute():
        out = project.path / out if out.parts[:1] == ("assets",) else root / out
    out = rules.guard_project(out)
    suffix = ".irradiance" if grid else ".ibl"
    if not out.is_relative_to(root) or out.suffix != suffix:
        raise Problem("bad_probe", f"Use a new {suffix} filename under the selected project's assets/ directory.")
    relative = out.relative_to(project.path).as_posix()
    if len(relative.encode("utf-8")) > 240 or any(part.startswith(".") for part in out.relative_to(root).parts):
        raise Problem("bad_probe", "Light probe path too long or hidden.")
    preview = rules.guard_project(Path(args.preview).expanduser()) if args.preview else None
    if preview and preview.suffix.lower() != ".png":
        raise Problem("bad_output", "The optional preview needs a .png path.")
    outputs = [out, preview] if preview else [out]
    check_outputs(outputs)
    for target in outputs:
        if target.exists():
            raise Problem("exists", f"Use a new output file: {target}")
    source = None if not args.script else Path("-") if args.script == "-" else project.script(args.script)
    script = compose(project, args, source)
    request = {"size": size if grid else size * 2, "exclude": args.exclude}
    if grid:
        selected = getattr(args, "renderer", None)
        if selected == "gl33":
            raise Problem("usage", "Irradiance baking requires d3d12 or gl43.")
        renderer = selected or script.get("windowsRenderer") or project.game.get("player", {}).get("windowsRenderer")
        script["windowsRenderer"] = "d3d12" if renderer == "d3d12" else "gl43"
        request.update(grid=grid, spacing=args.spacing, bounces=args.bounces or 1, exposure=args.exposure)
    if args.anchor is not None:
        request["anchor"] = args.anchor
    else:
        request["at"] = args.at
    script["_probe"] = request
    return script, out, preview


def unwrap(cube):
    """Sample OpenGL-oriented +X, -X, +Y, -Y, +Z, -Z faces in longitude rows."""
    import numpy as np
    from .ibl import directions
    n = cube.shape[1]
    rgb = np.empty((2*n, 4*n, 3), np.float32)
    for row in range(0, 2*n, 48):
        target = rgb[row:row+48]
        rays = directions(4*n, 2*n, row, row+len(target))
        axis = np.abs(rays).argmax(axis=2)
        for k in range(3):
            hits = axis == k
            if not hits.any():
                continue
            vectors = rays[hits]
            major = vectors[:, k]
            x, y, z = (vectors/np.abs(major[:, None])).T
            s, t = ((-x*z, -y), (x, y*z), (x*z, -y))[k]
            face = 2*k+(major < 0).astype(int)
            u = np.clip((s+1)*(n*.5)-.5, 0, n-1)
            v = np.clip((t+1)*(n*.5)-.5, 0, n-1)
            i, j = u.astype(int), v.astype(int)
            a, b = (u-i)[:, None], (v-j)[:, None]
            ii, jj = np.minimum(i+1, n-1), np.minimum(j+1, n-1)
            target[hits] = ((cube[face,j,i]*(1-a)+cube[face,j,ii]*a)*(1-b)
                            +(cube[face,jj,i]*(1-a)+cube[face,jj,ii]*a)*b)
    return rgb


def measure(args, project, binary, prepared):
    script, out, preview = prepared
    request = script["_probe"]
    if "grid" not in request or preview:
        sys.path.insert(0, str(TOOLS / "python"))
        try:
            import numpy as np
            from PIL import Image
            from .ibl import bake
        except ImportError as exc:
            raise Problem("missing_tools", "Lighting previews and .ibl baking require NumPy and Pillow.") from exc
    n = request["size"]
    with tempfile.TemporaryDirectory(prefix="ifscape-probe-", dir=scratch_dir()) as folder:
        temp = Path(folder)
        report = _native(binary/(project.id+".exe"), script, temp, True, args.timeout)
        if not report.get("ok"):
            raise Problem("probe_failed", "The scene or replay failed.", errors=report.get("errors"))
        if script.get("windowsRenderer") == "d3d12" and report.get("probe", {}).get("renderer") != "d3d12":
            raise Problem("renderer_mismatch", "The player did not produce a D3D12 lighting capture. Rebuild it.")
        if "grid" in request:
            return _field(project, temp, request, report.get("probe", {}), out, preview)
        file = temp / "ifscape-probe.rgba16f"
        if (report.get("probe", {}).get("size") != n or not file.is_file()
                or file.stat().st_size != 6*n*n*8):
            raise Problem("missing_probe", "Expected six complete HDR faces from a current Windows test build.")
        cube = np.fromfile(file, "<f2").reshape(6,n,n,4)[:, :, :, :3].astype(np.float32)
    # Negative wide-gamut intermediates cannot be carried in a light probe.
    if not np.isfinite(cube).all():
        raise Problem("bad_probe", "The renderer produced infinite or NaN radiance.")
    np.maximum(cube, 0, out=cube)
    panorama = unwrap(cube)
    base = cube.reshape(6, n//2, 2, n//2, 2, 3).mean(axis=(2,4))
    data = bake(panorama, n // 2, samples=args.samples or 192, exposure=args.exposure, base_faces=base)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("xb") as stream:
        stream.write(data)
    info = inspect_probe(out)
    result = {"file": str(out), "asset": out.relative_to(project.path).as_posix(),
              "sha256": sha256(out), "capture": report["probe"], **info}
    if preview:
        preview.parent.mkdir(parents=True, exist_ok=True)
        color = panorama*2.**args.exposure
        srgb = np.power(color/(1+color), 1/2.2)
        with preview.open("xb") as stream:
            Image.fromarray(np.rint(srgb*255).astype("u1")).save(stream, "PNG")
        result["preview"] = str(preview)
    return result


def _field(project, temp, request, report, out, preview):
    file = temp / "ifscape-probe.irradiance"
    if not file.is_file() or any(request[k] != report.get(k) for k in ("grid", "bounces", "size")):
        raise Problem("missing_probe", "Expected an irradiance volume from a current native Windows test build.")
    try:
        info = inspect_field(file, detail=bool(preview))
        if info["grid"] != request["grid"] or any(
            not math.isclose(x, y, rel_tol=1e-6, abs_tol=1e-7)
            for key, src in (("origin", "at"), ("spacing", "spacing"))
            for x, y in zip(info[key], request[src])
        ):
            raise ValueError("Captured volume does not match the requested world grid.")
    except ValueError as exc:
        raise Problem("bad_probe", str(exc)) from exc
    if preview:
        image = preview_field(info)
        del info["samples"]
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("xb") as stream:
        stream.write(file.read_bytes())
    result = {
        "file": str(out),
        "asset": out.relative_to(project.path).as_posix(),
        "sha256": sha256(out),
        "capture": report,
        **info,
    }
    if preview:
        preview.parent.mkdir(parents=True, exist_ok=True)
        with preview.open("xb") as stream:
            image.save(stream, "PNG")
        result["preview"] = str(preview)
    return result
