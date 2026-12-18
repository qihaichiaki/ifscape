"""Feedback protocol tests. No executable, account, browser or personal feedback is used."""
from __future__ import annotations

import argparse
import base64
import copy
import hashlib
import json
import os
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch
import zlib

from toolchain.inspection import feedback
from toolchain.projects.project import Problem, scratch_dir, write_json


def png(value):
    def chunk(name, payload):
        return (struct.pack(">I", len(payload)) + name + payload +
                struct.pack(">I", zlib.crc32(name + payload)))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 16, 9, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress((b"\0" + bytes([value])*48)*9)) + chunk(b"IEND", b""))


def embedded(value):
    return "data:image/png;base64," + base64.b64encode(png(value)).decode()


def example():
    versions = {"engine": "0.2.0", "engineSha256": "a"*64, "codeSha256": "b"*64,
                "scripts": {"assets/scripts/风.lua": "c"*64},
                "resources": {"game.json": "d"*64, "scenes/main.json": "e"*64}}
    stamp = hashlib.sha256(json.dumps(versions, ensure_ascii=False, sort_keys=True,
                                     separators=(",", ":")).encode()).hexdigest()
    anchor = {"generation": 2, "ticks": 7, "scene": "scenes/main.json", "seed": 17, "frame": 4,
              "viewport": [16, 9], "design": [16, 9], "fit": [0, 0, 16, 9],
              "camera2d": {"center": [8, 4.5]}, "camera3d": {"fov": 52}}
    entity = {"position": [6, 2, 0]}
    snapshot = {k: anchor[k] for k in ("scene", "seed", "frame", "camera2d", "camera3d")}
    snapshot.update(entities={"pilot": entity}, state={"entities": {"pilot": {"speed": 8}}},
                    config={"pace": 2}, warnings=[], errors=[], running=True, input={"keys": ["W"]})
    steps = [{"op": "key", "key": "RIGHT", "down": True}, {"op": "advance", "frames": 3},
             {"op": "reset"}, {"op": "mouse", "x": 3.2, "y": 8, "wheel": 0.5},
             {"op": "key", "key": "W", "down": True}, {"op": "advance", "frames": 4}]
    return {"schema": "ifscape.feedback/1", "id": "fb-" + "1"*24, "project": "cloud",
            "platform": "web", "createdUtc": "2025-01-01T00:00:00Z", "anchor": anchor,
            "versions": versions, "snapshot": snapshot, "note": "这里速度太快，能柔和些吗？",
            "screenshot": embedded(44), "selection": {"id": "pilot", "entity": copy.deepcopy(entity),
                "state": {"speed": 8}, "resources": ["assets/scripts/风.lua"], "bounds": [6, 2, 2, 3]},
            "marks": [{"kind": "rect", "from": [6, 2], "to": [8, 5]},
                      {"kind": "arrow", "from": [1, 1], "to": [8, 5]}],
            "recording": {"steps": steps, "recordedWith": "0.2.0", "seed": 17,
                          "scene": "scenes/main.json", "recordedTicks": 7},
            "recent": steps[-2:], "requiresHistory": False,
            "history": [{"generation": 1, "ticks": 0, "stamp": stamp},
                        {"generation": 2, "ticks": 3, "stamp": stamp}]}


class FeedbackTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="ifscape-feedback-test-", dir=scratch_dir())
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.store, self.file = self.root / "反馈", self.root / "浏览器下载 (2).json"
        self.project = self.root / "云项目"
        self.doc = example()
        self.feedback_id = self.doc["id"]
        self.file.write_bytes(json.dumps(self.doc, ensure_ascii=False, indent=3).encode() + b"\r\n")
        write_json(self.project / "game.json", {"id": "cloud", "width": 16, "height": 9})
        write_json(self.project / "scenes/main.json", {})
        self.versions = copy.deepcopy(self.doc["versions"])
        self.final = dict(copy.deepcopy(self.doc["snapshot"]), version="0.2.0", generation=2,
                          performance={"fps": 47}, audio={}, resources={}, logs=["player"], paused=False)
        self.parser = argparse.ArgumentParser()
        commands = self.parser.add_subparsers(dest="command", required=True)
        def command(name, description):
            p = commands.add_parser(name, help=description)
            p.add_argument("--json", action="store_true")
            return p
        feedback.register(command)
        for key in ("identify", "build", "verify_build", "execute"):
            mocked = patch.object(feedback, key)
            setattr(self, key, mocked.start())
            self.addCleanup(mocked.stop)
        self.identify.return_value = self.versions
        self.build.return_value = self.root / "bin"
        self.execute.side_effect = self.player

    def player(self, project, platform, binary, script, out, **kwargs):
        self.assertEqual(project.id, "cloud")
        self.assertEqual(script["seed"], 17)
        self.assertTrue(kwargs["render"])
        steps = script["steps"]
        if steps[-1]["op"] == "capture":
            self.assertEqual(steps[-1], {"op": "capture", "name": "proposal", "gameOnly": True})
            (out / "proposal.png").write_bytes(png(88))
            steps = steps[:-1]
        self.assertEqual(steps, self.doc["recording"]["steps"])
        return {"ok": True, "final": self.final, "sessionTicks": [0, 3]}

    def cli(self, *args):
        parsed = self.parser.parse_args(["feedback", *map(str, args), "--store", str(self.store), "--json"])
        return feedback.dispatch(parsed)

    def play(self, ref, *options):
        return self.cli("replay", ref, "--project", self.project, *options)

    def reject(self, code, call, *args):
        with self.assertRaises(Problem) as raised:
            call(*args)
        self.assertEqual(raised.exception.code, code, str(raised.exception))
        return raised.exception.details

    def test_script_object_selection_and_anchor(self):
        obj = {"layer":-4, "order":0, "bounds":[0,0,4,3]}
        self.doc["snapshot"]["regions"] = {"wind":obj}
        self.doc["snapshot"]["state"]["entities"]["wind"] = {"gust":2}
        selected = {"kind":"region","id":"wind","entity":None,"resources":[],"state":{"gust":2},**obj}
        self.doc["selection"] = selected
        feedback._validate(self.doc)
        feedback._origin(self.doc)
        for overrides in ({"state":None},{"layer":0},{"bounds":[1,0,4,3]},
                          {"entity":{"id":"wind"}},{"resources":["assets/sprite.png"]}):
            self.doc["selection"] = dict(selected, **overrides)
            self.reject("anchor_mismatch", feedback._origin, self.doc)

    def test_cpp_line_endings_and_hidden_headers(self):
        from toolchain.build.identity import hashes
        folder = self.project / "src"
        folder.mkdir()
        file = folder / ".internal.hpp"
        file.write_bytes(b"constexpr int reward=2;\r\n")
        initial = hashes(self.project, ("src",), source=True)
        self.assertIn("src/.internal.hpp", initial)
        raw = hashes(self.project, ("src",))
        self.assertNotIn("src/.internal.hpp", raw)
        file.write_bytes(b"constexpr int reward=2;\n")
        self.assertEqual(initial, hashes(self.project, ("src",), source=True))
        file.write_bytes(b"constexpr int reward=3;\n")
        self.assertNotEqual(initial, hashes(self.project, ("src",), source=True))

    def test_hash_batches_include_remainders_and_preserve_resource_bytes(self):
        import hashlib
        from toolchain.build.identity import hashes
        folder = self.project / "src"
        folder.mkdir()
        expected = {}
        for number in range(67):
            path = folder / (str(number) + (".cpp" if number % 2 else ".lua"))
            raw = (str(number) + "\r\n").encode()
            path.write_bytes(raw)
            expected["src/" + path.name] = hashlib.sha256(
                raw.replace(b"\r\n", b"\n") if number % 2 else raw).hexdigest()
        self.assertEqual(hashes(self.project, ("src",), source=True), expected)

    def test_dimensions_marks_and_proposal_filename(self):
        self.assertEqual(feedback._fit([2140,1040], [1280,720]), [145,0,1849,1040])
        self.assertEqual(feedback._fit([5,5], [2,1]), [0,1,5,3])
        for key, value in (("anchor", dict(self.doc["anchor"], fit=[1,0,15,9])),
                           ("marks", [dict(self.doc["marks"][0], to=[20,1])]),
                           ("marks", [self.doc["marks"][0]]*65)):
            with self.subTest(key=key):
                self.reject("invalid_feedback", feedback._validate, dict(self.doc, **{key:value}))
        self.reject("usage", self.cli, "propose", self.file, "--project", self.project,
                    "--note", "修正", "--out", self.root/"unreadable.json")

    def test_lossless_import_list_and_select_without_project(self):
        self.assertEqual(self.cli("list")["count"], 0)
        original = self.file.read_bytes()
        result = self.cli("import", self.file)
        self.assertTrue(result["imported"])
        self.assertEqual(result["sha256"], hashlib.sha256(original).hexdigest())
        self.assertEqual(Path(result["importedFile"]).read_bytes(), original)
        self.assertFalse(self.cli("import", self.file)["imported"])
        self.assertEqual(self.cli("list", "--project", "cloud", "--status", "open")["count"], 1)
        self.assertEqual(self.cli("list", "--project", "other")["count"], 0)
        self.assertEqual(self.cli("list", "--status", "accepted")["count"], 0)
        result = self.cli("show", self.feedback_id, "--select", "/note", "--select", "/selection/state/speed")
        self.assertEqual(result["selected"], {"/note": self.doc["note"], "/selection/state/speed": 8})
        self.assertNotIn("screenshot", json.dumps(result))
        self.assertEqual(self.cli("show", self.file)["recent"], self.doc["recent"])
        self.reject("missing_field", self.cli, "show", self.feedback_id, "--select", "/missing")
        self.identify.assert_not_called()
        self.execute.assert_not_called()

    def test_export_never_overwrites_existing_files(self):
        out = self.root / "提取"
        self.cli("show", self.file, "--out", out)
        self.assertEqual((out / "before.png").read_bytes(), png(44))
        self.assertEqual(json.loads((out / "recording.json").read_bytes()), self.doc["recording"])
        (out / "before.png").write_bytes(b"keep")
        self.reject("exists", self.cli, "show", self.file, "--out", out)
        self.assertEqual((out / "before.png").read_bytes(), b"keep")

    def test_immutable_conflict_and_invalid_siblings(self):
        source = self.file.read_bytes()
        self.cli("import", self.file)
        write_json(self.file, dict(self.doc, note="替换"))
        self.reject("feedback_conflict", self.cli, "import", self.file)
        self.assertEqual((self.store / (self.feedback_id + feedback.SUFFIX)).read_bytes(), source)
        (self.store / ("fb-" + "7"*24 + feedback.SUFFIX)).write_text("{}", encoding="utf-8")
        listing = self.cli("list")
        self.assertEqual(listing["count"], 1)
        self.assertEqual(len(listing["invalid"]), 1)
        self.reject("feedback_not_found", self.cli, "show", "fb-" + "2"*24)

    def test_trace_and_real_build_must_match(self):
        result = self.play(self.file, "-p", "windows", "--build-dir", self.root / "work", "--no-build")
        self.assertTrue(result["reproduced"] and result["originalVerified"])
        self.assertEqual((result["ticks"], result["frame"], result["generation"]), (7, 4, 2))
        self.assertTrue(self.build.call_args.kwargs["no_build"])
        self.verify_build.assert_called()
        self.verify_build.side_effect = Problem("stale_build", "changed executable")
        self.reject("stale_build", self.play, self.file, "--no-build")
        self.assertEqual(self.execute.call_count, 1)

    def test_missing_version_source_and_wrong_project_stop_before_build(self):
        self.versions["engineSha256"] = "f"*64
        details = self.reject("version_mismatch", self.play, self.file)
        self.assertTrue(details["originalImageAvailable"])
        self.assertFalse(details["reproduced"])
        self.versions["scripts"].clear()
        self.assertEqual(self.reject("missing_content", self.play, self.file)["missing"], ["assets/scripts/风.lua"])
        write_json(self.project / "game.json", {"id": "other"})
        self.reject("project_mismatch", self.play, self.file)
        self.build.assert_not_called()

    def test_implicit_transition_checked_even_when_endpoint_and_count_match(self):
        self.doc["history"].insert(1, dict(self.doc["history"][1], ticks=1))
        self.doc["history"][-1]["generation"] = self.doc["anchor"]["generation"] = 3
        self.final["generation"] = 3
        write_json(self.file, self.doc)
        self.execute.side_effect = None
        self.execute.return_value = {"ok": True, "final": self.final, "sessionTicks": [0, 2, 3]}
        self.reject("anchor_mismatch", self.play, self.file)
        self.execute.return_value["sessionTicks"] = [0, 1, 3]
        self.assertTrue(self.play(self.file)["reproduced"])

    def test_history_and_anchor_do_not_rely_on_scene_frame_alone(self):
        for field, value, code in [
            ("requiresHistory", True, "missing_history"),
            ("history", self.doc["history"][1:], "missing_history"),
            ("history", [self.doc["history"][0], dict(self.doc["history"][1], stamp="a"*64)], "missing_history"),
            ("history", [self.doc["history"][0], dict(self.doc["history"][1], ticks=2)], "anchor_mismatch"),
            ("recording", dict(self.doc["recording"], recordedTicks=4), "incomplete_recording"),
            ("recent", [{"op": "clear"}], "incomplete_recording"),
            ("anchor", dict(self.doc["anchor"], seed=32), "anchor_mismatch"),
            ("selection", dict(self.doc["selection"], state={"speed": 99}), "anchor_mismatch"),
        ]:
            with self.subTest(field=field):
                write_json(self.file, {**self.doc, field: value})
                self.reject(code, self.play, self.file)
        self.build.assert_not_called()
        write_json(self.file, {k: v for k, v in self.doc.items() if k != "recording"})
        self.reject("incomplete_recording", self.play, self.file)
        out = self.root / "evidence"
        self.assertIn("recordingUnavailable", self.cli("show", self.file, "--out", out))
        self.assertEqual((out / "before.png").read_bytes(), png(44))
        self.assertFalse((out / "recording.json").exists())

    def test_disallowed_actions_and_unbounded_input_are_never_executed(self):
        for step in ({"op": "capture", "name": "escape"}, {"op": "benchmark", "frames": 1},
                     {"op": "advance", "frames": True}, {"op": "reset", "file": "custom"},
                     {"op": "scene", "path": "scenes/../foreign.json"},
                     {"op": "set", "path": "/outside", "value": 2},
                     {"op": "advance", "frames": feedback.MAX_TICKS+1}):
            with self.subTest(step=step):
                bad = copy.deepcopy(self.doc)
                bad["recording"]["steps"].insert(0, step)
                write_json(self.file, bad)
                code = "recording_limit" if step.get("frames") == feedback.MAX_TICKS+1 else "unsafe_recording"
                self.reject(code, self.play, self.file)
                self.reject(code, self.cli, "import", self.file)
        self.execute.assert_not_called()
        self.build.assert_not_called()

    def test_snapshot_drift_and_marker_drift_are_distinct(self):
        self.final["state"]["entities"]["pilot"]["speed"] = 7
        details = self.reject("state_drift", self.play, self.file)
        self.assertEqual(details["comparison"]["differences"][0]["path"], "/state/entities/pilot/speed")
        self.final["generation"] = 1
        self.reject("anchor_mismatch", self.play, self.file)
        self.final["generation"], self.final["frame"] = 2, 1
        self.reject("anchor_mismatch", self.play, self.file)

    def test_proposals_and_decisions_keep_a_single_lineage(self):
        original = self.file.read_bytes()
        self.cli("import", self.file)
        self.reject("missing_revision", self.play, self.feedback_id, "--revision")
        self.versions["scripts"]["assets/scripts/风.lua"] = "7"*64
        self.final["state"]["entities"]["pilot"]["speed"] = 6
        proposal = self.cli("propose", self.feedback_id, "--project", self.project, "--note", "减速，试试首环", "-p", "web")
        self.assertFalse(proposal["originalVerified"])
        self.assertTrue(proposal["versionChanged"])
        path = Path(proposal["file"])
        packet = json.loads(path.read_bytes())
        self.assertEqual(feedback._base(packet), self.doc)
        self.assertNotIn("decision", packet)
        self.assertEqual(packet["revision"]["screenshot"], embedded(88))
        self.assertNotIn("generation", packet["revision"]["snapshot"])
        self.assertEqual(self.cli("list", "--status", "proposed")["count"], 1)
        self.reject("version_mismatch", self.play, self.feedback_id)
        verified = self.play(self.feedback_id, "--revision")
        self.assertTrue(verified["reproduced"])
        self.assertEqual(verified["verifiedId"], proposal["revisionId"])
        for i, status in enumerate(("changes", "accepted"), 1):
            packet["decision"] = {"id": "dc-" + str(i)*24, "createdUtc": f"2099-01-0{i}T00:00:00Z",
                                  "status": status, "note": "收到"}
            incoming = self.root / f"决定{i}.json"
            write_json(incoming, packet)
            self.cli("import", incoming)
            self.assertEqual(self.cli("list", "--status", status)["count"], 1)
        viewed = self.cli("show", self.feedback_id, "--out", self.root / "两版")
        self.assertEqual([row["status"] for row in viewed["timeline"]], ["open", "proposed", "changes", "accepted"])
        self.assertEqual((self.root / "两版/after.png").read_bytes(), png(88))
        self.reject("exists", self.cli, "propose", self.feedback_id, "--project", self.project,
                    "--note", "修订", "--out", self.file)
        self.assertEqual(self.file.read_bytes(), original)

    def test_numeric_equivalence_survives_browser_round_trip(self):
        self.cli("import", self.file)
        self.final["state"]["entities"]["pilot"]["speed"] = 8.0
        self.final["playtest"] = {"paused": True}
        self.assertTrue(self.play(self.feedback_id)["reproduced"])
        info = self.cli("propose", self.feedback_id, "--project", self.project, "--note", "再试一次")
        packet = json.loads(Path(info["file"]).read_bytes())
        self.assertNotIn("playtest", packet["revision"]["snapshot"])
        packet["snapshot"]["state"]["entities"]["pilot"]["speed"] = 8.0
        packet["revision"]["snapshot"]["state"]["entities"]["pilot"]["speed"] = 8
        packet["decision"] = {"id": "dc-" + "f"*24, "createdUtc": "2099-02-01T00:00:00Z",
                              "status": "changes", "note": "还想调一调"}
        incoming = self.root / "回传.json"
        write_json(incoming, packet)
        self.assertEqual(self.cli("import", incoming)["status"], "changes")
        packet["decision"]["id"] = "dc-" + "e"*24
        packet["snapshot"]["state"]["entities"]["pilot"]["speed"] = True
        write_json(incoming, packet)
        self.reject("feedback_conflict", self.cli, "import", incoming)

    def test_propose_new_file_and_changes_round_trip(self):
        self.cli("import", self.file)
        path = self.root / "自选输出.iffeedback.json"
        result = self.cli("propose", self.feedback_id, "--project", self.project, "--out", path,
                          "--note", "换一条路线")
        self.assertEqual(result["file"], str(path))
        self.assertEqual(self.cli("show", self.feedback_id)["status"], "open")
        self.assertEqual(self.cli("import", path)["status"], "proposed")
        self.assertEqual(self.play(path, "--revision")["verifiedId"], result["revisionId"])
        self.reject("exists", self.cli, "propose", self.feedback_id, "--project", self.project,
                    "--out", path, "--note", "另一次")
        self.reject("usage", self.cli, "propose", self.feedback_id, "--project", self.project, "--note", "  ")

    def test_changed_files_or_failed_player_do_not_report_success(self):
        self.verify_build.side_effect = [None, Problem("stale_build", "player changed during playback")]
        self.reject("stale_build", self.play, self.file)
        self.verify_build.side_effect = None
        self.execute.side_effect = None
        self.execute.return_value = {"ok": False, "errors": ["script error"]}
        self.reject("replay_failed", self.play, self.file)
        self.identify.side_effect = FileNotFoundError("input missing")
        error = self.reject("missing_content", self.play, self.file)
        self.assertTrue(error["originalImageAvailable"])

    def test_parallel_siblings_and_late_import_of_parent(self):
        # The player asks for changes, then a new proposal arrives within the same UTC second.
        result = self.cli("propose", self.file, "--project", self.project, "--note", "初次尝试")
        path = Path(result["file"])
        first = json.loads(path.read_bytes())
        when = first["revision"]["createdUtc"]
        decision = dict(first, decision={"id": "dc-" + "a"*24, "status": "changes",
                                         "createdUtc": when, "note": "继续调整"})
        incoming = self.root / "one.json"
        write_json(incoming, decision)
        dc = Path(self.cli("import", incoming)["importedFile"])
        # A standalone proposal may be imported later than the decision that contains it.
        os.utime(dc, (1_800_000_000, 1_800_000_000))
        os.utime(path, (1_800_000_005, 1_800_000_005))
        self.assertEqual(self.cli("show", self.feedback_id)["status"], "changes")
        second = dict(first, revision=dict(first["revision"], id="rv-" + "f"*24, note="第二版"))
        write_json(incoming, second)
        rv = Path(self.cli("import", incoming)["importedFile"])
        os.utime(rv, (1_800_000_003, 1_800_000_003))
        viewed = self.cli("show", self.feedback_id)
        self.assertEqual(viewed["status"], "proposed")
        self.assertEqual(viewed["revisionId"], second["revision"]["id"])
        self.assertEqual(viewed["timeline"][-1]["status"], "proposed")
        self.assertEqual(self.cli("show", dc)["status"], "changes")

    def test_proposal_limit_applies_before_creating_any_file(self):
        target = self.root / "too-large.iffeedback.json"
        with patch.object(feedback, "MAX_PROPOSAL_BYTES", 512):
            self.reject("feedback_limit", self.cli, "propose", self.file, "--project", self.project,
                        "--out", target, "--note", "缩小画幅")
        self.assertFalse(target.exists())

    def test_bad_image_identifier_and_schema(self):
        for key, value, code in (("id", "fb-../../../other", "invalid_feedback"),
                                 ("schema", "future", "invalid_feedback"),
                                 ("screenshot", embedded(30)[:-8], "invalid_png"),
                                 ("screenshot", "not an image", "invalid_png")):
            write_json(self.file, {**self.doc, key: value})
            self.reject(code, self.cli, "import", self.file)
        self.assertFalse(self.store.exists())


if __name__ == "__main__":
    unittest.main()
