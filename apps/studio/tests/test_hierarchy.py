"""Small, addressable scene reads across drafts, partitions and offline processes."""

import json
import shutil
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from apps.cli import studio
from apps.studio.session import Session
from apps.studio.tests.environment import ROOT, studio_home, template
from apps.studio.tests.test_partitions import fixture, MAIN, PIER, QUALIFIED
from apps.studio.tests.test_prefab_instances import CHILD, GATE, INTENSITY, LAMP, ROOT_ID, make_gate
from toolchain.projects.project import Problem, Project, read_object, write_json


class Hierarchy(unittest.TestCase):
    def setUp(self):
        self.home = studio_home(self)

    def gate(self):
        path = self.home / "共享 灯廊"
        shutil.copytree(ROOT / "templates/basic3d", path)
        project = Project.load(str(path))
        scene = make_gate(project)
        self.s = Session(project)
        return scene

    def op(self, op="hierarchy", **args):
        s = self.s
        return s.request(
            {"v": 1, "session": s.id, "copy": s.project.copy_id, "base": s.revision, "op": op, "args": args}
        )

    def fails(self, code, **args):
        with self.assertRaises(Problem) as error:
            self.op(**args)
        self.assertEqual(error.exception.code, code)

    def test_exact_member_points_to_sparse_override_and_parent_space(self):
        scene = self.gate()
        raw = scene.read_bytes()
        info = self.op("describe")
        self.assertIn("hierarchy", info["reads"])
        self.assertIn("light", info["hierarchy"]["components"])
        with patch("apps.studio.document.world_fields", side_effect=AssertionError):
            result = self.op(id=CHILD)
        self.assertEqual((result["scope"], result["total"], result["revision"]), ("saved", 1, 0))
        item = result["items"][0]
        self.assertEqual(item["instance"]["root"], ROOT_ID)
        self.assertEqual(item["instance"]["path"], "/children/beam/children/lamp~01")
        self.assertEqual(item["origins"], [LAMP + "#", GATE + "#" + item["instance"]["path"]])
        self.assertEqual(item["world"]["position"], [1, 3, 0])
        self.assertEqual(item["editable"]["position"], [0, 1, 0])
        self.assertEqual(item["editable"]["light"]["intensity"], 12)
        self.assertNotIn("body3d", item["editable"])
        self.assertNotIn("model", item["editable"]["mesh"])
        path = item["path"] + "/light/intensity"
        self.assertEqual(path, INTENSITY)
        self.op("edit", scene=result["scene"], path=path, value=5)
        draft = self.op(id=CHILD)
        self.assertEqual((draft["scope"], draft["revision"]), ("draft", 1))
        self.assertEqual(draft["items"][0]["editable"]["light"]["intensity"], 5)
        self.assertEqual(draft["items"][0]["origins"], self.op("source", id=CHILD)["origins"])
        self.assertEqual(scene.read_bytes(), raw)
        self.op("undo")
        self.assertEqual(self.op(id=CHILD)["scope"], "saved")

    def test_search_parent_and_selection_never_expand_runtime_nodes(self):
        self.gate()
        self.s.runtime = {"entities": {"ghost": {"light": {}}}}
        page = self.op(component="light", query="Gate @SPHERE 灯光")
        self.assertEqual([row["id"] for row in page["items"]], [CHILD, "west/beam/lamp~1"])
        self.assertNotIn("editable", page["items"][0])
        roots = self.op(parent="", component="prefab", detail=True)
        self.assertEqual([row["id"] for row in roots["items"]], [ROOT_ID, "west"])
        self.assertIn("body3d", roots["items"][0]["editable"])
        self.assertEqual(self.op(parent=ROOT_ID)["total"], 1)
        self.op("select", ids=["west", CHILD])
        self.assertEqual({row["id"] for row in self.op(selected=True)["items"]}, {"west", CHILD})
        self.fails("unknown_entity", id="ghost")
        self.fails("unknown_entity", parent="ghost")
        for args in (
            {"limit": True},
            {"limit": 101},
            {"id": None},
            {"component": "typo"},
            {"offset": 1},
            {"selected": 0},
        ):
            self.fails("bad_request", **args)

    def test_partition_reports_shared_scene_addresses_without_activating_it(self):
        self.s = Session(fixture(self.home))
        self.op("edit", path="/entities/arch/position", value=[0, 0, -4])
        doc, revision = self.s.doc, self.s.revision
        self.assertEqual(self.op()["cells"], 3)
        result = self.op(id=QUALIFIED)
        self.assertEqual((result["scope"], result["editorScene"], result["scene"]), ("saved", MAIN, PIER))
        self.assertEqual((result["cell"]["scope"], result["cell"]["uses"]), ("draft", 3))
        item = result["items"][0]
        self.assertEqual(item["qualifiedId"], QUALIFIED)
        self.assertEqual(item["id"], "arch/lamp")
        self.assertEqual(item["path"], "/entities/arch~1lamp")
        self.assertEqual(item["hostPosition"], [-4, 2.24, 0])
        self.assertEqual(item["world"]["position"], [0, 2.24, 0])
        self.assertEqual(self.op(cell="北.1", id="arch/lamp")["items"], [item])
        self.assertEqual(self.op(cell="南", component="light")["total"], 1)
        self.assertEqual(self.op(scene=PIER, id="arch/lamp")["items"][0]["world"], item["world"])
        self.fails("unknown_cell", cell="missing")
        self.assertIs(self.s.doc, doc)
        self.assertEqual(self.s.revision, revision)
        self.assertEqual(self.op(id="arch/lamp")["items"][0]["world"]["position"], [0, 2.24, -4])

    def test_cursor_rejects_edits_undo_filter_changes_and_tampering(self):
        self.gate()
        token = self.op(limit=2)["next"]
        self.assertEqual(self.op(limit=2, cursor=token)["offset"], 2)
        self.fails("stale_cursor", limit=2, cursor={**token, "offset": 3})
        self.fails("stale_cursor", limit=2, cursor=token, component="mesh")
        self.fails("stale_cursor", limit=2, cursor=None)
        self.op("edit", path=INTENSITY, value=8)
        self.fails("stale_cursor", limit=2, cursor=token)
        self.op("undo")
        self.fails("stale_cursor", limit=2, cursor=token)

    def test_offline_cursor_is_stable_between_processes_until_file_order_changes(self):
        scene = self.gate()

        def project(**args):
            request = SimpleNamespace(
                action="project",
                project=str(self.s.project.path),
                request=None,
                base=None,
                op="hierarchy",
                args=json.dumps(args),
                select=None,
            )
            return studio.dispatch(request, None)

        page = project(limit=3)
        token = page["next"]
        rows = page["items"]
        while page["next"]:
            page = project(limit=3, cursor=page["next"])
            rows += page["items"]
        self.assertEqual([item["id"] for item in rows], list(self.s.doc.current["entities"]))
        data = read_object(scene)
        data["entities"].reverse()
        write_json(scene, data)
        with self.assertRaises(Problem) as error:
            project(limit=3, cursor=token)
        self.assertEqual(error.exception.code, "stale_cursor")

    def test_two_dimensional_sprite_keeps_only_editable_channels(self):
        self.s = Session(template("2d"))
        rows = self.op(component="sprite", detail=True)["items"]
        self.assertTrue(rows)
        for row in rows:
            self.assertEqual(set(row["editable"]), {"position", "rotation", "scale", "visible"})
