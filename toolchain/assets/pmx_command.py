"""Inventory a PMX and export explicitly selected surfaces to a separate GLB."""

import argparse
from io import BytesIO
from pathlib import Path
import sys
import tempfile

from toolchain.build.package import sha256
from toolchain.paths import TOOLS
from toolchain.projects.project import Problem, read_object, scratch_dir
from toolchain.workspace.workspace import guard


def register(actions):
    cli = actions.add_parser("pmx", allow_abbrev=False, help="Inspect PMX or convert selected surfaces to GLB")
    cli.add_argument("source", type=Path, help="PMX 2.0 / 2.1 source")
    cli.add_argument("--details", action="store_true", help="List materials, textures, bones, morphs, bodies and joints")
    cli.add_argument("--profile", type=Path, help="ifscape.pmx/1 JSON with explicit meshes and material selections")
    cli.add_argument("--out", type=Path, help="Separate .glb file, requires --profile")
    cli.add_argument("--replace", metavar="SHA256", help="Only replace a GLB matching the previous digest")
    cli.add_argument("--json", action="store_true", default=argparse.SUPPRESS)


def inventory(model, details):
    info = {
        "name": model.name, "version": model.version,
        "vertices": len(model.positions), "triangles": len(model.triangles),
        "materials": len(model.materials), "textures": len(model.textures),
        "bones": len(model.skeleton), "morphs": len(model.morphs),
        "rigidBodies": len(model.rigid_bodies), "joints": len(model.joints),
        "sdef": int((model.deform == 3).sum()), "qdef": int((model.deform == 4).sum()),
    }
    if details:
        info["details"] = {
            "materials": [{"index": i, "name": m.name, "texture": m.texture, "triangles": m.count,
                           "toon": m.toon, "sharedToon": m.shared_toon, "sphere": m.sphere,
                           "sphereMode": m.sphere_mode, "edge": m.edge, "edgeScale": m.edge_scale,
                           "diffuse": m.diffuse, "doubleSided": bool(m.flags & 1)}
                          for i, m in enumerate(model.materials)],
            "textures": [{"index": i, "file": t} for i, t in enumerate(model.textures)],
            "bones": [{"index": i, "name": b.name, "parent": b.parent, "inherit": b.inherit,
                       "factor": b.factor, "rotation": bool(b.flags & 0x100), "translation": bool(b.flags & 0x200)}
                      for i, b in enumerate(model.skeleton)],
            "morphs": [{"index": i, "name": m.name, "kind": m.kind, "offsets": len(m.offsets)}
                       for i, m in enumerate(model.morphs)],
            "rigidBodies": [{"index": i, "name": r.name, "bone": r.bone, "shape": r.shape, "mode": r.mode,
                             "size": r.size, "position": r.position, "rotation": r.rotation, "group": r.group,
                             "collisionMask": r.collision_mask, "mass": r.mass, "moveDamping": r.move_damping,
                             "spinDamping": r.spin_damping, "restitution": r.restitution, "friction": r.friction}
                             for i, r in enumerate(model.rigid_bodies)],
            "joints": [{"index": i, "name": j.name, "kind": j.kind, "a": j.a, "b": j.b, "position": j.position,
                        "rotation": j.rotation, "minTranslation": j.min_translation, "maxTranslation": j.max_translation,
                        "minRotation": j.min_rotation, "maxRotation": j.max_rotation, "freeAxes": j.free_axes(),
                        "translationSpring": j.translation_spring, "rotationSpring": j.rotation_spring}
                       for i, j in enumerate(model.joints)],
        }
    return info


def fields(data, keys):
    if not isinstance(data, dict):
        raise ValueError("Expected a PMX profile object")
    for key in data:
        if key not in keys:
            raise ValueError(f"Unknown PMX profile field {key!r}")


