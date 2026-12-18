"""Synthetic snapshots only. Budget comparisons do not open or control a process."""
from __future__ import annotations

from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from apps.cli import app, hub
from toolchain.sessions import live_status, sessions, windows_process
from toolchain.projects.project import Problem


MIB = 1024 * 1024


def sample(pid, memory, *, state="running", created="100"):
    return dict(project="dawn", title="天亮了", copy="f" * 12, state=state, pid=pid, created=created,
                workingSetBytes=memory, peakWorkingSetBytes=8 * MIB, cpuMs=250,
                session="private", id="private", key="private", url="private", recording="private")


class BudgetTests(unittest.TestCase):
    def setUp(self):
        self.players, self.hosts = [], []
        self.native = self.start_patch(live_status, "snapshot", return_value={"live": self.players})
        self.web = self.start_patch(sessions, "snapshot", return_value={"sessions": self.hosts})
        self.start_patch(windows_process, "query", side_effect=AssertionError("Unexpected second process probe"))

    def start_patch(self, module, name, **options):
        change = patch.object(module, name, **options)
        self.addCleanup(change.stop)
        return change.start()

    def cli(self, *args, code=0):
        output = StringIO()
        with redirect_stdout(output), redirect_stderr(StringIO()):
            result = app.main(["hub", "budget", *args, "--json"])
        self.assertEqual(result, code)
        self.assertEqual(len(output.getvalue().splitlines()), 1)
        self.assertNotIn("private", output.getvalue())
        return json.loads(output.getvalue())

    def test_limit_is_per_call_and_only_compares_current_bytes(self):
        self.players.append(sample(101, 2 * MIB))
        self.hosts.append({**sample(102, MIB, state="grace"), "owner": "qa"})
        result = self.cli("--memory-mib", "3")
        self.assertEqual(result["status"], "within")
        self.assertEqual(result["budgetBytes"], result["workingSetBytes"])
        self.assertEqual((result["running"], result["measured"], result["unknown"]), (2, 2, 0))
        by_kind = {item["kind"]: item for item in result["processes"]}
        self.assertEqual(set(by_kind["windows"]), {"project", "title", "copy", "pid", "created", "state",
                                                  "workingSetBytes", "peakWorkingSetBytes", "cpuMs", "kind"})
        self.assertEqual(by_kind["windows"]["peakWorkingSetBytes"], 8 * MIB)
        self.assertEqual(by_kind["web"]["owner"], "qa")
        self.assertEqual(by_kind["web"]["cpuMs"], 250)
        self.assertEqual(self.cli("--memory-mib", "2")["status"], "over")
        unlimited = self.cli()
        self.assertEqual(unlimited["status"], "unlimited")
        self.assertIsNone(unlimited["budgetBytes"])

    def test_pass_same_filter_to_both_snapshot_readers(self):
        for value in ("dawn", "f" * 12, "同名工程/副本 甲"):
            with self.subTest(value=value):
                self.cli("--project", value)
                for reader in (self.native, self.web):
                    reader.assert_called_once_with(project=value)
                    reader.reset_mock()

    def test_deduplicate_by_pid_and_creation_not_pid_alone(self):
        self.players.append(sample(100, None))
        self.hosts.extend([sample(100, MIB), sample(100, MIB),
                           sample(100, 2 * MIB, created="200", state="waiting")])
        result = hub.budget(memory_mib=3)
        self.assertEqual((result["running"], result["measured"], result["workingSetBytes"]), (2, 2, 3 * MIB))
        self.assertEqual(result["status"], "within")

    def test_incomplete_is_distinct_from_zero_and_over_has_priority(self):
        self.players.append(sample(101, MIB + 1))
        self.hosts.append({"state": "grace", "pid": 202, "created": "200"})
        result = hub.budget(memory_mib=2)
        self.assertEqual((result["running"], result["measured"], result["unknown"]), (2, 1, 0))
        self.assertEqual(result["status"], "incomplete")
        unseen = next(row for row in result["processes"] if row["kind"] == "web")
        self.assertIsNone(unseen["workingSetBytes"])
        self.assertIsNone(unseen["peakWorkingSetBytes"])
        self.assertIsNone(unseen["cpuMs"])
        self.assertEqual(hub.budget(memory_mib=1)["status"], "over")
        self.hosts[0]["workingSetBytes"] = 0
        self.assertEqual(hub.budget(memory_mib=2)["status"], "within")

    def test_unconfirmed_records_never_contribute_counters(self):
        self.players.extend(sample(10, 8 * MIB, state=s) for s in ("exited", "stale"))
        self.hosts.append({"state": "unknown", "reason": "foreign_install"})
        self.assertEqual(hub.budget(memory_mib=1)["status"], "within")
        self.players.extend(sample(10, 8 * MIB, state=s) for s in ("legacy", "modified", "unknown"))
        self.hosts.extend([sample(20, 8 * MIB, state="stopping"), {"state": "running", "pid": 30}])
        result = hub.budget(memory_mib=1)
        self.assertEqual((result["running"], result["unknown"], result["workingSetBytes"]), (0, 5, 0))
        self.assertEqual(result["status"], "incomplete")
        self.assertEqual(result["processes"], [])
        self.players.append({"state": "stale", "reason": "missing_binary"})
        self.assertEqual(hub.budget(memory_mib=1)["unknown"], 6)
        self.hosts.append(sample(22, 3 * MIB))
        self.assertEqual(hub.budget(memory_mib=1)["status"], "over")

    def test_inaccessible_registry_preserves_other_samples_and_scope_rules(self):
        self.native.side_effect = PermissionError("private")
        self.hosts.append(sample(100, MIB))
        result = self.cli("--memory-mib", "2")
        self.assertEqual((result["running"], result["unknown"], result["status"]), (1, 1, "incomplete"))
        self.assertEqual(self.cli()["status"], "unlimited")
        self.native.side_effect = Problem("excluded", "excluded")
        self.assertEqual(self.cli("--project", "blocked", code=1)["error"]["code"], "excluded")

    def test_invalid_budget_rejected_before_any_query(self):
        for invalid in ("0", "-2", "1.5", "abc"):
            self.assertEqual(self.cli("--memory-mib", invalid, code=2)["error"]["code"], "usage")
        self.web.assert_not_called()
        self.native.assert_not_called()


class RegistryAccessTests(unittest.TestCase):
    def test_denied_web_registry_is_not_reported_as_zero_usage_within_budget(self):
        with (patch.object(live_status, "snapshot", return_value={"live": []}),
              patch.object(sessions.workspace, "policy"),
              patch.object(sessions, "_registry", return_value=Path("registry")),
              patch("os.scandir", side_effect=PermissionError("denied"))):
            report = hub.budget(memory_mib=32)
        self.assertEqual((report["status"], report["unknown"]), ("incomplete", 1))
