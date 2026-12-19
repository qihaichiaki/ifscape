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
DEVELOPMENT = export.PREFIX + "-Playtest"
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
    "templates/2d/game.json",
    "templates/3d/game.json",
    "templates/platformer/game.json",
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
        self.kit = self.root / "older-kit.zip"
        self.args = SimpleNamespace(ref="HEAD", source_only=False, reports=self.reports,
                                    extra=[DEVELOPMENT], kit=self.kit)
        self.png = (ROOT / "templates/2d/assets/pilot.png").read_bytes()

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
        source = {export.PREFIX + "/" + p: b"source" for p in tracked if p.split("/")[0] in selected}
        target = Path(next(s.removeprefix("--output=") for s in args if s.startswith("--output=")))
        self.zip(target, source, REVISION.encode("ascii"))
        return ""

    def data(self, name, **values):
        write_json(self.reports / (name + ".json"), {"version": VERSION, "ok": True, **values})

    def player(self, stem, entries):
        info = self.zip(self.dest / (stem + ".zip"), entries)
        game, host = stem.rsplit("-", 1)
        write_json(self.dest / (stem + ".manifest.json"),
                   {**info, "project": "ifscape" if game == export.PREFIX else game, "platform": host.lower()})
        return info

    def source(self):
        work = self.root / "source"
        work.mkdir()
        self.args.source_only = True
        with patch.object(export, "git", side_effect=self.fake_git), redirect_stdout(StringIO()):
            export.export(self.args, work, self.dest, studio=False)
        self.args.source_only = False
        return sha256(self.dest / (export.SOURCE + ".zip"))

    def legacy(self, players):
        packages, previous, traces = {}, {}, {}
        for name, info in players.items():
            game, host = name.rsplit("-", 1)
            packages[name] = {"sha256": info["sha256"], "ordinary": {
                "project": game, "platform": host, "version": VERSION, "playtest": False,
                "developmentMetadata": False, "released": {"sessionActive": False, "liveFiles": 0}}}
            manifest = self.dest / (name + ".manifest.json")
            if manifest.is_file():
                packages[name]["manifestSha256"] = sha256(manifest)
        comparison = {"ok": True, "compared": 1, "changed": 0, "maxAbsoluteDelta": 0, "tolerance": 0}
        for name, (archive, digest, ticks) in evidence.LEGACY_011.items():
            previous[name] = {"sha256": archive}
            game, source = name.rsplit("-", 1)
            targets = {}
            for host in evidence.PLATFORMS:
                stem = f"{game}-{host}"
                target = targets[host] = {"sameHostAsRecording": source == host, "comparison": comparison}
                for key, version, sha in (("previous", "0.1.1", evidence.LEGACY_011[stem][0]),
                                          ("current", VERSION, players[stem]["sha256"])):
                    target[key] = {"version": version, "frame": ticks, "packageSha256": sha,
                                   "released": {"sessionActive": False, "gpuObjects": 0}}
            traces[name] = {"scriptSha256": digest, "ticks": ticks, "targets": targets,
                            "crossPlatform": {k: {**comparison, "tolerance": .0001} for k in ("previous", "current")}}
        self.data("legacy", previous="0.1.1", previousPackages=previous, packages=packages, traces=traces,
                  counts={"ordinaryPlayers": len(packages), "recordings": 4, "replays": 16, "upgrades": 8,
                          "crossPlatform": 8, "changed": 0, "compared": 16, "maxAbsoluteDelta": 0})

    def batch(self):
        source = self.source()
        kit = self.zip(self.kit, {"sdk": b"locked"})
        self.locked = {"sdk": kit["files"]["sdk"]["sha256"]}
        self.data("devkit", devkit={"bytes": kit["bytes"], "sha256": kit["sha256"], "ok": True, "verified": 1},
                  source={"sourceSha256": source})
        builds, games, legacy, external, releases, covers = [], {}, {}, {}, [], {}
        for host in evidence.PLATFORMS:
            collection = {}
            for game in ("tide", "vale"):
                stem = game + "-" + host
                payload = stem.encode()
                collection[game + "/main"] = payload
                digest = self.player(stem, {"main": payload})["sha256"]
                builds.append({"project": game, "platform": host, "sha256": digest})
                games[stem] = {"sha256": digest, "captures": {}}
                legacy[stem] = {"packageSha256": digest, "assertions": 1, "released": {"bytes": 0}}
            external["lumenrelay-" + host] = {
                "sha256": self.player("lumenrelay-" + host, {"main": b"lumen"})["sha256"],
                "legacyRecording": {"ok": True, "released": {"bytes": 0}}, "captures": {}}
            stem = export.PREFIX + "-" + host.capitalize()
            if host == "windows":
                collection["Ifscape.exe"] = b"launcher"
            bundle = self.player(stem, collection)
            if host == "windows":
                launcher = bundle["files"]["Ifscape.exe"]
            releases.append({"platform": host, "archive": stem + ".zip", "sha256": bundle["sha256"]})
            path = self.reports / "screenshots" / host / "frame.png"
            path.parent.mkdir(parents=True)
            path.write_bytes(self.png)
            covers[host] = {"sha256": bundle["sha256"], "screenshot": {
                "file": path.relative_to(self.reports).as_posix(), "sha256": sha256(path)}}
        self.data("build", revision=REVISION, builds=builds, launcher=launcher)
        self.data("games", packages=games)
        self.data("benchmark", players={**games, **external})
        traces = {}
        for name in games:
            path = self.reports / "traces" / (name + ".json")
            write_json(path, {"recordedWith": VERSION, "recordedTicks": 1})
            traces[name] = {"script": path.name, "bytes": path.stat().st_size, "ticks": 1, "scriptSha256": sha256(path)}
        self.data("recording", packages=games, results=traces)
        self.data("realtime", packages=games)
        self.legacy({**games, **external})
        self.data("compatibility", revision=REVISION, sourceUnchanged=True, parity={"ok": True},
                  builds={p: external["lumenrelay-" + p] for p in evidence.PLATFORMS}, packages=external, legacy=legacy)
        self.data("bundles", releases=releases)
        self.data("showcase", **covers)
        self.data("input-edges", packages={p: games["tide-" + p] for p in evidence.PLATFORMS},
                  glide={"packages": {"vale-" + p: games["vale-" + p] for p in evidence.PLATFORMS}})
        extra = self.player(DEVELOPMENT, {"demo": b"test"})
        path = self.reports / "dev.png"
        path.write_bytes(self.png)
        self.data("development", revision=REVISION, packages={DEVELOPMENT: extra}, images={"dev.png": sha256(path)})
        # Isolate the generic archive checks from the real eight-player suite.
        self.cocreation = patch("scripts.cocreation.collect", return_value=read_object(self.reports / "development.json"))
        self.development = self.cocreation.start()
        self.addCleanup(self.cocreation.stop)
        self.gallery = {"version": VERSION, "links": {"development.json": "开发版"}, "repeat": None, "devkit": True,
                        "frames": [{"directory": "screenshots", "id": "frame"}]}
        (self.reports / "index.html").write_text(
            '<a href="games.json">Games</a><script id="evidence" type="application/json">' +
            json.dumps(self.gallery) + '</script>', encoding="utf-8")
        (self.reports / "summary.md").write_bytes(b"[Comparison](dev.png)\r\n")
        return source

    def test_round_trip_without_original_reports_or_git(self):
        self.batch()
        with patch("scripts.review.collect", return_value=self.gallery), patch.object(export, "git", self.fake_git), \
                patch.dict("sys.modules", {"scripts.devkit": SimpleNamespace(inputs=lambda: self.locked),
                                           "toolchain.build.toolchain": SimpleNamespace(SDK_VERSION="test")}), redirect_stdout(StringIO()):
            for i in range(2):
                work = self.root / f"export{i}"
                work.mkdir()
                export.export(self.args, work, self.dest, studio=False)
            source = read_object(self.dest / (export.SOURCE + ".manifest.json"))
            self.assertEqual(set(source["files"]), {export.PREFIX + "/" + path for path in SOURCE_FILES})
            archive = self.dest / (export.REVIEW + ".zip")
            with zipfile.ZipFile(archive) as z:
                self.assertEqual(z.read(export.REVIEW + "/summary.md"), b"[Comparison](dev.png)\r\n")
            self.assertFalse((self.dest / self.kit.name).exists())
            self.args.reports = None
            self.reports.rename(self.root / "unavailable")
            with patch.object(export, "git", side_effect=AssertionError):
                export.verify(self.args, self.root / "check", self.dest, studio=False)
                (self.dest / "SHA256SUMS.txt").write_bytes(b"wrong\n")
                with self.assertRaisesRegex(ValueError, "SHA256SUMS"):
                    export.verify(self.args, self.root / "tampered", self.dest, studio=False)

    def test_mixed_revision_or_untested_source(self):
        source = self.batch()
        evidence.packages(self.reports, source)
        with self.assertRaisesRegex(ValueError, "exact Source"):
            evidence.packages(self.reports, "b" * 64)
        with self.assertRaisesRegex(ValueError, "package list"):
            evidence.packages(self.reports, source, ["another"])
        self.data("development", revision="b" * 40)
        with self.assertRaisesRegex(ValueError, "Different build revisions"):
            evidence.packages(self.reports, source)

    def test_replaced_image_and_changed_links(self):
        self.batch()
        files = evidence.report_files(self.reports)
        self.assertEqual(evidence.check_media(self.reports, files), 3)
        evidence.check_links(self.reports, files)
        (self.reports / "dev.png").write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "Screenshot changed"):
            evidence.check_media(self.reports, evidence.report_files(self.reports))
        (self.reports / "more.png").write_bytes(self.png)
        with self.assertRaisesRegex(ValueError, "Unexpected or missing"):
            evidence.check_media(self.reports, evidence.report_files(self.reports))
        for link in ("Dev.png", "../dev.png", "file:///cover", "https://example.invalid/image"):
            (self.reports / "summary.md").write_text(f"[Bad]({link})", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Broken offline"):
                evidence.check_links(self.reports, files)

    def test_recomputed_development_inventory_is_required(self):
        source = self.batch()
        self.development.return_value["packages"][DEVELOPMENT]["sha256"] = "a" * 64
        with self.assertRaisesRegex(ValueError, "Co-creation report changed"):
            evidence.packages(self.reports, source)

    def test_changed_recording_and_manifest(self):
        source = self.batch()
        _, hashes, _ = evidence.packages(self.reports, source)
        trace = self.reports / "traces/tide-web.json"
        trace.write_bytes(trace.read_bytes().replace(b"  ", b"\t ", 1))
        with self.assertRaisesRegex(ValueError, "Changed recording"):
            evidence.packages(self.reports, source)
        manifest = self.dest / "tide-web.manifest.json"
        manifest.write_bytes(manifest.read_bytes() + b"\n")
        with self.assertRaisesRegex(ValueError, "Manifest changed since testing"):
            export.player_checksums(self.dest, hashes, self.reports)
        write_json(manifest, {**read_object(manifest), "project": "wrong"})
        with self.assertRaisesRegex(ValueError, "Player identity mismatch"):
            export.player_checksums(self.dest, hashes, self.reports)

    def test_untested_recording_or_realtime_archives(self):
        source = self.batch()
        for report in ("recording", "realtime"):
            path = self.reports / (report + ".json")
            original = read_object(path)
            for packages in ({}, {**original["packages"], "tide-web": {"sha256": "b" * 64}}):
                with self.subTest(report=report, empty=not packages):
                    write_json(path, {**original, "packages": packages})
                    with self.assertRaisesRegex(ValueError, report + " must use"):
                        evidence.packages(self.reports, source)
            write_json(path, original)
        path = self.reports / "recording.json"
        report = read_object(path)
        del report["results"]["tide-web"]["scriptSha256"]
        write_json(path, report)
        with self.assertRaisesRegex(ValueError, "Changed recording"):
            evidence.packages(self.reports, source)

    def test_mixed_legacy_recordings_and_replays(self):
        source = self.batch()
        path = self.reports / "legacy.json"
        original = path.read_bytes()
        for key, changed in (
            ("previous", "0.1.0"),
            ("previousPackages.vale-web.sha256", "a" * 64),
            ("packages.lumenrelay-web.sha256", "a" * 64),
            ("packages.tide-windows.ordinary.playtest", True),
            ("traces.tide-web.scriptSha256", "c" * 64),
            ("traces.tide-web.targets.windows.previous.packageSha256", "d" * 64),
            ("traces.vale-windows.targets.web.current.version", "0.1.1"),
            ("traces.vale-windows.targets.windows.current.packageSha256", "d" * 64),
            ("traces.vale-web.targets.windows.previous.released.gpuObjects", 1),
            ("traces.vale-web.targets.web.comparison.tolerance", .001),
            ("traces.tide-windows.crossPlatform.current.changed", 1),
            ("counts.replays", 15),
        ):
            with self.subTest(field=key):
                report = json.loads(original)
                obj = report
                *parents, field = key.split(".")
                for part in parents:
                    obj = obj[part]
                self.assertIn(field, obj)
                obj[field] = changed
                write_json(path, report)
                with self.assertRaises(ValueError):
                    evidence.packages(self.reports, source)

    def test_ordinary_examples_in_legacy_report(self):
        players = {name: {"sha256": "a" * 64} for name in evidence.PLAYERS | evidence.EXTERNAL}
        players.update({f"tidal-{host}": {"sha256": "b" * 64} for host in evidence.PLATFORMS})
        self.legacy(players)
        report = read_object(self.reports / "legacy.json")
        hashes = {k: v["sha256"] for k, v in players.items()}
        evidence.check_legacy(report, {**hashes, "skyway-dev-web": "c" * 64})
        with self.assertRaisesRegex(ValueError, "Ordinary player mismatch"):
            evidence.check_legacy(report, {**hashes, "tidal-windows": "d" * 64})
        del hashes["tidal-web"]
        with self.assertRaisesRegex(ValueError, "Incomplete legacy"):
            evidence.check_legacy(report, hashes)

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
