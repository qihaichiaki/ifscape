"""Invoked by Blender in a fresh background process. Never save the open source."""

import json
from pathlib import Path
import sys


def check_images(tree, owner, seen):
    import bpy

    if not tree or tree in seen:
        return
    seen.add(tree)
    for node in tree.nodes:
        if node.type == "GROUP":
            check_images(node.node_tree, owner, seen)
        if node.type != "TEX_IMAGE" or not any(output.is_linked for output in node.outputs):
            continue
        image = node.image
        if not image:
            raise ValueError(f"{owner} / {node.name}: assign an image or disconnect the texture")
        if image.source == "FILE" and not image.packed_file:
            path = bpy.path.abspath(image.filepath, library=image.library)
            if not Path(path).is_file():
                raise ValueError(f"{owner} / {node.name}: missing image {image.filepath!r}")


def select_objects(collection):
    import bpy

    context = bpy.context
    if collection:
        group = bpy.data.collections.get(collection)
        if not group:
            raise ValueError(f"Unknown collection {collection!r}")
        objects = group.all_objects
    else:
        objects = context.scene.objects
    selected = [obj for obj in objects if obj.type not in {"LIGHT", "CAMERA", "SPEAKER"}]
    if not selected:
        raise ValueError("No exportable objects in the requested collection")
    seen = set()
    members = set(selected)
    morph = any(obj.type == "MESH" and obj.data.shape_keys and len(obj.data.shape_keys.key_blocks) > 1
                for obj in selected)
    for obj in context.view_layer.objects:
        obj.select_set(False)
    for obj in selected:
        if context.view_layer.objects.get(obj.name) != obj:
            raise ValueError(f"{obj.name}: include the collection in the active view layer")
        obj.hide_select = obj.hide_viewport = False
        obj.hide_set(False)
        obj.select_set(True)
        if not obj.select_get():
            raise ValueError(f"{obj.name}: object is hidden or excluded from selection")
        if obj.type != "MESH":
            continue
        if morph:
            if obj.data.shape_keys and not obj.data.shape_keys.use_relative:
                raise ValueError(f"{obj.name}: export relative shape keys")
            # Applying modifiers removes Blender's shape keys. Turn it off
            # for the whole export and make any remaining omission explicit.
            for modifier in obj.modifiers:
                if modifier.type != "ARMATURE" and modifier.show_viewport:
                    raise ValueError(f"{obj.name}: bake {modifier.name!r} before exporting shape keys")
        for slot in obj.material_slots:
            if slot.material:
                check_images(slot.material.node_tree, slot.material.name, seen)
        armature = obj.find_armature()
        if not armature:
            continue
        if armature not in members:
            raise ValueError(f"{obj.name}: include armature {armature.name} in the collection")
        if len(armature.data.bones) > 256:
            raise ValueError(f"{armature.name}: export a rig with at most 256 joints per skin")
        indices = {g.index for g in obj.vertex_groups if g.name in armature.data.bones}
        for vertex in obj.data.vertices:
            if sum(g.group in indices and g.weight > 0 for g in vertex.groups) > 4:
                raise ValueError(f"{obj.name} vertex {vertex.index}: reduce to four joint influences")
    return len(selected), morph


