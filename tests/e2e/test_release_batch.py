"""Check batch setup without a clean commit, historical material or a player."""

from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tests.e2e import release_batch


class BatchTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve() / "engine"
        source = patch.object(release_batch, "ROOT", self.root)
        source.start()
        self.addCleanup(source.stop)
        batch = self.root.parent / "ifs-01234567"
        games = self.root.parent / "projects"
        self.args = SimpleNamespace(
            work=batch / "run",
            dest=batch / "dist",
            reports=self.root / ".local/reports/local" / batch.name,
            project=games / "lumen",
            ash=games / "ash",
            ash_old=games / "earlier",
            old=self.root / "dist/v0.1.1",
            previous=self.root / "dist/v0.2.0",
            studio_previous=self.root / "dist/v0.3.0",
            kit=self.root / "dist/kit.zip",
            review=self.root / ".local/reviews/v010",
            iteration=self.root / ".local/reports/v0.1.2/iteration",
        )

    def test_batch_beside_checkout_and_separate_reports(self):
        release_batch.check_locations(self.args)
        self.args.reports = self.args.work.parent / "reports"
        for name in ("dist", "delivery"):
            self.args.dest = self.args.work / name
            release_batch.check_locations(self.args)
        self.assertFalse(self.args.work.parent.exists())

    def test_daily_paths_and_overlapping_inputs_rejected_before_writes(self):
        for key, path in (
            ("work", self.root / ".local/temp/run"),
            ("dest", self.root / "dist/new"),
            ("reports", self.root / ".local/reports/task"),
            ("reports", self.args.work / "logs"),
            ("dest", self.args.project / "output"),
            ("work", self.args.ash.parent),
            ("dest", self.args.work),
            ("dest", self.args.work / "hosts"),
            ("dest", self.args.work / "games/ash"),
            ("dest", self.args.work.parent),
        ):
            with self.subTest(key=key, path=path), patch.object(self.args, key, path):
                with self.assertRaises(AssertionError):
                    release_batch.check_locations(self.args)
        self.assertFalse(self.root.exists())

    def test_preflight_lists_missing_archives_together_without_creating_outputs(self):
        with self.assertRaises(AssertionError) as caught:
            release_batch.prepare(self.args, "0" * 40, check_only=True)
        for name in (
            "game.json",
            "v0.1.1-Review.zip",
            "v0.2.0-Source.zip",
            "v0.3.0-Studio.zip",
            "tide-web.manifest.json",
            "skyway-dev-windows.zip",
            "kit.zip",
        ):
            self.assertIn(name, str(caught.exception))
        self.assertFalse(self.args.work.parent.exists())
        self.assertFalse(self.args.reports.exists())
