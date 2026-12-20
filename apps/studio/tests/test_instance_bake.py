"""An interrupted bake must leave the visible draft and both project trees unchanged."""

from copy import deepcopy
from hashlib import sha256
import unittest
from unittest.mock import patch

from apps.studio.instance_bake import Candidate
from apps.studio.resources import Pending, scan
from apps.studio.session import Session
from apps.studio.tests.environment import studio_home
from apps.studio.tests.scatter_fixture import fixture, MAIN
from apps.studio.tests.test_scatter import BRUSH
from toolchain.projects.project import Problem, read_object
from toolchain.workspace import locations


class Bake(unittest.TestCase):
    def setUp(self):
        self.game = fixture(studio_home(self))
        self.root = self.game.path
        self.scene = self.root / MAIN
        self.original = self.scene.read_bytes()
        self.s = Session(self.game)
        self.s.target = "windows"
        self.addCleanup(self.s.release_resources)
        self.op("compose", add=[{"source": "assets/larch.gltf", "id": "雪松"}])
        self.first = {"copy": {"ids": ["雪松"], "scatter": BRUSH}, "instances": {"clusterSize": 16}}

    def op(self, op, **args):
        s = self.s
        return s.request(
            {"op": op, "session": s.id, "copy": self.game.copy_id, "args": args, "v": 1, "base": s.revision}
        )

    def trial(self, args):
        info = self.op("plan", **args)["instanceDraft"]
        candidate = Candidate(self.s, {**args, "ticket": info["ticket"]}, "cli")
        pending = Pending(self.s, {}, candidate)
        pending.build(self.s)
        self.addCleanup(pending.work.cleanup)
        return pending, info

    def accept(self, pending):
        self.s.pending_resources = pending
        self.s.modify("resources.accept", {"key": pending.key}, "ui")

    def again(self):
        result = self.op("instances.read")
        args = {k: result[k] for k in ("copy", "instances")}
        args["copy"]["scatter"]["seed"] += 1
        return args

    def test_isolated_pack_accept_sparse_replacement_recovery_and_undo(self):
        before, original = self.s.doc.content, self.s.doc
        pending, first = self.trial(self.first)
        key, stream, recipe = first["id"], first["file"], first["recipeFile"]
        self.assertNotIn(key, original.origins)
        self.assertEqual(len(original.undo), 1)
        self.assertFalse((self.root / stream).exists())
        self.assertFalse((self.root / recipe).exists())
        data = pending.binary / "data"
        self.assertEqual(sha256((data / stream).read_bytes()).hexdigest(), first["sha256"])
        self.assertEqual((data / MAIN).read_bytes(), self.original)
        self.assertFalse((data / recipe).exists())
        self.assertEqual(pending.doc.rows[key]["mesh"]["instances"], stream)
        self.accept(pending)
        self.assertEqual(self.s.selection, key)
        self.assertEqual(scan(self.s, {})["total"], 0)
        self.assertEqual(self.op("instances.read", id=key)["copy"], self.first["copy"])
        self.assertEqual(read_object(self.root / recipe)["source"], first["sha256"])
        self.assertEqual(self.scene.read_bytes(), self.original)
        self.assertEqual(self.op("catalog.preview", source=stream)["item"]["instances"]["count"], 80)
        self.op("undo")
        self.assertEqual(self.s.doc.content, before)
        self.assertEqual(self.s.selection, "雪松")
        self.op("redo")
        self.s.doc.save(self.s.stamp, "cli", self.s.folder)
        # Use a fresh session to ensure sparse changes also apply to saved roots.
        self.s.release_resources()
        self.s = Session(self.game)
        self.s.target = "windows"
        self.addCleanup(self.s.release_resources)
        self.op("select", id=key)
        pending, second = self.trial(self.again())
        self.assertNotEqual(stream, second["file"])
        self.assertEqual(second["id"], key)
        self.assertFalse((pending.binary / "data" / recipe).exists())
        self.accept(pending)
        (patch_row,) = self.s.doc.diff()
        self.assertEqual(patch_row["path"], f"/entities/{key}/mesh/instances")
        self.assertEqual(patch_row["before"], stream)
        recovered = Session(self.game)
        recovered.doc.edit({"changes": self.s.doc.diff()}, "recovery", recovery=True)
        self.assertEqual(recovered.doc.content, self.s.doc.content)
        self.op("undo")
        self.assertFalse(self.s.doc.diff())
        self.assertEqual(self.op("instances.read")["file"], stream)
        self.op("redo")
        self.assertEqual(self.op("instances.read")["file"], second["file"])
        self.assertEqual(sha256((self.root / stream).read_bytes()).hexdigest(), first["sha256"])

    def test_changed_ticket_and_cancel(self):
        planned = self.op("plan", **self.first)["instanceDraft"]
        wrong = deepcopy(self.first)
        wrong["copy"]["scatter"]["seed"] += 1
        with self.assertRaises(Problem) as caught:
            self.op("instances.bake", **wrong, ticket=planned["ticket"])
        self.assertEqual(caught.exception.code, "stale_instances")
        before = self.s.doc.content
        pending, info = self.trial(self.first)
        pending.work.cleanup()
        self.assertEqual(self.s.doc.content, before)
        self.assertNotIn(info["id"], self.s.doc.origins)
        self.assertFalse((self.root / info["file"]).exists())
        self.assertFalse((self.root / info["recipeFile"]).exists())
        self.assertEqual(len(self.s.doc.undo), 1)

    def test_external_recipe_interference_and_moved_root(self):
        pending, info = self.trial(self.first)
        self.accept(pending)
        args = self.again()
        second, next_info = self.trial(args)
        old = self.root / info["recipeFile"]
        old.write_bytes(old.read_bytes() + b"\n")
        with self.assertRaises(Problem) as caught:
            second.accept(self.s, second.key)
        self.assertEqual(caught.exception.code, "recipe_conflict")
        self.assertFalse((self.root / next_info["file"]).exists())
        with self.assertRaises(Problem) as caught:
            self.op("plan", **args)
        self.assertEqual(caught.exception.code, "recipe_conflict")
        self.op("edit", path=f"/entities/{info['id']}/position", value=[1, 0, 0])
        with self.assertRaises(Problem) as caught:
            self.op("instances.read")
        self.assertEqual(caught.exception.code, "moved_instances")

    def test_concurrent_install_does_not_overwrite_or_leak_the_pair(self):
        before = self.s.doc.content
        pending, info = self.trial(self.first)
        author, file = self.root / info["recipeFile"], self.root / info["file"]
        install = locations.install_bytes

        def race(path, raw):
            if path == file:
                install(file, b"unrelated")
            install(path, raw)

        with patch.object(locations, "install_bytes", race), self.assertRaises(Problem) as caught:
            pending.accept(self.s, pending.key)
        self.assertEqual(caught.exception.code, "source_conflict")
        self.assertFalse(author.exists())
        self.assertEqual(file.read_bytes(), b"unrelated")
        self.assertEqual(self.s.doc.content, before)
        self.assertEqual(self.scene.read_bytes(), self.original)

    def test_never_remove_a_modified_author_file_during_rollback(self):
        pending, info = self.trial(self.first)
        author, file = self.root / info["recipeFile"], self.root / info["file"]
        install = locations.install_bytes

        def race(path, raw):
            if path == file:
                author.write_bytes(b"artist's changes")
                raise PermissionError()
            install(path, raw)

        with patch.object(locations, "install_bytes", race), self.assertRaises(Problem) as caught:
            pending.accept(self.s, pending.key)
        self.assertEqual(caught.exception.code, "rollback_conflict")
        self.assertEqual(author.read_bytes(), b"artist's changes")
        self.assertFalse(file.exists())
