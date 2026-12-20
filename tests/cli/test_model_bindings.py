"""Declared clips, model nodes and role graphs must survive a model replacement."""

from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from toolchain.assets import fbx_changes
from toolchain.assets.models import _metadata
from toolchain.projects.project import Problem, Project, read_object, scratch_dir, write_json
from toolchain.projects.validate import validate
from tests.cli.test_root_motion import MODEL, variant


class ModelBindings(unittest.TestCase):
    name = "assets/models/actor.glb"

    def setUp(self):
        work = tempfile.TemporaryDirectory(dir=scratch_dir())
        self.addCleanup(work.cleanup)
        self.folder = Path(work.name)
        self.root = self.folder / "工作室"
        shutil.copytree(MODEL.parents[2], self.root)
        self.game = Project.load(str(self.root))
        self.model = self.root / self.name
        self.after = self.folder / "导出.glb"

    def replace(self, *, nodes=None, clips=None):
        def edit(doc):
            for key, changes in (("nodes", nodes), ("animations", clips)):
                for item in doc[key]:
                    if changes and item.get("name") in changes:
                        item["name"] = changes[item["name"]]

        variant(self.model, self.after, edit)

    def protect(self):
        fbx_changes.protect([(self.name, self.model, self.after)])

    def failures(self):
        with self.assertRaises(Problem) as failure:
            self.protect()
        self.assertEqual(failure.exception.code, "fbx_bindings")
        return failure.exception.details["issues"]

    def test_graph_gait_jab_and_stance_diagnostics_survive_prefab_expansion(self):
        info = fbx_changes.preview(self.name, self.model)["bindings"]
        self.assertIn("Walk", info["clips"])
        self.assertIn("spine_02", info["nodes"])
        self.replace(clips={"Walk": "步行", "Jump_Loop": "跃起", "Punch_Jab": "拳"})
        errors = self.failures()
        self.assertEqual(len(errors), 3)
        self.assertEqual(
            {row["name"]: (row["file"], row["path"]) for row in errors},
            {
                "Walk": ("assets/gait.motion.json", "/clips/1/clip"),
                "Jump_Loop": ("assets/actor.graph.json", "/states/air/clip"),
                "Punch_Jab": ("assets/actor.prefab.json", "/properties/locomotion/jab/clip"),
            },
        )
        self.assertTrue(validate(self.game)["ok"])
        shutil.copyfile(self.after, self.model)
        self.assertCountEqual(validate(self.game)["issues"], errors)

    def test_unused_prefab_child_socket_and_newly_ambiguous_joint(self):
        file = self.root / "assets/道具.prefab.json"
        write_json(file, dict(mesh=dict(model=self.name), children={"charm": dict(parentNode="root")}))
        self.assertTrue(validate(self.game)["ok"])
        self.replace(nodes={"root": "origin", "spine_01": "pelvis"})
        errors = {row["name"]: row for row in self.failures()}
        self.assertEqual(errors["root"]["file"], "assets/道具.prefab.json")
        self.assertEqual(errors["root"]["path"], "/children/charm/parentNode")
        self.assertIn("Ambiguous", errors["pelvis"]["message"])
        self.assertIn("spine_01", errors)
        shutil.copyfile(self.after, self.model)
        self.assertIn("parentNode", str(validate(self.game)["issues"]))

    def test_direct_clips_layers_and_indices(self):
        file = self.root / "assets/演员.prefab.json"
        write_json(
            file,
            dict(
                mesh=dict(
                    model=self.name,
                    blendAnimation="walk",
                    layers=[
                        dict(animation="Run_Bad", reference="BadRef", additive=True, root="#9999", exclude=["Wrong"])
                    ],
                )
            ),
        )
        rows = validate(self.game)["issues"]
        self.assertEqual({row["name"] for row in rows}, {"walk", "Run_Bad", "BadRef", "#9999", "Wrong"})
        self.assertEqual({row["file"] for row in rows}, {"assets/演员.prefab.json"})

    def test_unrelated_strings_and_already_broken_bindings_do_not_block_repair(self):
        f = self.root / "assets/extra.prefab.json"
        data = _metadata(self.model)[0]
        refs = fbx_changes.preview(self.name, self.model)["bindings"]
        unused = next(item["name"] for item in data["animations"] if item["name"] not in refs["clips"])
        write_json(
            f,
            dict(
                mesh=dict(model=self.name, animation="PreviouslyMissing"),
                properties={"clip": unused, "locomotion": {"jab": {"clip": unused}}},
            ),
        )
        self.replace(clips={unused: "新动作"})
        self.protect()
        self.assertEqual([row["name"] for row in validate(self.game)["issues"]], ["PreviouslyMissing"])

    def test_unchanged_interface_skips_the_project_walk(self):
        variant(self.model, self.after, lambda data: data["asset"].update(generator="new build"))
        with patch.object(fbx_changes, "_references", side_effect=AssertionError("unexpected scan")):
            self.protect()
