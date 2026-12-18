"""Unattended diagnostics never send requests or adopt an unrelated process."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from toolchain.sessions import live, live_status, windows_process
from toolchain.projects.project import Problem, Project, VERSION, read_object, scratch_dir, write_json


_CREATED = "134418587697327980"
_TOKEN = "e" * 32
_USAGE = {"created": _CREATED, "workingSetBytes": 4096, "peakWorkingSetBytes": 8192, "cpuMs": 234}
_RELEASED = {"sessionActive": False, "liveBytes": 0, "liveFiles": 0, "decodedBytes": 0,
             "gpuObjects": 0, "luaBytes": 0, "luaVMs": 0}


@unittest.skipUnless(os.name == "nt", "Windows process counters")
class ProcessTests(unittest.TestCase):
    def test_only_a_matching_creation_time_and_image_can_report_usage(self):
        pid = os.getpid()
        status, info = windows_process.query(pid, executable=sys.executable)
        self.assertEqual(status, "running")
        self.assertEqual(set(info), {"created"})
        created = info["created"]
        self.assertEqual(windows_process.query(pid, created="0", executable=sys.executable), ("pid_reused", {}))
        self.assertEqual(windows_process.query(pid, created=created, executable="unrelated.exe"), ("image_changed", {}))
        status, usage = windows_process.query(pid, created=created, executable=sys.executable)
        self.assertEqual(status, "running")
        self.assertGreaterEqual(usage["cpuMs"], 0)
        self.assertGreaterEqual(usage["peakWorkingSetBytes"], usage["workingSetBytes"])
        self.assertGreater(usage["workingSetBytes"], 0)


class LiveDiagnosticsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="live-status-", dir=scratch_dir())
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.config = self.home / "workspace.json"
        self.library = self.home / "项目"
        self.scope()
        env = patch.dict(os.environ, {"IFSCAPE_HOME": str(self.home), "IFSCAPE_HUB_CONFIG": str(self.config)})
        env.start()
        self.addCleanup(env.stop)
        proc = patch.object(windows_process, "query", return_value=("running", _USAGE))
        self.query = proc.start()
        self.addCleanup(proc.stop)
        self.game, self.build = self.fixture("清晨")
        self.current = self.build / "live/current.json"
        self.folder = self.build / "live" / _TOKEN
        self.record = read_object(self.current)

    def scope(self, *exclude):
        write_json(self.config, {"root": str(self.library), "exclude": list(map(str, exclude))})

    def fixture(self, title, *, directory=None, dev=False, pid=9421):
        game = Project(self.library / title, {"id": "dawn", "title": title})
        write_json(game.path / "game.json", game.game)
        directory = directory or game.build_dir("windows", None, dev)
        write_json(directory / ".ifscape-source.json", {"id": game.id, "project": str(game.path),
                                                      "platform": "windows", "dev": dev})
        write_json(directory / ".ifscape-engine.json", {"home": str(self.home)})
        exe = directory / "bin/dawn.exe"
        exe.parent.mkdir(parents=True)
        exe.write_bytes(b"mock")
        write_json(directory / ".ifscape-identity.json", {"profile": "dev" if dev else "test",
                       "program": {exe.name: hashlib.sha256(exe.read_bytes()).hexdigest()}})
        control = {"session": _TOKEN, "pid": pid, "recording": str(self.home / "private-input.json")}
        registration = live_status.registration(game, directory, dev, control)
        write_json(directory / "live/current.json", registration)
        write_json(directory / "live" / _TOKEN / "ready.json", {"pid": pid, "version": VERSION})
        self.query.reset_mock()
        return game, directory

    def result(self, *states, **options):
        result = live_status.snapshot(**options)
        raw = json.dumps(result, ensure_ascii=False)
        for field in (_TOKEN, "private-input", '"diagnostic"', '"checksum"', '"recording"', '"session"'):
            self.assertNotIn(field, raw)
        self.assertCountEqual([r["state"] for r in result["live"]], states)
        self.assertEqual(result["running"], states.count("running"))
        for row in result["live"]:
            if row["state"] != "running":
                self.assertTrue({"pid", "created", "cpuMs", "workingSetBytes"}.isdisjoint(row))
        return result

    def test_copy_filters_two_builds_and_independent_measurement(self):
        other, _ = self.fixture("另一份", dev=True, pid=9422)
        both = self.result("running", "running", project="dawn")
        self.assertEqual((both["measured"], both["workingSetBytes"]), (2, 8192))
        self.assertEqual({r["dev"] for r in both["live"]}, {False, True})
        self.assertEqual(self.result("running", project=other.copy_id)["live"][0]["pid"], 9422)
        item = self.result("running", project=self.game.path / "game.json")["live"][0]
        self.assertEqual((item["path"], item["pid"]), (str(self.game.path), 9421))
        self.query.assert_called_with(9421, created=_CREATED, executable=self.build / "bin/dawn.exe")
        self.query.return_value = "running", {"created": _CREATED, "cpuMs": 5}
        without = self.result("running", project=self.game.copy_id)
        self.assertEqual((without["measured"], without["workingSetBytes"]), (0, 0))
        self.assertEqual(read_object(self.current), self.record)
        self.assertEqual([p.name for p in self.folder.iterdir()], ["ready.json"])

    def test_only_configured_build_root_or_one_explicit_build(self):
        special = self.home / "explicit"
        self.fixture("特殊", directory=special)
        self.result("running")
        write_json(self.home / ".ifscape.local.json", {"schema": "ifscape.paths/1", "revision": 1,
                   "paths": {"build": str(self.home / "new")}, "protected": []})
        self.result()
        self.assertFalse((self.home / "new").exists())
        self.assertEqual(self.result("running", build_dir=special)["live"][0]["title"], "特殊")
        self.result(project=self.game.copy_id, build_dir=special)
        with self.assertRaises(Problem):
            self.result(build_dir=self.home / "missing")

    def test_original_controller_finds_only_guarded_builds_during_project_edits(self):
        args = SimpleNamespace(start=False, directory=str(self.game.path), build_dir=None, dev=False)
        (self.game.path / "game.json").write_bytes(b"editing")
        with patch.object(live, "alive", return_value=True) as alive:
            self.assertEqual(live.current_project(args).id, self.game.id)
            alive.assert_called_once_with(9421)
            alive.reset_mock()
            self.scope(self.build.parent)
            with self.assertRaises(Problem) as error:
                live.current_project(args)
            self.assertEqual(error.exception.code, "invalid_json")
            args.build_dir = self.build
            with self.assertRaises(Problem) as error:
                live.current_project(args)
            self.assertEqual(error.exception.code, "excluded")
            alive.assert_not_called()

    def test_legacy_corrupt_changed_and_invalid_records_do_not_query_pids(self):
        self.current.write_bytes(b"invalid")
        self.result("unknown")
        for record, state in (({"pid": 9421, "session": _TOKEN}, "legacy"),
                              ({**self.record, "pid": 9422}, "modified"),
                              ({**self.record, "pid": True}, "modified"),
                              ({**self.record, "session": "../wrong"}, "modified"),
                              ({**self.record, "diagnostic": None}, "unknown")):
            write_json(self.current, record)
            self.result(state)
        write_json(self.current, self.record)
        write_json(self.folder / "ready.json", {"pid": 9999, "version": VERSION})
        self.result("modified")
        self.query.assert_not_called()

    def test_modified_game_executable_and_engine(self):
        (self.build / "bin/dawn.exe").write_bytes(b"same")
        self.assertEqual(self.result("modified")["live"][0]["reason"], "binary_changed")
        write_json(self.game.path / "game.json", {"id": "other"})
        self.assertEqual(self.result("modified")["live"][0]["reason"], "wrong_project")
        write_json(self.build / ".ifscape-engine.json", {"home": str(self.home / "other")})
        self.assertEqual(self.result("modified")["live"][0]["reason"], "wrong_engine")

    def test_stale_or_unconfirmed_never_carries_usage(self):
        for status, expected in [("gone", "stale"), ("pid_reused", "stale"),
                                 ("image_changed", "modified"), ("unknown", "unknown")]:
            self.query.return_value = status, {}
            self.result(expected)
        self.query.return_value = "gone", {}
        write_json(self.folder / "stopped.json", {"sessionActive": True})
        self.result("unknown")
        write_json(self.folder / "stopped.json", _RELEASED)
        self.result("exited")

    def test_changed_during_diagnosis(self):
        def replace(*args, **kwargs):
            write_json(self.current, {**self.record, "pid": 9422})
            return "running", _USAGE

        self.query.side_effect = replace
        self.result("unknown")

    def test_custom_data_exclusion_and_hardlinks(self):
        self.scope(self.game.path)
        self.result()
        with self.assertRaises(Problem) as error:
            self.result(project=self.game.path)
        self.assertEqual(error.exception.code, "excluded")
        self.scope(self.build.parent)
        self.result()
        with self.assertRaises(Problem) as error:
            self.result(build_dir=self.build)
        self.assertEqual(error.exception.code, "excluded")
        self.scope()
        write_json(self.home / ".ifscape.local.json", {"schema": "ifscape.paths/1", "revision": 1,
                   "paths": {"saves": str(self.folder)}, "protected": []})
        self.result()
        write_json(self.home / ".ifscape.local.json", {"schema": "ifscape.paths/1", "revision": 2,
                   "paths": {}, "protected": [str(self.game.path)]})
        self.result()
        write_json(self.home / ".ifscape.local.json", {"schema": "ifscape.paths/1", "revision": 3,
                   "paths": {}, "protected": []})
        os.link(self.current, self.home / "linked.json")
        self.result()
        self.query.assert_not_called()
