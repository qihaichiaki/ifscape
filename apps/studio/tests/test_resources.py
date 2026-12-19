"""Resource staging must never change an open document or a file on disk."""

import shutil
import unittest

from apps.studio.resources import Pending, scan
from apps.studio.session import Session
from apps.studio.tests.environment import ROOT, studio_home
from apps.studio.tests.test_lighting import dark_room
from toolchain.projects.project import Problem, Project, write_json


class Resources(unittest.TestCase):
    def setUp(self):
        self.root = studio_home(self) / "gallery"
        shutil.copytree(ROOT / "templates/basic3d", self.root)
        self.project = Project.load(str(self.root))
        self.source = self.root / self.project.game["scene"]
        self.script = self.root / self.project.game["script"]
        self.map = self.root / "assets/灯.ibl"
        self.map.write_bytes(dark_room())
        self.s = Session(self.project)

    def pending(self, target=None, **kwargs):
        return Pending(self.s, {"target": target or scan(self.s, {})["target"], **kwargs})

    def reject(self, code, *args, **kwargs):
        with self.assertRaises(Problem) as caught:
            self.pending(*args, **kwargs)
        self.assertEqual(caught.exception.code, code)

    def edit(self, value):
        self.s.doc.edit({"path": "/environment/ibl", "value": value}, "studio")

    def test_catalog_delta_and_late_change(self):
        self.reject("unchanged_resources")
        (self.root / "assets/.private.lua").write_bytes(b"return {}")
        self.assertEqual(scan(self.s, {})["total"], 0)
        self.map.unlink()
        self.script.write_bytes(b"return {}")
        write_json(self.root / "scenes/新馆.json", {"name": "hall", "entities": []})
        plan = scan(self.s, {"offset": 1, "limit": 1})
        self.assertEqual(plan["counts"], {"added": 1, "removed": 1, "changed": 1})
        self.assertEqual(plan["files"], [{"path": "assets/灯.ibl", "kind": "removed"}])
        pending = self.pending(plan["target"])
        self.assertNotIn("assets/.private.lua", [file["path"] for file in pending.files])
        self.assertIs(pending.doc, self.s.doc)
        self.script.write_bytes(b"return {} -- external edit")
        self.reject("stale_resources", plan["target"])
        with self.assertRaises(Problem) as caught:
            pending.accept(self.s, pending.key)
        self.assertEqual(caught.exception.code, "stale_resources")
        self.assertEqual(self.s.stamp, plan["stamp"])

    def test_active_document_and_history(self):
        original = self.source.read_bytes()
        self.edit("assets/灯.ibl")
        self.source.write_bytes(original + b"  \n")
        self.reject("source_conflict", resetHistory=True)
        self.assertTrue(self.s.doc.overrides)
        self.s.doc.travel(True)
        plan = scan(self.s, {})
        self.assertEqual(plan["resetHistory"], [self.s.doc.scene])
        self.reject("history_reset_required")
        self.assertIsNot(self.pending(resetHistory=True).doc, self.s.doc)
        self.assertEqual(self.source.read_bytes(), original + b"  \n")
        self.assertEqual(self.s.doc.raw[self.s.doc.scene], original)
        self.assertEqual(len(self.s.doc.redo), 1)

    def test_moved_resource_in_draft_undo_and_redo(self):
        self.edit("assets/灯.ibl")
        self.map.unlink()
        self.reject("invalid_scene")
        self.map.write_bytes(dark_room())
        self.edit("")
        self.map.unlink()
        self.reject("history_conflict")
        self.map.write_bytes(dark_room())
        self.s.doc.travel(True)
        self.s.doc.travel(True)
        self.map.unlink()
        self.reject("history_conflict")
        self.assertEqual((len(self.s.doc.undo), len(self.s.doc.redo)), (0, 2))

    def test_changed_native_sources_require_build(self):
        source = self.root / "src"
        source.mkdir(exist_ok=True)
        (source / "lighting.cpp").write_bytes(b"// relink")
        self.reject("rebuild_required")

    def test_unrelated_scene_preserves_history(self):
        self.edit("assets/灯.ibl")
        write_json(self.root / "scenes/hall.json", {"name": "hall", "entities": []})
        pending = self.pending()
        self.assertIs(pending.doc, self.s.doc)
        self.assertEqual(len(pending.doc.undo), 1)
        self.assertEqual(self.s.resource_epoch, 0)
        self.assertNotIn("scenes/hall.json", self.s.library.names)

    def test_only_live_browser_can_accept(self):
        with self.assertRaises(Problem) as caught:
            self.s.request(
                {
                    "v": 1,
                    "session": self.s.id,
                    "copy": self.project.copy_id,
                    "op": "resources.accept",
                    "base": self.s.revision,
                    "args": {"key": "invalid"},
                }
            )
        self.assertEqual(caught.exception.code, "unknown_operation")
