"""Local JSON Pointer reads must cost only the selected bytes on the wire."""

import json
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from apps.cli import studio
from apps.studio.service import StudioServer
from apps.studio.session import Session
from apps.studio.tests.environment import studio_home, template
from toolchain.projects.project import Problem


class CliFields(unittest.TestCase):
    def setUp(self):
        studio_home(self)
        self.session = Session(template("basic3d"))
        self.session.shared = True
        server = StudioServer(self.session, 0)
        self.addCleanup(server.server_close)
        server.register()
        thread = threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        self.args = SimpleNamespace(action="state", full=True, session=self.session.id, select=None)

    def test_live_fields_are_projected_before_document_expansion(self):
        key = next(iter(self.session.doc.current["entities"]))
        position = f"/document/values/entities/{key}/position"
        self.args.select = [position, position + "/0", "/ok", "/v", "/revision"]
        record = studio.session_record(studio.session_registry() / (self.session.id + ".json"))
        request = studio.operation(self.args, record)
        request["responseFields"] = self.args.select
        with patch.object(self.session.doc, "edit_packet", side_effect=AssertionError):
            response = studio.send(record, request)
            self.assertTrue(response["projected"])
            self.assertNotIn("document", response)
            value = self.session.doc.current["entities"][key]["position"]
            expected = {position: value, position + "/0": value[0], "/ok": True, "/v": 1, "/revision": 0}
            self.assertEqual(studio.dispatch(self.args, None), {"v": 1, "selected": expected})
            self.args.select = ["/runtime"]
            self.assertEqual(studio.dispatch(self.args, None)["selected"], {"/runtime": {}})
        self.args.select = ["/document"]
        full = json.loads(json.dumps(self.session.doc.packet()))
        self.assertEqual(studio.dispatch(self.args, None)["selected"]["/document"], full)
        self.args.select = ["/document/world/" + key]
        self.assertEqual(studio.dispatch(self.args, None)["selected"][self.args.select[0]], full["world"][key])

    def test_pointer_errors_and_offline_reads_keep_their_contract(self):
        for pointer, reason in (("/document/values/no", "missing_field"), ("broken~", "bad_pointer")):
            self.args.select = [pointer]
            with self.assertRaises(Problem) as err:
                studio.dispatch(self.args, None)
            self.assertEqual(err.exception.code, reason)
        args = SimpleNamespace(
            action="op",
            op="document",
            args=None,
            request=None,
            session=self.session.id,
            select=["/scene", "/values/camera3d/eye/1"],
            base=None,
        )
        live = studio.dispatch(args, None)
        args.action = "project"
        args.project = str(self.session.project.path)
        self.assertEqual(studio.dispatch(args, None), live)
        self.assertEqual(live["selected"]["/scene"], self.session.doc.scene)