def convert(model, directory, profile):
    from .pmx_glb import PmxScene, texture_path

    fields(profile, {"schema", "scale", "origin", "names", "meshes"})
    if profile.get("schema") != "ifscape.pmx/1" or type(profile.get("scale")) not in (int, float):
        raise ValueError("Expected ifscape.pmx/1 and a positive scale in metres per PMX unit")
    origin = profile.get("origin", [0, 0, 0])
    if not isinstance(origin, list) or len(origin) != 3 or any(type(a) not in (int, float) for a in origin):
        raise ValueError("origin must be a PMX [x,y,z]")
    names = profile.get("names", {})
    if not isinstance(names, dict) or any(not k.isdecimal() or str(int(k)) != k or int(k) >= len(model.skeleton)
                                          or not isinstance(v, str) or not v for k, v in names.items()):
        raise ValueError("names must map bone indices to nonempty strings")
    scene = PmxScene(model, scale=profile["scale"], origin=origin, names={int(k): v for k, v in names.items()})
    meshes = profile.get("meshes")
    if not isinstance(meshes, dict) or not meshes:
        raise ValueError("Select one or more named meshes")
    textures = {}
    selected = set()
    for name, spec in meshes.items():
        fields(spec, {"surfaces", "expressions"})
        expressions = spec.get("expressions", {})
        if not isinstance(expressions, dict) or any(not n or type(i) is not int for n, i in expressions.items()):
            raise ValueError(f"{name}: expressions must map target names to vertex morph indices")
        if not isinstance(spec.get("surfaces"), dict):
            raise ValueError(f"{name}: select one or more named surfaces")
        surfaces = {}
        for label, slot in spec["surfaces"].items():
            fields(slot, {"source", "texture", "doubleSided", "factor", "roughness", "metallic",
                          "alpha", "cutoff", "ifscape"})
            ids = slot.get("source")
            if not label or not isinstance(ids, list) or not ids or any(type(i) is not int for i in ids):
                raise ValueError(f"{name}.{label}: source must list PMX material indices")
            if selected.intersection(ids) or len(set(ids)) != len(ids):
                raise ValueError(f"{name}.{label}: PMX material selected twice")
            selected.update(ids)
            tri = scene.triangles(*ids)
            settings = {k: v for k, v in slot.items() if k != "source"}
            src = model.materials[ids[0]]
            settings.setdefault("doubleSided", bool(src.flags & 1))
            settings.setdefault("factor", src.diffuse)
            if not isinstance(settings["doubleSided"], bool):
                raise ValueError(f"{name}.{label}: doubleSided must be boolean")
            if "texture" in settings:
                index = settings["texture"]
                if type(index) is not int:
                    raise ValueError(f"{name}.{label}: texture must be a PMX texture index")
                if index not in textures:
                    path = guard(texture_path(directory, model, index))
                    if path.suffix.lower() in {".bmp", ".tga"}:
                        from PIL import Image

                        out = BytesIO()
                        with Image.open(path) as image:
                            image.convert("RGBA").save(out, format="PNG")
                        textures[index] = out.getvalue()
                    else:
                        textures[index] = path.read_bytes()
                settings["texture"] = textures[index]
            surfaces[label] = tri, settings
        scene.add_mesh(name, surfaces, expressions=expressions)
    return scene.bytes()


def dispatch(args):
    from .art import describe
    from .blender import _check_destination, _publish

    source = guard(args.source)
    if source.suffix.lower() != ".pmx" or not source.is_file():
        raise Problem("missing_source", "Expected a PMX file.", file=str(source))
    if bool(args.out) != bool(args.profile) or (args.replace is not None and not args.out):
        raise Problem("pmx_profile", "Use --profile and --out together to convert a model.")
    if args.out:
        output = guard(args.out)
        if output.suffix.lower() != ".glb":
            raise Problem("bad_output", "Write a separate .glb file.")
        _check_destination(output, args.replace)
    if str(TOOLS / "python") not in sys.path:
        sys.path.insert(0, str(TOOLS / "python"))
    try:
        from .pmx import load

        digest = sha256(source)
        model = load(source)
        result = {"source": str(source), "sourceSha256": digest, **inventory(model, args.details)}
        if args.out:
            profile = read_object(guard(args.profile))
            with tempfile.TemporaryDirectory(prefix="ifscape-pmx-", dir=scratch_dir()) as tmp:
                staged = Path(tmp) / "model.glb"
                staged.write_bytes(convert(model, source.parent, profile))
                info = describe(staged)
                if sha256(guard(source)) != digest:
                    raise Problem("changed", "The PMX changed during conversion. Run again.")
                _publish(staged, output, args.replace)
                result["output"] = {**info, "file": str(output)}
        return result
    except ImportError as exc:
        raise Problem("missing_tools", "PMX conversion requires the NumPy and Pillow art tools.") from exc
    except (ValueError, OSError, OverflowError, TypeError) as exc:
        raise Problem("bad_pmx", str(exc), file=str(source)) from exc
