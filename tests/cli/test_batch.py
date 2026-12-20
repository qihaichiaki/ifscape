"""Static placement extraction never writes an unrequested scene or modifies an existing source."""

import argparse
import os
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch

from toolchain.assets import batch
from toolchain.assets.instances import HEADER, RECORD
from toolchain.projects.project import Project, Problem, read_object, scratch_dir, write_json
from toolchain.projects.validate import validate


class Batch(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=scratch_dir())
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "assets/scripts").mkdir(parents=True)
        (self.root / "assets/scripts/main.lua").write_text("return {}", encoding="utf8")
        write_json(
            self.root / "game.json",
            dict(
                id="green",
                title="Green",
                width=480,
                height=270,
                script="assets/scripts/main.lua",
                scene="scenes/forest.json",
            ),
        )
        self.path = self.root / "scenes/forest.json"
        self.project = Project.load(str(self.root))
        self.target = "scenes/郊外/grove.json"
        self.payload = self.root / "assets/instances/郊外/grove.instances"
        write_json(self.root / "assets/pine.prefab.json", dict(mesh=dict(model="@cube", roughness=0.8)))
        self.doc = dict(
            name="grove",
            prefabs=dict(pine=dict(source="assets/pine.prefab.json")),
            entities=[dict(id="carrier", position=[21, 1, 5], rotation=[0, 30, 0])],
        )
        self.rows = self.doc["entities"]
        for i in range(21):
            self.rows.append(
                dict(
                    id=f"tree{i}",
                    prefab="pine",
                    parent="carrier",
                    position=[(13 * i) % 21, 0, i / 2],
                    mesh=dict(color=f"#{i:02x}73c9ff"),
                )
            )
        self.rows.insert(6, dict(id="player", properties=dict(health=100)))
        write_json(self.path, self.doc)

    def action(self, *args, select=("--prefix", "tree"), group="grove"):
        p = argparse.ArgumentParser()
        batch.register(p.add_subparsers())
        return batch.dispatch(
            p.parse_args(["batch", str(self.root), *select, "--id", group, "--cluster-size", "8", *args])
        )

    def test_dry_run_and_traceable_copy(self):
        originals = {
            path: path.read_bytes()
            for path in (self.path, self.root / "game.json", self.root / "assets/pine.prefab.json")
        }
        plan = self.action("--full")
        self.assertEqual(
            (21, 23, 3, "carrier", 3),
            tuple(plan[k] for k in ("count", "entitiesBefore", "entitiesAfter", "parent", "clusters")),
        )
        self.assertNotIn("asset", plan)
        self.assertFalse(self.payload.exists())
        out = self.action("--out", self.target, select=("--prefab", "pine"))
        self.assertEqual(out["sha256"], plan["sha256"])
        self.assertNotIn("packedIds", out)
        before = read_object(self.path)
        scene = read_object(self.root / self.target)
        self.assertEqual([e["id"] for e in scene["entities"]], ["carrier", "grove", "player"])
        self.assertEqual(scene["entities"][2], before["entities"][6])
        root = scene["entities"][1]
        self.assertEqual(root["parent"], "carrier")
        self.assertEqual(
            root["mesh"], dict(model="@cube", roughness=0.8, instances=self.payload.relative_to(self.root).as_posix())
        )
        rows = list(struct.iter_unpack(RECORD.format, self.payload.read_bytes()[HEADER.size :]))
        self.assertEqual(len(rows), 21)
        for name, row in zip(plan["packedIds"], rows, strict=True):
            index = int(name[4:])
            self.assertEqual((row[0], row[2], row[9]), ((index * 13) % 21, index / 2, index))
        check = validate(self.project)
        self.assertTrue(check["ok"], check["issues"])
        self.assertEqual(originals, {path: path.read_bytes() for path in originals})
        with self.assertRaises(Problem):
            self.action("--out", self.target)

    def test_exclude_runtime_and_different_attachments(self):
        for fields in (
            dict(visible=False),
            dict(body3d={}),
            dict(properties=dict(health=1)),
            dict(parent=""),
            dict(scale=[1, -1, 1]),
            dict(mesh=dict(roughness=0.3)),
            dict(mesh=dict(color="#ffffff55")),
            dict(mesh=dict(model="@sphere")),
            dict(light=dict(intensity=2)),
            dict(mesh=dict(animation="Walk")),
        ):
            with self.subTest(fields=fields):
                original = self.rows[1]
                self.rows[1] = {**original, **fields}
                write_json(self.path, self.doc)
                with self.assertRaises(Problem):
                    self.action("--out", self.target)
                self.assertFalse(self.payload.exists())
                self.rows[1] = original
        self.rows.append(dict(id="fruit", parent="tree2", mesh=dict(model="@sphere")))
        write_json(self.path, self.doc)
        with self.assertRaisesRegex(Problem, "parents"):
            self.action()
        self.rows.pop()
        self.doc["partition"] = dict(follow="tree1", cells=[dict(id="zone", scene="scenes/empty.json")])
        write_json(self.root / "scenes/empty.json", dict(name="empty", entities=[]))
        write_json(self.path, self.doc)
        with self.assertRaisesRegex(Problem, "followers"):
            self.action()

    def test_reject_partial_or_unsafe_selections(self):
        for select in (("--prefix", "tree20"), ("--prefix", ""), ("--prefab", "none")):
            with self.assertRaises(Problem):
                self.action(select=select)
        for name in ("carrier", "bad/id", ""):
            with self.assertRaises(Problem):
                self.action(group=name)
        for path in (
            "../x.json",
            "assets/x.json",
            "scenes/../new.json",
            "scenes/foo",
            "scenes/.x.json",
            "scenes/feedback/x.json",
            "scenes/forest.json",
        ):
            with self.assertRaises(Problem):
                self.action("--out", path)
        self.assertFalse((self.root / "assets/instances").exists())
        self.payload.parent.mkdir(parents=True)
        self.payload.write_bytes(b"author")
        with self.assertRaises(Problem):
            self.action("--out", self.target)
        self.assertEqual(self.payload.read_bytes(), b"author")
        self.assertFalse((self.root / self.target).exists())

    def test_race_after_installing_payload(self):
        # Simulate another writer claiming the scene after the preflight.
        method = "rename" if os.name == "nt" else "link"
        original = getattr(os, method)

        def collide(source, target):
            if Path(target) == self.root / self.target:
                self.assertTrue(self.payload.exists())
                Path(target).write_bytes(b"author")
            return original(source, target)

        with patch.object(os, method, collide), self.assertRaises(Problem):
            self.action("--out", self.target)
        self.assertFalse(self.payload.exists())
        self.assertEqual((self.root / self.target).read_bytes(), b"author")
