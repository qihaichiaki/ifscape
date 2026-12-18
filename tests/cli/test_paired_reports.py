"""Check paired reports without building a player or trusting archived absolute paths."""
from pathlib import Path
import tempfile
import unittest

from toolchain.projects.project import VERSION, read_object, scratch_dir, write_json
from tests.support.paired_reports import paired
from tests.integration.project_parity import compare


def fixture(root, platform):
    path = root / platform / "result.json"
    case = path.parent / "result-cases/last.json"
    stats = dict(sessionActive=False, decodedBytes=0, liveFiles=0, liveBytes=0, gpuObjects=0)
    state = dict(scene="a", entities={}, state={"hero": {"jumps": 1}}, frame=5,
                 version=VERSION, performance={"backend": platform})
    shared = dict(command="test", project="demo", platform=platform, ok=True)
    summary = dict(ok=True, frame=5, errors=[], released=stats, assertionCount=1,
                   report=r"X:\moved\last.json", script=r"X:\games\tests\last.json")
    write_json(case, dict(**shared, version=VERSION, script=summary["script"], errors=[],
                          assertions=[dict(ok=True, actual=1)], released=stats, final=state,
                          snapshots=[dict(name="jump", frame=4, state={**state, "frame": 4})]))
    write_json(path, dict(**shared, passed=1, failed=0, cases=[summary]))
    return path, case


class PairedReportsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="paired-", dir=scratch_dir())
        self.addCleanup(tmp.cleanup)
        self.win, self.first = fixture(Path(tmp.name), "windows")
        self.web, self.second = fixture(Path(tmp.name), "web")

    def test_relocated_pair_and_legacy_version_guard(self):
        result = paired(self.win, self.web)
        self.assertEqual((result["pairs"], result["checkpoints"], result["assertions"]), (1, 2, 1))
        with self.assertRaisesRegex(AssertionError, "Wrong version pair"):
            compare(read_object(self.first), read_object(self.second))

    def test_same_finish_different_intermediate_result(self):
        case = read_object(self.second)
        case["snapshots"][0]["state"]["state"]["hero"]["jumps"] = 0
        write_json(self.second, case)
        with self.assertRaisesRegex(AssertionError, "/0/state/state/hero/jumps"):
            paired(self.win, self.web)

    def test_cross_platform_tolerance_is_opt_in_and_does_not_mask_assertions(self):
        case = read_object(self.second)
        case["snapshots"][0]["state"]["state"]["hero"]["jumps"] += 0.00003
        write_json(self.second, case)
        with self.assertRaisesRegex(AssertionError, "jumps"):
            paired(self.win, self.web)
        result = paired(self.win, self.web, tolerance=0.0001)
        self.assertAlmostEqual(result["maxAbsoluteDelta"], 0.00003)
        self.assertEqual(result["cases"]["last.json"]["maxPath"], "/0/state/state/hero/jumps")
        case["assertions"][0]["actual"] += 0.00001
        write_json(self.second, case)
        with self.assertRaisesRegex(AssertionError, "Assertion results"):
            paired(self.win, self.web, tolerance=0.0001)
        for invalid in (-1, float("nan"), float("inf")):
            with self.assertRaisesRegex(AssertionError, "tolerance"):
                paired(self.win, self.web, tolerance=invalid)

    def test_bool_not_numeric_and_no_hidden_failures(self):
        case = read_object(self.second)
        case["assertions"][0]["actual"] = True
        write_json(self.second, case)
        with self.assertRaisesRegex(AssertionError, "types"):
            paired(self.win, self.web)
        case["assertions"][0]["ok"] = False
        write_json(self.second, case)
        with self.assertRaisesRegex(AssertionError, "Failed assertion"):
            paired(self.win, self.web)

    def test_duplicate_wrong_platform_leak_and_stale_case(self):
        with self.assertRaisesRegex(AssertionError, "web"):
            paired(self.win, self.win)
        suite = read_object(self.web)
        suite["cases"] *= 2
        suite["passed"] = 2
        write_json(self.web, suite)
        with self.assertRaisesRegex(AssertionError, "duplicate"):
            paired(self.win, self.web)
        suite["cases"].pop()
        suite["passed"] = 1
        case = read_object(self.second)
        case["released"]["liveBytes"] = 13
        suite["cases"][0]["released"]["liveBytes"] = 13
        write_json(self.web, suite)
        write_json(self.second, case)
        with self.assertRaisesRegex(AssertionError, "Resources still alive"):
            paired(self.win, self.web)
        write_json(self.second.with_name("stale.json"), case)
        with self.assertRaisesRegex(AssertionError, "Extra reports"):
            paired(self.win, self.web)
