"""Use a disposable installation and synthetic library. No SDK, no browser."""
from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from apps.cli import hub
from tests.support.workspace import block_reads, isolated_home, path_settings
from toolchain.workspace import installation, locations, recent
from toolchain.build.package import sha256
from apps.cli.app import parser
from toolchain.projects.project import (Problem, Project, check_id, new_project, projects,
                               read_object, scratch_dir, write_json)
from toolchain.projects.validate import validate


class HubTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=scratch_dir(), prefix="hub-")
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.home = root / "install"
        isolated_home(self.home)
        self.root = root / "work"
        self.library = self.root / "Projects"
        self.library.mkdir(parents=True)
        self.policy = self.home / "userdata/hub/workspace.json"
        self.excluded = self.library / "Excluded"
        self.configure([self.excluded])
        env = patch.dict(os.environ, {"IFSCAPE_HOME": str(self.home), "TMPDIR": str(root)})
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("IFSCAPE_HUB_CONFIG", None)
        locations.change("games", self.library)
        self.parser = parser()

    def configure(self, paths):
        write_json(self.policy, {"root": str(self.root), "exclude": list(map(str, paths))})

    def run_hub(self, *args):
        return hub.dispatch(self.parser.parse_args(["hub", *map(str, args), "--json"]))

    def check_error(self, code, *args):
        with self.assertRaises(Problem) as error:
            self.run_hub(*args)
        self.assertEqual(code, error.exception.code)

    def neighbor_settings(self):
        neighbor = self.root / "Workbench"
        isolated_home(neighbor)
        (neighbor / "Ifscape.exe").touch()
        return neighbor / locations.SETTINGS

    def test_missing_implicit_library_is_empty_until_the_first_project(self):
        fresh = self.home.parent / "fresh"
        fresh.mkdir()
        library = fresh / "games"
        with (
            patch.dict(os.environ, IFSCAPE_HOME=str(fresh)),
            patch.object(locations, "ROOT", fresh),
            patch("toolchain.projects.project.ROOT", fresh),
            patch("apps.cli.hub.ROOT", fresh),
        ):
            self.assertEqual(locations.describe()["paths"]["games"]["source"], "engine")
            self.assertTrue(locations.change("feedback", fresh / "notes", preview=True)["canApply"])
            self.assertFalse(locations.settings().exists())
            for action in ("list", "space"):
                result = self.run_hub(action)
                self.assertEqual(result["root"], str(library))
                self.assertEqual(result["games"], [])
                self.assertEqual(result["issues"], [])
                self.assertTrue(result["complete"])
            self.assertEqual(result["total"]["bytes"], 0)
            self.assertEqual(self.run_hub("library")["issues"], [])
            self.assertFalse(library.exists())
            self.check_error("missing_workspace", "list", "--root", library)
            locations.change("games", library)
            self.check_error("missing_workspace", "space")

    def test_portable_library_follows_unpack_location_and_preserves_overrides(self):
        fresh = self.home.parent / "解压 位置/Kit"
        fresh.mkdir(parents=True)
        (fresh / "Ifscape.Cli.exe").touch()
        library = fresh.parent / "Projects"
        with (
            patch.dict(os.environ, IFSCAPE_HOME=str(fresh)),
            patch.object(locations, "ROOT", fresh / "Engine"),
        ):
            self.assertEqual(locations.location("games"), library)
            self.assertEqual(self.run_hub("list")["root"], str(library))
            self.assertEqual(self.run_hub("library")["library"], str(library))
            self.assertFalse(locations.settings().exists())
            self.assertFalse(library.exists())
            first = self.run_hub("create", "风吹过")
            self.assertEqual(Path(first["path"]), library / "风吹过")
            self.assertEqual(Project.load(first["id"]).path, library / "风吹过")
            self.run_hub("set-library", self.library, "--revision", 0)
            second = self.run_hub("create", "回声")
            self.assertEqual(Path(second["path"]), self.library / "回声")
            self.assertEqual(self.run_hub("list")["root"], str(self.library))
            self.assertEqual(locations.location("games"), self.library)
            self.assertTrue((library / "风吹过/game.json").is_file())

    def test_title_does_not_identify_a_copy(self):
        title = "长风 入夜"
        flat = self.run_hub("create", title)
        depth = self.run_hub("create", title, "--parent", self.root / "别处", "--template", "basic3d")
        self.assertNotEqual(flat["copy"], depth["copy"])
        self.assertNotEqual(flat["id"], depth["id"])
        self.assertEqual(Project.load(flat["id"]).path, self.library / title)
        for item in [flat, depth]:
            game = Project.load(item["path"])
            self.assertEqual(game.id, check_id(item["project"]))
            self.assertLessEqual(len(game.id), 24)
            self.assertEqual(title, game.game["title"])
            self.assertTrue(validate(game)["ok"])
            self.assertEqual(1, validate(game)["tests"])
            self.assertEqual(1, validate(game)["assets"])
        self.assertEqual(self.run_hub("library")["games"][0]["copy"], depth["copy"])
        before = (self.library / title / "game.json").read_bytes()
        self.check_error("exists", "create", title)
        self.assertEqual(before, (self.library / title / "game.json").read_bytes())

    def test_learning_project_keeps_art_and_assigns_an_independent_save_id(self):
        for sample in ("minnow", "skyway"):
            source = hub.ROOT / "examples" / sample
            if not (source / "game.json").is_file():
                self.skipTest("Learning projects omitted in the minimal CLI test tree")
            with self.subTest(sample=sample):
                row = self.run_hub("create", "123 " + sample, "--template", sample)
                game = Project.load(row["path"])
                self.assertTrue(game.id.startswith(sample + "_123"))
                self.assertNotEqual(game.id, sample)
                self.assertEqual(game.game["title"], "123 " + sample)
                result = validate(game)
                self.assertTrue(result["ok"], result["issues"])
                self.assertGreater(result["tests"], 0)
                self.assertTrue(any((game.path / "art").glob("*.py")))
                self.assertEqual(Path(row["cover"]), game.path / "cover.png")
                self.assertEqual(sha256(Path(row["cover"])), sha256(source / "cover.png"))
                self.assertLess(Path(row["cover"]).stat().st_size, 2 * 1024 * 1024)
                self.assertEqual(self.run_hub("remember", game.path)["cover"], row["cover"])
                script = source / "assets/scripts/main.lua"
                original = script.read_bytes()
                (game.path / "assets/scripts/main.lua").write_bytes(b"-- independent")
                self.assertEqual(script.read_bytes(), original)

    def test_third_person_course_is_independent_and_editable(self):
        row = self.run_hub("create", "7号邮局", "--template", "thirdperson")
        game = Project.load(row["path"])
        self.assertRegex(game.id, r"^courier_7[a-z]+_[0-9a-f]{6}$")
        self.assertEqual(game.game["title"], "7号邮局")
        self.assertEqual(game.path, self.library / "7号邮局")
        result = validate(game)
        self.assertTrue(result["ok"], result["issues"])
        cover = self.run_hub("cover", game.path)
        self.assertEqual((cover["width"], cover["height"]), (672, 378))
        for asset in (
            "README.md",
            "cover.png",
            "scenes/main.json",
            "assets/scripts/pilot.lua",
            "assets/models/courier.glb",
            "assets/sound/harbour.wav",
            "art/bake.py",
            "art/courier.py",
            "tests/finish.json",
        ):
            self.assertEqual(
                (game.path / asset).read_bytes(), (hub.ROOT / "templates/thirdperson" / asset).read_bytes()
            )
        self.assertEqual(game.script("finish.json"), game.path / "tests/finish.json")

    def test_locomotion_starter_preserves_artwork_credits_and_controls(self):
        row = self.run_hub("create", "8号训练场", "--template", "locomotion")
        game = Project.load(row["path"])
        self.assertRegex(game.id, r"^mover_8[a-z]+_[0-9a-f]{6}$")
        self.assertEqual(game.game["title"], "8号训练场")
        self.assertEqual(Path(row["cover"]), game.path / "cover.png")
        result = validate(game)
        self.assertTrue(result["ok"], result["issues"])
        self.assertEqual(result["tests"], 3)
        root = hub.ROOT / "templates/locomotion"
        for source in root.rglob("*"):
            if source.is_file() and source.name != "game.json" and "__pycache__" not in source.parts:
                with self.subTest(asset=source.name):
                    self.assertEqual(sha256(game.path / source.relative_to(root)), sha256(source))
        self.assertIn("Quaternius", (game.path / "NOTICE.txt").read_text(encoding="utf-8"))
        self.assertTrue((game.path / "art/SOURCE.md").is_file())
        self.assertTrue((game.path / "art/rebuild.py").is_file())

    def test_optics_starter_keeps_dxr_settings_and_gets_its_own_save_id(self):
        row = self.run_hub("create", "3号星仪研究室", "--template", "optics")
        game = Project.load(row["path"])
        self.assertRegex(game.id, r"^orrery_3[a-z]+_[0-9a-f]{6}$")
        self.assertEqual(game.game["title"], "3号星仪研究室")
        self.assertEqual(game.game["player"]["windowsRenderer"], "d3d12")
        self.assertEqual(game.game["scene"], "scenes/salon.json")
        self.assertEqual(Path(row["cover"]), game.path / "cover.png")
        result = validate(game)
        self.assertTrue(result["ok"], result["issues"])
        for name in ("cover.png", "art/rebuild.py", "PLAY.md", "README.md", "tests/optics.json"):
            with self.subTest(file=name):
                self.assertEqual(sha256(game.path / name), sha256(hub.ROOT / "templates/optics" / name))

    def test_new_project_leaves_local_starter_state_behind(self):
        engine = self.home / "shadow"
        original = hub.ROOT / "templates/basic3d"
        starter = engine / "templates/basic3d"
        write_json(starter / "game.json", read_object(original / "game.json"))
        (engine / ".gitattributes").write_text("* -text\n", encoding="ascii")
        for private in ("userdata/saves/private.json", ".ifscape.local.json", "build/local.json"):
            write_json(starter / private, {"test": True})
        (starter / "PLAY.md").write_text("Press F", encoding="ascii")
        with patch("toolchain.projects.project.ROOT", engine):
            created = self.run_hub("create", "独立工程", "--template", "basic3d")
        dest = Path(created["path"])
        self.assertEqual({f.name for f in dest.iterdir()}, {"PLAY.md", "game.json", ".gitattributes", "assets"})

    def test_hub_cards_match_the_cli_catalog(self):
        from xml.etree import ElementTree

        file = hub.ROOT / "apps/hub/Launcher.xaml"
        if not file.is_file():
            self.skipTest("Hub source omitted in the minimal CLI test tree")
        ui = ElementTree.parse(file)
        names = [button.get("Tag") for button in ui.findall(".//{*}RadioButton[@Tag]")]
        self.assertCountEqual(names, hub.TEMPLATES)

    def test_collision_with_descriptors_and_saved_ids(self):
        new_project(str(self.library / "first"), "lua", "wind_123456", "Original")
        (locations.location("saves") / "wind_abcdef").mkdir(parents=True)
        with patch("toolchain.projects.project.secrets.token_hex", side_effect=["123456", "abcdef", "654321"]):
            row = self.run_hub("create", "Wind")
        self.assertEqual(row["id"], "wind_654321")
        self.assertEqual("wind_123456", Project.load("first").id)
        self.assertEqual("garden", new_project("garden", "3d", None, None)["id"])
        self.assertEqual("custom", new_project("sample", "basic3d", "custom", None)["id"])

    def test_id_collision_in_recent_project_outside_the_selected_root(self):
        outside = self.home.parent / "elsewhere"
        with patch("toolchain.projects.project.secrets.token_hex", side_effect=["aaaaaa", "aaaaaa", "bbbbbb"]):
            first = self.run_hub("create", "Wind", "--parent", outside)
            second = self.run_hub("create", "Wind", "--parent", outside / "other")
        self.assertEqual(first["id"], "wind_aaaaaa")
        self.assertEqual(second["id"], "wind_bbbbbb")
        self.assertLessEqual(len(self.run_hub("create", "123456789012345")["id"]), 24)

    def test_selected_cover_size_is_bounded_before_decoding(self):
        path = Path(self.run_hub("create", "Vignette")["path"])
        file = path / "cover.png"
        file.write_bytes(b"invalid")
        self.check_error("invalid_cover", "cover", path)
        file.write_bytes(b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR" + b"\xff" * 8)
        self.check_error("large_cover", "cover", path)

    def test_safe_filename_and_creation_failure(self):
        for name in ["", " ", " a", "a ", "a.", "a\nb", "bad/name", "..", "CON.txt", "COM1", "aux", "LPT².a", "D:bad"]:
            with self.subTest(name=name):
                self.check_error("invalid_name", "create", name)
        occupied = self.library / "file"
        occupied.write_bytes(b"original")
        self.check_error("create_failed", "create", "Example", "--parent", occupied)
        self.assertEqual(occupied.read_bytes(), b"original")
        self.check_error("protected_path", "create", "Example", "--parent", self.home / "userdata")
        if os.name == "nt":
            with patch("toolchain.projects.project._populate", side_effect=OSError("disk full")):
                self.check_error("create_failed", "create", "Failure")
            self.assertEqual(list(self.library.iterdir()), [occupied])

    def test_open_move_reopen_and_forget_no_deletion(self):
        row = self.run_hub("create", "微光", "--parent", self.home.parent / "elsewhere")
        path = Path(row["path"])
        renamed = path.with_name("迁移副本")
        path.rename(renamed)
        game = read_object(renamed / "game.json")
        write_json(renamed / "game.json", {**game, "title": "改名后"})
        self.assertIn("error", self.run_hub("library")["games"][0])
        updated = self.run_hub("remember", renamed / "game.json")
        self.assertEqual(updated["id"], row["id"])
        self.assertNotEqual(updated["copy"], row["copy"])
        self.assertEqual(self.run_hub("library")["games"][0]["title"], "改名后")
        self.run_hub("forget", path)
        self.run_hub("forget", renamed)
        self.assertTrue((renamed / "game.json").is_file())
        self.assertFalse(any(g["recent"] for g in self.run_hub("library")["games"]))

    def test_writing_recents_never_prunes_hidden_entries_or_probes_them(self):
        a, b, c = [Path(self.run_hub("create", name)["path"]) for name in "ABC"]
        history = recent.history_file()
        self.configure([a])
        original = Path.lstat

        def guard(path, *args, **kwargs):
            self.assertFalse(path.is_relative_to(a), path)
            return original(path, *args, **kwargs)

        with patch.object(Path, "lstat", guard):
            self.assertEqual(recent.folders(history), [c, b])
            self.assertNotIn("warning", self.run_hub("remember", b))
            self.run_hub("forget", c)
            self.assertEqual(recent.folders(history), [b])
        self.configure([])
        self.assertEqual(recent.folders(history), [b, a])

    @unittest.skipUnless(os.name == "nt", "Windows file sharing")
    def test_locked_neighbor_blocks_forget_and_remember_without_rewriting_recents(self):
        a, b, c = [Path(self.run_hub("create", name)["path"]) for name in "ABC"]
        marker = self.neighbor_settings()
        history = recent.history_file()
        before = history.read_bytes()
        self.assertEqual(recent.folders(history), [c, b, a])
        with block_reads(marker), patch("time.sleep"):
            self.check_error("invalid_settings", "forget", c)
            self.check_error("invalid_settings", "remember", a)
            self.assertEqual(history.read_bytes(), before)
        with block_reads(marker) as release, patch("time.sleep", side_effect=lambda _: release()):
            self.run_hub("forget", c)
        self.assertEqual(recent.folders(history), [b, a])
        self.assertTrue((c / "game.json").is_file())

    @unittest.skipUnless(os.name == "nt", "Windows file sharing")
    def test_late_lock_warns_after_open_or_create_but_keeps_original_history(self):
        project = self.run_hub("create", "Existing")
        marker = self.neighbor_settings()
        history = recent.history_file()
        before = history.read_bytes()
        record = recent.record

        def after_open(folder):
            with block_reads(marker), patch("time.sleep"):
                record(folder)

        with patch.object(recent, "record", side_effect=after_open):
            for action, target in (("remember", project["path"]), ("create", "New")):
                with self.subTest(action=action):
                    row = self.run_hub(action, target)
                    self.assertIn("warning", row)
                    self.assertEqual(history.read_bytes(), before)
                    self.assertEqual(Project.load(row["path"]).id, row["id"])

    @unittest.skipUnless(os.name == "nt", "Windows file sharing")
    def test_recheck_scope_before_retrying_a_recent_write(self):
        project = self.run_hub("create", "Existing")
        marker = self.neighbor_settings()
        history = recent.history_file()
        before = history.read_bytes()
        with history.open("rb") as reader:

            def change_scope(_):
                reader.close()
                write_json(marker, path_settings(marker.parent, protected=[project["path"]]))

            with patch("time.sleep", side_effect=change_scope):
                self.check_error("protected_path", "forget", project["path"])
        self.assertEqual(history.read_bytes(), before)

    def test_current_settings_apply_even_inside_a_private_parent(self):
        folder = Path(self.run_hub("create", "Garden")["path"])
        for name in ("userdata", "feedback", "saves", ".ifscape-sessions"):
            home = self.home.parent / name / "install"
            isolated_home(home)
            write_json(home / locations.SETTINGS, path_settings(home, protected=[folder / "scenes/old"]))
            with self.subTest(parent=name), patch.dict(os.environ, IFSCAPE_HOME=str(home)):
                with self.assertRaises(Problem) as failure:
                    Project.load(str(folder))
                self.assertEqual(failure.exception.code, "protected_path")
                self.check_error("protected_path", "remember", folder)
                self.assertFalse(recent.history_file().exists())

    def test_excluded_parent_and_stale_records_are_not_probed(self):
        previous = self.run_hub("create", "previous")
        path = Path(previous["path"])
        self.configure([self.excluded, path])
        original = Path.lstat

        def check(file, *args, **kwargs):
            if file.is_relative_to(self.excluded) or file.is_relative_to(path):
                self.fail("stat called on excluded file")
            return original(file, *args, **kwargs)

        with patch.object(Path, "lstat", check):
            self.check_error("excluded", "create", "another", "--parent", self.excluded)
            self.check_error("excluded", "remember", path)
            self.check_error("excluded", "cover", path)
            self.check_error("excluded", "set-library", path, "--revision", "1")
            with self.assertRaises(Problem):
                Project.load(str(path / "game.json"))
            for data in (projects(), self.run_hub("library"), self.run_hub("space")):
                self.assertNotIn("previous", json.dumps(data))
            with self.assertRaises(Problem):
                locations.change("games", path)

    def test_excluded_descendant_cannot_be_created_as_a_template(self):
        root = self.library / "a game"
        self.configure([root / "assets"])
        self.check_error("excluded", "create", root.name)
        self.assertFalse(root.exists())

    def test_package_check_reports_corruption_without_following_arbitrary_receipt_paths(self):
        self.check_error("no_installation", "verify")
        studio = self.home / "Engine/Studio.json"
        authoring = self.home / installation.AUTHORING
        shader_name = "Engine/engine/shaders/light_grid.comp"
        shader = self.home / shader_name
        shader.parent.mkdir(parents=True, exist_ok=True)
        shader.write_bytes(b"shader")
        inputs = {shader_name: sha256(shader)}
        launch = self.home / "Ifscape.exe"
        registration = {"revision": "1" * 40, "version": installation.VERSION, "emsdk": installation.SDK_VERSION}
        files = {"Studio.cmd": "", "apps/studio/service.py": "", "apps/studio/frontend/index.html": ""}
        for name in files:
            file = self.home / "Engine" / name
            file.parent.mkdir(exist_ok=True, parents=True)
            file.write_bytes(b"fixture")
            files[name] = sha256(file)

        def receipt():
            write_json(studio, {"version": installation.VERSION, "component": "Studio", "files": files})
            write_json(authoring, {"version": installation.VERSION, "files": inputs})
            write_json(
                self.home / "package.json",
                dict(
                    registration,
                    sha256={
                        "Ifscape.exe": sha256(launch),
                        "Engine/Studio.json": sha256(studio),
                        installation.AUTHORING: sha256(authoring),
                        "../outside": "ignored",
                    },
                ),
            )

        with (
            patch.object(
                installation, "core_files", return_value=("Ifscape.exe", "Engine/Studio.json", installation.AUTHORING)
            ),
            patch.object(installation.web_sdk, "installed", return_value=(self.home / "sdk", "shared")),
        ):
            launch.write_bytes(b"original")
            receipt()
            self.assertEqual(7 + len(installation.web_sdk.REQUIRED), self.run_hub("verify")["checked"])
            shader.unlink()
            with self.assertRaises(Problem) as caught:
                self.run_hub("verify")
            self.assertEqual(caught.exception.details["failures"], {shader_name: "missing"})
            shader.write_bytes(b"shader")
            for name in (
                "Engine/engine/../userdata",
                "Runtime/Lib/a:stream",
                "Engine/toolchain//a",
                "Engine/toolchain/CON.py",
                shader_name.upper(),
                "Engine/.local/secret.txt",
                r"Engine/toolchain/a\..\secret",
                "/Engine/docs/demo.md",
                "Runtime/Lib/a./source.py",
                "Runtime/Lib/__pycache__/unpaired.cpython-314.pyc",
                "Engine/apps/cli/__pycache__/app.cpython-313.pyc",
                "Engine/apps/cli/__pycache__/app.py",
                "Engine/toolchain/module.pyc",
                "Engine/templates/basic3d/__pycache__/module.cpython-314.pyc",
            ):
                inputs[name] = "a" * 64
                receipt()
                with self.subTest(entry=name):
                    self.check_error("invalid_installation", "verify")
                del inputs[name]
            receipt()
            launch.write_bytes(b"modified")
            self.check_error("installation_changed", "verify")
            self.assertEqual(b"modified", launch.read_bytes())
            files["../outside"] = "0" * 64
            receipt()
            self.check_error("invalid_installation", "verify")

    def test_installation_review_preserves_order_and_never_hashes_private_or_linked_files(self):
        names = [f"Engine/toolchain/check_{i}.py" for i in range(40)]
        (self.home / "Engine/toolchain").mkdir(parents=True)
        entries = {}
        for name in names:
            path = self.home / name
            path.write_bytes(name.encode())
            entries[name] = sha256(path)
        self.configure([self.home / names[2]])
        (self.home / names[1]).unlink()
        (self.home / names[5]).write_bytes(b"changed")
        os.link(self.home / names[7], self.home / "linked")
        entries[names[34]] = ""
        authoring = self.home / installation.AUTHORING
        write_json(authoring, {"version": installation.VERSION, "files": entries})
        component = "Engine/Studio.json"
        anchors = {installation.AUTHORING: sha256(authoring), component: "1" * 64}
        write_json(
            self.home / "package.json",
            dict(revision="1" * 40, version=installation.VERSION, emsdk=installation.SDK_VERSION, sha256=anchors),
        )

        def read(path):
            self.assertNotIn(path, (self.home / names[2], self.home / names[7]))
            return sha256(path)

        with (
            patch.object(installation, "core_files", return_value=tuple(anchors)),
            patch.object(installation, "sha256", side_effect=read),
            self.assertRaises(Problem) as caught,
        ):
            self.run_hub("verify")
        self.assertEqual("installation_changed", caught.exception.code)
        self.assertEqual(36, caught.exception.details["checked"])
        self.assertEqual(
            [
                (component, "missing"),
                (names[1], "missing"),
                (names[2], "unavailable"),
                (names[5], "changed"),
                (names[7], "unavailable"),
                (names[34], "missing_digest"),
            ],
            list(caught.exception.details["failures"].items()),
        )

    def test_library_attaches_only_this_copys_issues(self):
        a = self.run_hub("create", "first")
        self.run_hub("create", "first2")
        note = {"path": str(Path(a["path"]) / "play/export-web"), "message": "needs review"}
        snapshot = self.run_hub("list")
        snapshot["issues"] = [note]
        with patch("toolchain.workspace.workspace.scan", return_value=snapshot):
            rows = self.run_hub("library")["games"][:2]
        self.assertEqual([note], rows[1]["issues"])
        self.assertNotIn("issues", rows[0])

    def test_protected_preferences_and_failed_open_do_not_lose_project(self):
        history = recent.history_file()
        history.parent.mkdir(parents=True)
        history.write_bytes(b"invalid")
        project = self.run_hub("create", "书签")
        self.assertIn("warning", project)
        self.assertTrue((Path(project["path"]) / "game.json").is_file())
        self.assertEqual(history.read_bytes(), b"invalid")
        self.assertTrue(self.run_hub("library")["issues"])

    def test_game_parent_can_move_separately(self):
        self.run_hub("create", "旧位置")
        revision = self.run_hub("settings")["settingsRevision"]
        new = self.root / "新 目录"
        change = self.run_hub("set-library", new, "--revision", revision)
        self.assertFalse(change["moved"])
        self.check_error("stale_settings", "set-library", self.library, "--revision", revision)
        self.assertTrue((self.library / "旧位置/game.json").is_file())
        created = self.run_hub("create", "新位置")
        self.assertEqual(Path(created["path"]).parent, new)
        self.assertEqual(self.run_hub("settings")["root"], str(self.root))

    def test_lua_installation_defaults_only_when_a_template_is_omitted(self):
        with patch("toolchain.build.lua_players.installed", return_value="a" * 64) as probe:
            parsed = parser().parse_args(["new", str(self.library / "plain")])
            self.run_hub("create", "手选二维", "--template", "basic2d")
            self.run_hub("library")
            probe.assert_not_called()
            created = new_project(parsed.target, parsed.template, parsed.id, parsed.title)
            starter = self.run_hub("create", "自动三维")
            self.assertEqual((created["template"], starter["template"]), ("basic3d", "basic3d"))
            for game in (created, starter):
                project = Project.load(game["path"])
                self.assertIn("script", project.game)
                self.assertFalse((project.path / "src").exists())
            self.assertEqual(probe.call_count, 2)

    def test_template_catalog_filters_compiler_free_players_by_hardware_target(self):
        if not (hub.ROOT / "examples/minnow/game.json").is_file():
            self.skipTest("Learning projects omitted in the minimal CLI test tree")
        with (
            patch("toolchain.build.lua_players.installed", return_value="a" * 64),
            patch(
                "toolchain.build.lua_players.verify",
                return_value=("a" * 64, ["windows/dev/player.exe", "web/dev/game.js"]),
            ),
        ):
            rows = {row["template"]: row for row in self.run_hub("templates")["templates"]}
        self.assertEqual(rows["optics"]["compilerFree"], ["windows"])
        self.assertEqual(rows["basic3d"]["compilerFree"], ["windows", "web"])
        self.assertEqual(rows["3d"]["compilerFree"], [])

    def test_template_catalog_never_enters_the_user_workspace(self):
        if not (hub.ROOT / "examples/minnow/game.json").is_file():
            self.skipTest("Learning projects omitted in the minimal CLI test tree")
        with (
            patch.object(hub.workspace, "scan", side_effect=AssertionError("workspace scan")),
            patch("toolchain.workspace.inventory.Inventory.collect", side_effect=AssertionError("metadata scan")),
            patch.object(locations, "game_library", side_effect=AssertionError("library query")),
        ):
            catalog = self.run_hub("templates")
        self.assertEqual((catalog["newDefault"], catalog["hubDefault"]), ("2d", "basic2d"))
        rows = {row["template"]: row for row in catalog["templates"]}
        self.assertEqual(tuple(rows), hub.TEMPLATES)
        for name, row in rows.items():
            with self.subTest(name=name):
                self.assertEqual(row["compilerFree"], [])
                self.assertTrue(row["tests"])
                self.assertTrue((Path(row["path"]) / row["entry"]).exists())
        self.assertEqual(rows["basic3d"]["kind"], "scene")
        self.assertEqual(rows["2d"]["language"], "cpp")
        self.assertEqual(rows["platformer"]["dimension"], "2d")
        self.assertEqual(rows["thirdperson"]["dimension"], "3d")
        self.assertEqual(rows["thirdperson"]["language"], "lua")
        self.assertEqual(rows["locomotion"]["notices"], ["NOTICE.txt"])
        self.assertEqual(rows["locomotion"]["play"], "PLAY.md")
        self.assertEqual(rows["locomotion"]["tests"], ["course.json", "layers.json", "orbit.json"])
        self.assertEqual(
            rows["optics"]["requirements"],
            {
                "platform": "windows",
                "windowsRenderer": "d3d12",
                "discreteGPU": True,
                "dxr": "1.1",
            },
        )
        self.assertEqual(rows["optics"]["language"], "lua")
        self.assertEqual(rows["optics"]["tests"], ["optics.json"])
        self.assertEqual(rows["minnow"]["kind"], "study")
        self.assertEqual(rows["minnow"]["guide"], "README.md")
        self.assertEqual(rows["minnow"]["cover"], "cover.png")

    def test_doctor_can_require_web_without_native_tools_or_scanning_projects(self):
        from toolchain.workspace import diagnostics

        def build(platform):
            if platform == "windows":
                raise RuntimeError("cl missing")
            return ["offline SDK"]

        with (
            patch.object(diagnostics, "_build", side_effect=build),
            patch.object(diagnostics, "_browser", return_value=["Edge"]),
            patch.object(diagnostics, "_studio", return_value=["Studio"]),
            patch.object(diagnostics, "_package", return_value=["library"]),
            patch.object(hub.workspace, "scan", side_effect=AssertionError("scanned")),
        ):
            reply = self.run_hub("doctor", "--require", "studio-web")
            self.assertTrue(reply["ok"])
            self.assertTrue(reply["targets"]["web-test"]["ready"])
            self.assertFalse(reply["targets"]["windows"]["ready"])
            default = self.run_hub("doctor", "--require", "studio")
            self.assertFalse(default["ok"])
            self.assertEqual(default["targets"]["studio"], default["targets"]["studio-windows"])
            self.assertIn("--target web", default["error"]["remedy"])
            failure = self.run_hub("doctor", "--require", "windows")
            self.assertFalse(failure["ok"])
            self.assertEqual(failure["error"]["blockedBy"], ["windows"])
            self.assertIn("Windows SDK", failure["error"]["remedy"])
            self.assertIn("Windows SDK", next(c for c in failure["checks"] if not c["ready"])["remedy"])
            with patch.object(diagnostics, "_browser", side_effect=Problem("missing_browser", "Edge missing")):
                reply = self.run_hub("doctor", "--require", "web")
                self.assertTrue(reply["ok"])
                self.assertEqual(reply["targets"]["studio-web"]["blockedBy"], ["browser"])
                self.assertEqual(reply["targets"]["studio"]["blockedBy"], ["windows", "browser"])

    def test_export_preview_checks_source_and_keeps_outputs_out_of_projects(self):
        game = self.run_hub("create", "绘本")
        other = self.run_hub("create", "原件")
        parent = self.root / "成品"
        args = ("export", game["path"], "--preview")
        plan = self.run_hub(*args, "--dest", parent)
        self.assertEqual((plan["source"], plan["copy"], plan["project"]), (game["path"], game["copy"], game["id"]))
        self.assertEqual(plan["profile"], "release")
        self.assertEqual(plan["platform"], "windows")
        self.assertIn("浏览器", plan["storageOptions"]["web"]["release"])
        self.assertIn("userdata/saves", plan["storageOptions"]["windows"]["release"])
        self.assertIn("F8", plan["storageOptions"]["windows"]["dev"])
        self.assertFalse(parent.exists())
        self.check_error("changed_project", *args, "--expect", other["copy"])
        self.check_error("excluded", *args, "--dest", self.excluded)
        self.check_error("protected_path", *args, "--dest", self.home / "userdata/output")
        for row in (game, other):
            self.check_error("invalid_output", *args, "--dest", Path(row["path"]) / "assets/export")
            self.assertFalse((Path(row["path"]) / "assets/export").exists())

    def test_export_pins_player_notes_without_reading_unpublished_credits(self):
        game = self.run_hub("create", "群山", "--template", "locomotion")
        folder = Path(game["path"])
        extra = folder / "CREDITS.md"
        extra.write_bytes(b"\xff")
        (folder / "licenses").mkdir()
        (folder / "licenses/source.bin").write_bytes(b"fixture")
        (folder / "private.txt").write_bytes(b"never list")
        args = ("export", folder, "--dest", self.root / "成品")
        plan = self.run_hub(*args, "--preview", "--expect", game["id"] + "/" + game["copy"])
        docs = plan["documents"]
        self.assertEqual(
            {item["source"]: item["target"] for item in docs["included"]},
            {"PLAY.md": "README.md", "NOTICE.txt": "NOTICE.txt"},
        )
        self.assertGreater(docs["engineLicenses"], 0)
        self.assertEqual([item["name"] for item in docs["omitted"]], ["CREDITS.md", "licenses"])
        extra.write_text("private edit", encoding="utf-8")
        self.assertEqual(plan["expected"], self.run_hub(*args, "--preview")["expected"])
        (folder / "NOTICE.txt").write_bytes(b"new credits")
        self.check_error("changed_documents", *args, "--expect", plan["expected"])
        self.assertFalse((self.root / "成品").exists())
        saved = self.run_hub(*args, "--preview")
        (folder / "PLAY.md").write_bytes(b"changes")
        self.check_error("changed_documents", *args, "--expect", saved["expected"])
        (folder / "PLAY.md").write_bytes(b"\xff")
        self.check_error("bad_notice", *args, "--preview")

    def test_export_preserves_earlier_archives_and_explains_build_failures(self):
        from toolchain.build.package import publish
        from toolchain.workspace import game_export

        game = self.run_hub("create", "灯光")
        parent = self.root / "本地 导出"
        args = ("export", game["path"], "--dest", parent, "-p", "windows", "-j", 3)
        binary = self.root / "compiler"
        binary.mkdir()
        player = binary / "game.exe"
        player.write_bytes(b"first")

        def package(source, platform, folder, output, *, dev, zip_only, expected_documents):
            return publish(
                source.id, platform, folder, output, "same-name", profile="dev" if dev else "release", zip_only=zip_only
            )

        with patch.object(game_export, "build", side_effect=Problem("build_failed", "compile", log="missing")):
            with self.assertRaises(Problem) as caught:
                self.run_hub(*args)
            self.assertEqual(caught.exception.details["stage"], "build")
            self.assertEqual(caught.exception.details["log"], "missing")
            self.assertFalse(parent.exists())
        with (
            patch.object(game_export, "build", return_value=binary) as build,
            patch.object(game_export, "package", package),
        ):
            first = self.run_hub(*args)
            self.assertEqual(build.call_args.kwargs["jobs"], 3)
            self.assertTrue(build.call_args.kwargs["release"])
            player.write_bytes(b"second")
            second = self.run_hub(*args)
            self.assertNotEqual(first["output"], second["output"])
            self.assertNotEqual(first["sha256"], second["sha256"])
            self.assertEqual(sha256(Path(first["archive"])), first["sha256"])
            self.assertEqual(Path(second["archive"]).name, Path(first["archive"]).name)
            third = self.run_hub(*args, "--dev")
            self.assertEqual(third["profile"], "dev")
            self.assertTrue(build.call_args.kwargs["dev"])
            self.assertFalse(build.call_args.kwargs["release"])
            preview = self.run_hub(*args, "--zip-only", "--preview")
            self.assertTrue(preview["zipOnly"])
            zipped = self.run_hub(*args, "--zip-only", "--expect", preview["expected"])
            self.assertIsNone(zipped["directory"])
            self.assertEqual(zipped["sha256"], second["sha256"])
            self.assertGreaterEqual(zipped["work"]["buildMs"], 0)
            self.assertEqual(zipped["work"]["copyMs"], 0)
            self.assertEqual(len(list(Path(zipped["output"]).iterdir())), 2)
