"""Small standalone fixtures for the Hub Web preview contract."""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import http.client
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from tests.support.workspace import block_reads, isolated_home, path_settings
from toolchain.sessions import sessions
from toolchain.build.package import inventory
from toolchain.projects.project import ROOT, read_object, scratch_dir, write_json
from toolchain.sessions.web_preview import FIRST_PAGE, RECONNECT, PageLease


class LeaseTests(unittest.TestCase):
    def test_timers_follow_the_last_connected_tab(self):
        with patch("toolchain.sessions.web_preview.time.monotonic", return_value=0) as clock:
            lease = PageLease(first=30, grace=6)
            self.assertEqual(lease.snapshot()["remainingSeconds"], 30)
            with lease.connection():
                clock.return_value = 100
                with lease.connection():
                    self.assertEqual(lease.snapshot()["tabs"], 2)
                self.assertEqual(lease.snapshot()["state"], "running")
            self.assertEqual(lease.snapshot()["remainingSeconds"], 6)
            clock.return_value = 105
            with lease.connection():
                self.assertIsNone(lease.snapshot()["remainingSeconds"])
            clock.return_value = 110
            self.assertEqual(lease.snapshot()["remainingSeconds"], 1)
            clock.return_value = 112
            self.assertEqual(lease.wait(), "last_page")

    def test_missing_page_test_deadline_and_transfer(self):
        with patch("toolchain.sessions.web_preview.time.monotonic", return_value=10) as clock:
            absent, timed, kept = PageLease(), PageLease("test", seconds=9), PageLease("persistent")
            other = PageLease("test", first=1, grace=1, seconds=2)
            other.handoff()
            self.assertEqual((other.first, other.grace, other.mode), (FIRST_PAGE, RECONNECT, "play"))
            with timed.connection(), other.connection():
                clock.return_value = 100
                self.assertEqual(absent.wait(), "no_page")
                self.assertEqual(timed.wait(), "timeout")
                self.assertEqual(kept.snapshot()["state"], "running")
                self.assertIsNone(other.snapshot()["remainingSeconds"])


class SessionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="play-session-", dir=scratch_dir())
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        isolated_home(self.home)
        self.entry = ROOT / "ifscape.py"
        self.config = self.home / "workspace.json"
        self.project = self.home / "工程 甲"
        self.site = self.project / "play" / "sample-web"
        self.metadata = self.site.with_name(self.site.name + ".manifest.json")
        self.site.mkdir(parents=True)
        write_json(self.project / "game.json", {"id": "sample", "title": "春天"})
        for name in ("index.html", "game.js", "game.wasm", "game.data"):
            (self.site / name).write_bytes(name.encode())
        write_json(self.metadata, {"project": "sample", "platform": "web", "profile": "release",
                                   "files": inventory(self.site), "version": "0.4.0"})
        self.scope()
        env = patch.dict(os.environ, {"IFSCAPE_HOME": str(self.home), "IFSCAPE_HUB_CONFIG": str(self.config)})
        env.start()
        self.addCleanup(env.stop)
        self.owned = {}
        self.addCleanup(self.stop_own)

    def scope(self, *exclude):
        write_json(self.config, {"root": str(self.home), "exclude": list(map(str, exclude))})

    def cli(self, *args, failure=None):
        result = subprocess.run([sys.executable, "-B", "-S", str(self.entry), "session", *args, "--json"],
                                capture_output=True, timeout=12, cwd=self.home)
        self.assertEqual(len(result.stdout.splitlines()), 1, result.stderr)
        data = json.loads(result.stdout)
        self.assertEqual(result.returncode == 0, failure is None, data)
        if failure:
            self.assertEqual(data["error"]["code"], failure)
        elif "session" in data and data["session"]["state"] != "exited":
            self.owned[data["session"]["id"]] = data["session"]
        return data

    def start(self, *args, owner="qa", port=0, project=None, failure=None):
        return self.cli("start", project or self.project, "--owner", owner, "--no-open",
                        "--port", str(port), *args, failure=failure)

    def stop_own(self):
        for row in self.owned.values():
            self.cli("stop", row["id"], "--owner", row["owner"], "--revision", str(row["revision"]))

    def test_transfer_revision_and_port_reuse(self):
        args = ("--mode", "test", "--serve-seconds", "30", "--first-page-seconds", "8", "--grace-seconds", "1")
        first = self.start(*args)["session"]
        sid = first["id"]
        self.assertEqual(first["state"], "waiting")
        self.assertTrue(self.start(*args)["reused"])
        self.assertNotIn("key", self.cli("list", "--id", sid)["sessions"][0])
        self.start(owner="other", port=first["port"], failure="port_unavailable")
        change = ("transfer", sid, "--owner", "qa", "--revision", "1", "--to", "hub")
        handoff = self.cli(*change)["session"]
        self.assertEqual((handoff["owner"], handoff["revision"], handoff["mode"]), ("hub", 2, "play"))
        self.assertTrue(self.cli(*change)["reused"])
        old = ("stop", sid, "--owner", "qa", "--revision", "1")
        self.cli(*old, failure="ownership_changed")
        self.cli("transfer", sid, "--owner", "hub", "--revision", "2", "--to", "qa")
        self.cli(*old, failure="ownership_changed")
        stop = ("stop", sid, "--owner", "qa", "--revision", "3")
        self.assertEqual(self.cli(*stop)["session"]["state"], "exited")
        second = self.start("--mode", "persistent", port=first["port"])["session"]
        self.assertNotEqual(second["id"], sid)
        self.assertTrue(self.cli(*stop)["reused"])
        active = self.cli("list", "--active", "--project", str(self.project))["sessions"]
        self.assertEqual([row["id"] for row in active], [second["id"]])

    @unittest.skipUnless(os.name == "nt", "Windows file sharing")
    def test_reader_waits_for_the_published_session_record(self):
        opened = self.start()["session"]
        sid = opened["id"]
        file = self.home / ".ifscape-sessions/web" / (sid + ".json")
        with block_reads(file) as unlock, patch("time.sleep", side_effect=lambda _: unlock()):
            (row,) = sessions.snapshot(instance=sid)["sessions"]
        self.assertEqual((row["id"], row["owner"], row["revision"]), (sid, opened["owner"], 1))
        self.assertNotIn("key", row)

    def test_failed_identity_check_does_not_stop_server(self):
        opened = self.start()["session"]
        sid = opened["id"]
        file = self.home / ".ifscape-sessions" / "web" / (sid + ".json")
        record = read_object(file)
        if os.name == "nt":
            measured = self.cli("list", "--id", sid)
            public = measured["sessions"][0]
            self.assertEqual((measured["running"], measured["measured"]), (1, 1))
            self.assertEqual(measured["workingSetBytes"], public["workingSetBytes"])
            self.assertGreater(public["workingSetBytes"], 0)
            self.assertGreaterEqual(public["peakWorkingSetBytes"], public["workingSetBytes"])
            self.assertGreaterEqual(public["cpuMs"], 0)
        try:
            for change, expected in (({"created": "different"}, "stale"), ({"key": "0" * 64}, "unknown")):
                write_json(file, {**record, "workingSetBytes": 100, **change})
                missing = self.cli("list", "--id", sid)
                row = missing["sessions"][0]
                self.assertEqual((missing["running"], missing["measured"], missing["workingSetBytes"]), (0, 0, 0))
                self.assertEqual(row["state"], expected)
                self.assertNotIn("workingSetBytes", row)
                self.cli("stop", sid, "--owner", "qa", "--revision", "1", failure="unconfirmed")
            self.scope(self.project)
            self.assertEqual(self.cli("list")["sessions"], [])
            self.cli("stop", sid, "--owner", "qa", "--revision", "1", failure="no_session")
            self.start(failure="excluded")
        finally:
            self.scope()
            write_json(file, record)
        self.assertEqual(self.cli("list", "--id", sid)["sessions"][0]["state"], "waiting")

    def test_copied_installation_cannot_resume_or_control_original(self):
        original = self.start()["session"]
        sid = original["id"]
        clone = self.home / "另一套安装"
        isolated_home(clone)
        source = self.home / ".ifscape-sessions" / "web" / (sid + ".json")
        copied = clone / source.relative_to(self.home)
        copied.parent.mkdir(parents=True)
        shutil.copyfile(source, copied)
        with patch.dict(os.environ, {"IFSCAPE_HOME": str(clone)}):
            notice, = self.cli("list")["sessions"]
            self.assertEqual(set(notice), {"id", "state", "reason", "title"})
            self.assertEqual((notice["state"], notice["reason"]), ("unknown", "foreign_install"))
            self.assertFalse(self.cli("list", "--active")["sessions"])
            self.assertFalse(self.cli("list", "--project", "sample")["sessions"])
            self.cli("stop", sid, "--owner", "qa", "--revision", "1", failure="foreign_install")
            self.cli("transfer", sid, "--owner", "qa", "--revision", "1", "--to", "hub", failure="foreign_install")
            self.start(port=original["port"], failure="port_unavailable")
            other = self.start()["session"]
            self.assertNotEqual(other["id"], sid)
            self.cli("stop", other["id"], "--owner", "qa", "--revision", "1")
            self.owned.pop(other["id"])
        self.assertEqual(copied.read_bytes(), source.read_bytes())
        self.assertEqual(self.cli("list", "--active")["sessions"][0]["id"], sid)

    def test_browser_cannot_control_or_read_private_files(self):
        (self.site / "userdata").mkdir()
        (self.site / "userdata" / "save.json").write_bytes(b"private")
        opened = self.start()["session"]
        file = self.home / ".ifscape-sessions" / "web" / (opened["id"] + ".json")
        credential = read_object(file)["key"].encode()
        self.assertNotIn(credential, json.dumps(opened).encode())
        with closing(http.client.HTTPConnection("127.0.0.1", opened["port"], timeout=4)) as client:
            for method, url, status, headers in (
                    ("GET", "/", 200, {}),
                    ("GET", "/game.wasm", 200, {}),
                    ("GET", "/userdata/save.json", 404, {}),
                    ("GET", "/../game.json", 404, {}),
                    ("GET", "/", 403, {"Host": "unrelated.example"}),
                    ("POST", "/_ifscape/control", 404, {"Origin": opened["url"][:-1]}),
                    ("POST", "/_ifscape/control", 403, {})):
                client.request(method, url, headers=headers)
                result = client.getresponse()
                self.assertEqual(result.status, status)
                body = result.read()
                self.assertNotIn(credential, body)
                self.assertNotIn(b"private", body)
                if method == "GET" and url == "/" and status == 200:
                    self.assertIn(b"WebSocket", body)
                if url == "/game.wasm":
                    self.assertEqual(result.getheader("Content-Type"), "application/wasm")
        self.assertEqual((self.site / "index.html").read_bytes(), b"index.html")

    def test_changed_file_and_private_manifest(self):
        path = self.site / "game.js"
        original = path.read_bytes()
        path.write_bytes(b"changed")
        self.start(failure="site_changed")
        path.write_bytes(original)
        info = read_object(self.metadata)
        info["files"]["../secret.txt"] = {"bytes": 0}
        write_json(self.metadata, info)
        self.start(failure="private_site")
        self.assertFalse(self.cli("list")["sessions"])

    def test_repeat_start_rechecks_content_without_changing_a_live_player(self):
        original = self.start()["session"]
        path = self.site / "game.js"
        path.write_bytes(b"changed")
        self.start(failure="site_changed")
        with closing(http.client.HTTPConnection("127.0.0.1", original["port"], timeout=4)) as client:
            client.request("GET", "/game.js")
            self.assertEqual(client.getresponse().read(), b"game.js")
        self.assertEqual(path.read_bytes(), b"changed")
        path.write_bytes(b"game.js")
        self.assertEqual(self.start()["session"]["id"], original["id"])

    def test_custom_protected_and_excluded_subtrees_stay_private(self):
        private = self.site / "local-settings"
        blocked = self.site / "ignored"
        for folder in (private, blocked):
            folder.mkdir()
            (folder / "index.html").write_bytes(b"private")
        self.scope(blocked)
        write_json(self.home / ".ifscape.local.json", path_settings(self.home, 1, saves=private))
        self.start(project=private, failure="protected_path")
        command = [sys.executable, "-B", "-S", self.entry, "serve", self.site, "--port", "0",
                   "--no-open", "--serve-seconds", "1", "--json"]
        with subprocess.Popen(command, cwd=self.home, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as process:
            result = json.loads(process.stdout.readline())
            self.assertTrue(result["ok"], result)
            self.assertEqual(result["lifetime"], "timed")
            for path in ("/local-settings/index.html", "/ignored/", "/ignored/index.html"):
                with closing(http.client.HTTPConnection(result["url"].split("/")[2], timeout=2)) as client:
                    client.request("GET", path)
                    response = client.getresponse()
                    self.assertEqual(response.status, 403)
                    self.assertNotIn(b"private", response.read())
            self.assertEqual(process.wait(timeout=8), 0)

    def test_duplicate_id_stays_separate(self):
        second = self.home / "工程 乙"
        shutil.copytree(self.project, second)
        a = self.start()["session"]
        b = self.start(project=second)["session"]
        self.assertNotEqual(a["copy"], b["copy"])
        self.assertNotEqual(a["port"], b["port"])
        rows = self.cli("list", "--project", "sample")["sessions"]
        self.assertEqual(len(rows), 2)
        self.assertEqual(self.cli("list", "--project", b["copy"])["sessions"][0]["id"], b["id"])

    def test_concurrent_launches_merge_only_identical_requests(self):
        second = self.home / "工程 乙"
        shutil.copytree(self.project, second)
        # Hub and a CLI may both launch the same selection while an unrelated
        # project starts. Only identical requests should share a listener.
        with ThreadPoolExecutor(max_workers=3) as pool:
            calls = [pool.submit(self.start, project=p) for p in (self.project, self.project, second)]
        a, b, c = (call.result() for call in calls)
        self.assertEqual(a["session"]["id"], b["session"]["id"])
        self.assertNotEqual(a["reused"], b["reused"])
        self.assertNotEqual(a["session"]["id"], c["session"]["id"])
        self.assertEqual(len(self.cli("list", "--active")["sessions"]), 2)

    def test_choose_a_specific_export_when_versions_are_ambiguous(self):
        other = self.site.parent / "another" / self.site.name
        shutil.copytree(self.site, other)
        shutil.copyfile(self.metadata, other.parent / self.metadata.name)
        result = self.start(failure="ambiguous_site")
        self.assertEqual(set(map(Path, result["error"]["sites"])), {self.site, other})
        picked = self.start("--site", other)["session"]
        self.assertEqual(Path(picked["site"]), other)

    def test_source_without_studio_and_test_port_isolation(self):
        # Even a CLI-only installation can host a trusted retail Web export.
        base = self.home / "source"
        for part in ("apps/cli", "toolchain"):
            shutil.copytree(ROOT / part, base / part)
        for file in [self.entry, ROOT / "CMakeLists.txt", ROOT / "apps/__init__.py"]:
            shutil.copyfile(file, base / file.relative_to(ROOT))
        self.entry = base / "ifscape.py"
        with socket.socket() as user:
            user.bind(("127.0.0.1", 0))
            port = user.getsockname()[1]
            user.listen()
            write_json(self.config, {"root": str(self.home), "exclude": [], "ports": {str(self.project): port}})
            self.cli("start", self.project, "--owner", "hub", failure="port_unavailable")
            row = self.cli("start", self.project, "--owner", "test", "--mode", "test")["session"]
            self.assertNotEqual(row["port"], port)
            self.assertEqual(row["requestedPort"], 0)

    def test_interrupted_launcher_does_not_orphan_persistent_host(self):
        spec = sessions._selection(argparse.Namespace(project=self.project, site=None, port=0))
        spec.update(id="c" * 32, owner="interrupted", mode="persistent",
                    firstPageSeconds=45, graceSeconds=6, testSeconds=None)
        # Closing the launch pipe without sending the acknowledgement simulates
        # interruption between binding the socket and returning to the caller.
        result = subprocess.run([sys.executable, "-B", "-S", "-m", "toolchain.sessions.sessions"], cwd=ROOT,
                                input=json.dumps(spec).encode() + b"\n", capture_output=True, timeout=8)
        row = json.loads(result.stdout)["session"]
        self.assertEqual(self.cli("list", "--id", row["id"])["sessions"][0]["reason"], "cancelled")
        with socket.socket() as check:
            check.bind(("127.0.0.1", row["port"]))

    def test_open_startup_pipe_cannot_delay_expiry_or_handoff_an_unconfirmed_host(self):
        spec = sessions._selection(argparse.Namespace(project=self.project, site=None, port=0))
        spec.update(id="b" * 32, owner="pending", mode="test",
                    firstPageSeconds=30, graceSeconds=1, testSeconds=2)
        # A stalled launcher keeps its pipe open. Do not grant a transfer that
        # would immediately be lost when the launch is cancelled.
        with subprocess.Popen([sys.executable, "-B", "-S", "-m", "toolchain.sessions.sessions"], cwd=ROOT,
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as worker:
            worker.stdin.write(json.dumps(spec).encode() + b"\n")
            worker.stdin.flush()
            row = json.loads(worker.stdout.readline())["session"]
            self.cli("transfer", row["id"], "--owner", "pending", "--revision", "1", "--to", "hub",
                     failure="starting")
            self.assertEqual(worker.wait(timeout=5), 0)
        ended, = self.cli("list", "--id", row["id"])["sessions"]
        self.assertEqual((ended["state"], ended["reason"], ended["owner"]), ("exited", "cancelled", "pending"))
        with socket.socket() as check:
            check.bind(("127.0.0.1", row["port"]))
