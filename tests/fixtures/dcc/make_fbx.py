"""Run in Blender with -- NEW_DIRECTORY. No downloads or source saves.

Reuse the CC0 Quaternius rig and clips from templates/locomotion/NOTICE.txt
and the original Ifscape panel texture from the same template.
"""

from pathlib import Path
import shutil
import sys

import bpy


def make(folder):
    folder.mkdir(parents=True)
    assets = Path(__file__).resolve().parents[3] / "templates/locomotion/assets"
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.context.scene.render.fps = 30
    bpy.ops.import_scene.gltf(filepath=str(assets / "models/actor.glb"))
    rig = next(o for o in bpy.context.scene.objects if o.type == "ARMATURE")
    mesh = next(o for o in bpy.context.scene.objects if o.type == "MESH")
    rig.animation_data.action = None
    for track in list(rig.animation_data.nla_tracks):
        rig.animation_data.nla_tracks.remove(track)
    for bone in rig.pose.bones:
        bone.matrix_basis.identity()
    bpy.ops.object.select_all(action="DESELECT")
    rig.select_set(True)
    mesh.select_set(True)
    image = folder / "砖 色.png"
    shutil.copyfile(assets / "materials/panel.png", image)
    tree = bpy.data.materials["M_Main"].node_tree
    shader = next(n for n in tree.nodes if n.type == "BSDF_PRINCIPLED")
    tex = tree.nodes.new("ShaderNodeTexImage")
    tex.image = bpy.data.images.load(str(image))
    tree.links.new(tex.outputs["Color"], shader.inputs["Base Color"])
    bpy.context.view_layer.update()
    for name, embedded in (("厘米", False), ("米", True), ("动作", False)):
        mesh.select_set(name != "动作")
        result = bpy.ops.export_scene.fbx(
            filepath=str(folder / f"{name}.fbx"),
            use_selection=True,
            object_types={"MESH", "ARMATURE"},
            bake_anim=True,
            bake_anim_use_all_actions=True,
            bake_anim_use_nla_strips=False,
            bake_anim_step=1,
            bake_anim_simplify_factor=0,
            add_leaf_bones=False,
            path_mode="COPY" if embedded else "RELATIVE",
            embed_textures=embedded,
            axis_forward="-Y" if embedded else "-Z",
            axis_up="Z" if embedded else "Y",
            apply_scale_options="FBX_SCALE_UNITS" if embedded else "FBX_SCALE_NONE",
        )
        if "FINISHED" not in result:
            raise ValueError("FBX fixture was not exported")
    image.rename(folder / "贴图.png")  # The original FBX path must no longer work.


if __name__ == "__main__":
    make(Path(sys.argv[sys.argv.index("--") + 1]))
