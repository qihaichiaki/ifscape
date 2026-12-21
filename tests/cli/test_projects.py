"""CLI contracts that require neither a compiler nor a GPU.

Run from the engine checkout with python -m unittest discover -s tests/cli -v.
"""

import json
import os
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch

from apps.cli.app import parser
from tests.support.cli import cli
from tests.support.workspace import isolated_home, path_settings
from toolchain.assets import models
from toolchain.workspace import locations
from toolchain.projects.project import ROOT, Problem, Project, check_id, new_project, read_object, scratch_dir, write_json
from toolchain.inspection.replay import compose, lookup, needs_render, validate_replay
from toolchain.projects.validate import Check, merge, validate


class ProjectTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="cli-projects-", dir=scratch_dir())
        self.addCleanup(temp.cleanup)
        self.temp = Path(temp.name)
        self.source = self.temp / "飞行 项目"
        new_project(str(self.source), "2d", "pilot", '星夜 "航行"')
        self.game = Project.load(str(self.source))
        self.scene = self.source / "scenes" / "main.json"

    def cli(self, *args, expected=0, stdin=None):
        return cli(*args, cwd=self.temp, expected=expected, stdin=stdin, timeout=30)

    def test_new_project_and_unicode_paths(self):
        self.assertEqual('星夜 "航行"', self.game.game["title"])
        self.assertEqual("pilot", self.game.id)
        self.assertEqual(self.game, Project.load(str(self.source / "game.json")))
        self.assertEqual(self.game.script("collect.json"), self.source / "tests" / "collect.json")
        report = self.cli("validate", self.source)
        self.assertTrue(report["ok"])
        self.assertEqual((1, 1, 2), (report["scenes"], report["tests"], report["assets"]))
        self.assertEqual("pilot", report["project"])

    def test_default_studio_project_does_not_depend_on_bundled_games_or_the_library(self):
        args = parser().parse_args(["studio", "open"])
        self.assertEqual(args.target, "windows")
        project = Project.load(args.project)
        self.assertEqual(project.path, ROOT / "templates/platformer")
        self.assertTrue(validate(project)["ok"])
        explicit = parser().parse_args(["studio", "open", str(self.source), "--target", "web"])
        self.assertEqual(explicit.target, "web")
        self.assertEqual(Project.load(explicit.project).copy_id, self.game.copy_id)

    def test_3d_starter_is_independent(self):
        path = self.temp / "lanterns"
        self.assertEqual("lanterns", self.cli("new", path, "--template", "3d")["project"])
        self.assertTrue(self.cli("validate", "--project", path)["ok"])
        self.assertEqual("lamps", read_object(path / "scenes" / "main.json")["name"])
        self.assertTrue((path / "assets").is_dir())
        self.assertFalse((path / "assets" / "pilot.png").exists())

    def test_no_accidental_overwrite(self):
        before = (self.source / "game.json").read_bytes()
        self.assertEqual("exists", self.cli("new", self.source, "--id", "other", expected=1)["error"]["code"])
        self.assertEqual(before, (self.source / "game.json").read_bytes())

    @unittest.skipUnless(os.name == "nt", "Windows directory sharing")
    def test_locked_new_project_is_published_once_and_never_overwrites_a_competitor(self):
        rename = Path.rename
        for competing in (False, True):
            dest = self.temp / ("occupied" if competing else "free")
            attempts = []

            def publish(pending, target):
                attempts.append(pending)
                if len(attempts) == 1:
                    # A reader of a newly created file blocks renaming its parent on Windows.
                    with (pending / "game.json").open("rb"):
                        return rename(pending, target)
                if competing:
                    target.mkdir()
                    (target / "mine").write_bytes(b"keep")
                return rename(pending, target)

            with self.subTest(competing=competing), patch.object(Path, "rename", publish):
                if competing:
                    with self.assertRaises(Problem) as error:
                        new_project(str(dest), "lua", "demo", None)
                    self.assertEqual(error.exception.code, "exists")
                    self.assertEqual((dest / "mine").read_bytes(), b"keep")
                    self.assertFalse((dest / "game.json").exists())
                else:
                    new_project(str(dest), "lua", "demo", None)
                    self.assertEqual(Project.load(str(dest)).id, "demo")
                self.assertGreaterEqual(len(attempts), 2)
                self.assertEqual(len(set(attempts)), 1)
                self.assertFalse(list(self.temp.glob(".ifscape-new-*")))

    @unittest.skipUnless(os.name == "nt", "Windows directory sharing")
    def test_persistent_lock_is_reported_and_leaves_no_partial_project(self):
        dest = self.temp / "locked"
        denied = PermissionError("locked")
        denied.winerror = 32
        with patch.object(Path, "rename", side_effect=denied) as rename, patch("time.sleep") as wait:
            with self.assertRaises(Problem) as caught:
                new_project(str(dest), "lua", "demo", None)
        self.assertEqual(caught.exception.code, "create_failed")
        self.assertEqual((rename.call_count, wait.call_count), (4, 3))
        self.assertFalse(dest.exists())
        self.assertFalse(list(self.temp.glob(".ifscape-new-*")))

    @unittest.skipUnless(os.name == "nt", "Windows directory sharing")
    def test_retry_respects_newly_protected_data(self):
        home = self.temp / "test-home"
        dest = self.temp / "occupied"
        isolated_home(home)
        locked = PermissionError("locked")
        locked.winerror = 5

        def protect_while_waiting(_):
            write_json(home / locations.SETTINGS, path_settings(home, 1, saves=dest / "scenes/slots"))

        with (
            patch.dict(os.environ, IFSCAPE_HOME=str(home)),
            patch.object(Path, "rename", side_effect=locked) as rename,
            patch("time.sleep", side_effect=protect_while_waiting),
        ):
            with self.assertRaises(Problem) as caught:
                new_project(str(dest), "lua", "demo", None)
        self.assertEqual(caught.exception.code, "protected_path")
        self.assertEqual(rename.call_count, 1)
        self.assertFalse(dest.exists())

    def test_short_id_cannot_silently_select_a_bundled_example(self):
        example = self.temp / "bundled/skyway"
        write_json(example / "game.json", {"id": "skyway"})
        library = self.temp / "games"
        with (
            patch("toolchain.projects.project.EXAMPLES", example.parent),
            patch("toolchain.projects.project._library", return_value=library),
        ):
            self.assertEqual(Project.load("skyway").path, example)
            with self.assertRaises(Problem) as collision:
                new_project("skyway", "2d", None, None)
            self.assertEqual(collision.exception.code, "id_conflict")
            self.assertFalse(library.exists())
            copy = library / "skyway"
            new_project(str(copy), "2d", "skyway", None)
            for directory in (copy, library / "私人副本"):
                if directory != copy:
                    copy.rename(directory)
                with self.assertRaises(Problem) as ambiguous:
                    Project.load("skyway")
                self.assertEqual(ambiguous.exception.code, "ambiguous_project")
                self.assertEqual(set(ambiguous.exception.details["paths"]), {str(example), str(directory)})
                self.assertEqual(Project.load(str(example)).path, example)
                self.assertEqual(Project.load(str(directory / "game.json")).path, directory)

    def test_named_directory_does_not_shadow_another_projects_id(self):
        library = self.temp / "library"
        with patch("toolchain.projects.project._library", return_value=library):
            named = library / "glade"
            by_id = library / "林地"
            new_project(str(named), "2d", "another", None)
            new_project(str(by_id), "2d", "glade", None)
            with self.assertRaises(Problem) as error:
                Project.load("glade")
            self.assertEqual(error.exception.code, "ambiguous_project")
            self.assertEqual(set(error.exception.details["paths"]), {str(named), str(by_id)})
            self.assertEqual(Project.load(str(named)).id, "another")
            self.assertEqual(Project.load(str(by_id)).id, "glade")

    def test_no_build_rejects_previous_engine(self):
        build_dir = self.temp / "old"
        write_json(build_dir / ".ifscape-source.json", {"project": str(self.game.path),
                                                        "id": "pilot", "platform": "web"})
        for stamp in (None, "0.1.0"):
            if stamp:
                (build_dir / ".ifscape-version").write_text(stamp, encoding="utf-8")
            result = self.cli("package", self.source, "-p", "web", "--build-dir", build_dir, "--no-build", expected=1)
            self.assertEqual(result["error"]["code"], "stale_build")
            self.assertEqual(result["error"]["found"], stamp)

    def test_capture_aliases_rejected_before_build_or_write(self):
        replay = self.temp / "action.json"
        write_json(replay, {"steps": [{"op": "capture", "name": "menu"},
                                      {"op": "advance", "frames": 32}]})
        report = self.temp / "test.json"
        first = self.temp / "menu.png"
        first.write_bytes(b"keep this file")
        alias = self.temp / "alias.png"
        for output in (first, first.with_name("MENU.PNG"), alias):
            if output == alias:
                os.link(first, alias)
            error = self.cli("screenshot", self.source, "--script", replay, "--out", output,
                             "--report", report, "--no-build", expected=1)["error"]
            self.assertEqual(error["code"], "overlap")
            self.assertFalse(report.exists())
            self.assertEqual(first.read_bytes(), b"keep this file")
        protected = replay.read_bytes()
        self.assertEqual(self.cli("test", self.source, "--script", replay, "--report", replay, "--no-build",
                                  expected=1)["error"]["code"], "overlap")
        self.assertEqual(replay.read_bytes(), protected)

    def test_discovered_and_explicit_replays_reject_links_before_parsing(self):
        other = self.temp / "unrelated.json"
        other.write_bytes(b"not a replay")
        replay = self.source / "tests" / "linked.json"
        os.link(other, replay)
        for flags in ((), ("--script", replay)):
            with self.subTest(flags=flags):
                result = self.cli("test", self.source, "--no-build", *flags, expected=1)
                self.assertEqual(result["error"]["code"], "linked_path")

    def test_unrelated_hardlinked_output_is_not_truncated(self):
        reference = self.temp / "prior.json"
        reference.write_bytes(b"unchanged")
        target = self.temp / "report.json"
        os.link(reference, target)
        result = self.cli("inspect", self.source, "--report", target, "--no-build", expected=1)
        self.assertEqual(result["error"]["code"], "overlap")
        self.assertEqual(reference.read_bytes(), b"unchanged")

    def test_recording_needs_an_interactive_player(self):
        target = self.temp / "input.json"
        for command, flags in (("run", ["-p", "web"]), ("run", ["--frames", "1"]), ("live", [])):
            with self.subTest(command=command, flags=flags):
                rejected = self.cli(command, self.source, "--record", target, *flags, expected=2)
                self.assertEqual("usage", rejected["error"]["code"])
                self.assertFalse(target.exists())

    def test_ids_are_portable(self):
        for value in ("../bad", "Title", "", "aux", "lpt1", "nul", "a" * 49, "1a", "x-y", [], None):
            with self.subTest(value=value), self.assertRaises(Problem):
                check_id(value)
        self.assertEqual("world_2", check_id("world_2"))

    def test_strict_json(self):
        path = self.temp / "bad.json"
        for content in ('{"a":0,"a":1}', "[]", '{"x":NaN}', '{"x":1e309}', "\ufeff{}", '{"x":'):
            path.write_text(content, encoding="utf-8")
            with self.subTest(content=content), self.assertRaises(Problem):
                read_object(path)

    def test_sprite_flash_range(self):
        scene = read_object(self.scene)
        scene["entities"].append({"id":"glint","sprite":{"flash":.5}})
        write_json(self.scene, scene)
        self.assertTrue(validate(self.game)["ok"])
        for wrong in (-.01, 1.1, True, "1"):
            scene["entities"][-1]["sprite"]["flash"] = wrong
            write_json(self.scene, scene)
            self.assertTrue(any(i["path"].endswith("/sprite/flash") for i in validate(self.game)["issues"]))

    def test_local_water_and_gusts(self):
        data = read_object(self.scene)
        pond = dict(center=[2, .1, -4], radii=[2.3, .9], waveHeight=.007)
        data.update(environment=dict(wind=[.8, -.4], windGust=.85),
                    ocean=dict(height=-3, pools=[pond]))
        write_json(self.scene, data)
        self.assertTrue(validate(self.game)["ok"])
        data["environment"]["windGust"] = 1.1
        data["ocean"]["pools"] = [dict(pond, center=[2, 3], radii=[1, 0], clarity=0, waveHeight=-1),
                                  dict(pond, radii=False), 7]
        write_json(self.scene, data)
        paths = {item["path"] for item in validate(self.game)["issues"]}
        self.assertLessEqual({"/environment/windGust", "/ocean/pools/0/center", "/ocean/pools/0/radii",
                              "/ocean/pools/0/clarity", "/ocean/pools/0/waveHeight",
                              "/ocean/pools/1/radii", "/ocean/pools/2"}, paths)
        data["ocean"]["pools"] = [pond] * 9
        write_json(self.scene, data)
        self.assertIn("/ocean/pools", {item["path"] for item in validate(self.game)["issues"]})

    def test_reports_bad_fields_and_multiple_graph_errors(self):
        data = read_object(self.scene)
        data["camera3d"] = {"eye": [0, 1, 0], "target": [0, 1, 0], "near": -1}
        data["environment"] = {"direction": [0, 0, 0]}
        data["entities"] = [
            {"id": "a", "parent": "b"}, {"id": "b", "parent": "a"},
            {"id": "c", "parent": "unknown"}, {"id": "a"},
            {"id": "bad", "prefab": "missing", "body3d": {"shape": "capsule", "size": [2, 1, 1]}},
            {"id": "atlas", "sprite": {"columns": 1, "frames": 4, "texture": "assets/missing.png"}},
            {"id": "wrong", "scale": 1, "mesh": {"model": "assets/../game.json"}},
        ]
        write_json(self.scene, data)
        report = self.cli("validate", self.source, expected=1)
        self.assertFalse(report["ok"])
        paths = {x["path"] for x in report["issues"]}
        expected = {"/camera3d", "/environment", "/entities/0/parent", "/entities/2/parent", "/entities/3/id",
                    "/entities/4/prefab", "/entities/4/body3d/size", "/entities/5/sprite/frames",
                    "/entities/5/sprite/texture", "/entities/6/scale", "/entities/6/mesh/model"}
        self.assertTrue(expected <= paths, report["issues"])

    def test_invalid_types_are_diagnostics(self):
        bad = {"name": 2, "prefabs": {"a": None}, "entities": [
            {"id": 0, "parent": 8, "scale": {}, "mesh": {"model": False}, "sprite": {"frames": "one"}},
            {"id": [], "prefab": [], "body2d": False, "body3d": {"type": {}}},
        ]}
        write_json(self.scene, bad)
        self.assertFalse(validate(self.game)["ok"])

    def test_asset_case_and_corruption(self):
        self.game.game["preload"] = ["assets/PILOT.png"]
        (self.source / "assets" / "pilot.png").write_bytes(b"corrupt")
        issues = validate(self.game)["issues"]
        self.assertIn("/preload/0", [i["path"] for i in issues])
        self.assertIn("assets/pilot.png", [i["file"] for i in issues])

    def test_repeated_meshes_cache_only_valid_typed_scalar_settings_within_a_scene(self):
        mesh = {"model": "@cube", "texture": "assets/pilot.png", "color": "#d49065", "castShadow": True}
        rows = [{"id": f"post-{i}", "mesh": dict(mesh)} for i in range(256)]
        scene = {"name": "Grove", "entities": rows}
        checker = Check(self.game)
        with patch.object(checker, "reference", wraps=checker.reference) as reference:
            checker.scene(scene)
            self.assertFalse(checker.issues)
            self.assertEqual(reference.call_count, 1)
        self.assertIsNone(checker._scene_meshes)
        rows[3]["mesh"]["castShadow"] = 1
        rows[4]["mesh"]["castShadow"] = 1
        rows[5]["position"] = [0, True, 0]
        rows[6]["parent"] = "missing"
        rows[7]["mesh"]["materials"] = {"cap": {"texture": "assets/missing.png"}}
        rows[8]["mesh"]["instances"] = "assets/missing.instances"
        checker.scene(scene)
        self.assertEqual(
            {i["path"] for i in checker.issues},
            {
                "/entities/3/mesh/castShadow",
                "/entities/4/mesh/castShadow",
                "/entities/5/position",
                "/entities/6/parent",
                "/entities/7/mesh/materials/cap/texture",
                "/entities/8/mesh/instances",
            },
        )
        checker.issues.clear()
        (self.temp / "alias").hardlink_to(self.source / "assets/pilot.png")
        checker.scene({"name": "Moved", "entities": rows[:3]})
        self.assertEqual([i["path"] for i in checker.issues], [f"/entities/{i}/mesh/texture" for i in range(3)])

    def test_shared_path_diagnostics_live_for_one_scene_only(self):
        name = "assets/pilot.png"
        texture = self.source / name
        checker = Check(self.game)
        rows = [{"id": f"id-{i}", "sprite": {"texture": name}} for i in range(256)]
        scene = {"name": "Copies", "entities": rows}
        with patch.object(checker.rules, "guard", wraps=checker.rules.guard) as guarded:
            checker.scene(scene)
            self.assertFalse(checker.issues)
            self.assertEqual(sum(call.args[0] == texture for call in guarded.call_args_list), 1)
        rows[0]["sprite"]["texture"] = "assets/PILOT.png"
        checker.scene(scene)
        self.assertEqual([i["path"] for i in checker.issues], ["/entities/0/sprite/texture"])
        rows[0]["sprite"]["texture"] = name
        checker.issues.clear()
        other = self.temp / "alias"
        other.hardlink_to(texture)
        with patch.object(checker.rules, "guard", wraps=checker.rules.guard) as guarded:
            checker.scene(scene)
            self.assertEqual(sum(call.args[0] == texture for call in guarded.call_args_list), 1)
        self.assertEqual(
            [i["path"] for i in checker.issues], [f"/entities/{i}/sprite/texture" for i in range(len(rows))]
        )
        other.unlink()
        checker.issues.clear()
        checker.scene(scene)
        self.assertFalse(checker.issues)

    def test_existing_wrong_build_rejected(self):
        build_dir = self.temp / "other"
        write_json(build_dir / ".ifscape-source.json", {"project": str(self.temp), "id": "pilot", "platform": "windows"})
        result = self.cli("inspect", self.source, "--no-build", "--build-dir", build_dir, expected=1)
        self.assertEqual("wrong_build", result["error"]["code"])

    def test_gltf_local_and_embedded_buffers(self):
        assets = self.source / "assets"
        (assets / "position data.bin").write_bytes(bytes(36))
        file = assets / "model.gltf"
        data = {
            "asset": {"version": "2.0"},
            "buffers": [{"byteLength": 36, "uri": "position%20data.bin"},
                        {"byteLength": 4, "uri": "data:application/octet-stream;base64,AAAAAA=="}],
            "bufferViews": [{"buffer": 0, "byteLength": 36}],
            "accessors": [{"bufferView": 0, "componentType": 5126, "count": 3, "type": "VEC3"}],
            "meshes": [{"primitives": [{"attributes": {"POSITION": 0}}]}],
        }
        write_json(file, data)
        self.assertTrue(validate(self.game)["ok"])
        data["buffers"][0]["uri"] = "../game.json"
        data["buffers"][1]["uri"] = "data:application/octet-stream;base64,??"
        data["bufferViews"][0]["byteOffset"] = 8
        data["meshes"][0]["primitives"][0]["mode"] = 1
        data["images"] = [{"uri": "missing.png"}]
        data["skins"] = [{"joints": list(range(257))}]
        write_json(file, data)
        paths = {issue["path"] for issue in validate(self.game)["issues"]}
        self.assertEqual(paths, {"/buffers/0/uri", "/buffers/1/uri", "/bufferViews/0", "/images/0/uri",
                                 "/meshes/0/primitives/0/mode", "/skins/0/joints"})

    def test_shared_model_dependencies_reuse_only_exact_paths_within_one_check(self):
        assets = self.source / "assets"
        shared = assets / "一 块.bin"
        shared.write_bytes(bytes(16))
        data = {
            "asset": {"version": "2.0"},
            "buffers": [{"byteLength": 16, "uri": "../一%20块.bin"}],
            "images": [{"uri": "../一 块.bin"}],
        }
        for i in range(12):
            write_json(assets / f"tiles/{i}.gltf", data)
        with patch.object(models, "guard", wraps=models.guard) as guard:
            self.assertTrue(validate(self.game)["ok"])
            self.assertEqual([call.args[0] for call in guard.call_args_list], [shared, shared])

        data["buffers"][0]["byteLength"] = 17
        data["images"] = [{"uri": "../一 块.BIN"}, {"uri": "../../game.json"}]
        write_json(assets / "tiles/bad.gltf", data)
        issues = validate(self.game)["issues"]
        self.assertEqual({p["file"] for p in issues}, {"assets/tiles/bad.gltf"})
        self.assertEqual({p["path"] for p in issues}, {"/buffers/0", "/images/0/uri", "/images/1/uri"})
        shared.write_bytes(bytes(12))
        errors = validate(self.game)["issues"]
        self.assertEqual(sum(p["path"] == "/buffers/0" for p in errors), 13)

    def test_recheck_shared_model_dependency_after_concurrent_change(self):
        assets = self.source / "assets"
        shared = assets / "common.bin"
        for label in ("a", "b", "c"):
            write_json(
                assets / f"{label}.gltf",
                {"asset": {"version": "2.0"}, "buffers": [{"byteLength": 16, "uri": shared.name}]},
            )
        original = models._metadata

        def read(file):
            if file.name == "c.gltf":
                change()
            return original(file)

        for change in (lambda: shared.write_bytes(bytes(8)), lambda: os.link(shared, self.temp / "alias.bin")):
            shared.write_bytes(bytes(16))
            with patch.object(models, "_metadata", read):
                issues = validate(self.game)["issues"]
            self.assertEqual([p["file"] for p in issues], ["assets/common.bin"])
            self.assertIn("changed", issues[0]["message"])

    def test_mesh_collider_uses_selected_scene_and_static_proxy(self):
        file = self.source / "assets" / "walk.gltf"
        model = {
            "asset": {"version": "2.0"},
            "scene": 1,
            "scenes": [{"nodes": [0]}, {"nodes": [1]}],
            "nodes": [{"mesh": 0, "skin": 0}, {"children": [2]}, {"mesh": 0}],
            "accessors": [{"componentType": 5126, "count": 3, "type": "VEC3"}],
            "meshes": [{"primitives": [{"attributes": {"POSITION": 0}}]}],
        }
        write_json(file, model)
        row = {"id": "walk", "body3d": {"shape": "mesh"}, "mesh": {"model": "assets/walk.gltf"}, "scale": [-1, 1, 0.5]}
        scene = {"name": "walk", "entities": [row]}
        write_json(self.scene, scene)
        self.assertTrue(validate(self.game)["ok"])
        row["body3d"]["model"] = "assets/walk.gltf"
        row["mesh"]["model"] = "@cube"
        write_json(self.scene, scene)
        self.assertTrue(validate(self.game)["ok"])
        model["scene"] = 0
        model["meshes"][0]["primitives"][0]["targets"] = [{}]
        write_json(file, model)
        issues = {i["path"] for i in validate(self.game)["issues"]}
        self.assertTrue({"/nodes/0", "/meshes/0/primitives/0/targets"} <= issues)
        row["scale"][0] = 0
        row["body3d"].update(type="kinematic", model="")
        write_json(self.scene, scene)
        issues = {i["path"] for i in validate(self.game)["issues"]}
        self.assertTrue({"/entities/0/scale", "/entities/0/body3d/type", "/entities/0/body3d/model"} <= issues)
        self.assertNotIn("/nodes/0", issues)
        row.update(scale=[1, 1, 1], body3d={"shape": "mesh", "model": "@island"})
        write_json(self.scene, scene)
        self.assertTrue(validate(self.game)["ok"])

    def test_glb_chunks_and_declared_lengths(self):
        file = self.source / "assets" / "model.glb"
        meta = b'{"asset":{"version":"2.0"},"buffers":[{"byteLength":4}]}'
        meta += b" " * (-len(meta) % 4)
        blob = (struct.pack("<4sIII4s", b"glTF", 2, 32 + len(meta), len(meta), b"JSON") + meta
                + struct.pack("<I4sI", 4, b"BIN\0", 0))
        file.write_bytes(blob)
        self.assertTrue(validate(self.game)["ok"])
        for damaged in (blob[:-1], b"bad", blob[:16] + b"NOPE" + blob[20:]):
            file.write_bytes(damaged)
            self.assertFalse(validate(self.game)["ok"])

    def test_invalid_arguments_are_structured(self):
        for flags in (["--frames", "-1"], ["--platform", "mobile"], ["--clean", "--no-build"],
                      ["--jobs", "2", "--no-build"], ["--jobs", "0"]):
            with self.subTest(flags=flags):
                self.assertEqual("usage", self.cli("test", self.source, *flags, expected=2)["error"]["code"])
        for flags in (["--tests", "--no-build"], ["--tests", "--platform", "web"]):
            with self.subTest(flags=flags):
                self.assertEqual("usage", self.cli("build", self.source, *flags, expected=2)["error"]["code"])

    def test_merge_patch(self):
        merged = merge({"model": "m", "style": {"x": 1, "y": 2}}, {"style": {"x": None, "z": 4}})
        self.assertEqual({"model": "m", "style": {"y": 2, "z": 4}}, merged)

    def test_scene_entry_is_a_bounded_object_at_launch_and_during_replay(self):
        for data in [{"entry": "north", "coins": [1, 2]}, None, [], 42, {"bad": float("inf")}, {"x": [0] * 16384}]:
            switch = {"op": "scene", "path": "scenes/main.json", "arrival": data}
            for script in [{"steps": [], "arrival": data}, {"steps": [switch]}]:
                if isinstance(data, dict) and "entry" in data:
                    validate_replay(self.game, script, "two-rooms")
                else:
                    with self.assertRaises(Problem):
                        validate_replay(self.game, script, "two-rooms")

    def test_cli_overrides_preserve_script_and_capture_order(self):
        script = self.game.script("collect.json")
        base = script.read_bytes()
        args = parser().parse_args(["screenshot", str(self.source), "--script", str(script), "--scene", "main",
                                    "--seed", "22", "--set", "/config/speed=147.5", "--frames", "11", "--name", "frame"])
        data = compose(self.game, args, script)
        self.assertEqual(22, data["seed"])
        self.assertEqual("scenes/main.json", data["scene"])
        self.assertEqual({"op": "set", "path": "/config/speed", "value": 147.5}, data["steps"][0])
        self.assertEqual([{"op": "advance", "frames": 11}, {"op": "capture", "name": "frame"}], data["steps"][-2:])
        self.assertTrue(needs_render(data))
        self.assertEqual(base, script.read_bytes())

    def test_assert_other_path_is_a_pointer_and_an_exclusive_comparator(self):
        check = {"op": "assert", "path": "/state/target", "eqPath": "/entities/arm~11~0/properties/target"}
        validate_replay(self.game, {"steps": [check]}, "pair")
        for edit in ({"eq": 2}, {"exists": True}, {"eqPath": 2}, {"eqPath": "target"}, {"eqPath": "/bad~"}):
            with self.subTest(edit=edit), self.assertRaises(Problem):
                validate_replay(self.game, {"steps": [check | edit]}, "pair")

    def test_bad_scripts(self):
        for step in ({"op": "tap"}, {"op": "capture", "name": "../escape"}, {"op": "capture", "name": "nul"},
                     {"op": "set", "path": "/entities/hero", "value": 7},
                     {"op": "scene", "path": "scenes/../game.json"}, {"op": "unknown"},
                     {"op": "advance", "frames": -1}, {"op": "pause", "value": "true"},
                     {"op": "mouse", "x": 1, "y": 2, "button": "LEFT"},
                     {"op": "assert", "path": "/frame"}, {"op": "assert", "path": "state", "eq": 1}):
            with self.subTest(step=step), self.assertRaises(Problem):
                validate_replay(self.game, {"steps": [step]}, "case")
        with self.assertRaises(Problem):
            validate_replay(self.game, {"steps": [{"op": "capture", "name": s} for s in ("Shot", "shot")]}, "case")

    def test_pacing_is_a_rendered_inspect_option(self):
        file = self.game.script("collect.json")
        original = file.read_bytes()
        def inspect(span):
            args = parser().parse_args(["inspect", str(self.source), "--pace", span, "--frames", "10"])
            return compose(self.game, args, file)
        result = inspect("2:8")
        self.assertTrue(needs_render(result))
        self.assertEqual(result["pace"], {"start":2, "end":8})
        self.assertEqual(inspect("2:8@144")["pace"], {"start":2, "end":8, "hz":144})
        self.assertEqual(file.read_bytes(), original)
        for span in ("0:1","30:1","1","1:8.0","2:2147483648","1:2:3","2:8@23","2:8@361","2:8@"):
            with self.subTest(span=span), self.assertRaises(Problem):
                inspect(span)
        file = self.temp / "timing.json"
        for source in ({"steps":[], "pace":{"start":1,"end":2}},
                       {"steps":[{"op":"benchmark","frames":2}]}):
            write_json(file,source)
            with self.assertRaises(Problem):
                inspect("1:2")

    def test_observation_ticks_across_tap_pause_and_reset(self):
        file = self.temp / "markers.json"
        original = {"steps":[{"op":"pause","value":True},{"op":"advance","frames":100},
                             {"op":"tap","key":"D"},{"op":"step","frames":3},{"op":"reset"},
                             {"op":"pause","value":False},{"op":"advance","frames":9},
                             {"op":"assert","path":"/frame","eq":9}]}
        write_json(file, original)
        def observe(*options):
            args = parser().parse_args(["inspect",str(self.source),"--set","/config/x=5",*options])
            return compose(self.game,args,file)
        data = observe("--capture-at","0,1,5,7","--capture-at","5","--snapshot-at","2,14")
        steps = data["steps"]
        self.assertTrue(data["trackSessions"] and needs_render(data))
        self.assertEqual(steps[0]["op"],"set")
        self.assertEqual([s["atTick"] for s in steps if s["op"]=="capture"],[0,1,5,7])
        self.assertEqual([s["atTick"] for s in steps if s["op"]=="snapshot"],[2,14])
        self.assertEqual([s["down"] for s in steps if s["op"]=="key"],[True,False])
        self.assertEqual(steps[-1],original["steps"][-1])
        self.assertEqual(read_object(file),original)
        prefix = observe("--until","1")["steps"]
        self.assertEqual([s["op"] for s in prefix],["set","pause","advance","key","step","snapshot"])
        self.assertTrue(prefix[-3]["down"])
        self.assertEqual(observe("--until","0")["steps"][-1]["name"],"t00000")
        self.assertEqual(observe("--capture-at","3")["steps"][-1]["op"],"assert")
        for options in (("--capture-at","15"),("--snapshot-at","3,xyz"),
                        ("--until","7","--pace","1:8"),("--until","2","--snapshot-at","5"),
                        ("--capture-at",",".join(map(str,range(33))))):
            with self.subTest(options=options), self.assertRaises(Problem):
                observe(*options)
        for op in ("snapshot","capture"):
            write_json(file, {"steps":[{"op":op,"name":"T00001"},{"op":"tap","key":"A"}]})
            with self.assertRaises(Problem):
                observe("--capture-at","1","--snapshot-at","1")

    def test_step_trace_options_and_live_requests(self):
        from toolchain.sessions.live import request_for
        flags = [str(self.source), "--trace", "/state/jumped", "--trace", "/events",
                 "--trace-start", "3", "--trace-end", "9", "--trace-every", "2", "--trace-all",
                 "--trace-limit", "5", "--track-audio"]
        simulate = compose(self.game, parser().parse_args(["inspect",*flags,"--frames","10"]), None)
        stream = request_for(parser().parse_args(["live",*flags,"--op",'{"op":"advance","frames":10}']),self.game)
        self.assertEqual(simulate,stream)
        self.assertTrue(stream["trackAudio"])
        self.assertEqual(stream["trace"], {"paths":["/state/jumped","/events"],"start":3,"end":9,
                                           "every":2,"changes":False,"limit":5})
        source = self.temp / "trace.json"
        write_json(source,simulate)
        args = parser().parse_args(["live",str(self.source),"--script",str(source),"--trace-end","7"])
        self.assertEqual(request_for(args,self.game)["trace"],dict(simulate["trace"],end=7))
        self.assertEqual(read_object(source),simulate)
        for invalid in (None, [], {}, {"paths":[]}, {"paths":["x"]}, {"paths":["/x","/x"]},
                        {"paths":["/x"],"start":2,"end":1}, {"paths":["/x"],"limit":8193},
                        {"paths":["/x"],"every":True}, {"paths":["/x"],"changes":"false"},
                        {"paths":["/x"],"unknown":1}, {"paths":["/"+str(i) for i in range(33)]}):
            with self.assertRaises(Problem):
                validate_replay(self.game,{"trace":invalid,"steps":[]},"bad")
        with self.assertRaises(Problem):
            validate_replay(self.game,dict(stream,steps=[{"op":"benchmark","frames":10}]),"mixed")
        with self.assertRaises(Problem):
            compose(self.game,parser().parse_args(["inspect",str(self.source),"--trace-end","2"]),None)

    def test_stdin_reports_the_bad_step_before_build(self):
        bad = json.dumps({"steps": [{"op": "no-such-step"}]})
        result = self.cli("inspect", self.source, "--script", "-", "--no-build", expected=1, stdin=bad)
        self.assertEqual("invalid_script", result["error"]["code"])
        self.assertEqual("/steps/0/op", result["error"]["path"])

    def test_json_pointer_selection(self):
        state = {"a/b": {"~": [7, True]}, "": "empty"}
        self.assertEqual(7, lookup(state, "/a~1b/~0/0"))
        self.assertEqual("empty", lookup(state, "/"))
        for key in ("bad", "/oops", "/a~1b/~0/-1", "/a~2b", "/a~1b/~0/01"):
            with self.assertRaises(Problem):
                lookup(state, key)
