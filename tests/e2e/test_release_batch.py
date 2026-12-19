"""Check batch setup without a clean commit, historical material or a player."""

from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tests.e2e import release_batch
from toolchain.build.package import sha256
from toolchain.projects.project import write_json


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
            ("dest", self.args.work / "render/screens"),
            ("dest", self.args.work / "handoff"),
            ("dest", self.args.work.parent),
        ):
            with self.subTest(key=key, path=path), patch.object(self.args, key, path):
                with self.assertRaises(AssertionError):
                    release_batch.check_locations(self.args)
        self.assertFalse(self.root.exists())

    def test_preflight_checks_the_roles_of_external_projects(self):
        games = {"lumenrelay": self.args.project, "ash": self.args.ash, "ashold": self.args.ash_old}
        for name, path in games.items():
            write_json(path / "game.json", {"id": name})
        with self.assertRaisesRegex(AssertionError, "--project"):
            release_batch.check_projects({**games, "lumenrelay": self.args.ash})
        for previous in (self.args.ash_old, self.args.ash):
            with self.subTest(previous=previous), self.assertRaisesRegex(AssertionError, "--ash-old"):
                release_batch.check_projects({**games, "ashold": previous})
        write_json(self.args.ash_old / "game.json", {"id": "ash"})
        release_batch.check_projects(games)
        self.assertFalse(self.args.work.parent.exists())

    def test_preflight_checks_reference_images_on_both_platforms(self):
        audit = self.args.review / "lumen"
        frames = {}
        for index in range(12):
            name = f"shot{index}"
            frames[name] = {}
            for platform, key in (("windows", "native"), ("web", "web")):
                image = audit / platform / (name + ".png")
                image.parent.mkdir(parents=True, exist_ok=True)
                image.write_bytes(f"{name}-{platform}".encode())
                frames[name][key] = sha256(image)
        write_json(audit / "results.json", {"frames": frames})
        release_batch.check_frames(audit)
        for platform in ("windows", "web"):
            with self.subTest(platform=platform):
                image = audit / platform / "shot11.png"
                original = image.read_bytes()
                image.unlink()
                with self.assertRaisesRegex(AssertionError, "Missing.*shot11.png"):
                    release_batch.check_frames(audit)
                image.write_bytes(b"modified")
                with self.assertRaisesRegex(AssertionError, "match.*shot11.png"):
                    release_batch.check_frames(audit)
                image.write_bytes(original)
        del frames["shot11"]
        for extra in ({}, {"../escape": {}}, {"SHOT0": {}}):
            write_json(audit / "results.json", {"frames": frames | extra})
            with self.subTest(extra=extra), self.assertRaisesRegex(AssertionError, "12 distinct"):
                release_batch.check_frames(audit)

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
