"""Joint endpoint ownership, ranges and authoring diagnostics."""

import argparse
import tempfile
import unittest
from pathlib import Path

from tests.regression.partition import fixture
from toolchain.assets import partition
from toolchain.projects.project import Problem, read_object, scratch_dir, write_json
from toolchain.projects.validate import Check, validate


class JointChecks(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=scratch_dir())
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)
        self.project = fixture(self.path, 1)
        self.file = self.path / "scenes/main.json"
        self.link = dict(
            id="drive",
            type="hinge",
            a="post",
            b="gate",
            anchor=[1, 0, 3],
            limits=[0, 90],
            motor=dict(speed=60, maxForce=22),
        )
        self.body = dict(type="dynamic", lockRotation=False, angularVelocity=[0, 1, 0], linearDamping=0.1)
        self.doc = dict(
            name="dock",
            prefabs={"gate": dict(body3d=self.body)},
            entities=[
                dict(id="post", body3d={}),
                dict(id="gate", prefab="gate"),
                dict(id="step", mesh=dict(model="@cube")),
            ],
            joints3d=[self.link],
        )

    def problems(self):
        check = Check(self.project)
        check.file = "scenes/main.json"
        check.scene(self.doc)
        return {issue["path"] for issue in check.issues}

    def test_fields(self):
        self.assertFalse(self.problems())
        self.doc["solver3d"] = dict(velocityIterations=0, positionIterations=True)
        self.assertEqual(self.problems(), {"/solver3d/velocityIterations", "/solver3d/positionIterations"})
        for substeps in (True, 1.5, 0, 9):
            self.doc["solver3d"] = dict(substeps=substeps)
            self.assertEqual(self.problems(), {"/solver3d/substeps"})
        self.doc["solver3d"] = dict(velocityIterations=24, positionIterations=6, substeps=8)
        self.assertFalse(self.problems())
        self.link.update(
            axis=[0, 0, 0],
            limits=[10, 330],
            motor=dict(speed=False, maxForce=0),
            enabled="true",
            collide=1,
            breakForce=-3,
            breakTorque=[],
            note={},
            anchor=[1],
        )
        paths = self.problems()
        for prop in (
            "axis",
            "limits",
            "motor/speed",
            "motor/maxForce",
            "enabled",
            "collide",
            "breakForce",
            "breakTorque",
            "note",
            "anchor",
        ):
            self.assertIn("/joints3d/0/" + prop, paths)
        self.link.update(type="ball")
        self.assertIn("/joints3d/0/motor", self.problems())

    def test_references(self):
        self.body["lockRotation"] = True
        self.body["angularDamping"] = -1
        self.assertIn("/joints3d/0/b", self.problems())
        self.assertIn("/entities/1/body3d/angularVelocity", self.problems())
        self.assertIn("/entities/1/body3d/angularDamping", self.problems())
        self.body.update(lockRotation=False, angularDamping=0)
        self.doc["joints3d"].append(dict(self.link, a="gate", b="post"))
        self.assertEqual(self.problems(), {"/joints3d/1/id", "/joints3d/1/b"})
        self.link.update(a="step", b="missing")
        self.assertTrue({"/joints3d/0/a", "/joints3d/0/b"} <= self.problems())

    def test_do_not_split_joint(self):
        write_json(self.file, self.doc)
        parser = argparse.ArgumentParser()
        partition.register(parser.add_subparsers())

        def action(*extra):
            return partition.dispatch(parser.parse_args(["partition", str(self.path), "--grid", "16", *extra]))

        with self.assertRaises(Problem):
            action("--root", "post")
        report = action("--rebase", "--out", "scenes/yard")
        result = read_object(self.path / report["entry"])
        self.assertEqual(result["joints3d"], [self.link])
        self.assertEqual([e["id"] for e in result["entities"]], ["post", "gate"])
        self.assertEqual(validate(self.project)["issues"], [])
