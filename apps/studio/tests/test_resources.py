"""Resource staging must never change an open document or a file on disk."""

import shutil
import unittest
from unittest.mock import Mock, patch

from apps.studio import continuity
from apps.studio.native import NativeHost, retainable
from apps.studio.resources import Pending, files, scan
from apps.studio.session import Session
from apps.studio.tests.environment import ROOT, studio_home
from apps.studio.tests.test_lighting import dark_room
from toolchain.build.content import sha256
from toolchain.build.build import stage
from toolchain.projects.project import Problem, Project, write_json


class Continuity(unittest.TestCase):
    def test_only_opted_in_native_replays_have_selected_fields(self):
        self.assertEqual(continuity.selection({"replay": True}, "windows"), ())
        valid = {"replay": True, "preserve": ["/state", "/entities/actor/position"]}
        self.assertEqual(
            continuity.selection(valid, "windows"),
            ("/playtest/ticks", "/scene", "/frame", "/state", "/entities/actor/position"),
        )
        with self.assertRaises(Problem):
            continuity.selection(valid, "web")
        with self.assertRaises(Problem):
            continuity.selection({**valid, "replay": False}, "windows")
        for invalid in (True, [], [1], ["/a", "/a"], ["/a~2"], ["/" + "灯" * 342], [f"/{i}" for i in range(33)]):
            with self.subTest(invalid=invalid), self.assertRaises(Problem) as err:
                continuity.selection({**valid, "preserve": invalid}, "windows")
            self.assertEqual(err.exception.code, "invalid_preserve")

    def test_first_mismatch_is_a_bounded_json_pointer(self):
        def compare(a, b):
            return continuity.compare(["/state"], {"state": a}, {"state": b})

        self.assertIsNone(compare({"a": 1, "b": [False, None]}, {"b": [False, None], "a": 1}))
        change = compare({"a/b~": [1, False]}, {"a/b~": [1, 0]})
        self.assertEqual(change["path"], "/state/a~1b~0/1")
        self.assertIs(change["before"], False)
        self.assertIsNot(change["after"], False)
        self.assertEqual(compare([], [55])["before"], {"missing": True})
        self.assertEqual(compare({"health": 5}, {})["after"], {"missing": True})
        self.assertTrue(continuity.compare(["/absent"], {}, {})["keptPrevious"])
        problem = continuity.mismatch(compare("a" * 5000, "b" * 6000))
        self.assertLess(len(str(problem)), 450)
        self.assertEqual(problem.details["before"]["length"], 5000)