def import_fbx(job):
    """Load only the private, relinked FBX prepared by the recipe reader."""
    import bpy

    if bpy.app.version < (5, 0, 0) or not hasattr(bpy.ops.wm, "fbx_import"):
        raise ValueError("FBX import requires Blender 5 with the native FBX importer (tested with 5.3).")
    if bpy.app.online_access:
        raise ValueError("Run the FBX importer with --offline-mode.")
    bpy.ops.wm.read_factory_settings(use_empty=True)
    config = job["fbx"]
    result = bpy.ops.wm.fbx_import(
        filepath=job["source"],
        global_scale=config["scale"],
        use_custom_props=False,
        use_anim=job["animations"] != "none",
        anim_offset=0.0,
        validate_meshes=True,
    )
    if "FINISHED" not in result:
        raise ValueError("Cannot open the staged FBX")
    scene = bpy.context.scene
    rate = scene.render.fps / scene.render.fps_base
    textures = {}
    for image in bpy.data.images:
        if image.source != "FILE":
            continue
        path = Path(bpy.path.abspath(image.filepath))
        name = config["images"].get(path.name)
        if not name or path.parent != Path(job["source"]).parent or min(image.size) == 0:
            raise ValueError(f"FBX image {name or path.name!r} could not be loaded from the staged textures.")
        image.name = name
        textures[name] = list(image.size)
    rigs = [obj for obj in scene.objects if obj.type == "ARMATURE"]
    actions = []
    rename = config["rename"]
    owners = {obj.name for obj in scene.objects}
    edits = []
    for action in bpy.data.actions:
        original = action.name
        owner, sep, take = original.partition("|")
        default = take if sep and owner in owners and take else original
        name = rename.get(original, default)
        start, end = action.frame_range
        actions.append({"source": original, "name": name, "duration": round((end - start) / rate, 6)})
        edits.append((action, name))
    unknown = sorted(set(rename) - {item["source"] for item in actions})
    if unknown:
        raise ValueError(f"Unknown FBX take {unknown[0]!r}. Use the exact source name from --status.")
    if len(set(name for _, name in edits)) != len(edits):
        raise ValueError("Two FBX takes have the same target name. Disambiguate with fbx.rename.")
    # Use two passes so swapping two take names does not add .001 suffixes.
    for index, (action, _) in enumerate(edits):
        action.name = f"__ifscape_private_{index}"
    for action, name in edits:
        action.name = name
        if action.name != name:
            raise ValueError(f"Blender could not preserve action name {name!r}. Use a shorter fbx.rename.")
    return {
        "actions": actions,
        "textures": textures,
        "roots": sorted(obj.name for obj in scene.objects if not obj.parent and obj.type not in {"LIGHT", "CAMERA"}),
        "rigs": [
            {"name": rig.name, "joints": len(rig.data.bones), "roots": [b.name for b in rig.data.bones if not b.parent]}
            for rig in rigs
        ],
    }


def export(job):
    import bpy

    extra = {}
    if "fbx" in job:
        extra["fbx"] = import_fbx(job)
    else:
        result = bpy.ops.wm.open_mainfile(filepath=job["source"], load_ui=False, use_scripts=False)
        if "FINISHED" not in result:
            raise ValueError("Cannot open the source .blend")
    if bpy.context.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")
    count, morph = select_objects(job.get("collection"))
    mode = job.get("animations", "actions")
    options = dict(
        filepath=job["destination"], check_existing=False, export_format="GLB",
        use_selection=True, export_yup=True, export_apply=not morph,
        export_materials="EXPORT", export_image_format="AUTO", export_tangents=True,
        export_skins=True, export_all_influences=True, export_morph=morph,
        export_animations=mode != "none", export_animation_mode="NLA_TRACKS" if mode == "tracks" else "ACTIONS",
        export_force_sampling=True, export_frame_step=1, export_anim_slide_to_zero=True,
    )
    if "copyright" in job:
        options["export_copyright"] = job["copyright"]
    if "fbx" in job:
        # Blender's key reduction turns constant root channels into two STEP
        # keys. Keep sampled curves continuous for root-motion extraction.
        options["export_optimize_animation_size"] = False
    if morph:
        options.update(export_morph_normal=True, export_morph_tangent=True,
                       export_morph_animation=mode != "none", export_try_sparse_sk=True)
    if "FINISHED" not in bpy.ops.export_scene.gltf(**options):
        raise ValueError("glTF export was cancelled")
    scene = bpy.context.scene
    return {
        "version": bpy.app.version_string,
        "objects": count,
        "fps": scene.render.fps / scene.render.fps_base,
        **extra,
    }


def main():
    folder = Path(sys.argv[sys.argv.index("--") + 1])
    result = folder / "status.json"
    index = None
    try:
        job = json.loads((folder / "job.json").read_text(encoding="utf-8"))
        if "batch" in job:
            items = []
            for index, item in enumerate(job["batch"]):
                if "fbx" not in item:
                    raise ValueError("Only staged FBX inputs can share a Blender process.")
                # import_fbx resets the scene to empty factory settings first.
                items.append(export(item))
            report = {"batch": items}
        else:
            report = export(job)
    except Exception as exc:
        result.write_text(json.dumps({"error": str(exc), "index": index}), encoding="utf-8")
        raise
    result.write_text(json.dumps(report), encoding="utf-8")


if __name__ == "__main__":
    main()
