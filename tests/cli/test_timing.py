"""Input timing experiments must not revise existing replay expectations."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from apps.cli.app import parser
from toolchain.projects.project import ROOT, Problem, Project, read_object, scratch_dir, write_json
from toolchain.inspection.timing import measure, plan


class TimingTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory(prefix="timing-", dir=scratch_dir())
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.game = Project.load(str(ROOT / "tests/fixtures/platform2d"))
        self.source = self.root / "original.json"
        self.steps = [{"op":"key","key":"D","down":True},
                      {"op":"advance","frames":3},
                      {"op":"mouse","x":42,"y":14,"button":"LEFT","down":True},
                      {"op":"tap","key":"SPACE"},
                      {"op":"assert","path":"/frame","eq":5},
                      {"op":"snapshot","name":"original"},
                      {"op":"capture","name":"original"},
                      {"op":"advance","frames":3},
                      {"op":"key","key":"D","down":False}]
        write_json(self.source, {"seed":123, "steps":self.steps})

    def arguments(self, *opts):
        return parser().parse_args(["timing",str(self.game.path),"--script",str(self.source),"--key","SPACE",
                                    "--at","9","--select","/state/jumps","--report",str(self.root / "table.json"),
                                    *opts])

    def test_hold_duration_unrelated_mouse_and_original_assertions(self):
        prepared = plan(self.arguments("--set","/config/coyote=4"), self.game)
        self.assertEqual(prepared[-1]["ignoredCommands"], {"assert":1, "snapshot":1, "capture":1})
        self.assertEqual(len(prepared[2]),5)
        for tick,(row, trial) in enumerate(prepared[2], start=2):
            self.assertEqual(trial["seed"],123)
            self.assertEqual(row["pressedAt"],tick)
            self.assertEqual(row["releasedAt"],tick+1)
            self.assertEqual(trial["steps"][0], {"op":"set","path":"/config/coyote","value":4})
            events, current = [], 1
            for step in trial["steps"][1:]:
                if step["op"]=="advance":
                    current += step["frames"]
                else:
                    events.append((current,step.get("key",step.get("button")),step["down"]))
            self.assertEqual(current,10)
            self.assertEqual(events,sorted([(1,"D",True),(4,"LEFT",True),(tick,"SPACE",True),
                                            (tick+1,"SPACE",False),(9,"D",False)], key=lambda e:e[0]))
        self.assertEqual(read_object(self.source)["steps"],self.steps)

    def test_keep_entry_state_and_scene_in_every_input_trial(self):
        arrival = {"chapter": 2, "equipment": ["lamp"], "checkpoint": {"id": 3}}
        scene = self.game.game["scene"]
        write_json(self.source, {"scene": scene, "arrival": arrival, "steps": self.steps})
        for _, trial in plan(self.arguments(), self.game)[2]:
            self.assertEqual(trial["scene"], scene)
            self.assertEqual(trial["arrival"], arrival)

    def test_choose_press_and_stop_before_reset(self):
        write_json(self.source, {"steps":[*self.steps, {"op":"tap","key":"SPACE"},
                                          {"op":"reset"},{"op":"tap","key":"SPACE"}]})
        args = self.arguments("--press","2","--late","0","--at","10")
        trials = plan(args,self.game)[2]
        self.assertEqual([row["pressedAt"] for row,_ in trials],[7,8,9])
        self.assertFalse(any(s["op"]=="reset" for s in trials[0][1]["steps"]))
        with self.assertRaisesRegex(Problem,"reset"):
            plan(self.arguments("--at","11"), self.game)
        with self.assertRaisesRegex(Problem,"overlap"):
            plan(self.arguments("--late","4"), self.game)
        with self.assertRaisesRegex(Problem,"overlap"):
            plan(self.arguments("--press","2","--early","4","--late","0"),self.game)

    def test_unsafe_edits_and_ambiguous_commands_rejected_before_build(self):
        for options in (("--press","2"),("--early","4"),("--at","4"),("--select","noSlash"),
                        ("--set","/state/score=3"),("--report",str(self.source))):
            with self.subTest(options=options), self.assertRaises(Problem):
                plan(self.arguments(*options),self.game)
        for step in ({"op":"clear"}, {"op":"set","path":"/state/score","value":5},
                     {"op":"pause","value":True},{"op":"key","key":"SPACE","down":True}):
            write_json(self.source, {"steps":[step,*self.steps]})
            with self.subTest(step=step), self.assertRaises(Problem):
                plan(self.arguments(),self.game)
        self.assertFalse((self.root / "table.json").exists())

    @patch("toolchain.inspection.timing.execute")
    def test_missing_fields_export_and_failed_sample(self, execute):
        execute.side_effect = [{"ok":True,"final":{"state":{"jumps":1}}},
                               {"ok":True,"final":{"state":{}}},
                               {"ok":False,"errors":["sample did not reach replay tick 9"]}]
        args = self.arguments("--early","1","--late","1","--out",str(self.root / "replays"),
                              "--select","/state/misspelt")
        table = measure(args,self.game,self.root,plan(args,self.game))
        self.assertFalse(table["ok"])
        self.assertTrue(table["observationOnly"])
        self.assertEqual(table["neverFound"],["/state/misspelt"])
        self.assertEqual(table["rows"][1]["missing"],["/state/jumps","/state/misspelt"])
        self.assertEqual(table["rows"][2]["errors"],["sample did not reach replay tick 9"])
        self.assertEqual(read_object(Path(table["report"])),table)
        original = read_object(Path(table["rows"][1]["input"]))
        self.assertFalse(any(s["op"] in ("assert","capture","snapshot") for s in original["steps"]))
        self.assertEqual(execute.call_args.args[3]["steps"][-1]["atTick"],9)
        with self.assertRaisesRegex(Problem,"existing inputs"):
            plan(args,self.game)
