"""Synthetic workspaces only. No user installation or global directory edits."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch

from toolchain.projects.project import Problem, Project, scratch_dir
from toolchain.workspace.workspace import guard, guard_project, playable, policy, scan, scope

from tests.performance.sdk_overlap import compare as sdk_overlap
from tests.support.workspace import block_reads, isolated_home, path_settings


def put(path, value=b""):
    path.parent.mkdir(parents=True, exist_ok=True)
    data = value if isinstance(value, bytes) else json.dumps(value, ensure_ascii=False).encode()
    path.write_bytes(data)
    return {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}


def game(path, title="庭院", name="garden"):
    put(path / "game.json", {"id": name, "title": title, "scene": "scenes/main.json"})
    put(path / "scenes/main.json", {"entities": []})
    return path


def install(path):
    sums = {name: put(path / name, b"local launchers")["sha256"] for name in ("Ifscape.exe", "Ifscape.Cli.exe")}
    put(path / "package.json", {"version": "1.2.3", "revision": "ab" * 20, "sha256": sums, "emsdk": "1"})
    put(path / "Engine/.tools/emsdk-1/bin/compiler", b"a" * 217)
    game(path / "Engine/templates/2d")
    game(path / "Engine/games/demo")
    return path


def web(path, version="current", profile="release"):
    dest = path / "play" / version
    site = dest / "garden-web"
    members = {item: put(site / item, item.encode()) for item in ("index.html", "game.wasm", "game.js", "game.data")}
    archive = put(dest / "garden-web.zip", b"receipt checks archive bytes")
    receipt = {**archive, "files": members, "platform": "web", "project": "garden", "version": version}
    if profile:
        receipt["profile"] = profile
    put(dest / "garden-web.manifest.json", receipt)
    return site


def snapshot(root):
    """Only used on small isolated cases with no links or exclusions."""
    return {path: (path.stat().st_size, path.stat().st_mtime_ns) for path in root.rglob("*") if path.is_file()}


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="workspace-", dir=scratch_dir())
        self.addCleanup(temp.cleanup)
        self.temp = Path(temp.name)
        self.home = self.temp / "Home"
        isolated_home(self.home)
        self.root = self.temp / "创作 工作区"
        self.root.mkdir()
        self.rule = self.home / "userdata/hub/workspace.json"
        self.configure()
        env = patch.dict(os.environ, IFSCAPE_HOME=str(self.home), IFSCAPE_HUB_CONFIG=str(self.rule))
        env.start()
        self.addCleanup(env.stop)

    def configure(self, **values):
        put(self.rule, {"root": str(self.root), "exclude": [], **values})

    def test_new_layout_distinguishes_build_scripts_from_compiler_output(self):
        app = install(self.root / "Workbench")
        game(app / "Engine/examples/skyway", name="skyway")
        put(app / "Engine/toolchain/build/build.py", b"source")
        put(app / ".local/cache/objects", b"cache")
        put(app / ".local/temp/job.log", b"log")
        put(app / ".local/build/skyway/web/.ifscape-source.json",
            {"project": str(app / "Engine/examples/skyway"), "id": "skyway", "platform": "web"})
        report = scan(space=True)
        self.assertEqual(report["installs"][0]["categories"]["build"]["files"], 3)
        self.assertNotIn("unconfirmed_build", str(report["issues"]))

    def test_disjoint_totals_builds_and_external_reports(self):
        first = game(self.root / "Projects/原件")
        other = game(self.root / "早期 副本")
        nested = game(first / "variants/puzzle", name="puzzle")
        copy = Project(first, {"id": "garden"}).copy_id
        put(first / ".git/objects/tag", b"abc")
        put(first / "assets/keep.zip", b"authored source")
        put(first / "cover.png", b"cover")
        put(first / "play/old-web.cmd", b"do not execute")
        put(first / "play/x-windows/x.exe", b"signed")
        game(first / "play/x-windows/data", name="player")
        put(first / "play/x-windows/userdata/saves/game/slot.json", b"keep")
        web(first)
        material = self.root / "原画"
        self.configure(materials=[str(material)])
        put(material / "refs/original", b"draft")
        put(self.root / "loose.file", b"?")
        app = install(self.root / "Workbench")
        build = app / "build/cache-1/windows"
        put(build / ".ifscape-source.json", {"project": str(first), "id": "garden", "platform": "windows"})
        put(build / "CMakeFiles/core.dir/scene.obj", b"objects")
        put(build / "my-edit.txt", b"extra")
        put(build / "bin/userdata/save-1.json", b"~")
        put(app / f"reports/local/garden-{copy}/web/test.json", b"report")
        put(app / "build/unconfirmed/generated.obj", b"no marker")
        put(app / "build/.engine/web/.ifscape-engine", b"web\n")
        put(app / "build/.engine/web/common.a", b"shared cache")
        before = snapshot(self.root)
        report = scan(space=True)
        self.assertEqual(before, snapshot(self.root))
        self.assertTrue(report["readOnly"])
        self.assertEqual(report["reclaimableBytes"], 0)
        self.assertEqual(report["total"]["estimatedBytes"], len(b"objectsshared cache"))
        self.assertEqual(report["total"]["files"], len(before))
        self.assertEqual(report["total"]["bytes"], sum(size for size, _ in before.values()))
        for key in ("files", "bytes", "estimatedBytes"):
            self.assertEqual(report["total"][key], sum(v[key] for v in report["categories"].values()))
            self.assertEqual(report["total"][key], sum(r[key] for group in ("games", "materials", "installs", "others")
                                                       for r in report[group]))
        rows = {Path(g["path"]): g for g in report["games"]}
        self.assertEqual(set(rows), {first, other, nested})
        self.assertNotEqual(rows[first]["copy"], rows[other]["copy"])
        self.assertEqual(rows[first]["cover"], str(first / "cover.png"))
        self.assertEqual(rows[first]["categories"]["git"]["bytes"], 3)
        self.assertEqual(rows[first]["categories"]["userdata"]["bytes"], 5)
        self.assertEqual(rows[first]["categories"]["build"]["files"], 3)
        self.assertEqual(rows[first]["categories"]["reports"]["bytes"], 6)
        self.assertEqual(rows[first]["categories"]["zip"]["files"], 1)
        self.assertEqual({e["kind"] for e in rows[first]["evidence"]}, {"metadata", "build", "reports"})
        self.assertFalse(rows[other]["categories"]["build"]["measured"])
        self.assertEqual(rows[other]["files"], 2)
        self.assertEqual(report["installs"][0]["categories"]["sdk"]["bytes"], 217)
        self.assertEqual(report["installs"][0]["uses"], [copy])
        self.assertEqual(report["installs"][0]["physical"]["files"], len(snapshot(app)))
        self.assertEqual(report["materials"][0]["bytes"], 5)
        self.assertEqual(report["others"][0]["bytes"], 1)
        self.assertIn("missing_manifest", {i["code"] for i in report["issues"]})

    def test_moved_copy_refresh_and_selectors(self):
        old = game(self.root / "旧")
        game(self.root / "副本")
        before = scan(project=str(old / "game.json"))["games"][0]
        self.assertEqual(before, scan(project=before["copy"])["games"][0])
        self.assertEqual(len(scan(project="garden")["games"]), 2)
        new = self.root / "新"
        self.assertEqual(new.parent.resolve(), old.resolve().parent)
        old.rename(new)
        game(new, "显示名有变化")
        after = scan(project=new)["games"][0]
        self.assertEqual(before["id"], after["id"])
        self.assertNotEqual(before["copy"], after["copy"])
        self.assertEqual(after["title"], "显示名有变化")
        self.assertEqual(scan(space=True)["total"]["files"], 4)
        with self.assertRaises(Problem) as fail:
            scan(project=before["copy"])
        self.assertEqual(fail.exception.code, "no_project")

    def test_partial_installations_and_players_are_not_creative_projects(self):
        source = game(self.root / "Projects/Data", name="ifscape")
        put(source / "play/ifscape-windows/ifscape.exe", b"retail")
        game(source / "play/ifscape-windows/data", name="ifscape")
        game(source / "play/renamed-windows/data", name="orphan")
        missing = self.root / "incomplete"
        game(missing / "Engine/games/sample")
        put(missing / "package.json", {"version": "1.0", "revision": "old"})
        report = scan(space=True)
        self.assertEqual([p["path"] for p in report["games"]], [str(source)])
        self.assertEqual([p["path"] for p in report["installs"]], [str(missing)])
        self.assertEqual(report["installs"][0]["status"], "incomplete")

    def test_interrupted_build_remains_attributed_without_rebuild_estimate(self):
        project = game(self.root / "source")
        cache = self.root / "build/test"
        put(cache / ".ifscape-source.json", {"id": "garden", "project": str(project), "platform": "web"})
        put(cache / "out.o", b"unfinished")
        put(cache / ".ifscape-incomplete")
        report = scan(space=True, project=project)
        self.assertEqual(report["selection"]["files"], 5)
        self.assertEqual(report["games"][0]["categories"]["build"]["files"], 3)
        self.assertEqual(report["selection"]["estimatedBytes"], 0)
        self.assertIn("unfinished_build", [issue["code"] for issue in report["issues"]])

    def test_light_discovery_does_not_recurse_into_sdk_or_hash_covered_outputs(self):
        app = install(self.root / "app")
        project = game(self.root / "project")
        web(project)
        visit = os.scandir

        def checked(path):
            self.assertFalse(Path(path).is_relative_to(app / "Engine"))
            return visit(path)

        with patch("os.scandir", checked), patch("toolchain.workspace.storage.sha256", side_effect=AssertionError):
            report = scan()
        self.assertNotIn("total", report)
        self.assertEqual(len(report["games"]), 1)
        self.assertEqual(report["installs"][0]["status"], "ready")

    def test_multiple_exports_require_an_explicit_choice(self):
        project = game(self.root / "project")
        first = web(project)
        previous = web(project, "previous", profile=None)
        web(project, "coop", profile="dev")
        row = playable(project)
        self.assertIsNone(row["web"])
        self.assertEqual({s["path"] for s in row["webs"]}, {str(first), str(previous)})
        self.configure(ports={str(project): 31857}, sites={str(project): str(previous)})
        self.assertEqual(playable(project)["port"], 31857)
        self.assertEqual(playable(project)["web"], str(previous))
        self.configure(sites={str(project): str(self.root / "gone")})
        self.assertIsNone(playable(project)["web"])
        self.assertIn("missing_site", {i["code"] for i in scan()["issues"]})

    def test_archive_and_same_length_edits_are_retained_and_detected(self):
        project = game(self.root / "project")
        site = web(project)
        put(site / "index.html", b"INDEX.HTML")
        put(site / "local.txt", b"only here")
        put(site / "userdata/saves/game/private", b"profile")
        put(site.parent / "garden-web.zip", b"different")
        before = snapshot(self.root)
        report = scan(space=True)
        self.assertEqual(snapshot(self.root), before)
        self.assertEqual(report["total"]["estimatedBytes"], 0)
        self.assertEqual(report["games"][0]["outputs"][0]["integrity"], {
            "changedFiles": 1, "extraFiles": 1, "protectedFiles": 1, "missingFiles": 0,
            "expanded": "changed", "archive": "changed"})
        self.assertEqual(report["games"][0]["outputs"][0]["expandedSize"]["files"], 5)
        self.assertEqual(report["games"][0]["outputs"][0]["archiveSize"], {"files": 1, "bytes": 9})
        self.assertEqual({"changed_output", "changed_archive"}, {i["code"] for i in report["issues"]})

    def test_never_open_private_contents_including_custom_and_previous_locations(self):
        project = game(self.root / "project")
        app = install(self.root / "z-app")
        dirs = [self.root / "a-other", self.root / "b-before", self.root / "c-legacy", project / "userdata"]
        paths = {"data": str(dirs[0]), "studio": str(dirs[1])}
        put(app / ".ifscape.local.json", {"schema": "ifscape.paths/1", "paths": paths,
                                           "protected": [str(dirs[2])]})
        for p in dirs:
            game(p, title="must stay private", name="unread")
            put(p / "not-a-game.manifest.json", {"sensitive": 1})
        original = Path.open

        def checked(path, *args, **kwargs):
            self.assertFalse(any(path.is_relative_to(d) for d in dirs))
            return original(path, *args, **kwargs)

        with patch.object(Path, "open", checked):
            report = scan(space=True)
            self.assertEqual(scan()["games"][0]["path"], str(project))
        self.assertEqual(len(report["games"]), 1)
        self.assertEqual(report["categories"]["userdata"]["files"], 13)
        self.assertNotIn("must stay private", str(report))

    def test_narrowing_scope_and_direct_selection_preserve_neighboring_install_protection(self):
        neighboring = install(self.root / "old-app")
        current = game(self.root / "Projects/settings", name="private_example")
        old = game(self.root / "former", name="previous_private_example")
        outside = game(self.temp / "external")
        put(neighboring / ".ifscape.local.json", {"paths": {"studio": str(current)}, "protected": [str(old)]})
        original = Path.open

        def checked(path, *args, **kwargs):
            self.assertFalse(path.is_relative_to(old) or path.is_relative_to(current))
            return original(path, *args, **kwargs)

        with patch.object(Path, "open", checked):
            rules = policy()
            self.assertEqual(scan(rules=rules)["games"], [])
            # Reading recent entries must reuse the scope, even for hundreds
            # of older descriptors. The next independent request reloads it.
            with patch("toolchain.workspace.inventory.Inventory.collect", side_effect=AssertionError):
                self.assertEqual(rules.guard_project(outside), outside)
                self.assertEqual(rules.guard_project(outside / "new"), outside / "new")
                for source in (current, old / "game.json"):
                    with self.assertRaises(Problem) as issue:
                        rules.guard_project(source)
                    self.assertEqual(issue.exception.code, "protected_path")
            narrowed = scan(root=current, space=True)
            self.assertEqual(narrowed["games"], [])
            self.assertEqual(narrowed["categories"]["userdata"]["files"], 2)
            with self.assertRaises(Problem) as issue:
                playable(old)
            self.assertEqual(issue.exception.code, "protected_path")
        put(neighboring / ".ifscape.local.json", {"paths": {}, "protected": []})
        self.assertEqual(guard_project(current), current)

    def test_exclusion_precedes_stat_scan_and_cache_reuse(self):
        excluded = self.root / "Redacted Aggregate"
        private_game = game(excluded / "hidden", name="previously_visible")
        game(self.root / "Redacted Aggregate-extra", name="allowed")
        game(self.root / "other" / excluded.name, name="another")
        self.assertEqual(len(scan()["games"]), 3)
        marker = self.root / "legacy/build/cache/.ifscape-source.json"
        put(marker, {"project": str(private_game), "id": "previously_visible", "platform": "web"})
        self.configure(exclude=[str(excluded)], materials=[str(excluded)])

        def checked(fn):
            def run(path, *args, **kwargs):
                self.assertFalse(Path(path).is_relative_to(excluded), f"touched exclusion: {path}")
                return fn(path, *args, **kwargs)
            return run

        with patch("os.scandir", checked(os.scandir)), patch("os.lstat", checked(os.lstat)), \
                patch("os.stat", checked(os.stat)), patch.object(Path, "open", checked(Path.open)):
            for space in (False, True):
                result = scan(space=space)
                self.assertEqual({g["id"] for g in result["games"]}, {"allowed", "another"})
                self.assertNotIn("previously_visible", str(result))
                self.assertNotIn(json.dumps(str(private_game)), json.dumps(result))
                if space:
                    self.assertEqual(result["total"]["files"], 5)
            for call in (lambda: scan(root=private_game), lambda: scan(project=str(excluded)),
                         lambda: playable(private_game), lambda: guard(private_game / "game.json"),
                         lambda: guard(self.root / "ok/.." / excluded.name / "child")):
                with self.assertRaises(Problem) as fail:
                    call()
                self.assertEqual(fail.exception.code, "excluded")
                self.assertNotIn(excluded.name, str(fail.exception))

    @unittest.skipUnless(os.name == "nt", "Windows path aliases and directory junctions")
    def test_windows_aliases_and_junction(self):
        import _winapi
        target = game(self.root / "Hidden Engine")
        shortcut = self.root / "redirect"
        _winapi.CreateJunction(str(target), str(shortcut))
        self.assertTrue(shortcut.is_junction())
        self.addCleanup(os.rmdir, shortcut)
        self.configure(exclude=[str(target)])
        aliases = [str(target).upper(), str(target) + ". ", str(target) + " /game.json",
                   str(target) + ".../game.json", str(target) + ":stream", "\\\\?\\" + str(target),
                   self.root / "HIDDEN~1/game.json", shortcut / "game.json"]
        for value in aliases:
            with self.subTest(path=value):
                with self.assertRaises(Problem) as fail:
                    guard(value)
                self.assertIn(fail.exception.code, ("excluded", "linked_path"))
        for result in (scan(), scan(space=True)):
            self.assertEqual(result["games"], [])
            self.assertNotIn(target.name, str(result))
            self.assertEqual([i["code"] for i in result["issues"]], ["linked_path"])

        # Model a substituted drive without creating a machine-wide mapping.
        import ctypes
        rules = policy()

        def mapped(drive, buffer, length):
            buffer.value = "\\??\\" + str(target)
            return len(buffer.value) + 1

        with patch.object(ctypes.windll.kernel32, "QueryDosDeviceW", mapped), \
                patch.object(Path, "lstat", side_effect=AssertionError), self.assertRaises(Problem) as fail:
            rules.guard("Z:/child")
        self.assertEqual(fail.exception.code, "linked_path")

    def test_hardlinked_metadata_and_orphaned_install(self):
        app = self.root / "partial"
        put(app / "Ifscape.exe", b"old")
        source = self.temp / "outside"
        put(source, {"id": "hidden"})
        os.link(source, self.root / "game.json")
        with self.assertRaises(Problem):
            guard(self.root / "game.json")
        report = scan(space=True)
        self.assertEqual(report["games"], [])
        self.assertEqual(report["installs"][0]["status"], "incomplete")
        self.assertEqual(report["total"]["files"], 1)
        self.assertFalse(report["complete"])

    def test_bad_policy_fails_closed_before_discovery(self):
        for value in (b"{", {"root": str(self.root)}, {"root": str(self.root), "exclude": ["relative"]}):
            put(self.rule, value)
            with patch("os.scandir", side_effect=AssertionError), self.assertRaises(Problem) as fail:
                scan()
            self.assertEqual(fail.exception.code, "workspace_config")
        self.configure()
        with patch.dict(os.environ):
            os.environ.pop("IFSCAPE_HUB_CONFIG")
            self.assertEqual(scope()["root"], str(self.root))
            self.assertEqual(scope()["config"], str(self.rule))

    def test_process_override_can_add_exclusions_but_cannot_clear_installed_ones(self):
        old = game(self.root / "installed")
        other = game(self.root / "additional")
        visible = game(self.root / "visible")
        self.configure(exclude=[str(old)], ports={str(visible): 12000})
        override = self.temp / "scope.json"
        put(override, {"root": str(self.root), "exclude": [str(other)], "ports": {str(visible): 12001}})
        with patch.dict(os.environ, IFSCAPE_HUB_CONFIG=str(override)):
            self.assertEqual(policy().exclude, (old, other))
            self.assertEqual(policy().ports, {visible: 12001})
            self.assertEqual(scope()["config"], str(override))
            self.assertEqual([row["path"] for row in scan(space=True)["games"]], [str(visible)])
            self.assertEqual(policy(config=override).exclude, (other,))  # package only selected paths
            for root in (old, other):
                with self.assertRaises(Problem) as fail:
                    guard_project(root / "game.json")
                self.assertEqual(fail.exception.code, "excluded")
            put(self.rule, b"{")
            with patch("os.scandir", side_effect=AssertionError), self.assertRaises(Problem) as fail:
                scan()
            self.assertEqual(fail.exception.code, "workspace_config")
            self.rule.unlink()
            self.assertEqual(policy().exclude, (other,))
            put(override, b"{")
            with self.assertRaises(Problem) as fail:
                policy()
            self.assertEqual(fail.exception.code, "workspace_config")

    def test_process_selection_retains_neighbor_data_protection_and_checks_cached_folders(self):
        from toolchain.workspace import recent
        app = install(self.root / "old-install")
        visible = game(self.root / "games/normal")
        private = game(self.root / "games/local", name="private")
        previous = game(self.temp / "retained", name="old")
        extra = game(self.root / "ignore-this", name="excluded")
        put(app / ".ifscape.local.json", {"paths": {"studio": str(private)}, "protected": [str(previous)]})
        history = self.temp / "recent.json"
        put(history, {"paths": list(map(str, (private, previous, extra, visible)))})
        override = self.temp / "view.json"
        original = Path.open

        def checked(path, *args, **kwargs):
            self.assertFalse(any(path.is_relative_to(folder) for folder in (private, previous, extra)))
            return original(path, *args, **kwargs)

        with patch.dict(os.environ, IFSCAPE_HUB_CONFIG=str(override)), patch.object(Path, "open", checked):
            for view in ({"root": str(visible.parent)}, {"root": str(self.root), "materials": [str(app)]}):
                put(override, {"exclude": [str(extra)], **view})
                rules = policy()
                result = scan(space=True, rules=rules)
                self.assertEqual([row["path"] for row in result["games"]], [str(visible)])
                # In the wider view the installation's local settings file is also private.
                self.assertEqual(result["categories"]["userdata"]["files"], 3 if "materials" in view else 2)
                with patch("toolchain.workspace.inventory.Inventory.collect", side_effect=AssertionError):
                    self.assertEqual(recent.folders(history, rules), [visible])
                    for path in (private, previous / "game.json"):
                        with self.assertRaises(Problem) as fail:
                            Project.load(str(path), rules=rules)
                        self.assertEqual(fail.exception.code, "protected_path")
                self.assertEqual(scan(root=previous, space=True)["categories"]["userdata"]["files"], 2)

    @unittest.skipUnless(os.name == "nt", "Windows device namespace")
    def test_extended_paths_cannot_bypass_private_data_when_no_exclusions_are_configured(self):
        app = install(self.root / "old-install")
        private = game(self.root / "personal")
        alias = "\\\\?\\" + str(private)
        # Plain libraries without custom data markers retain legacy access.
        self.assertEqual(Project.load(alias).id, "garden")
        put(app / ".ifscape.local.json", {"paths": {"data": str(private)}})
        for call in (lambda: Project.load(alias), lambda: scan(root=alias), lambda: playable(alias)):
            with self.assertRaises(Problem) as fail:
                call()
            self.assertEqual(fail.exception.code, "linked_path")
        # Legacy settings can themselves contain the device spelling, while
        # the project chooser and directory enumeration use drive letters.
        put(app / ".ifscape.local.json", {"paths": {"data": alias}})
        self.assertEqual(scan()["games"], [])
        with self.assertRaises(Problem) as fail:
            Project.load(str(private))
        self.assertEqual(fail.exception.code, "protected_path")
        with patch.dict(os.environ):
            os.environ.pop("IFSCAPE_HUB_CONFIG")
            self.rule.unlink()
            with self.assertRaises(Problem) as fail:
                scan(root="\\\\?\\" + str(self.root), space=True)
            self.assertEqual(fail.exception.code, "linked_path")

    @unittest.skipUnless(os.name == "nt", "Windows file sharing")
    def test_locked_settings_never_disable_protection_when_opening_by_path(self):
        private = game(self.root / "personal")
        marker = self.home / ".ifscape.local.json"
        other = install(self.root / "neighbor") / marker.name
        for path in (marker, other):
            with self.subTest(file=path):
                put(marker, path_settings(self.home))
                put(path, path_settings(path.parent, protected=[private / "scenes/slots"]))
                with block_reads(path) as unlock, patch("time.sleep", side_effect=lambda _: unlock()):
                    with self.assertRaises(Problem) as error:
                        Project.load(str(private))
                self.assertEqual(error.exception.code, "protected_path")
                with block_reads(path), patch("time.sleep"), self.assertRaises(Problem) as error:
                    Project.load(str(private))
                self.assertEqual(error.exception.code, "invalid_settings")
                put(path, path_settings(path.parent))
                self.assertEqual(Project.load(str(private)).id, "garden")

    def test_damaged_location_entry_cannot_discard_other_valid_protected_roots(self):
        app = install(self.root / "old-install")
        private = game(self.root / "personal")
        marker = app / ".ifscape.local.json"
        for config in ({"paths": {"data": "bad", "studio": str(private)}},
                       {"paths": {"data": str(private)}, "protected": None},
                       {"paths": None, "protected": [str(private)]},
                       {"paths": {"saves": None}, "protected": ["bad", str(private)]}):
            with self.subTest(config=config):
                put(marker, config)
                report = scan()
                self.assertEqual(report["games"], [])
                self.assertIn("bad_paths", {item["code"] for item in report["issues"]})
                with self.assertRaises(Problem) as fail:
                    guard_project(private)
                self.assertEqual(fail.exception.code, "protected_path")

    def test_open_rejects_restricted_inputs_without_hiding_ordinary_nested_saves(self):
        app = install(self.root / "old-install")
        hidden = game(self.root / "hidden")
        reserved = game(self.root / "reserved")
        normal = game(self.root / "normal")
        put(app / ".ifscape.local.json", {"paths": {"studio": str(reserved / "assets/personal")},
                                          "protected": [str(normal / "play/custom")]})
        put(normal / "userdata/saves/session", b"keep")
        self.configure(exclude=[str(hidden / "scenes"), str(normal / "exports/legacy")])
        original = Path.lstat

        def check(path):
            self.assertFalse(path.is_relative_to(hidden / "scenes"))
            return original(path)

        with patch.object(Path, "lstat", check):
            for folder, code in ((hidden, "excluded"), (reserved, "protected_path")):
                with self.assertRaises(Problem) as fail:
                    Project.load(str(folder))
                self.assertEqual(fail.exception.code, code)
            self.assertEqual(Project.load(str(normal)).path, normal)
            self.assertEqual([row["path"] for row in scan()["games"]], [str(normal)])

    @unittest.skipUnless(os.name == "nt", "Windows directory junctions")
    def test_entry_scene_cannot_follow_nested_junction_to_excluded_data(self):
        import _winapi
        project = game(self.root / "visible")
        hidden = game(self.root / "hidden")
        self.configure(exclude=[str(hidden)])
        shortcut = project / "scenes/door"
        _winapi.CreateJunction(str(hidden / "scenes"), str(shortcut))
        self.addCleanup(os.rmdir, shortcut)
        put(project / "game.json", {"id": "garden", "scene": "scenes/door/main.json"})
        with self.assertRaises(Problem) as fail:
            Project.load(str(project))
        self.assertEqual(fail.exception.code, "linked_path")
        self.assertEqual(scan()["games"], [])

    @unittest.skipUnless(os.name == "nt", "Windows directory junctions")
    def test_validate_never_lists_an_unreferenced_junction_under_scenes(self):
        import _winapi
        from toolchain.projects.validate import validate
        project = game(self.root / "public")
        hidden = game(self.root / "hidden")
        self.configure(exclude=[str(hidden)])
        shortcut = project / "scenes/door"
        _winapi.CreateJunction(str(hidden), str(shortcut))
        self.addCleanup(os.rmdir, shortcut)
        original = os.scandir

        def check(path):
            self.assertFalse(Path(path).is_relative_to(shortcut))
            self.assertFalse(Path(path).is_relative_to(hidden))
            return original(path)

        with patch("os.scandir", check):
            result = validate(Project.load(str(project)))
        self.assertEqual(result["scenes"], 1)
        self.assertTrue(any("redirected project input" in issue["message"] for issue in result["issues"]))
        self.assertNotIn(shortcut.name, str(result))

    def test_model_dependency_rejected_before_resolving_an_excluded_parent(self):
        from toolchain.projects.validate import validate
        project = game(self.root / "public")
        hidden = game(self.root / "private-sample")
        self.configure(exclude=[str(hidden)])
        put(project / "assets/model.gltf", {"asset": {"version": "2.0"}, "buffers": [
            {"byteLength": 1, "uri": "../../private-sample/game.json"}]})
        original = Path.resolve

        def checked(path, *args, **kwargs):
            self.assertFalse(Path(os.path.abspath(path)).is_relative_to(hidden))
            return original(path, *args, **kwargs)

        with patch.object(Path, "resolve", checked):
            report = validate(Project.load(str(project)))
        self.assertIn("/buffers/0/uri", [issue["path"] for issue in report["issues"]])
        self.assertNotIn(hidden.name, str(report))

    def test_input_walk_checks_immediate_children_before_probing(self):
        assets = game(self.root / "library") / "assets"
        put(assets / "明亮/scene.lua", b"return {}")
        put(assets / ".local/hidden.lua", b"return {}")
        put(assets / "backup/draft.lua", b"return {}")
        source = self.temp / "source"
        put(source, b"same bytes")
        (assets / "copy.lua").hardlink_to(source)
        denied = {assets / "old", assets / "userdata"}
        if os.name == "nt":
            denied.add(assets / "COPY~1.LUA")
        for item in denied:
            put(item, b"private")
        self.configure(exclude=[str(assets / "old")])
        rules = policy()
        rules.protected()
        failed = []
        original = Path.lstat

        def check(path):
            self.assertNotIn(path, denied)
            return original(path)

        with patch.object(Path, "lstat", check):
            files = list(rules.project_files(assets, blocked=lambda: failed.append(True)))
        self.assertEqual(sorted(name for name, _, _ in files), ["assets/backup/draft.lua", "assets/明亮/scene.lua"])
        self.assertEqual(len(failed), len(denied) + 1)

    def test_validation_rechecks_a_file_replaced_after_sorting(self):
        from toolchain.projects.validate import validate
        from toolchain.workspace.workspace import Policy

        root = game(self.root / "public")
        target = root / "assets/valid.png"
        other = self.temp / "unrelated"
        put(target, b"old")
        put(other, b"unrelated")
        walk = Policy.project_files

        def replace(rules, folder, **options):
            yield from walk(rules, folder, **options)
            if folder == target.parent:
                target.unlink()
                target.hardlink_to(other)

        with patch.object(Policy, "project_files", replace):
            result = validate(Project.load(str(root)))
        errors = [i["message"] for i in result["issues"] if i["file"] == "assets/valid.png"]
        self.assertEqual(len(errors), 1)
        self.assertIn("redirected project input", errors[0])

    def test_override_location_checked_before_lstat_or_read(self):
        hidden = self.root / "off-limits"
        self.configure(exclude=[str(hidden)])
        override = hidden / "workspace.json"
        original = Path.lstat

        def check(path):
            self.assertFalse(path.is_relative_to(hidden))
            return original(path)

        with patch.dict(os.environ, IFSCAPE_HUB_CONFIG=str(override)), patch.object(Path, "lstat", check):
            for options in ({}, {"config": override}):
                with self.assertRaises(Problem) as fail:
                    policy(**options)
                self.assertEqual(fail.exception.code, "excluded")
                self.assertNotIn(str(hidden), str(fail.exception))

    def test_sdk_overlap_distinguishes_matched_cache_from_other_members(self):
        left, right = (install(self.root / name) for name in ("left", "right"))
        sdk = Path("Engine/.tools/emsdk-1")
        for root in (left, right):
            put(root / sdk / "upstream/emscripten/cache/sysroot/a.a", b"same")
            put(root / sdk / "bin/tool", root.name.encode())
            put(root / sdk / "userdata/game.json", b"excluded")
        put(left / sdk / "before.txt", b"x")
        put(right / sdk / "after.txt", b"yz")
        before = snapshot(self.root)
        report = sdk_overlap((left, right))
        self.assertEqual(before, snapshot(self.root))
        self.assertTrue(report["ok"])
        self.assertEqual(report["reclaimableBytes"], 0)
        item = report["comparisons"][0]
        self.assertEqual(item["identical"], {"files": 2, "bytes": 221})
        self.assertEqual(item["possibleStateMatches"]["bytes"], 4)
        self.assertEqual(item["otherMatches"]["bytes"], 217)
        self.assertEqual(item["onlyBaseline"]["bytes"], 1)
        self.assertEqual(item["onlyCompared"]["bytes"], 2)
        self.assertEqual(item["changedCompared"]["files"], 1)
        self.assertNotEqual(report["installs"][0]["treeSha256"], report["installs"][1]["treeSha256"])
        self.configure(exclude=[str(right)])
        with self.assertRaises(Problem) as fail:
            sdk_overlap((left, right))
        self.assertEqual(fail.exception.code, "excluded")

    def test_shared_sdk_fingerprint_uses_consistent_windows_executable_modes(self):
        from tests.performance.sdk_shared import snapshot as fingerprint
        sample = self.temp / "sdk"
        files = [sample / "launch.bat", sample / "node.exe", sample / "compiler.py"]
        for path in files:
            put(path, b"not executable")
        try:
            before = fingerprint(sample, freeze=True)
            self.assertEqual(before, fingerprint(sample))
            put(sample / "cache/extra.pyc", b"new")
            self.assertNotEqual(before["treeSha256"], fingerprint(sample)["treeSha256"])
        finally:
            for path in files:
                path.chmod(stat.S_IREAD | stat.S_IWRITE)
