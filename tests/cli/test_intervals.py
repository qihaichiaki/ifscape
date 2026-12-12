"""Interval boundaries, ordered input and mid-clip drift."""
import unittest

from tools.cli import intervals as iv
from tools.cli.project import Problem


class IntervalTests(unittest.TestCase):
    def test_inclusive_post_edge_samples(self):
        trace = [{"op":"key","key":"A","down":True},{"op":"advance","frames":10},
                 {"op":"key","key":"A","down":False},{"op":"key","key":"B","down":True},
                 {"op":"advance","frames":5},{"op":"clear"}]
        split = iv.sample_steps(trace,[15,10,10,7,0])
        self.assertEqual([e["name"] for e in split if e["op"]=="snapshot"],["t0","t7","t10","t15"])
        self.assertEqual([(e["tick"],e["op"]) for e in iv.indexed(trace)],[(0,"key"),(10,"key"),(10,"key"),(15,"clear")])
        self.assertEqual(split[0],trace[0])
        self.assertEqual(split[2],{"op":"advance","frames":7})
        self.assertEqual(split[5:7],trace[2:4])
        self.assertEqual(split[7],{"op":"snapshot","name":"t10"})
        self.assertEqual(split[-2],{"op":"clear"})
        self.assertEqual(sum(e.get("frames",0) for e in split),15)
        with self.assertRaises(Problem):
            iv.sample_steps(trace,[16])

    def test_single_frame_and_event_instants(self):
        ivr = {"start":7,"focus":7,"end":7,"markers":[],"events":[]}
        self.assertEqual(iv.times(ivr),[7])
        ivr.update(start=0,end=45,markers=[{"tick":18}],events=[{"tick":20}])
        self.assertEqual(iv.times(ivr),[0,6,7,8,18,20,45])

    def test_same_final_state_does_not_hide_intermediate_drift(self):
        def samples(value):
            return [{"scene":"scenes/main.json","tick":i,"generation":1,"frame":i,"seed":17,
                     "snapshot":{"state":{"opening":v}}} for i,v in enumerate([0,value,1])]
        with self.assertRaises(Problem) as exc:
            iv.compare_samples(samples(.4),samples(.6))
        self.assertEqual(exc.exception.code,"state_drift")
        self.assertEqual(exc.exception.details["tick"],1)

    def test_identical_scene_frames_after_restart_are_distinct(self):
        before = [{"scene":"scenes/main.json","tick":17,"generation":1,"frame":3,"seed":5,"snapshot":{}}]
        after = [{**before[0],"generation":2}]
        with self.assertRaises(Problem) as exc:
            iv.compare_samples(before,after)
        self.assertEqual(exc.exception.code,"anchor_mismatch")
        self.assertEqual(exc.exception.details["field"],"generation")
