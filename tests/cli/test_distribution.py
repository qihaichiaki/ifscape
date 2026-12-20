"""File distribution, PNG integrity and loopback hosting tests."""

from contextlib import closing
import http.client
import json
import os
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import urlparse
import zipfile

from toolchain.build import identity
from toolchain.build.package import package, publish, sha256
from toolchain.projects.project import ROOT, Problem, Project, read_object, scratch_dir, write_json
from toolchain.sessions.runner import png_size
from toolchain.sessions.web import serve


class DistributionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="cli-dist-", dir=scratch_dir())
        self.addCleanup(temp.cleanup)
        self.temp = Path(temp.name)
        self.binary = self.temp / "bin"
        self.binary.mkdir()
        self.output = self.temp / "release"
        self.project = Project.load(str(ROOT / "templates" / "3d"))
        (self.binary / "index.html").write_text("<title>Distribution test</title>", encoding="utf-8")
        (self.binary / "content").mkdir()
        (self.binary / "content" / "text.txt").write_text("星光", encoding="utf-8")

        for name in ("game.js", "game.wasm", "game.data"):
            (self.binary / name).write_bytes(name.encode())
        self.versions = {"engine": "test", "resources": {}}
        stub = patch.object(identity, "identify", return_value=self.versions)
        stub.start()
        self.addCleanup(stub.stop)
        self.receipt()

    def receipt(self, profile="release"):
        write_json(self.temp / ".ifscape-source.json",
                   {"project": str(self.project.path), "id": self.project.id, "platform": "web",
                    "dev": profile == "dev", "release": profile == "release"})
        write_json(self.temp / ".ifscape-identity.json",
                   {"profile": profile, "versions": self.versions,
                    "program": identity.player_hashes(self.project, self.temp, "web")})

    def release(self):
        return package(self.project, "web", self.binary, self.output)

    def test_retail_driver_pins_storage_even_under_an_engine_checkout(self):
        from tests.e2e import retail

        # With an unset home the Windows player searches ancestors for these markers.
        (self.temp / "ifscape.py").touch()
        markers = self.temp / "toolchain/workspace"
        markers.mkdir(parents=True)
        (markers / "locations.py").touch()
        with patch.object(retail, "Windows"):
            player = retail.Desktop(self.project, self.binary, self.temp, {})
            self.assertEqual(Path(player.env["IFSCAPE_HOME"]), self.binary.resolve())
            self.assertEqual(player.saves, self.binary / "userdata/saves" / self.project.id)
            with self.assertRaises(AssertionError):
                retail.Desktop(self.project, self.temp, self.binary, {})
            write_json(self.binary / ".ifscape.local.json", {"paths": {"saves": str(self.temp)}})
            with self.assertRaises(AssertionError):
                retail.Desktop(self.project, self.binary, self.temp, {})

    def test_player_rejects_current_and_legacy_studio_paths(self):
        from tests.e2e.retail import check_program

        check_program(b"player.js", "game.js")
        for marker in ("apps/studio/frontend", r"apps\studio\frontend", "studio/web", r"studio\web"):
            for encoding in ("utf-8", "utf-16-le"):
                with self.subTest(marker=marker, encoding=encoding):
                    with self.assertRaises(AssertionError) as caught:
                        check_program((marker + "/sound.js").encode(encoding), "game.wasm")
                    self.assertIn(marker, str(caught.exception))

    def test_source_keeps_current_exercises_and_build_code_but_excludes_prototypes_and_local_roots(self):
        from scripts import export
        files = {
            export.PREFIX + "/" + name
            for name in (
                "ifscape.py",
                "AGENTS.md",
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
                "toolchain/build/build.py",
            )
        }
        export.check_source({"files": files})
        for name in (
            "AGENTS.md",
            "templates/basic3d/game.json",
            "templates/locomotion/NOTICE.txt",
            "templates/locomotion/art/SOURCE.md",
            "licenses/README.md",
            "CMakeLists.txt",
            "engine/CMakeLists.txt",
            "engine/Player.cmake",
            "scripts/Studio.cmd",
            "scripts/Play-Web.cmd",
        ):
            with self.subTest(missing=name), self.assertRaisesRegex(ValueError, "Incomplete source export.*" + name):
                export.check_source({"files": files - {export.PREFIX + "/" + name}})
        for local in (
            "examples/custom/game.json",
            "examples/minnow-old/game.json",
            "games/user/game.json",
            ".local/tools/bin",
            ".DEPS/cache",
            ".tools/python",
            "reports/summary.md",
            "build/objects",
            "userdata/saves/player.json",
        ):
            with self.subTest(path=local), self.assertRaisesRegex(ValueError, "Unexpected source entry"):
                export.check_source({"files": files | {export.PREFIX + "/" + local}})

    def test_reproducible_archive_and_inventory(self):
        release = self.release()
        manifest = read_object(Path(release["manifest"]))
        archive = Path(release["archive"])
        self.assertEqual(sha256(archive), release["sha256"])
        with zipfile.ZipFile(archive) as z:
            self.assertIsNone(z.testzip())
            self.assertEqual(set(z.namelist()), set(manifest["files"]))
            self.assertIn("index.html", z.namelist())
            self.assertIn("README.md", z.namelist())
            self.assertIn("LICENSES/glm.txt", z.namelist())
            self.assertNotIn("content/text.txt", z.namelist())
            self.assertEqual(manifest["profile"], "release")
            self.assertTrue({"game.data", "game.wasm", "game.js"}.issubset(z.namelist()))
        (self.binary / "index.html").touch()
        self.assertEqual(self.release()["sha256"], release["sha256"])

    def test_repack_excludes_removed_inputs(self):
        def bundle():
            return publish("showcase", "web", self.binary, self.output, "collection")
        first = bundle()
        (self.binary / "content" / "text.txt").unlink()
        second = bundle()
        self.assertNotEqual(first["sha256"], second["sha256"])
        self.assertFalse((Path(first["directory"]) / "content" / "text.txt").exists())

    def test_development_instructions_only_in_development_package(self):
        ordinary = self.release()
        self.receipt("dev")
        developer = package(self.project, "web", self.binary, self.output, dev=True)
        with zipfile.ZipFile(ordinary["archive"]) as z:
            self.assertNotIn("PLAYTEST.md", z.namelist())
        with zipfile.ZipFile(developer["archive"]) as z:
            instructions = z.read("PLAYTEST.md").decode("utf-8")
            for term in ("F8", ".iffeedback.json", "保存反馈并继续", "打开反馈包"):
                self.assertIn(term, instructions)

    def notes_fixture(self):
        root = self.temp / "本地 游戏"
        root.mkdir()
        write_json(root / "game.json", self.project.game)
        self.project = Project.load(str(root))
        self.receipt()
        (root / "PLAY.md").write_text("向右移动\n", encoding="utf-8-sig")
        (root / "README.md").write_bytes(b"private development notes")
        (root / "NOTICE.txt").write_bytes(b"fixture credit")
        (root / "CREDITS.md").write_bytes(b"internal notes")
        return root

    def test_project_notices_have_exact_sources_and_never_read_redirected_material(self):
        root = self.notes_fixture()
        first = self.release()
        with zipfile.ZipFile(first["archive"]) as archive:
            guide = archive.read("README.md").decode("utf-8")
            self.assertIn("向右移动", guide)
            self.assertNotIn("private", guide)
            self.assertNotIn("CREDITS.md", archive.namelist())
            self.assertEqual(archive.read("NOTICE.txt"), b"fixture credit")
        for name in ("PLAY.md", "NOTICE.txt", "LICENSE"):
            target = root / name
            target.unlink(missing_ok=True)
            os.link(root / "README.md", target)
            with self.assertRaises(Problem) as failure:
                self.release()
            self.assertEqual(failure.exception.code, "bad_notice")
            self.assertEqual(failure.exception.details["file"], name)
            target.unlink()
        self.assertEqual(first["sha256"], sha256(Path(first["archive"])))

    def test_late_change_to_notices_rolls_back_before_replacing_a_release(self):
        from toolchain.build.package import _archive

        root = self.notes_fixture()
        for only in (False, True):

            def export():
                return package(self.project, "web", self.binary, self.output / str(only), zip_only=only)

            baseline = export()
            manifest = Path(baseline["manifest"])
            previous = manifest.read_bytes()
            for name in ("PLAY.md", "NOTICE.txt", "LICENSE.md"):
                target = root / name
                existed = target.exists()
                old = target.read_bytes() if existed else None

                def interfere(*args):
                    result = _archive(*args)
                    target.write_bytes(b"late change")
                    return result

                with patch("toolchain.build.package._archive", interfere), self.assertRaises(Problem) as changed:
                    export()
                self.assertEqual(changed.exception.code, "changed_documents")
                self.assertEqual(previous, manifest.read_bytes())
                self.assertEqual(sha256(Path(baseline["archive"])), baseline["sha256"])
                if not only:
                    self.assertEqual((Path(baseline["directory"]) / "NOTICE.txt").read_bytes(), b"fixture credit")
                if existed:
                    target.write_bytes(old)
                else:
                    target.unlink()

    def test_release_rejects_wrong_profiles_and_changed_program(self):
        original = self.release()
        for profile in ("dev", "test"):
            self.receipt(profile)
            with self.assertRaises(Problem) as result:
                self.release()
            self.assertEqual(result.exception.code, "wrong_build")
        with self.assertRaises(Problem) as result:
            package(self.project, "web", self.binary, self.output, test_host=True)
        self.assertEqual(result.exception.code, "changed_package")
        self.receipt()
        (self.binary / "game.js").write_bytes(b"unverified")
        with self.assertRaises(Problem) as result:
            self.release()
        self.assertEqual(result.exception.code, "stale_build")
        self.assertEqual(original["sha256"], sha256(Path(original["archive"])))

    def test_large_payload_checks_every_copy_and_preserves_the_previous_release(self):
        payload = {}
        for index in range(48):
            name = f"data/图层{index % 5}/asset-{index:03}.txt"
            source = self.binary / name
            source.parent.mkdir(parents=True, exist_ok=True)
            source.write_text(f"revision {index}", encoding="utf-8")
            payload[name] = sha256(source)

        def build():
            return publish("atlas", "windows", self.binary, self.output, "atlas", payload=payload)

        original = build()
        with zipfile.ZipFile(original["archive"]) as archive:
            self.assertEqual(set(archive.namelist()), set(payload))
            self.assertIsNone(archive.testzip())
        self.assertEqual(original["sha256"], build()["sha256"])
        (self.binary / name).write_bytes(b"revision 00")
        with self.assertRaises(Problem) as caught:
            build()
        self.assertEqual(caught.exception.code, "stale_build")
        self.assertEqual(original["sha256"], sha256(Path(original["archive"])))
        self.assertEqual(payload[name], sha256(Path(original["directory"]) / name))

    def test_package_rejects_ambiguous_or_nonportable_paths_before_copying(self):
        for name in ("INDEX.html", "index.html.", "game.data:stream", "content/../index.html", r"content\text.txt"):
            payload = {"index.html": "0" * 64, name: "1" * 64}
            with self.subTest(name=name), self.assertRaises(Problem) as caught:
                publish("trial", "windows", self.binary, self.output, "trial", payload=payload)
            self.assertEqual(caught.exception.code, "bad_package")
            self.assertFalse((self.output / "trial").exists())

    def test_export_refuses_hardlinked_staging_files_even_when_the_hash_matches(self):
        source = self.binary / "game.wasm"
        other = self.temp / "retained.bin"
        os.link(source, other)
        with self.assertRaises(Problem) as error:
            self.release()
        self.assertEqual(error.exception.code, "linked_asset")
        self.assertEqual(other.read_bytes(), b"game.wasm")
        self.assertFalse(list(self.output.glob("*.zip")))

    def test_user_edits_while_archiving_survive_a_matching_repack(self):
        from toolchain.build.package import _archive

        for kind in ("folder", "zip", "manifest"):
            with self.subTest(kind=kind):
                dest = self.output / kind
                prior = publish("atlas", "windows", self.binary, dest, "sky")
                note = Path(prior["directory"]) / "private.txt"
                target = {"folder": note, "zip": Path(prior["archive"]), "manifest": Path(prior["manifest"])}[kind]
                text = b"local edit"

                def edit(*args):
                    result = _archive(*args)
                    target.write_bytes(text)
                    return result

                with patch("toolchain.build.package._archive", edit), self.assertRaises(Problem) as caught:
                    publish("atlas", "windows", self.binary, dest, "sky")
                self.assertEqual(caught.exception.code, "changed_package")
                self.assertEqual(target.read_bytes(), text)
                self.assertEqual(len(list(dest.iterdir())), 3)

    def test_a_second_workbench_can_finish_first_but_cannot_be_overwritten(self):
        # The other writer is a separate interpreter with an independent home,
        # so an in-process or home-local lock alone cannot pass this test.
        foreign = self.temp / "另一工作包"
        foreign.mkdir()
        (self.temp / "other").mkdir()
        (foreign / "owner.txt").write_bytes(b"other creator")
        code = (
            "import sys;from pathlib import Path;from toolchain.build.package import publish;"
            "publish('atlas','windows',Path(sys.argv[1]),Path(sys.argv[2]),'sky')"
        )
        for replace in (False, True):
            with self.subTest(replace=replace):
                dest = self.output / str(replace)
                if replace:
                    publish("atlas", "windows", self.binary, dest, "sky")

                def other(_tree):
                    process = subprocess.run(
                        [sys.executable, "-B", "-c", code, str(foreign), str(dest)],
                        env=dict(os.environ, IFSCAPE_HOME=str(self.temp / "other")),
                        cwd=ROOT,
                        capture_output=True,
                        timeout=60,
                    )
                    self.assertEqual(process.returncode, 0, process.stderr.decode("utf-8", errors="replace"))

                with self.assertRaises(Problem) as caught:
                    publish("atlas", "windows", self.binary, dest, "sky", prepare=other)
                self.assertEqual(caught.exception.code, "changed_package")
                self.assertEqual((dest / "sky/owner.txt").read_bytes(), b"other creator")
                manifest = read_object(dest / "sky.manifest.json")
                self.assertEqual(manifest["sha256"], sha256(dest / "sky.zip"))
                self.assertEqual(len(list(dest.iterdir())), 3)

    def test_install_lock_and_rollback_do_not_mix_editions(self):
        from toolchain.build.package import _place

        def deliver():
            return publish("atlas", "windows", self.binary, self.output, "sky")

        prior = deliver()
        old = Path(prior["manifest"]).read_bytes()
        (self.binary / "new.txt").write_bytes(b"updated")
        archive = Path(prior["archive"])
        errors = []

        def interfere(source, target):
            if target == Path(prior["directory"]) and not errors:
                with self.assertRaises(Problem) as busy:
                    deliver()
                errors.append(busy.exception.code)
            elif target == archive and len(errors) == 1:
                errors.append("interrupted")
                raise PermissionError("Locked by a ZIP reader")
            _place(source, target)

        with patch("toolchain.build.package._place", interfere), self.assertRaises(PermissionError):
            deliver()
        self.assertEqual(errors, ["package_busy", "interrupted"])
        self.assertFalse((Path(prior["directory"]) / "new.txt").exists())
        self.assertEqual(sha256(archive), prior["sha256"])
        self.assertEqual(Path(prior["manifest"]).read_bytes(), old)
        self.assertEqual(len(list(self.output.iterdir())), 3)
        self.assertNotEqual(deliver()["sha256"], prior["sha256"])

    def test_rollback_preserves_the_previous_file_if_a_new_edit_occupies_its_path(self):
        from toolchain.build.package import _place

        def deliver():
            return publish("atlas", "windows", self.binary, self.output, "sky", zip_only=True)

        prior = deliver()
        archive = Path(prior["archive"])
        manifest = Path(prior["manifest"])
        original = manifest.read_bytes()
        (self.binary / "new.txt").write_bytes(b"new")

        def conflict(source, target):
            if target == manifest and not manifest.exists():
                manifest.write_bytes(b"private")
            _place(source, target)

        with patch("toolchain.build.package._place", conflict), self.assertRaises(Problem) as blocked:
            deliver()
        self.assertEqual(blocked.exception.code, "package_recovery")
        saved = Path(blocked.exception.details["directory"])
        self.assertEqual(saved.parent, self.output)
        self.assertEqual((saved / manifest.name).read_bytes(), original)
        self.assertEqual(manifest.read_bytes(), b"private")
        self.assertEqual(sha256(archive), prior["sha256"])

    def test_busy_old_copy_reports_the_successful_install_and_preserved_directory(self):
        from shutil import rmtree

        def hold(path, *args, **kwargs):
            if Path(path).name == "sky":
                raise PermissionError("Open old files")
            return rmtree(path, *args, **kwargs)

        def deliver():
            return publish("atlas", "windows", self.binary, self.output, "sky")

        prior = deliver()
        (self.binary / "new.txt").write_bytes(b"new")
        with patch("toolchain.build.package.shutil.rmtree", hold), self.assertRaises(Problem) as busy:
            deliver()
        self.assertEqual(busy.exception.code, "package_cleanup")
        previous = Path(busy.exception.details["directory"])
        self.assertFalse((previous / "sky/new.txt").exists())
        self.assertTrue((previous / "sky/index.html").exists())
        self.assertTrue((self.output / "sky/new.txt").exists())
        self.assertNotEqual(prior["sha256"], sha256(Path(busy.exception.details["archive"])))

    def test_media_storage_uses_content_and_size_and_keeps_repeat_exports_identical(self):
        # Synthetic bytes test the compression choice independently of a decoder.
        data = random.Random(12).randbytes(80 * 1024)
        for name, content in (
            ("tile.PNG", data),
            ("small.png", data[:4096]),
            ("blocks.png", b"x" * len(data)),
            ("model.glb", data),
        ):
            (self.binary / name).write_bytes(content)
        first = publish("images", "windows", self.binary, self.output, "media")
        with zipfile.ZipFile(first["archive"]) as archive:
            self.assertEqual(archive.getinfo("tile.PNG").compress_type, zipfile.ZIP_STORED)
            self.assertEqual(archive.read("tile.PNG"), data)
            for name in ("small.png", "blocks.png", "model.glb"):
                self.assertEqual(archive.getinfo(name).compress_type, zipfile.ZIP_DEFLATED)
        again = publish("images", "windows", self.binary, self.output, "media")
        self.assertEqual(again["sha256"], first["sha256"])

    def test_bounded_deflate_matches_streaming_including_utf8_and_zip64_offsets(self):
        data = random.Random(25).randbytes(640 * 1024)
        files = {
            # Incompressible media stays stored. Force ZIP64 offsets in CI
            # without building a multi-gigabyte package.
            "a.png": data * 4,
            "b.glb": data + b"mesh" * 7000,
            "c.dat": data[::-1],
            "街景.glb": data * 3,
            "镜子.bin": data * 2,
        }
        for name, raw in files.items():
            (self.binary / name).write_bytes(raw)

        def build(dest, limit, *, zip_only=False):
            with patch("toolchain.build.package._IN_MEMORY", limit), patch("zipfile.ZIP64_LIMIT", 2 * 1024 * 1024):
                return publish("city", "windows", self.binary, dest, "测试", zip_only=zip_only)

        expected = build(self.output, 0)
        actual = build(self.temp / "快速", 1536 * 1024, zip_only=True)
        self.assertEqual(expected["work"]["parallelFiles"], 0)
        self.assertEqual(actual["work"]["parallelFiles"], 3)
        self.assertEqual(actual["work"]["parallelBytes"], sum(len(files[n]) for n in ("b.glb", "c.dat", "镜子.bin")))
        self.assertEqual(actual["sha256"], expected["sha256"])
        with zipfile.ZipFile(actual["archive"]) as archive:
            for name, raw in files.items():
                self.assertEqual(archive.read(name), raw)
            self.assertGreater(archive.getinfo("镜子.bin").header_offset, 2 * 1024 * 1024)

    def test_a_changed_worker_input_does_not_replace_the_previous_release(self):
        from toolchain.build.package import _deflate

        data = b"mesh" * (256 * 1024)
        for name in ("a.glb", "b.glb"):
            (self.binary / name).write_bytes(data)

        def export():
            return publish("scene", "windows", self.binary, self.output, "scene", zip_only=True)

        previous = export()
        old_receipt = Path(previous["manifest"]).read_bytes()
        for replacement in (b"x" * len(data), data + b"!", data[:-1]):

            def changed(name, path, expected):
                if name == "b.glb":
                    path.write_bytes(replacement)
                return _deflate(name, path, expected)

            (self.binary / "b.glb").write_bytes(data)
            with patch("toolchain.build.package._deflate", changed), self.assertRaises(Problem) as caught:
                export()
            self.assertEqual(caught.exception.code, "stale_build")
            self.assertEqual(previous["sha256"], sha256(Path(previous["archive"])))
            self.assertEqual(old_receipt, Path(previous["manifest"]).read_bytes())

    def test_change_after_inventory_cannot_replace_a_valid_player(self):
        from toolchain.build.package import _archive

        original = self.release()

        def changed(tree, archive, files, direct):
            target = tree / "game.wasm"
            target.write_bytes(b"!" * target.stat().st_size)
            return _archive(tree, archive, files, direct)

        with patch("toolchain.build.package._archive", changed), self.assertRaises(Problem) as caught:
            self.release()
        self.assertEqual(caught.exception.code, "stale_build")
        self.assertEqual(original["sha256"], sha256(Path(original["archive"])))

    def directory_player(self, **options):
        (self.binary / "local.exe").write_bytes(b"test image")
        return publish("local", "windows", self.binary, self.output, "本地", directory_only=True, **options)

    def test_directory_only_rejects_implicit_web_and_ambiguous_requests_before_building(self):
        from apps.cli import app, commands

        with patch.object(commands, "build", side_effect=AssertionError("unexpected build")):
            for more in ([], ["-p", "web", "--dest", str(self.output)], ["--zip-only"]):
                with self.subTest(more=more), self.assertRaises(Problem) as caught:
                    options = app._parse(["package", str(self.project.path), "--directory-only", *more])
                    commands.dispatch(options, None)
                self.assertEqual(caught.exception.code, "usage")

    def test_directory_only_matches_full_release_and_never_takes_over_zip_outputs(self):
        with patch("toolchain.build.package._archive", side_effect=AssertionError("unexpected ZIP")):
            first = self.directory_player()
            second = self.directory_player()
        self.assertTrue(first["directoryOnly"])
        self.assertIsNone(first["archive"])
        self.assertNotIn("zipMs", first["work"])
        self.assertNotIn("sha256", first)
        self.assertEqual(first["directorySha256"], second["directorySha256"])
        self.assertEqual(len(list(self.output.iterdir())), 2)
        full = publish("local", "windows", self.binary, self.temp / "完整", "本地")
        files = read_object(Path(full["manifest"]))["files"]
        self.assertEqual(read_object(Path(first["manifest"]))["files"], files)
        self.assertEqual(first["directoryBytes"], sum(item["bytes"] for item in files.values()))
        self.assertEqual(first["directorySha256"], identity.fingerprint(files))
        for folder, loose in ((self.output, False), (self.temp / "完整", True)):
            with self.assertRaises(Problem) as caught:
                publish("local", "windows", self.binary, folder, "本地", directory_only=loose)
            self.assertEqual(caught.exception.code, "changed_package")
        self.assertEqual(sha256(Path(full["archive"])), full["sha256"])

    def test_directory_only_keeps_interrupted_edits_and_occupied_windows_players(self):
        first = self.directory_player()
        root, manifest = Path(first["directory"]), Path(first["manifest"])
        before = manifest.read_bytes()
        old = (root / "game.data").read_bytes()
        (self.binary / "game.data").write_bytes(b"revised")
        if os.name == "nt":
            from tests.support.workspace import block_reads

            with block_reads(root / "local.exe"), self.assertRaises(Problem) as busy:
                self.directory_player()
            self.assertEqual(busy.exception.code, "player_busy")
            with (root / "game.data").open("rb"), self.assertRaises(Problem) as busy:
                self.directory_player()
            self.assertEqual(busy.exception.code, "player_busy")
            self.assertEqual(manifest.read_bytes(), before)

        def interrupt():
            raise Problem("cancelled", "late edit")

        with self.assertRaises(Problem) as failed:
            self.directory_player(recheck=interrupt)
        self.assertEqual(failed.exception.code, "cancelled")
        self.assertEqual((root / "game.data").read_bytes(), old)
        self.assertEqual(manifest.read_bytes(), before)
        extra = root / "留存"
        extra.mkdir()
        with self.assertRaises(Problem) as edited:
            self.directory_player()
        self.assertEqual(edited.exception.code, "changed_package")
        self.assertTrue(extra.is_dir())
        extra.rmdir()
        os.link(root / "game.data", self.temp / "outside.bin")
        with self.assertRaises(Problem) as linked:
            self.directory_player()
        self.assertEqual(linked.exception.code, "linked_asset")
        self.assertEqual((self.temp / "outside.bin").read_bytes(), old)
        self.assertEqual(manifest.read_bytes(), before)

    def test_only_zip_skips_expansion_but_keeps_identical_content_and_protects_existing_files(self):
        full = self.release()
        target = self.temp / "单独导出"
        with patch("toolchain.build.package._copy_payload", side_effect=AssertionError("unwanted copy")):
            zipped = package(self.project, "web", self.binary, target, zip_only=True)
        self.assertEqual(len(list(target.iterdir())), 2)
        self.assertTrue(zipped["zipOnly"])
        self.assertIsNone(zipped["directory"])
        self.assertEqual(full["sha256"], zipped["sha256"])
        self.assertEqual(Path(full["manifest"]).read_bytes(), Path(zipped["manifest"]).read_bytes())
        manifest = read_object(Path(zipped["manifest"]))
        self.assertNotIn("work", manifest)
        self.assertEqual(zipped["work"]["copyMs"], 0)
        self.assertEqual(zipped["work"]["sourceBytes"], sum(v["bytes"] for v in manifest["files"].values()))
        for stage in ("inputsMs", "inventoryMs", "zipMs", "crcMs", "installMs"):
            self.assertGreaterEqual(zipped["work"]["packageMs"], zipped["work"][stage])
        same = package(self.project, "web", self.binary, target, zip_only=True)
        self.assertEqual(same["sha256"], zipped["sha256"])
        with self.assertRaises(Problem) as caught:
            package(self.project, "web", self.binary, self.output, zip_only=True)
        self.assertEqual(caught.exception.code, "changed_package")
        self.assertTrue(Path(full["directory"]).is_dir())
        self.assertEqual(full["sha256"], sha256(Path(full["archive"])))
        Path(zipped["archive"]).write_bytes(b"private")
        with self.assertRaises(Problem):
            package(self.project, "web", self.binary, target, zip_only=True)
        self.assertEqual(Path(zipped["archive"]).read_bytes(), b"private")

    def test_only_zip_checks_source_again_while_streaming_and_retains_previous_outputs(self):
        from toolchain.build.package import _archive

        prior = package(self.project, "web", self.binary, self.output, zip_only=True)
        manifest = Path(prior["manifest"]).read_bytes()

        def changed(tree, archive, files, direct):
            target = direct["game.data"][0]
            self.assertEqual(target, self.binary / "game.data")
            target.write_bytes(b"!" * target.stat().st_size)
            return _archive(tree, archive, files, direct)

        with patch("toolchain.build.package._archive", changed), self.assertRaises(Problem) as caught:
            package(self.project, "web", self.binary, self.output, zip_only=True)
        self.assertEqual(caught.exception.code, "stale_build")
        self.assertEqual(prior["sha256"], sha256(Path(prior["archive"])))
        self.assertEqual(manifest, Path(prior["manifest"]).read_bytes())

    def test_repack_protects_local_changes(self):
        first = self.release()
        note = Path(first["directory"]) / "notes.txt"
        note.write_text("private", encoding="utf-8")
        with self.assertRaises(Problem):
            self.release()
        self.assertEqual("private", note.read_text(encoding="utf-8"))
        self.assertEqual(first["sha256"], sha256(Path(first["archive"])))

    def test_overlap_is_rejected(self):
        with self.assertRaises(Problem):
            package(self.project, "web", self.binary, self.binary / "release")

    def test_png_crc_and_dimensions(self):
        original = (ROOT / "templates" / "2d" / "assets" / "pilot.png").read_bytes()
        self.assertEqual((384, 96), png_size(original))
        with self.assertRaises(Problem):
            png_size(original[:-4])
        damaged = bytearray(original)
        damaged[80] ^= 1
        with self.assertRaises(Problem):
            png_size(damaged)

    def test_static_http_root_and_mime(self):
        (self.binary / "lib.wasm").write_bytes(b"\x00asm\x01\x00\x00\x00")
        with serve(self.binary) as url:
            address = urlparse(url)
            self.assertEqual(address.hostname, "127.0.0.1")
            with closing(http.client.HTTPConnection(address.hostname, address.port, timeout=3)) as client:
                client.request("GET", "/?test=1")
                response = client.getresponse()
                self.assertEqual(response.status, 200)
                self.assertEqual(response.read(), (self.binary / "index.html").read_bytes())
                client.request("GET", "/lib.wasm")
                response = client.getresponse()
                self.assertEqual(response.getheader("Content-Type"), "application/wasm")
                response.read()
                client.request("GET", "/content/")
                response = client.getresponse()
                self.assertEqual(response.status, 404)
                response.read()

    @unittest.skipUnless(sys.platform == "win32", "Windows launcher")
    def test_web_shortcut_accepts_relative_directory_from_another_working_directory(self):
        result = subprocess.run([ROOT / "scripts/Play-Web.cmd", "bin", "--no-open", "--json", "--port", "0",
                                 "--serve-seconds", "1"], cwd=self.temp, stdin=subprocess.DEVNULL,
                                capture_output=True, encoding="utf-8", timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        reply = json.loads(result.stdout.splitlines()[-1])
        self.assertFalse(reply["opened"])
        self.assertEqual(Path(reply["directory"]), self.binary)

    def test_serve_package_without_compiler(self):
        cli = [sys.executable, str(ROOT / "ifscape.py"), "serve", "--no-open", "--json", "--port", "0"]
        missing = subprocess.run(cli, cwd=self.temp, encoding="utf-8", capture_output=True, timeout=10)
        self.assertEqual(missing.returncode, 2)
        self.assertEqual(json.loads(missing.stdout)["error"]["code"], "usage")
        failure = subprocess.run([*cli, str(self.temp)], encoding="utf-8", capture_output=True, timeout=10)
        self.assertEqual(failure.returncode, 1)
        self.assertEqual(json.loads(failure.stdout)["error"]["code"], "missing_site")
        with subprocess.Popen([*cli, str(self.binary), "--serve-seconds", "1"], stdout=subprocess.PIPE,
                              encoding="utf-8", cwd=self.temp) as child:
            reply = json.loads(child.stdout.readline())
            address = urlparse(reply["url"])
            self.assertEqual(address.hostname, "127.0.0.1")
            self.assertFalse(reply["opened"])
            with closing(http.client.HTTPConnection(address.hostname, address.port, timeout=3)) as client:
                client.request("GET", "/")
                response = client.getresponse()
                self.assertEqual(response.read(), (self.binary / "index.html").read_bytes())
            self.assertEqual(child.wait(timeout=15), 0)
