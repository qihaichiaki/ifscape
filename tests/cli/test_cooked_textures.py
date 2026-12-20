"""Exercise the real image planner, source staging, Lua hosts, receipts and ZIP."""

from __future__ import annotations

import base64
import os
from pathlib import Path
import random
import struct
from unittest.mock import patch
import zipfile

from PIL import Image

from tests.cli.test_lua_players import LuaPlayerFixture
from toolchain.assets import cooked
from toolchain.build import identity, lua_players, textures
from toolchain.build.content import sha256
from toolchain.build.package import package
from toolchain.projects.project import Problem, Project, read_object, write_json
from toolchain.projects.validate import Check
from toolchain.workspace import locations, workspace


class CookedTextures(LuaPlayerFixture):
    def setUp(self):
        super().setUp()
        self.configure("bc7")
        self.image = self.script.parent / "湿 岩.png"
        self.model = self.script.parent / "道具.gltf"
        self.texture("orange")
        self.cache = locations.location("cache") / "cooked-textures"
        self.output = self.home / "正式 包"

    def texture(self, color):
        Image.new("RGB", (128, 128), color).save(self.image)
        self.digest = sha256(self.image)
        embedded = "data:image/png;base64," + base64.b64encode(self.image.read_bytes()).decode("ascii")
        write_json(self.model, {"asset": {"version": "2.0"}, "images": [{"uri": embedded}]})

    def configure(self, value):
        if value is None:
            self.game.game.pop("player", None)
        else:
            self.game.game["player"] = {"windowsTextures": value}
        write_json(self.game.path / "game.json", self.game.game)

    def work(self, binary):
        return read_object(binary.parent / ".ifscape-work.json")["resources"]["textures"]

    def dds(self, binary):
        return binary / "data" / textures.FOLDER / (self.digest + ".dds")

    def test_default_studio_and_web_never_invoke_cooker(self):
        with patch.object(cooked, "recipe", side_effect=AssertionError("unexpected cooker")):
            for value in (None, "source"):
                self.configure(value)
                self.assertFalse((self.compile() / "data" / textures.FOLDER).exists())
            self.configure("bc7")
            self.assertFalse((self.compile(profile="dev") / "data" / textures.FOLDER).exists())
            for profile in ("dev", "test", "release"):
                web = self.compile("web", profile)
                self.assertNotIn(textures.FOLDER.encode(), (web / "game.data").read_bytes())
            self.assertFalse(self.cache.exists())

    def test_version_lookup_preserves_existing_cooks_and_rejects_a_mixed_environment(self):
        import PIL
        import numpy

        prefix = cooked.recipe().partition("-pillow-")[0]
        previous = f"{prefix}-pillow-{PIL.__version__}-numpy-{numpy.__version__}"
        with patch.object(cooked, "recipe", return_value=previous):
            self.compile()
        with patch.object(cooked, "encode", side_effect=AssertionError("invalidated an identical recipe")):
            self.assertEqual(self.work(self.compile())["reused"], 1)
        with patch.object(cooked, "_numpy_distribution", return_value="wrong-installation"):
            with self.assertRaisesRegex(Problem, "NumPy"):
                cooked.recipe()
            with self.assertRaisesRegex(Problem, "NumPy"):
                cooked.encode(self.game, "assets/湿 岩.png", self.digest)

    def test_invalid_setting_has_a_manifest_location(self):
        for value in (False, 3, {}, [], "BC7", "dxt"):
            self.configure(value)
            check = Check(self.game)
            check.manifest()
            self.assertIn("/player/windowsTextures", [issue["path"] for issue in check.issues])
            with self.assertRaisesRegex(Problem, "windowsTextures"):
                self.compile()

    def test_plan_reuses_verified_metadata_but_checks_each_name_and_each_alias_digest(self):
        duplicate = self.image.with_name("copy.png")
        duplicate.write_bytes(self.image.read_bytes())
        self.model.with_name("copy.gltf").write_bytes(self.model.read_bytes())
        resources = identity.identify(self.game)["resources"]
        rules = workspace.policy()
        rules.protected()
        with (
            patch.object(workspace, "policy", return_value=rules) as request,
            patch.object(rules, "guard_project", wraps=rules.guard_project) as guard,
            patch.object(Image, "open", wraps=Image.open) as opened,
        ):
            chosen = cooked.plan(self.game, resources)
        request.assert_called_once()
        self.assertEqual(guard.call_count, 4)
        self.assertEqual(opened.call_count, 2)
        self.assertEqual(len(chosen), 4)
        self.assertEqual(set(chosen.values()), {self.digest})
        Image.new("RGB", (128, 128), "green").save(duplicate)
        with self.assertRaisesRegex(Problem, "Duplicate source changed"):
            cooked.plan(self.game, resources)

    def test_current_build_uses_one_scan_but_rechecks_every_staged_byte(self):
        with patch.object(cooked, "_scan", wraps=cooked._scan) as scan:
            binary = self.compile()
            self.assertEqual(scan.call_count, 1)
            self.compile(no_build=True)
            self.assertEqual(scan.call_count, 2)
            package(self.game, "windows", binary, self.output, test_host=True)
            self.assertEqual(scan.call_count, 3)
        record = identity.record

        def tamper(*args, **kwargs):
            self.dds(binary).write_bytes(b"after staging")
            return record(*args, **kwargs)

        with patch.object(identity, "record", tamper), self.assertRaises(Problem) as stale:
            self.compile()
        self.assertEqual(stale.exception.code, "stale_build")
        self.assertTrue((binary.parent / ".ifscape-incomplete").is_file())

    def test_staging_measures_each_alias_once_before_the_independent_copy_check(self):
        duplicate = self.image.with_name("alias.png")
        duplicate.write_bytes(self.image.read_bytes())
        with patch.object(cooked, "sha256", wraps=sha256) as scanned:
            self.compile()
        self.assertEqual(sum(call.args[0] == self.image for call in scanned.call_args_list), 1)
        self.assertEqual(sum(call.args[0] == duplicate for call in scanned.call_args_list), 1)

    def test_package_existing_checks_inputs_once_and_refuses_changed_payload(self):
        from apps.cli import app, commands

        binary = self.compile(profile="release")
        args = app.parser("package").parse_args(
            ["package", str(self.game.path), "-p", "windows", "--no-build", "--zip-only", "--dest", str(self.output)]
        )
        with (
            patch.object(Project, "load", return_value=self.game),
            patch.object(cooked, "_scan", wraps=cooked._scan) as scans,
            patch.object(identity, "identify", wraps=identity.identify) as inputs,
        ):
            first = commands.dispatch(args, None)
            self.assertEqual(scans.call_count, 1)
            self.assertEqual(inputs.call_count, 1)
            dds = self.dds(binary)
            before = dds.stat()
            body = dds.read_bytes()
            dds.write_bytes(body[:-1] + bytes([body[-1] ^ 1]))
            os.utime(dds, ns=(before.st_atime_ns, before.st_mtime_ns))
            with self.assertRaises(Problem) as changed:
                commands.dispatch(args, None)
            self.assertEqual(changed.exception.code, "stale_build")
            dds.unlink()
            with self.assertRaises(Problem) as missing:
                commands.dispatch(args, None)
            self.assertEqual(missing.exception.code, "stale_build")
            self.assertEqual(sha256(self.output / "flight-windows.zip"), first["sha256"])

    def test_shared_data_uri_and_external_image_across_profiles_and_packages(self):
        test = self.compile()
        release = self.compile(profile="release")
        self.assertEqual(self.work(test)["images"], 2)
        self.assertEqual(self.work(test)["encoded"], 1)
        self.assertEqual(self.work(release)["reused"], 1)
        self.assertEqual(self.work(release)["encoded"], 0)
        dds = self.dds(test)
        body = dds.read_bytes()
        self.assertEqual(body[:4], b"DDS ")
        self.assertEqual(struct.unpack_from("<I", body, 28)[0], 8)
        self.assertEqual(struct.unpack_from("<I", body, 128)[0], 98)
        images = {"assets/湿 岩.png": self.digest, "assets/道具.gltf#0": self.digest}
        index = {"format": "ifscape.textures/1", "recipe": cooked.recipe(), "images": images, "fallback": []}
        self.assertEqual(read_object(test / "data" / textures.INDEX), index)
        versions = identity.identify(self.game)
        self.assertFalse(any(textures.FOLDER in key for key in versions["resources"]))
        for binary, zip_only in ((test, False), (release, True)):
            result = package(
                self.game,
                "windows",
                binary,
                self.output / binary.parent.name,
                test_host=binary == test,
                zip_only=zip_only,
            )
            manifest = read_object(Path(result["manifest"]))
            self.assertEqual(manifest["identity"], identity.fingerprint(versions))
            name = f"data/{textures.FOLDER}/{self.digest}.dds"
            self.assertEqual(manifest["files"][name]["sha256"], identity.digest(body))
            with zipfile.ZipFile(result["archive"]) as archive:
                self.assertEqual(archive.read(name), body)
                self.assertEqual(archive.read("data/" + textures.INDEX), identity.encode(index))
                self.assertEqual(archive.read("data/assets/湿 岩.png"), self.image.read_bytes())
                self.assertEqual(archive.read("data/assets/道具.gltf"), self.model.read_bytes())
                self.assertFalse(any("cooked-textures" in key for key in archive.namelist()))

    def test_cache_and_stage_corruption_are_independently_repaired(self):
        binary = self.compile()
        dds = self.dds(binary)
        slot = self.cache / (self.digest + ".bin")
        original = dds.read_bytes()
        before = dds.stat()
        raw = slot.read_bytes()
        slot.write_bytes(raw[:-1] + bytes([raw[-1] ^ 1]))
        self.compile()
        self.assertEqual(self.work(binary)["encoded"], 1)
        self.assertEqual(self.work(binary)["written"], 0)
        self.assertEqual(dds.stat().st_mtime_ns, before.st_mtime_ns)
        self.assertEqual(slot.read_bytes(), raw)
        dds.write_bytes(original[:-1] + bytes([original[-1] ^ 1]))
        os.utime(dds, ns=(before.st_atime_ns, before.st_mtime_ns))
        with self.assertRaises(Problem):
            self.compile(no_build=True)
        with self.assertRaises(Problem):
            package(self.game, "windows", binary, self.output, test_host=True, zip_only=True)
        self.compile()
        self.assertEqual(self.work(binary)["reused"], 1)
        self.assertEqual(self.work(binary)["written"], 1)
        self.assertEqual(dds.read_bytes(), original)
        with patch.object(cooked, "recipe", return_value="new-version"):
            for installed in (True, False):
                with patch.object(lua_players, "installed", wraps=lua_players.installed) as check:
                    if not installed:
                        check.return_value = None
                    with self.assertRaises(Problem) as failure:
                        self.compile(no_build=True)
                    self.assertEqual(failure.exception.code, "stale_build")
            with self.assertRaises(Problem):
                package(self.game, "windows", binary, self.output, test_host=True)
            self.compile()
            self.assertEqual(self.work(binary)["encoded"], 1)
            self.assertEqual(list(self.cache.iterdir()), [slot])

    def test_removed_or_unclaimed_derivatives_fail_even_with_a_rewritten_inventory(self):
        binary = self.compile()
        record = binary.parent / ".ifscape-identity.json"
        original = read_object(record)
        for name in (self.dds(binary).name, "index.json", "unknown.dds"):
            receipt = read_object(record)
            path = "data/" + textures.FOLDER + "/" + name
            if name == "unknown.dds":
                receipt["files"][path] = self.digest
            else:
                del receipt["files"][path]
            receipt["data"] = identity.fingerprint(receipt["files"])
            write_json(record, receipt)
            with self.assertRaises(Problem) as refused:
                package(self.game, "windows", binary, self.output, test_host=True)
            self.assertEqual(refused.exception.code, "stale_build")
            write_json(record, original)

    def test_real_quality_fallback_is_sorted_deduplicated_and_validated(self):
        rejected = []
        for i in range(2):
            path = self.script.parent / f"noise{i}.png"
            Image.frombytes("RGB", (128, 128), random.Random(i).randbytes(128 * 128 * 3)).save(path)
            rejected.append(sha256(path))
        (self.script.parent / "copy.png").write_bytes(path.read_bytes())
        binary = self.compile()
        self.assertEqual(self.work(binary)["images"], 5)
        self.assertEqual(self.work(binary)["unique"], 3)
        self.assertEqual(self.work(binary)["fallback"], 2)
        index = binary / "data" / textures.INDEX
        document = read_object(index)
        self.assertEqual(document["fallback"], sorted(rejected))
        self.assertEqual(list(index.parent.glob("*.dds")), [self.dds(binary)])
        with patch.object(cooked, "encode", side_effect=AssertionError("unexpected encode")):
            self.compile()
        self.assertEqual(self.work(binary)["reused"], 3)
        document["fallback"].reverse()
        index.write_bytes(identity.encode(document))
        record = binary.parent / ".ifscape-identity.json"
        receipt = read_object(record)
        receipt["files"]["data/" + textures.INDEX] = sha256(index)
        receipt["data"] = identity.fingerprint(receipt["files"])
        write_json(record, receipt)
        with self.assertRaises(Problem) as failure:
            self.compile(no_build=True)
        self.assertEqual(failure.exception.code, "stale_build")

    def test_quality_fallback_is_cached_and_replaces_previously_staged_dds(self):
        binary = self.compile()
        dds = self.dds(binary)
        self.assertTrue(dds.is_file())
        with (
            patch.object(cooked, "recipe", return_value="quality-2"),
            patch.object(cooked, "encode", return_value=None) as encode,
        ):
            self.compile()
            self.assertFalse(dds.exists())
            self.assertEqual(self.work(binary)["fallback"], 1)
            self.assertEqual(read_object(binary / "data" / textures.INDEX)["fallback"], [self.digest])
            self.compile()
            self.assertEqual(self.work(binary)["reused"], 1)
            encode.assert_called_once()
            self.compile(no_build=True)
            package(self.game, "windows", binary, self.output, test_host=True)
            slot = self.cache / (self.digest + ".bin")
            slot.write_bytes(slot.read_bytes()[:-1] + b"!")
            self.compile()
            self.assertEqual(encode.call_count, 2)
        self.compile()
        self.assertTrue(dds.is_file())

    def test_new_sources_empty_plan_and_disabling_remove_obsolete_outputs(self):
        binary = self.compile()
        old = self.dds(binary)
        self.texture("blue")
        self.compile()
        self.assertFalse(old.exists())
        self.assertTrue(self.dds(binary).exists())
        self.configure("source")
        with self.assertRaises(Problem):
            self.compile(no_build=True)
        self.compile()
        self.assertFalse((binary / "data" / textures.FOLDER).exists())
        self.configure("bc7")
        self.model.unlink()
        Image.new("RGB", (32, 32)).save(self.image)
        self.compile()
        self.assertEqual(self.work(binary)["images"], 0)
        self.assertFalse((binary / "data" / textures.INDEX).exists())

    def test_source_edits_during_planning_and_encoding_failure_block_launch(self):
        plan = cooked.plan_files

        def change(project, resources):
            result = plan(project, resources)
            self.texture("yellow")
            return result

        with patch.object(cooked, "plan_files", side_effect=change):
            with self.assertRaises(Problem) as stale:
                self.compile()
            self.assertEqual(stale.exception.code, "source_changed")
        with patch.object(cooked, "encode", side_effect=ValueError("test encoder")):
            with self.assertRaises(Problem) as failed:
                self.compile()
            self.assertEqual(failed.exception.code, "texture_cook_failed")
            self.assertIn("assets/", str(failed.exception))
        with self.assertRaises(Problem) as interrupted:
            self.compile(no_build=True)
        self.assertEqual(interrupted.exception.code, "incomplete_build")
        before = self.image.read_bytes()
        self.compile()
        self.assertEqual(self.image.read_bytes(), before)

    def test_invalid_planner_paths_or_digests_do_not_address_the_cache(self):
        with patch.object(textures, "_MAX_INDEX", 32):
            with self.assertRaisesRegex(Problem, "index exceeds"):
                self.compile()
        for invalid in (
            {"assets/missing.png": self.digest},
            {"assets/湿 岩.png": "../escape"},
            {"assets/道具.gltf#-1": self.digest},
        ):
            with patch.object(cooked, "_scan", return_value=invalid):
                with self.assertRaises(Problem) as failure:
                    self.compile()
                self.assertEqual(failure.exception.code, "texture_cook_failed")
        self.assertFalse(self.cache.exists())

    def test_cache_link_to_game_data_is_rejected_before_overwriting(self):
        slot = self.cache / (self.digest + ".bin")
        self.cache.mkdir(parents=True)
        keep = self.home / "personal-notes.txt"
        keep.write_bytes(b"personal notes")
        try:
            os.link(keep, slot)
        except OSError:
            self.skipTest("The temporary drive does not allow hard links")
        with self.assertRaises(Problem) as failure:
            self.compile()
        self.assertEqual(failure.exception.code, "texture_cook_failed")
        self.assertEqual(keep.read_bytes(), b"personal notes")
        self.assertEqual(sha256(self.image), self.digest)
