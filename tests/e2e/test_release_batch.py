"""Verify the current release plan and resumable evidence on isolated synthetic inputs."""

from contextlib import ExitStack
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tests.e2e import release_batch as batch
from tests.support.workspace import isolated_home
from toolchain.build.package import sha256
from toolchain.projects.project import write_json


class BatchTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        base = Path(stack.enter_context(tempfile.TemporaryDirectory())).resolve()
        home = base / "home"
        isolated_home(home)
        stack.enter_context(patch.dict(os.environ, IFSCAPE_HOME=str(home)))
        os.environ.pop("IFSCAPE_HUB_CONFIG", None)
        self.root = base / "engine"
        stack.enter_context(patch.object(batch, "ROOT", self.root))
        run = base / "本轮 交付"
        self.head = "a" * 40
        self.args = SimpleNamespace(
            work=run / "run",
            dest=run / "dist",
            reports=self.root / ".local/reports/local" / run.name,
            kit=base / "deps/kit.zip",
            jobs=3,
            start="quality",
        )

    def test_batch_beside_checkout_and_separate_reports(self):
        batch.check_locations(self.args)
        self.args.reports = self.args.work.parent / "reports"
        for name in ("dist", "delivery"):
            self.args.dest = self.args.work / name
            batch.check_locations(self.args)
        self.assertFalse(self.args.work.parent.exists())

    def test_daily_paths_and_overlapping_inputs_rejected_before_writes(self):
        for key, path in (
            ("work", self.root / ".local/temp/run"),
            ("dest", self.root / "dist/new"),
            ("reports", self.root / ".local/reports/task"),
            ("reports", self.args.work / "logs"),
            ("dest", self.args.kit.parent),
            ("kit", self.args.work / "deps/kit.zip"),
            ("kit", self.args.reports / "kit.zip"),
            ("dest", self.args.work),
            ("dest", self.args.work / "installed/Ifscape"),
            ("dest", self.args.work / "logs"),
            ("dest", self.args.work / "render/screens"),
            ("dest", self.args.work / "quality/run"),
            ("dest", self.args.work.parent),
        ):
            with self.subTest(key=key, path=path), patch.object(self.args, key, path):
                with self.assertRaises(AssertionError):
                    batch.check_locations(self.args)
        self.assertFalse(self.root.exists())

    def test_batch_installs_the_paired_components_and_uses_a_private_desktop(self):
        plan = batch.commands(self.args)
        self.assertEqual(list(plan), [*batch.STEPS, "export", "verify"])
        for step in ("offline", "workbench"):
            command = plan[step]
            for flag, component in (("--source", batch.SOURCE), ("--studio", batch.STUDIO)):
                self.assertEqual(command[command.index(flag) + 1], self.args.dest / (component + ".zip"))
        install = self.args.work / "installed/Ifscape"
        self.assertIn(install, plan["workbench"])
        self.assertIn(install, plan["desktop"])
        for step in ("retail-windows", "desktop"):
            self.assertEqual(plan[step][0], "tests/support/isolated_desktop.py")
        self.assertFalse(self.args.work.parent.exists())

    def test_preflight_lists_current_missing_inputs_without_creating_outputs(self):
        with (
            patch.object(batch, "check_source"),
            patch.object(batch.web_sdk, "source", return_value=self.root / "sdk"),
            self.assertRaises(AssertionError) as caught,
        ):
            batch.prepare(self.args, self.head, check_only=True)
        for name in (
            "templates/basic3d/game.json",
            "templates/locomotion/NOTICE.txt",
            "examples/minnow/game.json",
            "licenses/README.md",
            "apps/hub/package.py",
            "apps/studio/build.py",
            "tests/e2e/installed.py",
        ):
            self.assertIn(str(self.root / name), str(caught.exception))
        self.assertIn(str(self.args.kit), str(caught.exception))
        self.assertFalse(self.args.work.parent.exists())
        self.assertFalse(self.args.reports.exists())

    def prepare(self, *, init=False, head=None, kit="b"):
        with patch.object(batch, "check_source"), patch.object(batch, "check_inputs", return_value=kit * 64):
            return batch.prepare(self.args, head or self.head, check_only=not init)

    def partial(self):
        self.assertEqual(self.prepare()["steps"], [])
        self.assertFalse(self.args.work.exists())
        record = self.prepare(init=True)
        log = self.args.work / "logs/quality.log"
        log.write_text("passed", encoding="utf-8")
        write_json(self.args.reports / "result.json", {"ok": True})
        record["reports"] = batch.outputs(self.args.reports)
        record["steps"] = [{"id": "quality", "exitCode": 0, "logSha256": sha256(log)}]
        write_json(self.args.work / "batch.json", record)
        self.args.start = "fixture"
        return record

    def test_resume_binds_revisions_devkit_and_the_next_step(self):
        record = self.partial()
        self.assertEqual(self.prepare(), record)
        for other in ({"head": "c" * 40}, {"kit": "d"}):
            with self.subTest(other=other), self.assertRaisesRegex(AssertionError, "Different inputs"):
                self.prepare(**other)
        for start in ("quality", "render"):
            with patch.object(self.args, "start", start), self.assertRaisesRegex(AssertionError, "next step"):
                self.prepare()

    def test_changed_outputs_and_step_logs_block_resume(self):
        record = self.partial()
        write_json(self.args.reports / "result.json", {"ok": False})
        with self.assertRaisesRegex(AssertionError, "Earlier results changed"):
            self.prepare()
        write_json(self.args.reports / "result.json", {"ok": True})
        self.assertEqual(self.prepare(), record)
        (self.args.work / "logs/quality.log").write_text("edited", encoding="utf-8")
        with self.assertRaisesRegex(AssertionError, "step log: quality"):
            self.prepare()

    def test_receipt_paths_are_rejected_before_accessing_logs(self):
        record = self.partial()
        record["steps"][0]["id"] = "../outside"
        write_json(self.args.work / "batch.json", record)
        with patch.object(batch, "sha256", side_effect=AssertionError("unexpected log read")):
            with self.assertRaisesRegex(AssertionError, "next step"):
                self.prepare()
