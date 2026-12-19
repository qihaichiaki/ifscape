"""Generate an animated, local shape key for the optional Blender round trip."""

import json
from pathlib import Path
import sys

import bpy


def main():
    folder = Path(sys.argv[sys.argv.index("--")+1])
    folder.mkdir()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.mesh.primitive_uv_sphere_add(segments=24, ring_count=16)
    face = bpy.context.object
    face.name = "Face"
    face.shape_key_add(name="Basis")
    blink = face.shape_key_add(name="Blink")
    for p in blink.data:
        if p.co.y < -.8:
            p.co.z *= .05
    for frame, weight in ((1, 0.), (11, 1.), (21, 0.)):
        blink.value = weight
        blink.keyframe_insert("value", frame=frame)
    face.data.shape_keys.animation_data.action.name = "wink"
    scene = bpy.context.scene
    scene.frame_start, scene.frame_end = 1, 21
    scene.render.fps = 20
    scene.frame_set(1)
    bpy.ops.wm.save_as_mainfile(filepath=str(folder / "wink.blend"), compress=True)
    recipe = {"source": "wink.blend", "output": "assets/wink.glb", "animations": "actions"}
    (folder / "wink.json").write_text(json.dumps(recipe), encoding="utf-8")


if __name__ == "__main__":
    main()
