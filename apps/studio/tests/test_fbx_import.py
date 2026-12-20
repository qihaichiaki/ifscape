"""Studio confirmations and player acceptance around the SDK's FBX importer."""

from __future__ import annotations

import os
from pathlib import Path
import time
from types import SimpleNamespace
from unittest import TestCase, mock

from apps.studio import fbx_sources
from apps.studio.session import Session
from apps.studio.tests.asset_fixture import fixture
from apps.studio.tests.environment import ROOT, studio_home
from toolchain.assets import blender
from toolchain.build.content import sha256
from toolchain.projects.project import Problem, write_json


class StudioFbx(TestCase):
    def setUp(self):
        self.home = studio_home(self)
        self.s = Session(fixture(self.home))
        self.addCleanup(self.s.release_resources)
        self.s.target = "windows"
        self.s.args = SimpleNamespace(collaborate=True)
        self.s.client = "local"
        self.s.blender = self.home / "blender.exe"
        self.s.blender.touch()
        self.game = self.s.project.path
        self.source = "art/灯架/灯.fbx"
        self.recipe = "art/灯架/灯.fbx.json"
        self.output = "assets/models/灯.glb"
        (self.game / self.source).parent.mkdir(parents=True)
        (self.game / self.source).write_bytes(b"source")
        self.old = None
        self.model = ROOT / "templates/thirdperson/assets/models/lamp.glb"
        self.preview = self.enterContext(mock.patch.object(blender, "fbx_status", side_effect=self.status))
        self.runner = self.enterContext(mock.patch.object(blender, "dispatch", side_effect=self.convert))
        self.accept = self.enterContext(mock.patch.object(self.s, "wait", side_effect=self.player))
        self.intervene = None

    def op(self, op="resources.fbx", *, actor="ui", **args):
        s = self.s
        s.last_browser = time.monotonic()
        data = dict(op=op, args=args, session=s.id, copy=s.project.copy_id, base=s.revision, v=1)
        return s.request(data, actor=actor)

    def status(self, root, recipe, value, binary, *, imports=None):
        self.assertEqual(root, self.game)
        self.assertEqual(recipe, self.game / self.recipe)
        self.assertEqual(value, {"source": "灯.fbx", "output": self.output})
        self.assertEqual(binary, self.s.blender)
        return dict(
            status="stale" if self.old else "missing",
            sha256=self.old,
            inputSha256="expected",
            fbx={"textures": []},
            **({"imports": imports.relative_to(root).as_posix()} if imports else {}),
        )

    def convert(self, args, *, draft, staged):
        self.assertEqual(args.expected, "expected")
        self.assertEqual(args.blender, self.s.blender)
        self.assertEqual(args.project, self.game)
        self.assertTrue(args.reimport)
        self.assertIsNone(args.replace)
        report = {"sha256": sha256(self.model), "status": "updated" if self.old else "created"}
        target = self.game / self.output

        def commit():
            if not self.old:
                write_json(args.recipe, draft)
            target.parent.mkdir(exist_ok=True)
            target.write_bytes(self.model.read_bytes())
            self.old = report["sha256"]
            return report

        staged(self.model, target, report, commit)
        return report

    def player(self, serial):
        s = self.s
        pending = s.pending_resources
        self.assertEqual(pending.preload, [self.output])
        self.assertEqual((self.game / self.recipe).exists(), bool(self.old))
        try:
            if self.intervene:
                self.intervene(pending)
            pending.accept(s, pending.key)
            return {"result": {"asset": s.asset_update}}
        finally:
            del s.requests[serial]
            if s.pending_resources:
                s.pending_resources.work.cleanup()
                s.pending_resources = None

    def start(self):
        ticket = self.op(file=self.source)["ticket"]
        return self.op("resources.fbx.import", ticket=ticket)

    def test_no_launch_on_discovery_cli_or_untrusted_path(self):
        write_json(self.game / "art/unrelated.json", {"source": "stage.blend"})
        self.assertEqual([item["file"] for item in self.op()["items"]], [self.source])
        for args in (
            {"file": "art/unrelated.json"},
            {"file": "art/../assets/model.fbx"},
            {"file": str(self.game / self.source)},
            {"file": "art/灯架/other.blend"},
            {"file": self.source, "output": "art/model.glb"},
            {"file": self.source, "textures": {"eye.png": "../../map.png"}},
            {"file": self.source, "blender": str(self.s.blender)},
            {"file": self.source, "imports": "art/cast.json"},
        ):
            with self.assertRaises(Problem):
                self.op(**args)
        self.preview.assert_not_called()
        self.assertNotIn("ticket", self.op(actor="cli", file=self.source))
        ticket = self.op(file=self.source)["ticket"]
        with self.assertRaises(Problem):
            self.op("resources.fbx.import", actor="cli", ticket=ticket)
        with self.assertRaises(Problem):
            self.op("resources.fbx.import", ticket=ticket, blender="other")
        self.s.client = "new-window"
        with self.assertRaises(Problem):
            self.op("resources.fbx.import", ticket=ticket)
        self.runner.assert_not_called()
        self.assertFalse((self.game / self.recipe).exists())

    def test_refuse_stale_intent_or_late_edit(self):
        old = self.op(file=self.source)["ticket"]
        self.op(file=self.source)
        with self.assertRaises(Problem):
            self.op("resources.fbx.import", ticket=old)
        job = self.start()
        self.op("select", id="lamp")
        with self.assertRaises(Problem):
            job.run()
        self.assertFalse(self.s.converting)
        self.accept.assert_not_called()
        self.assertFalse((self.game / self.output).exists())

    def test_motion_library_is_not_a_placeable_model(self):
        write_json(
            self.game / self.recipe,
            {"source": "灯.fbx", "output": "art/library.glb", "fbx": {"motionOnly": True}},
        )
        with self.assertRaises(Problem) as error:
            self.op(file=self.recipe)
        self.assertEqual(error.exception.code, "motion_library")
        self.preview.assert_not_called()
        self.runner.assert_not_called()

    def test_manifest_belongs_to_the_selected_project_and_approval(self):
        write_json(self.game / self.recipe, {"source": "灯.fbx", "output": self.output})
        for invalid in ("assets/cast.json", "art/../outside.json", str(self.home / "bad.json"), "art/a.exe"):
            with self.assertRaises(Problem):
                self.op(file=self.recipe, imports=invalid)
        self.preview.assert_not_called()
        name = "art/模型.json"
        write_json(self.game / name, {"imports": [self.recipe.removeprefix("art/")]})
        result = self.op(file=self.recipe, imports=name, actor="cli")
        self.assertNotIn("ticket", result)
        self.assertEqual(result["imports"], name)
        result = self.op(file=self.recipe, imports=name)
        self.assertEqual(self.s.fbx_review.imports, self.game / name)
        with self.assertRaises(Problem):
            self.op("resources.fbx.import", ticket=result["ticket"], imports="art/cast.json")
        self.runner.assert_not_called()

    def test_local_registration_requires_a_current_one_use_window_ticket(self):
        write_json(self.game / self.recipe, {"source": "灯.fbx", "output": self.output})
        self.s.versions["resources"][self.output] = "approved"
        proposal = {"file": self.recipe, "register": True}
        with mock.patch("toolchain.assets.fbx_register.Registration") as factory:
            plan = factory.return_value
            plan.report.return_value = {"output": self.output, "sha256": "approved", "preview": True}
            plan.path = self.game / "art/imports.json"
            plan.actions = [{"file": "art/imports.json", "action": "create"}]
            plan.hash = "current"
            plan.apply.return_value = {"status": "registered"}
            self.assertNotIn("ticket", self.op(actor="cli", **proposal))
            token = self.op(**proposal)["ticket"]
            with self.assertRaises(Problem) as denied:
                self.op("resources.fbx.register", actor="cli", ticket=token)
            self.assertEqual(denied.exception.code, "unknown_operation")
            self.s.client = "other"
            with self.assertRaises(Problem):
                self.op("resources.fbx.register", ticket=token)
            token = self.op(**proposal)["ticket"]
            with self.assertRaises(Problem):
                self.op("resources.fbx.register", ticket=token, imports="art/other.json")
            plan.apply.assert_not_called()
            token = self.op(**proposal)["ticket"]
            result = self.op("resources.fbx.register", ticket=token)["result"]
            self.assertEqual(result["registration"]["status"], "registered")
            with self.assertRaises(Problem):
                self.op("resources.fbx.register", ticket=token)
            plan.apply.assert_called_once_with("current")
            self.s.versions["resources"][self.output] = "changed"
            with self.assertRaises(Problem) as changed:
                self.op(**proposal)
            self.assertEqual(changed.exception.code, "source_conflict")
        self.runner.assert_not_called()

    def test_trial_bytes_rechecked_before_publishing(self):
        self.intervene = lambda p: (p.binary / "data" / self.output).write_bytes(b"altered")
        with self.assertRaises(Problem) as error:
            self.start().run()
        self.assertEqual(error.exception.code, "source_conflict")
        self.assertFalse((self.game / self.recipe).exists())
        self.assertFalse((self.game / self.output).exists())
        self.assertFalse(self.s.converting)

    def test_existing_project_issues_do_not_blame_new_model(self):
        from toolchain.build.identity import fingerprint, identify

        write_json(self.game / "scenes/unready.json", {"entities": []})
        self.s.versions = identify(self.s.project)
        self.s.stamp = fingerprint(self.s.versions)
        with self.assertRaises(Problem) as error:
            self.start().run()
        self.assertEqual(error.exception.code, "existing_issues")
        self.assertIn("scenes/unready.json", str(error.exception.details["issues"]))
        self.accept.assert_not_called()
        self.assertFalse((self.game / self.recipe).exists())
        self.assertFalse((self.game / self.output).exists())

    def test_one_confirmation_per_publication_and_byte_exact_backup(self):
        self.op("edit", path="/entities/lamp/position", value=[0, 1, 0])
        content = self.s.doc.content
        job = self.start()
        self.assertFalse((self.game / self.recipe).exists())
        self.runner.assert_not_called()
        result = job.run()["result"]["asset"]
        self.assertEqual(result["recipe"], self.recipe)
        self.assertIsNone(result["backup"])
        self.assertTrue(self.s.doc.changes)
        self.assertEqual(content, self.s.doc.content)
        self.assertEqual(self.s.versions["resources"][self.output], self.old)
        self.assertEqual(self.op()["items"][0]["file"], self.recipe)
        self.start().run()
        self.accept.assert_called_once()  # An unchanged GLB only updates the signed SDK receipt.
        original = self.model.read_bytes()
        self.model = self.model.with_name("postbox.glb")
        review = self.op(file=self.recipe)
        self.assertEqual(review["usage"]["directCount"], 0)
        result = self.op("resources.fbx.import", ticket=review["ticket"]).run()["result"]["asset"]
        self.assertEqual(Path(result["backup"]).read_bytes(), original)
        self.assertEqual((self.game / self.output).read_bytes(), self.model.read_bytes())
        self.assertEqual(self.s.versions["resources"][self.output], self.old)
        self.assertEqual(self.s.doc.content, content)
        with self.assertRaises(Problem):
            self.op("resources.fbx.import", ticket=review["ticket"])

    def test_draft_only_socket_is_protected_before_remount(self):
        lamp = self.model
        self.model = ROOT / "templates/locomotion/assets/models/actor.glb"
        self.start().run()
        self.op(
            "compose",
            add=[
                dict(id="carrier", source=self.output),
                dict(id="lantern", source="@cube", parent="carrier", parentNode="hand_l"),
            ],
        )
        before = self.s.doc.content
        review = self.op(file=self.recipe)
        self.assertEqual(review["usage"]["directCount"], 0)
        self.assertEqual(review["draftBindings"]["nodes"], ["hand_l"])
        self.model = self.home / "replacement.glb"
        self.model.write_bytes(lamp.read_bytes())
        with self.assertRaises(Problem) as failed:
            self.op("resources.fbx.import", ticket=review["ticket"]).run()
        self.assertEqual(failed.exception.code, "fbx_bindings")
        error = failed.exception.details["issues"][0]
        self.assertEqual(
            (error["draft"], error["path"], error["name"]), (True, "/entities/lantern/parentNode", "hand_l")
        )
        self.assertEqual(self.s.doc.content, before)
        self.assertEqual(self.old, sha256(self.game / self.output))
        self.accept.assert_called_once()

    def test_receipt_only_review_uses_no_tool_and_keeps_draft_and_player(self):
        self.start().run()
        self.s.blender = None
        self.op("edit", path="/entities/lamp/position", value=[0, 1, 0])
        before = self.s.doc.content
        original = sha256(self.game / self.output)

        def preview(*args, **kwargs):
            return {**self.status(*args, **kwargs), "checkOnly": True}

        def verify(args, *, draft, staged):
            self.assertTrue(args.check_only)
            self.assertIsNone(args.blender)
            report = dict(checkOnly=True, sha256=original, status="updated")
            staged(None, self.game / self.output, report, lambda: report)
            return report

        self.preview.side_effect = preview
        self.runner.side_effect = verify
        review = self.op(file=self.recipe)
        self.assertNotIn("executable", review)
        result = self.op("resources.fbx.import", ticket=review["ticket"]).run()["result"]["asset"]
        self.assertTrue(result["checkOnly"])
        self.assertIsNone(result["backup"])
        self.assertEqual(before, self.s.doc.content)
        self.assertEqual(original, sha256(self.game / self.output))
        self.accept.assert_called_once()

    def test_only_host_configuration_selects_an_executable(self):
        if os.name != "nt":
            self.skipTest("Windows-only discovery")
        with mock.patch.dict(os.environ, IFSCAPE_BLENDER="blender.exe"):
            self.assertIsNone(fbx_sources.installed())
        with mock.patch.dict(os.environ, IFSCAPE_BLENDER=str(self.s.blender)):
            self.assertEqual(fbx_sources.installed(), self.s.blender)
        self.s.blender = self.game / "assets/blender.exe"
        self.preview.side_effect = None
        self.preview.return_value = dict(status="missing", fbx={"textures": []}, inputSha256="ignored")
        result = self.op(file=self.source)
        self.assertNotIn("ticket", result)
        self.assertIsNone(self.preview.call_args.args[-1])