class Resources(unittest.TestCase):
    def setUp(self):
        self.root = studio_home(self) / "gallery"
        shutil.copytree(ROOT / "templates/basic3d", self.root)
        self.project = Project.load(str(self.root))
        self.source = self.root / self.project.game["scene"]
        self.script = self.root / self.project.game["script"]
        self.map = self.root / "assets/灯.ibl"
        self.map.write_bytes(dark_room())
        self.s = Session(self.project)

    def pending(self, target=None, **kwargs):
        return Pending(self.s, {"target": target or scan(self.s, {})["target"], **kwargs})

    def reject(self, code, *args, **kwargs):
        with self.assertRaises(Problem) as caught:
            self.pending(*args, **kwargs)
        self.assertEqual(caught.exception.code, code)

    def edit(self, value):
        self.s.doc.edit({"path": "/environment/ibl", "value": value}, "studio")

    def test_catalog_delta_and_late_change(self):
        self.reject("unchanged_resources")
        (self.root / "assets/.private.lua").write_bytes(b"return {}")
        self.assertEqual(scan(self.s, {})["total"], 0)
        self.map.unlink()
        self.script.write_bytes(b"return {}")
        write_json(self.root / "scenes/新馆.json", {"name": "hall", "entities": []})
        plan = scan(self.s, {"offset": 1, "limit": 1})
        self.assertEqual(plan["counts"], {"added": 1, "removed": 1, "changed": 1})
        self.assertEqual(plan["files"], [{"path": "assets/灯.ibl", "kind": "removed"}])
        pending = self.pending(plan["target"])
        self.assertNotIn("assets/.private.lua", [file["path"] for file in pending.files])
        self.assertIs(pending.doc, self.s.doc)
        self.script.write_bytes(b"return {} -- external edit")
        self.reject("stale_resources", plan["target"])
        with self.assertRaises(Problem) as caught:
            pending.accept(self.s, pending.key)
        self.assertEqual(caught.exception.code, "stale_resources")
        self.assertEqual(self.s.stamp, plan["stamp"])

    def test_active_document_and_history(self):
        original = self.source.read_bytes()
        self.edit("assets/灯.ibl")
        self.source.write_bytes(original + b"  \n")
        self.reject("source_conflict", resetHistory=True)
        self.assertTrue(self.s.doc.overrides)
        self.s.doc.travel(True)
        plan = scan(self.s, {})
        self.assertEqual(plan["resetHistory"], [self.s.doc.scene])
        self.reject("history_reset_required")
        self.assertIsNot(self.pending(resetHistory=True).doc, self.s.doc)
        self.assertEqual(self.source.read_bytes(), original + b"  \n")
        self.assertEqual(self.s.doc.raw[self.s.doc.scene], original)
        self.assertEqual(len(self.s.doc.redo), 1)

    def test_checked_names_are_only_used_for_the_current_refresh(self):
        self.edit("assets/灯.ibl")
        self.script.write_bytes(b"return {}")
        self.pending()
        self.map.unlink()
        with self.assertRaises(Problem) as error:
            self.s.doc.check(self.s.doc.docs)
        self.assertEqual(error.exception.code, "invalid_scene")
        self.reject("invalid_scene")

    def test_direct_reload_matches_the_exact_written_bytes_and_base(self):
        name = self.project.game["script"]
        self.script.write_bytes(b"return {}\r\n")
        stamp = self.s.stamp
        changes = {name: sha256(self.script).upper()}
        pending = Pending(self.s, {"stamp": stamp, "changed": changes})
        self.assertEqual(pending.target, scan(self.s, {})["target"])
        for args, code in (
            ({"stamp": "stale", "changed": changes}, "stale_resources"),
            ({"stamp": stamp, "changed": changes, "target": pending.target}, "invalid_changes"),
            ({"stamp": stamp, "changed": {}}, "invalid_changes"),
            ({"stamp": stamp, "changed": {name: False}}, "invalid_changes"),
            ({"stamp": stamp, "changed": {"assets/../../outside.lua": None}}, "invalid_changes"),
        ):
            with self.subTest(code=code), self.assertRaises(Problem) as error:
                Pending(self.s, args)
            self.assertEqual(error.exception.code, code)
        # A second editor even changing only the line endings must be noticed.
        self.script.write_bytes(b"return {}\n")
        with self.assertRaises(Problem) as error:
            Pending(self.s, {"stamp": stamp, "changed": changes})
        self.assertEqual(error.exception.details, {"path": name, "reason": "digest"})
        with self.assertRaises(Problem) as error:
            pending.accept(self.s, pending.key)
        self.assertEqual(error.exception.code, "stale_resources")
        self.assertEqual(self.s.stamp, stamp)

    def test_direct_reload_requires_both_sides_of_renames_and_all_other_edits(self):
        old, new = "assets/灯.ibl", "assets/室内.ibl"
        renamed = self.map.rename(self.root / new)
        digest = sha256(renamed)

        def review(changes):
            return Pending(self.s, {"stamp": self.s.stamp, "changed": changes})

        for changes, path, reason in (
            ({new: digest}, old, "unexpected"),
            ({old: None}, new, "unexpected"),
            ({new: digest, old: digest}, old, "deleted"),
            ({new: None, old: None}, new, "not_deleted"),
            ({new: digest, old: None, "game.json": None}, "game.json", "unchanged"),
        ):
            with self.subTest(changes=changes), self.assertRaises(Problem) as error:
                review(changes)
            self.assertEqual(error.exception.code, "stale_resources")
            self.assertEqual(error.exception.details, {"path": path, "reason": reason})
        changes = {new: digest, old: None}
        self.assertEqual(review(changes).target, scan(self.s, {})["target"])
        self.script.write_bytes(b"return {} -- another author")
        with self.assertRaises(Problem) as error:
            review(changes)
        self.assertEqual(error.exception.details, {"path": self.project.game["script"], "reason": "unexpected"})
        self.assertTrue(renamed.exists())
        self.assertFalse(self.map.exists())
        self.assertEqual(self.script.read_bytes(), b"return {} -- another author")

    def test_moved_resource_in_draft_undo_and_redo(self):
        self.edit("assets/灯.ibl")
        self.map.unlink()
        self.reject("invalid_scene")
        self.map.write_bytes(dark_room())
        self.edit("")
        self.map.unlink()
        self.reject("history_conflict")
        self.map.write_bytes(dark_room())
        self.s.doc.travel(True)
        self.s.doc.travel(True)
        self.map.unlink()
        self.reject("history_conflict")
        self.assertEqual((len(self.s.doc.undo), len(self.s.doc.redo)), (0, 2))

    def test_changed_native_sources_require_build(self):
        source = self.root / "src"
        source.mkdir(exist_ok=True)
        (source / "lighting.cpp").write_bytes(b"// relink")
        self.reject("rebuild_required")

    def test_palette_only_reads_eligible_mounted_files(self):
        src = self.root / "src"
        src.mkdir(exist_ok=True)
        (src / "player.hpp").write_bytes(b"// public")
        (src / ".hidden.hpp").write_bytes(b"// hidden")
        (self.root / "assets/new.lua").write_bytes(b"return {}")
        (self.root.parent / "linked").hardlink_to(self.map)
        with patch("apps.studio.resources.lighting.info", side_effect=AssertionError("read a linked probe")):
            rows = list(files(self.project, self.s.versions))
        listed = [f["path"] for f in rows]
        self.assertEqual(listed, sorted(listed))
        self.assertIn("src/player.hpp", listed)
        self.assertNotIn("src/.hidden.hpp", listed)
        self.assertNotIn("assets/new.lua", listed)
        self.assertNotIn("assets/灯.ibl", listed)

    def test_unrelated_scene_preserves_history(self):
        self.edit("assets/灯.ibl")
        write_json(self.root / "scenes/hall.json", {"name": "hall", "entities": []})
        pending = self.pending()
        self.assertIs(pending.doc, self.s.doc)
        self.assertEqual(len(pending.doc.undo), 1)
        self.assertEqual(self.s.resource_epoch, 0)
        self.assertNotIn("scenes/hall.json", self.s.library.names)

    def native(self):
        self.s.target = "windows"
        self.s.binary = self.root.parent / "original"
        self.s.binary.mkdir()
        executable = self.s.binary / "game.exe"
        executable.write_bytes(b"native")
        self.s.program = {executable.name: sha256(executable)}
        self.s.native = NativeHost(self.s, Mock())
        self.addCleanup(self.s.release_resources)

    def staged(self, change):
        self.script.write_bytes(change)
        pending = self.pending()
        pending.build(self.s)
        self.s.pending_resources = pending
        host = self.s.native.candidate = NativeHost(self.s, Mock())
        return pending, host

    def test_only_an_unmodified_fresh_opening_may_skip_seek(self):
        self.native()
        pending, _ = self.staged(b"return {}")
        host = self.s.native
        clip = {
            "scene": pending.command["scene"],
            "seed": pending.command["seed"],
            "arrival": {},
            "steps": [],
            "recordedTicks": 0,
        }
        self.assertTrue(host.fresh_opening(pending, clip))
        for change in (
            {"seed": 22},
            {"scene": "scenes/other.json"},
            {"recordedTicks": 1},
            {"steps": [{"op": "key", "key": "A", "down": True}]},
            {"arrival": {"from": "sea"}},
            {"initial": []},
        ):
            self.assertFalse(host.fresh_opening(pending, clip | change))
        self.s.editor_arrival = {"door": "south"}
        self.assertFalse(host.fresh_opening(pending, clip))
        self.s.editor_arrival = {}
        with patch.dict(pending.command, replay=True):
            self.assertFalse(host.fresh_opening(pending, clip))
        for field in ("preserve", "management", "candidate"):
            with patch.object(pending, field, True):
                self.assertFalse(host.fresh_opening(pending, clip))

        request = {"key": pending.key, "recording": clip}
        paused = dict(scene=clip["scene"], seed=clip["seed"], ticks=0, paused=True)
        with (
            patch.object(NativeHost, "mount", return_value={"session": paused}) as mount,
            patch.object(NativeHost, "seek", return_value={"session": paused}) as seek,
        ):
            host.preview_candidate(request)
            mount.assert_called_once_with(pending, None, raw=True)
            seek.assert_not_called()
            mount.return_value = {"session": dict(paused, ticks=1)}
            host.preview_candidate(request)
            seek.assert_called_once_with(clip, preview=pending.doc)
            custom = clip | {"seed": 22}
            mount.return_value = {"session": dict(paused, seed=22)}
            host.preview_candidate(request | {"recording": custom})
            mount.assert_called_with(pending, custom, raw=True)
            with self.assertRaises(Problem) as caught:
                host.preview_candidate({"key": pending.key})
            self.assertEqual("invalid_script", caught.exception.code)

    def test_native_try_again_and_replace_a_live_bundle(self):
        self.native()
        self.edit("assets/灯.ibl")
        original = self.source.read_bytes()
        pending, host = self.staged(b"return {}")
        path = pending.binary / "data" / self.s.doc.scene
        stamp = pending.binary / "data/engine/playtest.json"
        before = stamp.read_bytes()
        with patch("shutil.copyfile", side_effect=AssertionError("copied the private archive twice")):
            host.prepare(pending)
            host.stage(pending, pending.doc.preview())
        self.assertNotEqual(path.read_bytes(), original)
        self.assertNotEqual(stamp.read_bytes(), before)
        self.s.native.discard_candidate()
        self.assertEqual(path.read_bytes(), original)
        self.assertEqual(stamp.read_bytes(), before)
        self.s.native.candidate = host
        host.prepare(pending)
        host.stage(pending, pending.doc.preview())
        player = host.player = Mock()
        self.s.native.accept_candidate(pending.key)
        self.assertTrue(path.is_file())
        player.close.side_effect = lambda: self.assertTrue(path.is_file())
        next_pack, next_host = self.staged(b"return {} -- next")
        next_host.prepare(next_pack)
        next_host.player = Mock()
        self.s.native.accept_candidate(next_pack.key)
        player.close.assert_called_once()
        self.assertFalse(path.exists())
        self.assertEqual(self.source.read_bytes(), original)
        self.assertEqual((self.root.parent / "original/game.exe").read_bytes(), b"native")
        self.s.release_resources()
        self.assertFalse(next_pack.binary.exists())

    def test_hold_both_players_before_replacing_any_content(self):
        self.native()
        self.script.write_bytes(b"return {} -- score")
        pending = self.pending(replay=True, preserve=["/state"])
        pending.build(self.s)
        self.s.pending_resources = pending
        active = self.s.native
        candidate = active.candidate = NativeHost(self.s, Mock())
        candidate.prepare(pending)
        stamp = self.s.stamp
        active.content = self.s.doc.content
        for host, score in ((active, 7), (candidate, 9)):
            host.held = True
            host.player = Mock()
            host.player.session.return_value = {
                "ok": True,
                "session": {"paused": True, "opened": False},
                "final": {"scene": "main", "frame": 2, "playtest": {"ticks": 2}, "state": {"score": score}},
            }
        with self.assertRaises(Problem) as err:
            active.accept_candidate(pending.key)
        self.assertEqual(err.exception.code, "state_mismatch")
        self.assertEqual(err.exception.details, {"path": "/state/score", "before": 7, "after": 9, "keptPrevious": True})
        self.assertIs(active, self.s.native)
        self.assertEqual(stamp, self.s.stamp)
        self.assertIsNone(self.s.bundle)
        for host in (active, candidate):
            host.player.session.assert_called_once_with("hold")
            host.player.close.assert_not_called()

    def test_native_snapshot_checks_generated_files_and_rejects_links(self):
        self.native()
        pending, host = self.staged(b"return {}")
        font = pending.binary / "data/engine/font.png"
        original = font.read_bytes()
        font.write_bytes(b"x" * len(original))
        with self.assertRaises(Problem) as caught:
            host.prepare(pending)
        self.assertEqual(caught.exception.code, "rebuild_required")
        font.write_bytes(original)
        host.prepare(pending)
        self.edit("assets/灯.ibl")
        before = self.source.read_bytes()
        linked = pending.binary / "data" / self.s.doc.scene
        linked.unlink()
        linked.hardlink_to(self.source)
        with self.assertRaises(Problem) as caught:
            host.stage(pending, pending.doc.preview())
        self.assertEqual(caught.exception.code, "rebuild_required")
        self.assertEqual(self.source.read_bytes(), before)
        host.close()
        with self.assertRaises(Problem) as caught:
            host.prepare(pending)
        self.assertEqual(caught.exception.code, "rebuild_required")
        self.assertEqual(caught.exception.details["file"], str(linked))

    def accepted(self, change):
        pending, host = self.staged(change)
        host.prepare(pending)
        host.stage(pending, pending.doc.preview())
        player = host.player = Mock()
        player.running.return_value = True
        player.close.side_effect = lambda: setattr(player.running, "return_value", False)
        self.s.native.accept_candidate(pending.key)
        return host

    def test_only_retired_data_can_seed_a_later_candidate(self):
        self.native()
        for i in range(128):
            (self.root / f"assets/chunk-{i}").write_bytes(b"same")
        self.edit("assets/灯.ibl")
        first = self.accepted(b"return {} -- 1")
        self.assertFalse(first.spare)
        (first.binary.parent / "mailbox").write_bytes(b"local")
        second = self.accepted(b"return {} -- 2")
        self.assertTrue(second.spare)
        prior = second.spare_path()
        self.assertFalse(first.binary.exists())
        self.assertEqual({p.name for p in prior.iterdir()}, {"game.json", "assets", "scenes", "engine"})
        (prior / "assets/chunk-1").write_bytes(b"edit")
        with patch("shutil.copyfile", wraps=shutil.copyfile) as copied:
            third = self.accepted(b"return {} -- 3")
        written = {call.args[1].name for call in copied.call_args_list}
        self.assertIn("chunk-1", written)
        self.assertNotIn("chunk-2", written)
        self.assertIn(self.source.name, written)  # reset the old draft before preview
        self.assertEqual((third.data / "assets/chunk-1").read_bytes(), b"same")
        self.assertFalse(prior.exists())
        self.assertTrue(third.spare)
        self.assertNotEqual((third.data / self.s.doc.scene).read_bytes(), self.source.read_bytes())

        # A redirect inserted after retirement invalidates the spare. Stage
        # must start in an empty workspace and leave the other file intact.
        changed = third.spare_path() / "assets/chunk-3"
        external = self.root.parent / "untouched"
        external.write_bytes(b"keep")
        changed.unlink()
        changed.hardlink_to(external)
        with patch("apps.studio.resources.stage", wraps=stage) as builds:
            fourth = self.accepted(b"return {} -- 4")
        self.assertEqual(builds.call_count, 2)
        self.assertEqual((fourth.data / "assets/chunk-3").read_bytes(), b"same")
        self.assertEqual(external.read_bytes(), b"keep")
        spare = fourth.spare_path()
        self.s.release_resources()
        self.assertFalse(spare.exists())

    def test_tiny_or_over_budget_archives_are_not_retained(self):
        data = self.root.parent / "archive"
        data.mkdir()
        (data / "tiny").write_bytes(b"a")
        self.assertFalse(retainable(data))
        for i in range(128):
            (data / str(i)).write_bytes(b"x")
        self.assertTrue(retainable(data))
        with patch("apps.studio.native.MAX_SPARE_ENTRIES", 128):
            self.assertFalse(retainable(data))
        with patch("apps.studio.native.MAX_SPARE_BYTES", 128):
            self.assertFalse(retainable(data))

    def test_only_live_browser_can_accept(self):
        with self.assertRaises(Problem) as caught:
            self.s.request(
                {
                    "v": 1,
                    "session": self.s.id,
                    "copy": self.project.copy_id,
                    "op": "resources.accept",
                    "base": self.s.revision,
                    "args": {"key": "invalid"},
                }
            )
        self.assertEqual(caught.exception.code, "unknown_operation")
