"""Temporal identity, compact observations and offline review safety without a GPU."""

from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from apps.cli.app import parser
from toolchain.build.identity import digest
from toolchain.inspection import study, study_view
from toolchain.inspection.replay import compose
from toolchain.projects.project import Problem, Project, read_object, scratch_dir, write_json


class StudyTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory(prefix="study-tests-", dir=scratch_dir())
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.project = Project(
            self.root / "game",
            {"id": "small", "title": "试飞", "width": 320, "height": 180, "scene": "scenes/test.json"},
        )
        self.scene = self.project.path / "scenes/test.json"
        write_json(self.scene, {"entities": [{"id": "specimen", "prefab": "bird/blue"}]})
        self.source = self.root / "path.json"
        self.steps = [
            {"op": "pause", "value": True},
            {"op": "advance", "frames": 6},
            {"op": "tap", "key": "SPACE"},
            {"op": "step", "frames": 3},
            {"op": "assert", "path": "/frame", "eq": 5},
            {"op": "capture", "name": "t00005"},
            {"op": "reset"},
            {"op": "snapshot", "name": "t00005"},
            {"op": "step", "frames": 3},
        ]
        write_json(self.source, {"steps": self.steps})

    def command(self, *options):
        return parser().parse_args(
            [
                "study",
                str(self.project.path),
                "--script",
                str(self.source),
                "--out",
                str(self.root / "results"),
                *options,
            ]
        )

    def plan(self, *options):
        return study.plan(self.command(*options), self.project)

    def test_surface_options_stay_out_of_replay_input_and_request_a_native_dev_player(self):
        args = self.command("--at", "2", "--pixel", "319", "179", "--surfaces")
        plan = study.plan(args, self.project)
        self.assertTrue(args.dev)
        self.assertEqual(plan.route["input"], self.plan("--at", "2").route["input"])
        self.assertEqual(plan.route["surfaces"], {"layers": True, "pixels": [[319, 179]]})
        self.assertEqual(study._sample(plan)["windowsRenderer"], "d3d12")
        self.assertNotIn("_surfaces", json.dumps(study._sample(plan)))
        self.assertNotIn("windowsRenderer", study._sample(plan, probe=True))
        for option in (
            ("--surfaces", "-p", "web"),
            ("--surfaces", "--renderer", "gl43"),
            ("--pixel", "320", "0"),
            ("--pixel", "0", "180"),
            ("--pixel", "0", "1") * 17,
        ):
            with self.assertRaises(Problem):
                self.plan("--at", "2", *option)
        self.project.game.update(width=3840, height=2160)
        with self.assertRaises(Problem):
            self.plan("--at", "1,2", "--surfaces")
        self.assertEqual(self.plan("--at", "1,2", "--pixel", "0", "0").ticks, [1, 2])

    def test_scene_arrival_is_part_of_the_study_and_its_input_identity(self):
        baseline = self.plan("--at", "2").route["input"]
        write_json(self.source, {"steps": self.steps, "arrival": {"gate": "west"}})
        shifted = self.plan("--at", "2")
        self.assertEqual(study._sample(shifted)["arrival"], {"gate": "west"})
        self.assertNotEqual(shifted.route["input"], baseline)

    def test_native_history_is_visual_only_and_does_not_warm_up_the_event_probe(self):
        plan = self.plan("--at", "2", "--renderer", "gl43", "--history", "12")
        self.assertEqual(plan.route["input"], self.plan("--at", "2").route["input"])
        self.assertEqual(study._sample(plan)["renderHistory"], 12)
        self.assertEqual(study._sample(plan)["windowsRenderer"], "gl43")
        self.assertNotIn("renderHistory", study._sample(plan, probe=True))
        self.assertNotIn("windowsRenderer", study._sample(plan, probe=True))
        with self.assertRaises(Problem):
            self.plan("--at", "2", "--history", "8", "-p", "web")
        for options in (["--frames", "5"], ["--frames", "5", "--capture-at", "3", "--pace", "1:3"]):
            args = parser().parse_args(["inspect", "--history", "3", *options])
            with self.assertRaises(Problem):
                compose(self.project, args, None)

    def test_wav_only_on_bounded_native_replays_without_altering_input(self):
        plain = self.plan("--at", "2")
        listening = self.plan("--wav", "--at", "2")
        self.assertEqual(plain.route["input"], listening.route["input"])
        self.assertNotIn("_wave", study._sample(listening))
        write_json(self.source, {"steps": [{"op": "step", "frames": 2}]})
        for options in [("-p", "web"), ("--until", "0"), ("--frames", "216000")]:
            with self.subTest(options=options):
                with self.assertRaises(Problem) as issue:
                    self.plan("--wav", *options)
                self.assertEqual(issue.exception.code, "bad_wave")

    def test_exact_captures_even_across_pauses_and_resets(self):
        plan = self.plan("--at", "0:8:2,1", "--mark", "5=起跳", "--set", "/state/wind=1")
        self.assertEqual(plan.ticks, [0, 1, 2, 4, 5, 6, 8])
        self.assertEqual(plan.notes, {5: "起跳"})
        self.assertEqual(plan.route["omitted"], {"capture": 1, "snapshot": 1})
        script = study._sample(plan)
        self.assertTrue(script["trackSessions"])
        self.assertTrue(script["trackAudio"])
        self.assertNotIn("mixAudio", script)
        steps = script["steps"]
        self.assertEqual(steps[0]["path"], "/state/wind")
        names = [s["op"] for s in steps]
        self.assertEqual(names.count("assert"), 1)
        self.assertEqual(names.count("reset"), 1)
        self.assertEqual([s["down"] for s in steps if s["op"] == "key"], [True, False])
        for i, s in enumerate(steps):
            if s["op"] == "capture":
                self.assertTrue(s["gameOnly"])
                self.assertEqual(steps[i + 1], {"op": "snapshot", "name": s["name"], "atTick": s["atTick"]})
        self.assertEqual(read_object(self.source)["steps"], self.steps)
        # The existing inspect command still records the state before rendering it.
        args = parser().parse_args(["inspect", "--capture-at", "1", "--snapshot-at", "1", "--frames", "1"])
        legacy = compose(self.project, args, None)["steps"]
        self.assertEqual([s["op"] for s in legacy], ["advance", "snapshot", "capture"])

    def test_bounds_and_ambiguous_requests_fail_before_compilation(self):
        for options in (
            ("--at", "9"),
            ("--at", "0:5:0"),
            ("--at", "1:2147483647:1"),
            ("--at", "3:1:1"),
            ("--at", "4", "--until", "3"),
            ("--mark", "3=左", "--mark", "3=右"),
            ("--mark", "2="),
            ("--select", "wrong"),
            ("--entity", "p", "--entity", "p"),
            ("--around", "2"),
            ("--out", str(self.source)),
            ("--out", str(self.project.path / "assets/output")),
        ):
            with self.subTest(options=options), self.assertRaises(Problem):
                self.plan(*options)
        self.assertFalse((self.root / "results").exists())
        self.assertEqual(study._sample(self.plan("--at", "1", "--until", "1"))["steps"][-1]["atTick"], 1)
        self.project.game.update(width=3840, height=2160)
        with self.assertRaisesRegex(Problem, "megapixels"):
            self.plan("--at", "1:7:1")
        self.assertEqual(self.plan().ticks, [0, 3, 5, 8])
        self.project.game.update(width=7680, height=4320)
        self.assertEqual(self.plan().ticks, [8])

    def test_event_selection_and_trace_overflow(self):
        pulse = {"type": "pulse", "data": None}
        result = {
            "snapshots": [{"tick": 0, "state": {"events": [pulse]}}],
            "trace": {"rows": [{"tick": 5, "values": {"/events": [pulse, pulse]}}], "truncated": True},
        }
        args = self.command("--event", "pulse", "--occurrence", "2", "--around", "2")
        plan = study.plan(args, self.project)
        with patch.object(study, "execute", return_value=result) as run:
            study._focus(args, self.project, self.root, plan, self.root)
        self.assertFalse(run.call_args.kwargs["render"])
        self.assertFalse(run.call_args.args[3]["trackAudio"])
        self.assertEqual(plan.ticks, [3, 5, 7])
        self.assertEqual(plan.notes, {5: "pulse"})
        self.assertEqual(study._find_event(self.command("--event", "pulse"), result), 0)
        with self.assertRaises(Problem) as error:
            study._find_event(self.command("--event", "missing"), result)
        self.assertTrue(error.exception.details["truncated"])
        self.assertEqual(error.exception.details["seen"], {"pulse": 3})

    def test_camera_projection_and_screen_limits(self):
        project = study._project
        view = [320, 180]
        camera = {
            "eye": [0, 0, 0],
            "target": [0, 0, -1],
            "up": [0, 1, 0],
            "near": 0.1,
            "far": 100,
            "fov": 90,
            "height": 2,
            "ortho": False,
        }
        self.assertEqual(project([1, 1, -2], camera, view), ([205, 45], True))
        self.assertEqual(project([0, 0, 1], camera, view), (None, False))
        self.assertEqual(project([0, 0, -0.01], camera, view), ([160, 90], False))
        self.assertEqual(project([1, 0.5, -4], dict(camera, ortho=True), view), ([250, 45], True))
        self.assertEqual(project([1, 1, 0], {"center": [0, 0], "zoom": 2}, view), ([162, 92], True))
        self.assertEqual(project([160, 0, 0], {"center": [0, 0], "zoom": 1}, view), ([320, 90], False))

    def test_invalid_ledger_and_partial_replay_leave_no_study(self):
        args = self.command("--at", "3")
        plan = study.plan(args, self.project)
        binary = self.root / "build/bin"
        write_json(binary.parent / ".ifscape-identity.json", {"versions": {"resources": {}, "scripts": {}}})
        ledger = binary.parent / ".ifscape-inputs.json"
        write_json(ledger, {})
        with self.assertRaises(Problem) as e:
            study.measure(args, self.project, binary, plan)
        self.assertEqual(e.exception.code, "stale_build")
        write_json(ledger, {"sources": {}})
        with (
            patch.object(study, "execute", return_value={"ok": False, "errors": ["stopped"]}),
            self.assertRaises(Problem) as e,
        ):
            study.measure(args, self.project, binary, plan)
        self.assertEqual(e.exception.code, "study_incomplete")
        self.assertEqual(e.exception.details["errors"], ["stopped"])
        self.assertFalse(plan.folder.exists())
        self.assertFalse(list(self.root.glob(".study-*")))

    def test_lua_study_needs_only_script_sources_even_after_a_cpp_build(self):
        args = self.command("--at", "3")
        plan = study.plan(args, self.project)
        binary = self.root / "build/bin"
        scripts = {"assets/main.lua": "entry"}
        program = {"small.exe": "player"}
        write_json(
            binary.parent / ".ifscape-identity.json",
            {
                "versions": {"resources": {}, "scripts": scripts},
                "program": program,
                "luaPlayer": {"program": program},
            },
        )
        for previous in (False, True):
            if previous:
                write_json(binary.parent / ".ifscape-inputs.json", {"sources": {"project/src/stale.cpp": "old"}})
            with (
                patch.object(study, "execute", return_value={}),
                patch.object(study, "_index", side_effect=Problem("stop", "Observed inputs.")) as index,
                self.assertRaises(Problem) as caught,
            ):
                study.measure(args, self.project, binary, plan)
            self.assertEqual(caught.exception.code, "stop")
            self.assertEqual(index.call_args.args[-1], scripts)

    def test_moment_tracks_parented_entity_and_distinguishes_null_from_missing(self):
        args = self.command(
            "--at", "0", "--entity", "specimen", "--select", "/state/a~1b", "--select", "/state/missing"
        )
        plan = study.plan(args, self.project)
        model = {
            "worldPosition": [0, 0, -6],
            "position": [0, 0, 0],
            "visible": True,
            "parent": "root",
            "mesh": {
                "model": "assets/a.glb",
                "animation": "idle",
                "time": 0.2,
                "blendAnimation": "fly",
                "blendWeight": 0.4,
                "layers": [{"animation": "aim", "root": "arm", "weight": .25, "time": .1}],
            },
        }
        state = {
            "entities": {"specimen": model},
            "state": {"a/b": None},
            "scene": "scenes/test.json",
            "frame": 0,
            "seed": 1,
            "generation": 1,
            "input": {"keys": ["A"], "buttons": []},
            "events": [],
            "particles": 0,
            "performance": {"drawCalls": 4},
            "resources": {
                "gpu": {"stage": {"hdr": True, "savedDraws": 15}, "device": {"path": "d3d12", "backend": "Direct3D 12"}}
            },
            "camera3d": {
                "eye": [0, 0, 0],
                "target": [0, 0, -1],
                "up": [0, 1, 0],
                "near": 0.1,
                "far": 100,
                "fov": 60,
                "ortho": False,
            },
        }
        result = {
            "trace": {"rows": [], "truncated": False, "ticks": 8},
            "host": "d3d12",
            "version": "1",
            "ok": True,
            "snapshots": [{"tick": 0, "frame": 0, "name": "t00000", "state": state}],
            "captures": [{"tick": 0, "frame": 0, "name": "t00000", "width": 320, "height": 180, "sha256": "a"}],
            "audioEvents": [],
            "audioOverflow": False,
        }
        versions = {"resources": {"scenes/test.json": digest(self.scene.read_bytes())}}
        index = study._index(args, self.project, result, plan, versions, {})
        self.assertEqual(index["host"], "d3d12")
        self.assertEqual(index["device"]["backend"], "Direct3D 12")
        self.assertFalse(index["ok"])
        moment = index["moments"][0]
        self.assertEqual(moment["selected"], {"/state/a~1b": None})
        self.assertEqual(index["neverFound"]["selected"], ["/state/missing"])
        self.assertEqual(moment["counts"]["savedDraws"], 15)
        entity = moment["entities"]["specimen"]
        self.assertEqual(entity["source"], "scenes/test.json#/entities/0")
        self.assertEqual(entity["prefab"], "scenes/test.json#/prefabs/bird~1blue")
        self.assertEqual(entity["world"], [0, 0, -6])
        self.assertEqual(entity["screen"], [160, 90])
        self.assertEqual(entity["blend"], "fly")
        self.assertEqual(entity["layers"], model["mesh"]["layers"])
        result["captures"][0]["tick"] = 1
        with self.assertRaisesRegex(Problem, "collect every"):
            study._index(args, self.project, result, plan, versions, {})

    def test_transient_events_and_repeated_loop_controls_are_bounded(self):
        loop = {"kind": "loop", "slot": 0, "tick": 1, "file": "wind.wav"}
        cues = [
            loop,
            dict(loop, tick=2),
            {"kind": "stopLoop", "slot": 0, "tick": 3},
            dict(loop, tick=4),
            {"kind": "reset", "tick": 5},
            dict(loop, tick=5),
        ]
        result = {
            "trace": {
                "rows": [{"tick": 2, "values": {"/events": [{"type": "hit", "data": 1}] * 257}}],
                "truncated": False,
            },
            "audioEvents": cues,
            "audioOverflow": False,
        }
        timeline = study._timeline(result)
        self.assertEqual(timeline["omitted"], {"ramps": 1, "events": 1})
        self.assertEqual([c["tick"] for c in timeline["cues"]], [1, 3, 4, 5, 5])
        self.assertEqual(timeline["events"][0]["tick"], 2)
        self.assertIn("omittedBytes", study._short("值" * 1024))

    def test_reference_respects_route_and_does_not_follow_manifest_paths(self):
        root = self.root / "old"
        before = self.plan("--at", "3")
        data = {
            "schema": study.SCHEMA,
            "project": "small",
            "route": before.route,
            "fields": ["/state/score"],
            "platform": "windows",
            "engine": "a",
            "build": "b",
            "moments": [
                {
                    "tick": 3,
                    "note": "高点",
                    "image": str(self.source),
                    "sha256": digest(self.source.read_bytes()),
                    "selected": {},
                }
            ],
        }
        write_json(root / "index.json", data)
        paired = self.plan("--against", str(root), "--set", "/config/speed=5")
        self.assertEqual(paired.notes, {3: "高点"})
        with self.assertRaisesRegex(Problem, "seed"):
            self.plan("--against", str(root), "--seed", "2")
        with self.assertRaisesRegex(Problem, "missing in the reference"):
            self.plan("--against", str(root), "--at", "4")
        with self.assertRaisesRegex(Problem, "Missing or oversized"):
            study._compare(paired, {"moments": [{"tick": 3}], "fields": []}, self.root, {})
        self.assertEqual(read_object(self.source)["steps"], self.steps)

    def test_idle_comparison_retains_the_original_duration(self):
        root = self.root / "idle"
        args = self.command("--at", "5,10,15")
        args.script = None
        before = study.plan(args, self.project)
        data = {
            "schema": study.SCHEMA,
            "project": "small",
            "route": before.route,
            "fields": [],
            "platform": "windows",
            "engine": "a",
            "build": "b",
            "moments": [{"tick": n, "selected": {}, "sha256": "no image"} for n in before.ticks],
        }
        write_json(root / "index.json", data)
        after = self.command("--against", str(root), "--at", "5")
        after.script = None
        paired = study.plan(after, self.project)
        self.assertEqual(paired.ticks, [5])
        self.assertEqual(paired.route["ticks"], 15)

    def test_reference_reports_event_drift_and_only_compares_shared_fields(self):
        root = self.root / "old"
        before = self.plan("--at", "3")
        before.route["event"] = {"type": "jump", "tick": 3, "occurrence": 2}
        picture = root / "frames/t00003.png"
        picture.parent.mkdir(parents=True)
        picture.write_bytes(b"reference")
        row = {
            "tick": 3,
            "image": "frames/t00003.png",
            "sha256": digest(picture.read_bytes()),
            "scene": "scenes/test.json",
            "frame": 3,
            "generation": 1,
            "seed": 1,
            "selected": {"/state/score": 1},
        }
        data = {
            "schema": study.SCHEMA,
            "project": "small",
            "route": before.route,
            "fields": ["/state/score"],
            "platform": "windows",
            "engine": "a",
            "build": "b",
            "moments": [row],
        }
        write_json(root / "index.json", data)
        paired = self.plan("--against", str(root), "--select", "/state/score", "--select", "/state/fly")
        index = {
            "size": [320, 180],
            "fields": paired.fields,
            "moments": [dict(row, selected={"/state/score": 2, "/state/fly": True})],
        }
        result = {
            "trace": {
                "rows": [{"tick": n, "values": {"/events": [{"type": "jump"}]}} for n in (2, 5)],
                "truncated": False,
            }
        }
        with (
            patch.object(study, "png_size", return_value=(320, 180)),
            patch.object(
                study,
                "pixels",
                return_value={"changedPixels": 3, "meanRGB": 0.02, "bounds": [0, 0, 2, 2], "maxChannel": 3},
            ),
        ):
            study._compare(paired, index, self.root, result)
        self.assertEqual(index["against"]["fields"], ["/state/score"])
        self.assertEqual(
            index["against"]["event"], {"type": "jump", "occurrence": 2, "before": 3, "current": 5, "incomplete": False}
        )
        self.assertEqual(index["moments"][0]["reference"]["changed"], ["/state/score"])
        self.assertTrue(index["moments"][0]["reference"]["aligned"])

    def test_escaped_offline_record_and_source_hints(self):
        attack = "</script><em>note</em>&"
        record = {"title": attack, "fields": ["/state/wind"], "timeline": {"events": [{"type": "take.off"}]}}
        with patch.object(study_view, "_sheet"):
            study_view.render(record, self.root)
        page = (self.root / "index.html").read_text("utf-8")
        self.assertNotIn(attack, page)
        embedded = page.split('<script id="record" type="application/json">')[1].split("</script>")[0]
        self.assertEqual(json.loads(embedded), record)
        asset = "assets/scripts/main.lua"
        file = self.project.path / asset
        file.parent.mkdir(parents=True)
        file.write_bytes(b's.wind = s.wind + 1\npost("take.off")')
        sources = {asset: digest(file.read_bytes())}
        hints = study._source_hints(self.project, sources, record, lambda x: x)
        self.assertEqual(hints, {"/state/wind": [asset + ":1"], "event take.off": [asset + ":2"]})
        file.write_bytes(b"s.wind = 1")
        self.assertFalse(study._source_hints(self.project, sources, record, lambda x: x))


if __name__ == "__main__":
    unittest.main()
