"""Motion comparisons distinguish source identity and transient simulation changes."""
import unittest

from toolchain.inspection.cues import cue_changes
from toolchain.inspection.motion import Track, behavior, file_changes, moment, slices
from toolchain.projects.project import Problem
from toolchain.projects.validate import Check


def track(values, script="A"):
    result=Track(range(len(values)))
    rows=[{"tick":i,"generation":1,"frame":i,"scene":"start","snapshot":{
        "state":{"glow":value},"script":{"files":{"light.lua":script}}}} for i,value in enumerate(values)]
    result.receive(rows,{"audioEvents":[],"final":rows[-1]["snapshot"]})
    return result


class MotionTests(unittest.TestCase):
    def test_layer_validation_precedes_asset_loading(self):
        checks = Check(None)
        aim = {"animation": "aim", "root": "spine", "modelSpaceRotation": True, "exclude": ["coat"]}
        kick = {"animation": "kick", "additive": True, "reference": "relaxed", "referenceTime": .2}
        checks.animation_layers("/mesh/layers", [aim, kick], "assets/actor.glb")
        self.assertEqual(checks.issues, [])
        for layers in [None, [1], [{}], [aim] * 9, [dict(aim, weight=1.1)], [dict(aim, root="")],
                       [dict(aim, exclude=["coat", "coat"])], [dict(aim, exclude=["spine"])],
                       [dict(aim, exclude=[{}])], [dict(aim, additive=True)], [dict(aim, typo=1)],
                       [dict(kick, reference="")], [dict(kick, additive=False)]]:
            with self.subTest(layers=layers):
                checks.issues.clear()
                checks.animation_layers("/mesh/layers", layers, "assets/actor.glb")
                self.assertTrue(checks.issues)
        checks.issues.clear()
        checks.animation_layers("/mesh/layers", [aim], "@cube")
        self.assertTrue(checks.issues)

    def test_pose_constraint_shape_limits(self):
        checks = Check(None)
        aim = {"node": "head", "axis": [0, 0, 1], "target": [1, 1.3, 2], "limit": 30}
        reach = {"type": "reach", "node": "wrist", "pole": [1, 0, 1], "offset": [.3, 0, 0]}
        chain = dict(reach, root="shoulder", joint="#12")
        turn = {"type": "rotate", "node": "chest", "target": [0, 12, 8]}
        checks.constraints("/mesh/constraints", [aim, reach, chain, turn], "assets/actor.glb")
        self.assertEqual(checks.issues, [])
        for bad in [
            [],
            {},
            dict(aim, limit=181),
            dict(aim, axis=[0] * 3),
            dict(reach, preserveRotation=False),
            dict(reach, pole=True),
            dict(reach, weight=-0.1),
            dict(reach, softness=-0.1),
            dict(chain, root=1),
            dict(chain, joint=""),
            dict(chain, node="#12"),
            dict(chain, type="aim"),
            dict(reach, joint="elbow"),
            dict(chain, joint="shoulder"),
            dict(aim, extra=1),
            dict(aim, type="bad"),
        ]:
            with self.subTest(bad=bad):
                checks.issues.clear()
                checks.constraints("/mesh/constraints", [bad], "assets/actor.glb")
                self.assertTrue(checks.issues)

    def test_gain_and_retiming_with_a_shared_anchor(self):
        gust={"kind":"play","tick":35,"file":"gust.wav","gain":.6,"pan":0}
        gold={**gust,"file":"gold.wav","tick":58}
        a=[gust,gold]
        self.assertEqual(cue_changes(a,a,26,49),{"total":0,"within":0,"truncated":False,"rows":[]})
        softer={**gust,"gain":.35}
        self.assertEqual(cue_changes(a,[softer,gold],26,49)["rows"],[
            {"original":gust,"proposal":softer,"fields":["gain"],"change":"modified"}])
        earlier={**gust,"tick":10}
        shifted={**gust,"tick":48,"rate":1.1}
        result=cue_changes([earlier,gust,{**gust,"tick":44},gold],[gust,shifted],45,49)
        self.assertEqual([r["change"] for r in result["rows"]],["modified","removed","removed"])
        self.assertEqual(result["rows"][0]["fields"],["rate","tick"])
        self.assertEqual(result["within"],1)
        self.assertEqual(result["rows"][1]["original"],earlier)
        self.assertIsNone(result["rows"][1]["proposal"])

    def test_cues_do_not_cross_resets_or_hide_same_tick_order(self):
        music={"kind":"music","tick":4,"file":"a.wav","gain":1,"loop":True}
        stop={"kind":"stopMusic","tick":4}
        swapped=cue_changes([music,stop],[stop,music],0,10)["rows"]
        self.assertEqual([r["fields"] for r in swapped],[["order"],["order"]])
        self.assertEqual((swapped[1]["originalOrder"],swapped[1]["proposalOrder"]),(2,1))
        reset={"kind":"reset","tick":5}
        separate=cue_changes([music,reset],[reset,{**music,"tick":8}],0,10)
        self.assertEqual([r["change"] for r in separate["rows"]],["removed","added"])
        added=cue_changes([stop],[music,stop],4,4)
        self.assertEqual(added["rows"],[{"original":None,"proposal":music,"fields":[],"change":"added"}])

    def test_cue_detail_budget_prioritizes_late_window(self):
        calls=[{"kind":"volume","tick":i,"gain":.4} for i in range(70)]
        result=cue_changes([],calls,67,68)
        self.assertEqual((result["total"],result["within"],result["truncated"]),(70,2,True))
        self.assertEqual(len(result["rows"]),64)
        self.assertEqual([r["proposal"]["tick"] for r in result["rows"][:3]],[67,68,0])

    def test_content_is_still_attributed_but_not_counted_as_motion(self):
        source={"engine":"0","engineSha256":"E","codeSha256":"C","scripts":{"a":"1"},"resources":{"b":"2"}}
        edited={**source,"scripts":{"a":"3"},"resources":{"c":"4"}}
        self.assertEqual(file_changes(source,edited),[
            {"path":"a","kind":"scripts","change":"changed"},
            {"path":"b","kind":"resources","change":"removed"},
            {"path":"c","kind":"resources","change":"added"}])
        a=track([0,1,1])
        b=track([0,1,1],"B")
        self.assertEqual(slices(a,b,0,2)["changedTicks"],0)
        key="/script/files/light.lua"
        self.assertEqual(moment(a,b,0,[key])["selected"][key],["A","B"])
        b.points[0]["generation"]=2
        self.assertEqual(slices(a,b,0,2)["paths"],["/generation"])

    def test_timing_ranges_and_distinct_return(self):
        a=track([0,2,3,4,5,6,7])
        b=track([0,0,1,4,2,6,7],"B")
        x=slices(a,b,0,6)
        self.assertEqual(x["ranges"],[{"start":1,"end":2},{"start":4,"end":4}])
        self.assertTrue(x["sameAtEnd"])
        self.assertEqual(x["changedTicks"],3)
        self.assertEqual(x["paths"],["/state/glow"])
        self.assertEqual(moment(a,b,2,["/state/glow"])["selected"]["/state/glow"],[3,1])
        self.assertEqual(a.crossed("/state/glow",1,1,6),1)
        self.assertEqual(b.crossed("/state/glow",1,1,6),3)
        self.assertIsNone(a.crossed("/state/glow",1,2,6))

    def test_no_unobserved_or_missing_cues(self):
        for report in ({"audioOverflow":True,"audioEvents":[]},{}):
            with self.assertRaises(Problem) as failure:
                Track([]).receive([],report)
            self.assertEqual(failure.exception.code,"missing_audio")
        with self.assertRaises(Problem) as failure:
            Track([1]).receive([],{"audioEvents":[],"final":{}})
        self.assertEqual(failure.exception.code,"missing_history")

    def test_typed_state_and_no_source_mutation(self):
        x={"script":{"files":{"a":"SHA"}}}
        self.assertEqual(behavior(x)["script"]["files"],["a"])
        self.assertEqual(x["script"]["files"],{"a":"SHA"})
        self.assertEqual(slices(track([1]),track([True]),0,0)["changedTicks"],1)
        with self.assertRaises(Problem):
            track([False]).crossed("/state/glow",0,0,0)
