"""Motion comparisons distinguish source identity and transient simulation changes."""
import unittest

from tools.cli.motion import Track, behavior, file_changes, moment, slices
from tools.cli.project import Problem


def track(values, script="A"):
    result=Track(range(len(values)))
    rows=[{"tick":i,"generation":1,"frame":i,"scene":"start","snapshot":{
        "state":{"glow":value},"script":{"files":{"light.lua":script}}}} for i,value in enumerate(values)]
    result.receive(rows,{"audioEvents":[],"final":rows[-1]["snapshot"]})
    return result


class MotionTests(unittest.TestCase):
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
