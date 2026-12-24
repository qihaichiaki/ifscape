"""Tiny local fixtures exercise the archive boundary without compiling or using any actual releases."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import zipfile

from scripts import evidence, export
from toolchain.build.package import sha256
from toolchain.projects.project import ROOT, VERSION, read_object, scratch_dir, write_json


REVISION = "a" * 40
SOURCE_FILES = (
    "ifscape.py",
    "AGENTS.md",
    "README.md",
    "VISION.md",
    "licenses/README.md",
    "CMakeLists.txt",
    "engine/CMakeLists.txt",
    "engine/Player.cmake",
    "engine/include/ifscape/ifscape.hpp",
    "scripts/Studio.cmd",
    "scripts/Play-Web.cmd",
    "scripts/devkit.py",
    *export.STARTER_FILES,
    "tests/fixtures/motion/game.json",
    "tests/e2e/release_batch.py",
)


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="evidence-", dir=scratch_dir())
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.reports = self.root / "本地 开发"
        self.dest = self.root / "release"
        self.dest.mkdir()
        self.reports.mkdir()
        self.kit = self.root / "offline-kit.zip"
        self.args = SimpleNamespace(ref="HEAD", source_only=False, reports=self.reports, kit=self.kit)
        self.component = {}
        self.png = (ROOT / "templates/2d/assets/pilot.png").read_bytes()

    def test_offline_index_uses_current_players_and_survives_final_receipt(self):
        from scripts.release import players
        from scripts.review import page

        packages = {
            stem: dict(
                project=project,
                platform=host,
                profile=profile,
                bytes=123,
                buildSeconds=1,
                identity="a" * 64,
                sha256=f"{i:064x}",
                manifestSha256="c" * 64,
            )
            for i, (stem, project, host, profile) in enumerate(players())
        }
        write_json(self.reports / "players.json", dict(version=VERSION, revision=REVISION, packages=packages))
        (self.reports / "frame & #1.png").write_bytes(self.png)
        report = page(self.reports, evidence.report_files(self.reports))
        for stem in packages:
            self.assertIn(stem, report)
        self.assertIn('href="players.json"', report)
        self.assertIn('src="frame%20%26%20%231.png"', report)
        self.assertIn("frame &amp; #1.png", report)
        (self.reports / "index.html").write_bytes(report.encode("utf-8"))
        write_json(self.reports / "verification.json", {})
        self.assertEqual(report, page(self.reports, evidence.report_files(self.reports)))

    def test_review_rejects_absolute_machine_paths_in_diagnostics(self):
        report = self.reports / "errors.json"
        for directory in (r"Z:\工作目录\sample", "z:/private root/demo"):
            write_json(report, {"message": "cannot open " + directory + "/data/input.png"})
            with self.assertRaisesRegex(ValueError, "Machine path in report: errors.json"):
                evidence.report_files(self.reports)
        write_json(report, {"message": "cannot open data/input.png", "server": "http://127.0.0.1:1"})
        self.assertIn("errors.json", evidence.report_files(self.reports))

    @staticmethod
    def zip(path, files, comment=b""):
        with zipfile.ZipFile(path, "x") as archive:
            archive.comment = comment
            for name, data in files.items():
                archive.writestr(zipfile.ZipInfo(name), data)
        return export.archive_info(path)

    def fake_git(self, command, *args):
        tracked = [
            *SOURCE_FILES,
            *self.component,
            "examples/private-prototype/game.json",
            "games/user/game.json",
            "reports/v0.1.1/legacy",
            "reports/v0.2.0/local",
            "reviews/test",
            "feedback/personal",
            "secret.iffeedback.json",
        ]
        if command == "rev-parse":
            return REVISION
        if command == "status":
            return ""
        if command == "ls-tree":
            return "\0".join(tracked) + "\0"
        if command == "show":
            return "2026-12-12T12:00:00+00:00"
        self.assertIn("archive", args)
        selected = args[args.index("--")+1:]
        source = {
            export.PREFIX + "/" + p: self.component.get(p, b"source")
            for p in tracked
            if any(p == root or p.startswith(root + "/") for root in selected)
        }
        target = Path(next(s.removeprefix("--output=") for s in args if s.startswith("--output=")))
        self.zip(target, source, REVISION.encode("ascii"))
        return ""

    def player(self, stem="motion_probe-web"):
        game, host = stem.rsplit("-", 1)
        info = self.zip(self.dest / (stem + ".zip"), {"index.html": b"ordinary player"})
        path = self.dest / (stem + ".manifest.json")
        metadata = {"project": game, "platform": host, "profile": "release", "identity": "b" * 64}
        write_json(path, {"version": VERSION, **metadata, **info})
        return {stem: {**metadata, "manifestSha256": sha256(path), "bytes": info["bytes"], "sha256": info["sha256"]}}

    def test_round_trip_without_original_reports_or_git(self):
        # Use the actual Studio pair and the current archive/checksum APIs. The
        # render suite is separately verified, without inventing any old games.
        from apps.studio.build import sources

        self.component = sources()
        del self.component["Studio.cmd"]
        for name in ("scripts/Studio.cmd", "scripts/requirements.txt"):
            self.component[name] = (ROOT / name).read_bytes()
        kit = self.zip(self.kit, {"sdk/tool": b"locked"})
        locked = {"sdk/tool": kit["files"]["sdk/tool"]["sha256"]}
        tested = {"bytes": kit["bytes"], "sha256": kit["sha256"], "verified": 1}
        package = self.player()
        (self.reports / "index.html").write_bytes(b"offline review\r\n")
        with (
            patch.object(export, "git", side_effect=self.fake_git),
            patch.object(export, "packages", return_value=(package, tested, 0)),
            patch("scripts.devkit.inputs", return_value=locked),
            patch("scripts.devkit.notices", return_value={}),
            redirect_stdout(StringIO()),
        ):
            for i in range(2):
                work = self.root / f"export{i}"
                work.mkdir()
                export.export(self.args, work, self.dest)
            with zipfile.ZipFile(self.dest / (export.REVIEW + ".zip")) as archive:
                self.assertEqual(archive.read(export.REVIEW + "/index.html"), b"offline review\r\n")
                record = json.loads(archive.read(export.REVIEW + "/EVIDENCE.json"))
                for stem in (export.SOURCE, export.STUDIO):
                    actual = sha256(self.dest / (stem + ".zip"))
                    self.assertEqual(
                        record["sourceSha256"] if stem == export.SOURCE else record["studio"][stem + ".zip"], actual
                    )
            self.assertFalse((self.dest / self.kit.name).exists())
            self.args.reports = None
            self.reports.rename(self.root / "unavailable")
            with patch.object(export, "git", side_effect=AssertionError):
                export.verify(self.args, self.root / "check", self.dest)
                (self.dest / "SHA256SUMS.txt").write_bytes(b"wrong\n")
                with self.assertRaisesRegex(ValueError, "SHA256SUMS"):
                    export.verify(self.args, self.root / "tampered", self.dest)

    def test_player_identity_and_exact_manifest(self):
        tested = self.player()
        self.assertEqual(len(export.player_checksums(self.dest, tested)), 2)
        row = tested["motion_probe-web"]
        with self.assertRaisesRegex(ValueError, "Manifest differs"):
            export.player_checksums(self.dest, {"motion_probe-web": dict(row, identity="d" * 64)})
        (self.dest / "motion_probe-web.manifest.json").write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "changed manifest"):
            export.player_checksums(self.dest, tested)

    def test_player_folder_or_zip_replaced_after_testing(self):
        tested = self.player()
        folder = self.dest / "motion_probe-web"
        folder.mkdir()
        (folder / "index.html").write_bytes(b"private change")
        with self.assertRaisesRegex(ValueError, "Local player changed"):
            export.player_checksums(self.dest, tested)
        (self.dest / "motion_probe-web.zip").write_bytes(b"not tested")
        with self.assertRaisesRegex(ValueError, "differs from tested bytes"):
            export.player_checksums(self.dest, tested)

    def test_profiles_share_inputs_but_not_archives(self):
        from scripts.release import players

        info = {
            stem: {
                "project": game,
                "platform": host,
                "profile": profile,
                "identity": "c" * 64,
                "sha256": f"{i:064x}",
                "manifestSha256": "a" * 64,
                "bytes": 1,
                "buildSeconds": 1,
            }
            for i, (stem, game, host, profile) in enumerate(players())
        }
        evidence.check_players(info)
        row = info["motion_probe-web"]
        for change, error in (
            ({"identity": "e" * 64}, "Different inputs"),
            ({"profile": "dev"}, "Wrong player"),
            ({"sha256": info["motion_probe-windows"]["sha256"]}, "Reused player"),
        ):
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, error):
                evidence.check_players({**info, "motion_probe-web": {**row, **change}})
        del info["motion_probe-web"]
        with self.assertRaisesRegex(ValueError, "Incomplete release"):
            evidence.check_players(info)

    def test_review_requires_every_step_and_registered_bytes(self):
        rows = [
            {"id": step, "exitCode": 0, "seconds": 1, "logSha256": "a" * 64, "files": {}} for step in evidence.STEPS
        ]
        files = {"frame.png": {"bytes": 10, "sha256": "b" * 64}}
        rows[0]["files"] = files
        evidence.check_steps({"steps": rows}, files)
        with self.assertRaisesRegex(ValueError, "release steps"):
            evidence.check_steps({"steps": rows[:-1]}, files)
        with self.assertRaisesRegex(ValueError, "Unregistered"):
            evidence.check_steps({"steps": rows}, {**files, "untested.png": files["frame.png"]})
        rows[1]["files"] = files
        with self.assertRaisesRegex(ValueError, "Overwritten"):
            evidence.check_steps({"steps": rows}, files)

    def test_unpaired_replay_and_incomplete_assertions(self):
        case = {"assertions": 2, "checkpoints": 1, "values": 4}
        data = {
            "version": VERSION,
            "project": "demo",
            "ok": True,
            "pairs": 1,
            "cases": {"route.json": case},
            "changed": 0,
            "tolerance": 0,
            "maxAbsoluteDelta": 0,
            **case,
        }
        evidence.parity(data, "demo", {"route.json"})
        with self.assertRaisesRegex(ValueError, "Unpaired"):
            evidence.parity(data, "demo", {"route.json", "missed.json"})
        with self.assertRaisesRegex(ValueError, "Incomplete assertions"):
            evidence.parity(dict(data, assertions=1), "demo", {"route.json"})

    def test_offline_requires_the_exact_tested_export(self):
        for revision, hashed in ((REVISION, "b" * 64), ("e" * 40, "a" * 64)):
            offline = {
                "version": VERSION,
                "ok": True,
                "source": {"empty": True, "revision": revision, "sourceSha256": hashed},
            }
            with self.assertRaisesRegex(ValueError, "Untested source"):
                evidence.check_offline(self.reports, offline, {}, {}, "a" * 64, "f" * 64, REVISION)

    def test_review_rejects_last_minute_media_change(self):
        frame = self.reports / "frame.png"
        frame.write_bytes(self.png)
        files = evidence.report_files(self.reports)
        frame.write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "Local files changed"):
            export.review_archive(self.dest, self.reports, {"files": files})

    def test_conflicts_never_replace_existing_delivery(self):
        (self.reports / "add").write_bytes(b"x")
        (self.reports / "conflict").write_bytes(b"new")
        (self.dest / "conflict").write_bytes(b"old")
        with self.assertRaisesRegex(ValueError, "different file"):
            export.install(self.reports, self.dest)
        self.assertEqual((self.dest / "conflict").read_bytes(), b"old")
        self.assertFalse((self.dest / "add").exists())

    def test_unsafe_private_or_ambiguous_inventory(self):
        for i, files in enumerate(({"../outside": b""}, {"folder/../inside": b""}, {"feedback/note": b""},
                                   {"note.iffeedback": b""}, {"a": b"", "A": b""})):
            with self.assertRaisesRegex(ValueError, "Invalid"):
                self.zip(self.dest / f"{i}.zip", files)
        (self.reports / "Private.IFFEEDBACK.JSON").write_bytes(b"")
        with self.assertRaisesRegex(ValueError, "Private"):
            evidence.report_files(self.reports)

    def test_source_archive_includes_root_guides_and_licenses(self):
        with patch.object(export, "git", side_effect=self.fake_git):
            source = export.source_archive(self.root, REVISION)
        self.assertEqual(set(source["files"]), {export.PREFIX + "/" + path for path in SOURCE_FILES})

    def test_export_requires_clean_revision_even_for_documentation(self):
        for result in ([REVISION, "b" * 40], [REVISION, REVISION, " M VISION.md"]):
            with self.subTest(result=result), patch.object(export, "git", side_effect=result):
                with self.assertRaisesRegex(ValueError, "clean committed source"):
                    export.export(self.args, self.root, self.dest)
