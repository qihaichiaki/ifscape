"""Self-contained morph accessors, contacts with other motion and real Blender export."""

import json
import os
from pathlib import Path
from runpy import run_path
import struct
import subprocess
import tempfile
from types import SimpleNamespace
import unittest

from toolchain.assets import blender, preflight, retarget
from toolchain.build.package import sha256
from toolchain.projects.project import ROOT, Problem, scratch_dir
from toolchain.projects.validate import Check

fixture = run_path(str(ROOT / "tests/fixtures/dcc/make_automaton.py"))
import numpy as np
from toolchain.assets.retarget_io import library


def shaped(ids=(1, 2), *, translation=0., flat=False):
    scene = fixture["actor"](True)
    doc = scene.doc
    mesh = doc["meshes"][0]
    mesh.update(extras={"targetNames": ["blink", "puff"]}, weights=[.1, .3])
    node = len(doc["nodes"])-1
    doc["nodes"][node].update(name="Face", weights=[.2, -.4])
    dense = scene.view(struct.pack("<6f", translation, .2, 0, translation, .5, 0))
    indices = scene.view(bytes(ids))
    for primitive in mesh["primitives"]:
        n = doc["accessors"][primitive["attributes"]["POSITION"]]["count"]
        # Base and sparse replacements have different strides.
        view = scene.view(struct.pack("<4f", translation, 0., .3, 4.)*n)
        doc["bufferViews"][view]["byteStride"] = 16
        a = len(doc["accessors"])
        doc["accessors"].append({"bufferView": view, "count": n, "componentType": 5126, "type": "VEC3",
                                 "min": [translation, 0., 0.], "max": [translation, .5, .3],
                                 "sparse": {"count": 2, "indices": {"bufferView": indices, "componentType": 5121},
                                            "values": {"bufferView": dense}}})
        doc["accessors"].append({"count": n, "componentType": 5126, "type": "VEC3"})
        if flat:
            primitive["attributes"].pop("NORMAL")
        primitive["targets"] = [{"POSITION": a}, {} if flat else {"NORMAL": a+1}]
    pulse = doc["animations"][0]
    values = scene.accessor([0., -.2, .7, .6, 0., -.2], "SCALAR")
    pulse["samplers"].append({"input": pulse["samplers"][0]["input"], "output": values})
    pulse["channels"].append({"sampler": 1, "target": {"path": "weights", "node": node}})
    doc["buffers"][0]["byteLength"] = len(scene.data)
    return scene


