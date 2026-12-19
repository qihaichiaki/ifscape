"""Interval boundaries, ordered input and mid-clip drift."""
import unittest

from toolchain.inspection import intervals as iv
from toolchain.projects.project import Problem


class IntervalTests(unittest.TestCase):
    def test_solid_sprite_surface_still_binds_to_exact_object_and_layer(self):
        point = [80, 45]
        surface = {"kind": "sprite", "texture": "", "layer": -1, "world": point, "local": [0, 0], "sample": point}
        mark = {"tick": 2, "to": point, "hit": {"surface": surface, "id": "box"}}
        view = {"hidden": [], "camera2d": {"center": point, "zoom": 1}}
        sprite = {"layer": -1, "texture": ""}

        def check(body):
            iv.verify_surface(mark, view, {"box": {"visible": True, "sprite": body}}, [160, 90])

        iv.validate_surface(surface)
        check(sprite)
        for bad in (dict(sprite, texture="a.png"), dict(sprite, layer=1)):
            with self.subTest(bad=bad), self.assertRaises(Problem):
                check(bad)
        for value in (None, "../private", "C:/game", "/settings", False):
            with self.subTest(texture=value), self.assertRaises(Problem):
                iv.validate_surface(dict(surface, texture=value))
        with self.assertRaises(Problem):
            iv.validate_surface(dict(surface, kind="mesh", model="", depth=0, world=[0, 0, 0], local=[0, 0, 0]))

    def test_screen_regions_preserve_screen_coordinates_and_draw_order(self):
        design = [320,180]
        region = {"layer":3, "order":1, "bounds":[64,10,20,40]}
        sample = {"regions":{"fox":region},"entities":{}}
        view = {"origin":"game"}
        hit = {"id":"fox","bounds":region["bounds"],"surface":None,"region":{"layer":3,"order":1}}
        point = {"tick":12,"to":[75,25],"hit":hit}
        box = {"tick":12,"from":[100,60],"to":[70,20],
               "regions":[{"id":"fox","layer":3,"order":1,"area":420}]}
        iv.verify_regions(point, view, sample, design)
        iv.verify_regions(box, view, sample, design)
        for mark, v, state in ((point,{"origin":"scene"},sample), (point,view,{"entities":{}}),
                               (point,view,dict(sample,entities={"fox":{}})),
                               (dict(point,to=[100,20]),view,sample), (dict(box,to=[80,21]),view,sample),
                               (point,view,dict(sample,regions={"fox":dict(region,order=0)}))):
            with self.assertRaises(Problem) as exc:
                iv.verify_regions(mark, v, state, design)
            self.assertEqual(exc.exception.code,"anchor_mismatch")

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