class Morph(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=scratch_dir())
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.asset = self.folder / "shape.glb"

    def test_scene_overrides(self):
        gaze = dict(node="Face", target="Gaze", weight=-.95)
        eye = dict(node="Face", target="#3", weight=0.)
        check = Check(None)
        check.morphs("/mesh/morphs", [gaze, eye], "assets/guide.glb")
        self.assertFalse(check.issues)
        for items in ([gaze, gaze], [dict(gaze, weight=True)], [dict(eye, node="")],
                      [dict(gaze, hidden=True)], ["Gaze"], {}, None):
            with self.subTest(items=items):
                check.issues.clear()
                check.morphs("/mesh/morphs", items, "assets/guide.glb")
                self.assertTrue(check.issues)

    def test_sparse_interleaved_defaults_and_animated_seam(self):
        self.asset.write_bytes(shaped().bytes())
        report = preflight.inspect(self.asset, {"clips": {"pulse": {"loop": True}}})
        self.assertEqual(0., report["clips"][0]["seam"]["weights"])
        self.assertEqual(["blink", "puff"], report["morphs"][0]["targets"])
        self.assertEqual([.2, -.4], report["morphs"][0]["weights"])
        with library(self.asset) as r:
            index = r.doc["meshes"][0]["primitives"][0]["targets"][0]["POSITION"]
            rows = r.streams.rows(index, "", "VEC3", sparse=True)
            np.testing.assert_allclose([rows[0], rows[1], rows[2]], [[0, 0, .3], [0, .2, 0], [0, .5, 0]])

    def test_retarget_keeps_target_shape_motion_and_original(self):
        folder = self.folder / "case"
        fixture["make"](folder)
        model = shaped()
        # Halfway to the target timeline, the peak lies between baked ticks.
        # Exact LINEAR corners survive resampling onto the patrol.
        clock = model.accessor([0., .6234, 2.], "SCALAR")
        model.doc["animations"][0]["samplers"][-1]["input"] = clock
        model.doc["buffers"][0]["byteLength"] = len(model.data)
        self.asset.write_bytes(model.bytes())
        before = sha256(self.asset)
        args = SimpleNamespace(source=folder / "courier.glb", target=self.asset, profile=folder / "profile.json",
                               out=folder / "play.glb", replace=None)
        retarget.dispatch(args)
        self.assertEqual(before, sha256(self.asset))
        with library(args.out) as r:
            sample = r.sample("patrol", np.array([0., .3117, 1.]))
            np.testing.assert_allclose(sample[r.node("Face"), "weights"], [[0., -.2], [.7, .6], [0., -.2]],
                                       atol=1.e-6)

    def test_reserved_and_duplicate_names_use_indices(self):
        for names in (["face", "face"], ["#1", "#0"]):
            model = shaped()
            model.doc["nodes"][-1]["name"] = "#0"
            model.doc["meshes"][0]["extras"]["targetNames"] = names
            self.asset.write_bytes(model.bytes())
            item = preflight.inspect(self.asset)["morphs"][0]
            self.assertEqual(f"#{item['index']}", item["node"])
            self.assertEqual(["#0", "#1"], item["targets"])

    def test_bad_targets_and_invalid_sparse_storage(self):
        for ids in ((1, 1), (2, 1), (1, 255)):
            with self.subTest(ids=ids), self.assertRaises(Problem):
                self.asset.write_bytes(shaped(ids).bytes())
                preflight.inspect(self.asset)
        for edit in (
            lambda d: d["meshes"][0]["primitives"][0]["targets"].pop(),
            lambda d: d["meshes"][0].update(weights=[.1]),
            lambda d: d["nodes"][-1].update(weights=["a", 0.]),
            lambda d: d["meshes"][0]["primitives"][0]["targets"][0].update(TANGENT=0),
            lambda d: d["accessors"][-1].update(count=4),
            lambda d: d["meshes"][0]["extras"].update(targetNames=["missing"]),
        ):
            scene = shaped()
            edit(scene.doc)
            with self.subTest(edit=edit), self.assertRaises(Problem):
                self.asset.write_bytes(scene.bytes())
                preflight.inspect(self.asset)

    @unittest.skipUnless(os.getenv("IFSCAPE_TEST_MORPH_PLAYER"), "Set IFSCAPE_TEST_MORPH_PLAYER to a dev player")
    def test_skinned_culling_pass_sharing_and_retirement(self):
        binary = Path(os.environ["IFSCAPE_TEST_MORPH_PLAYER"])
        self.asset = self.folder / "assets/actor.glb"
        self.asset.parent.mkdir()
        (self.folder / "scenes").mkdir()
        (self.folder / "assets/scripts").mkdir()
        scene, script = "scenes/test.json", "assets/scripts/test.lua"
        (self.folder / "game.json").write_text(json.dumps(dict(
            id="shapes", title="Shapes", width=480, height=360, seed=8, scene=scene, script=script)))
        (self.folder / script).write_text("""
return {
  start=function(c)
    if c.entity("a").position[1]==0 then return end
    c.morph3D("a","Face","blink",-1)
    assert(c.morph3D("a","Face","#0")==-1)
    assert(math.abs(c.morph3D("b","Face","blink")-.2)<.0001)
    c.morph3D("b","Face","blink",1)
    c.morph3D("c","Face","blink",1)
  end,
  update=function(c)
    if c.frame==2 then
      for _,id in ipairs({"a","b","c"}) do c.morph3D(id,"Face","blink",0) end
    elseif c.frame==4 then
      for _,id in ipairs({"a","b","c"}) do
        c.set(id,{position={0,0,0}})
        c.morph3D(id,"Face","blink",false)
      end
      assert(math.abs(c.morph3D("a","Face","blink")-.2)<.0001)
    end
  end
}""")

        def draw(model, positions, frames):
            self.asset.write_bytes(model.bytes())
            preflight.inspect(self.asset)
            actors = [dict(id=k, position=[x, 0, 0], mesh=dict(model="assets/actor.glb"))
                      for k, x in zip("abc", positions)]
            (self.folder / scene).write_text(json.dumps(dict(
                name="forms", entities=actors, environment=dict(shadows=True, shadowCascades=2),
                camera3d=dict(eye=[0, 1.4, 5], target=[0, 1, 0], fov=40, near=.03, far=30))))
            steps = []
            for i in range(frames):
                if i:
                    steps.append(dict(op="advance", frames=1))
                steps.extend([dict(op=op, name=f"pose{i}") for op in ("capture", "snapshot")])
            probe = self.folder / "probe.json"
            report = self.folder / "report.json"
            probe.write_text(json.dumps(dict(steps=steps)))
            subprocess.run([binary, "--project", self.folder, "--engine", ROOT / "engine",
                            "--script", probe, "--report", report, "--out", self.folder],
                           cwd=self.folder, timeout=75, check=True)
            result = json.loads(report.read_bytes())
            self.assertTrue(result["ok"], result["errors"])
            self.assertEqual(0, result["released"]["gpuObjects"])
            return [snap["state"]["resources"]["gpu"]["stage"] for snap in result["snapshots"]]

        self.assertNotIn("morphStreams", draw(fixture["actor"](True), [0], 1)[0])
        for flat in (False, True):
            # All bind boxes start outside the camera. The signed offsets
            # move the actors into view, two sharing an identical shape.
            with self.subTest(flat=flat):
                stages = draw(shaped(translation=6., flat=flat), [4.5, -6., -4.5], 5)
                self.assertEqual([9, 9, 0, 0, 9], [s["visibleDraws"] for s in stages])
                self.assertGreater(stages[0]["shadowDraws"], 0)
                self.assertEqual([6, 0, 0, 0, 3], [s["morphUploads"] for s in stages])
                self.assertEqual([6, 6, 6, 0, 3], [s["morphStreams"] for s in stages])
                self.assertEqual(0, stages[3]["morphScratchBytes"])
                self.assertEqual(0, stages[3]["morphStreamBytes"])
                self.assertEqual(stages[0]["morphUploadBytes"], stages[0]["morphStreamBytes"])

    @unittest.skipUnless(os.getenv("IFSCAPE_TEST_BLENDER"), "Set IFSCAPE_TEST_BLENDER for a local DCC round trip")
    def test_blender_shape_key_round_trip(self):
        binary = Path(os.environ["IFSCAPE_TEST_BLENDER"])
        folder = self.folder / "wink"
        script = ROOT / "tests/fixtures/dcc/make_morph.py"
        subprocess.run([binary, "--background", "--factory-startup", "--disable-autoexec", "--python-exit-code",
                        "1", "--python", script, "--", folder], cwd=self.folder, check=True, timeout=90)
        original = sha256(folder / "wink.blend")
        args = SimpleNamespace(blender=binary, recipe=folder / "wink.json", replace=None)
        report = blender.dispatch(args)
        self.assertEqual(original, sha256(folder / "wink.blend"))
        self.assertEqual(["Blink"], report["morphs"][0]["targets"])
        self.assertIn("weights", report["clips"][0]["seam"])
        with library(Path(report["file"])) as r:
            sample = r.sample(report["animations"][0], np.array([0., .5, 1.]))
            np.testing.assert_allclose(sample[r.node("Face"), "weights"][:, 0], [0., 1., 0.], atol=1e-4)


if __name__ == "__main__":
    unittest.main()
