"""Partition ownership, sparse writeback and qualified source resolution."""

from copy import deepcopy
from itertools import product
from math import radians, tan
import shutil
import unittest
from unittest.mock import Mock, patch

from apps.studio.partitions import SceneIndex, frame_cell
from apps.studio.document import Document
from apps.studio.resources import check_history
from apps.studio.session import Session
from toolchain.assets.mesh import cross, dot, sub, unit
from apps.studio.tests.environment import ROOT, studio_home
from toolchain.build.identity import identify
from toolchain.projects.project import Problem, Project, read_object, write_json

MAIN = "scenes/main.json"
PIER = "scenes/港/栈桥.json"
PORT = "scenes/港/入口.json"
TIMBER = "assets/kits/arch.prefab.json"
QUALIFIED = "北.1/arch/lamp"


def fixture(work):
    path = work / "game"
    shutil.copytree(ROOT / "templates/basic3d", path)
    project = Project.load(str(path))
    (path / project.game["script"]).write_text(
        "return {start=function(c) c.state={} end, update=function(c) end}", encoding="utf-8"
    )

    def block(x, y, z, w, h, d, color="#b35937"):
        return {"position": [x, y, z], "scale": [w, h, d], "mesh": {"model": "@cube", "color": color}}

    lamp = block(0, 2.24, 0, 0.48, 0.68, 0.48, "#ffc573")
    lamp["mesh"]["emissive"] = 2.2
    lamp["light"] = {"color": "#ff9e4a", "intensity": 6, "range": 3}
    arch = dict(
        left=block(-1.34, 1.37, 0, 0.28, 2.8, 0.28),
        right=block(1.34, 1.37, 0, 0.28, 2.8, 0.28),
        beam=block(0, 2.67, 0, 3.65, 0.22, 0.34),
        lintel=block(0, 2.9, 0, 4.1, 0.35, 0.85, "#253448"),
        trim=block(0, 3.07, 0, 4.34, 0.07, 0.96, "#ba8850"),
        lamp=lamp,
    )
    write_json(path / TIMBER, {"children": arch})
    modules = {"Gate": {"source": TIMBER}}
    camera = {"eye": [0, 4.4, 12], "target": [0, 1.4, 0], "fov": 43}
    deck = [{"id": f"plank.{i}", **block(0, -0.12, (i - 4) * 0.52, 7.94, 0.23, 0.49, "#513a37")} for i in range(9)]
    write_json(
        path / PIER,
        {"name": "栈桥", "prefabs": modules, "camera3d": camera, "entities": [{"id": "arch", "prefab": "Gate"}, *deck]},
    )
    write_json(path / PORT, {"name": "入口", "camera3d": camera, "entities": []})
    cells = [
        {"id": name, "origin": [x, 0, 0], "scene": PIER, "center": [0, 1, 0], "size": [7.8, 3, 4.8]}
        for name, x in (("北.1", -4), ("南", 4), ("远", 32))
    ]
    write_json(
        path / MAIN,
        {
            "name": "灯桥",
            "camera3d": camera,
            "environment": {
                "sky": "#1e2952",
                "horizon": "#c26b6a",
                "ground": "#172233",
                "ambient": "#8a9ed4",
                "sun": "#ffd1a0",
                "direction": [0.5, 0.4, 0.4],
                "intensity": 1.2,
                "bloom": 0.34,
            },
            "partition": {"follow": "arch/lamp", "loadDistance": 7, "cells": cells},
            "prefabs": modules,
            "entities": [
                {"id": "arch", "prefab": "Gate", "position": [0, 0, -2]},
                {"id": "water", **block(0, -0.6, 0, 120, 0.2, 120, "#194f60")},
            ],
        },
    )
    return project


class Partitions(unittest.TestCase):
    def setUp(self):
        self.project = fixture(studio_home(self))
        self.root = self.project.path
        self.s = Session(self.project)
        self.spec = read_object(self.root / MAIN)["partition"]
        self.before = {name: (self.root / name).read_bytes() for name in (MAIN, PIER, PORT, TIMBER)}

    def op(self, op, **args):
        s = self.s
        return s.request(
            {"op": op, "args": args, "v": 1, "session": s.id, "copy": s.project.copy_id, "base": s.revision}
        )

    def edit(self, value):
        return self.op("edit", path="/partition", value=value)

    def save(self):
        return self.op("save", stamp=self.s.stamp, content=self.s.doc.content)

    def test_host_framing_is_reversible_navigation(self):
        initial = self.s.doc.content
        spec = deepcopy(self.spec)
        spec["cells"][-1].update(origin=[3000, 10, -5000], center=[2, 3, -4], size=[160, 12, 40])
        self.edit(spec)
        original = self.op("view", mode="game", solo=["arch"], camera={"focus": 8}, previewCells=False)
        frame = self.op("view", frameCell="远")
        self.assertEqual(frame["editorCamera"]["target"], [3002, 13, -5004])
        self.assertEqual(frame["editorCamera"]["focus"], 0)
        self.assertEqual(frame["cellFocus"], "远")
        self.assertEqual(frame["view"]["solo"], [])
        self.assertEqual(frame["view"]["mode"], "scene")
        self.assertTrue(frame["view"]["clearFog"] and frame["view"]["previewCells"])
        for args in (dict(frameCell="已删"), dict(frameCell=False), dict(frameCell="南", mode="game")):
            with self.assertRaises(Problem):
                self.op("view", **args)
            self.assertEqual(frame["view"], self.s.view)
        self.op("view", grid=False)
        self.op("view", frameCell="南")
        self.assertFalse(self.s.view["clearFog"])
        self.assertEqual(self.s.doc.content, original["content"])
        self.op("undo")
        self.assertIsNone(self.op("scene.open", scene=PIER)["cellFocus"])
        self.assertEqual(self.op("scene.open", scene=MAIN)["cellFocus"], "南")
        back = self.op("view", frameCell=None)
        self.assertEqual(back["view"], dict(original["view"], grid=False))
        self.assertIsNone(back["cellFocus"])
        self.assertEqual(back["gameCamera"], original["gameCamera"])
        self.assertEqual(back["content"], initial)
        self.assertEqual(read_object(self.root / MAIN)["partition"], self.spec)
        with self.assertRaises(Problem):
            self.op("view", frameCell=None)

    def test_fit_all_cell_corners_in_tall_and_wide_hosts(self):
        row = dict(center=[-2, 5, 1], size=[66, 45, 120])
        for ortho, aspect in product((True, False), (0.5, 2.0)):
            initial = dict(self.s.editor_camera, eye=[3, 6, 8], ortho=ortho, far=15, near=4)
            cam, distance = frame_cell(row, initial, aspect)
            front = unit(sub(cam["target"], cam["eye"]))
            right = unit(cross(front, cam["up"]))
            up = cross(right, front)
            for point in product((-33, 33), (-22.5, 22.5), (-60, 60)):
                z = distance + dot(point, front)
                self.assertLess(cam["near"], z)
                self.assertLess(z, cam["far"])
                extent = cam["height"] / 2 if ortho else z * tan(radians(cam["fov"]) / 2)
                self.assertLess(abs(dot(point, up)), extent)
                self.assertLess(abs(dot(point, right)), extent * aspect)
            point, _ = frame_cell({}, initial, aspect)
            self.assertEqual(point["target"], [0, 0, 0])
            self.assertGreater(point["height"], 4)

    def test_qualified_provenance_is_not_a_write_target(self):
        root = self.op("source", id="arch/lamp")
        self.assertEqual(root["origin"], "scene")
        source = self.op("source", id=QUALIFIED)
        self.assertEqual(source["origin"], "partition")
        self.assertFalse(source["present"])
        self.assertEqual(source["source"]["scene"], PIER)
        self.assertEqual(source["source"]["path"], root["path"])
        self.assertEqual(source["source"]["instance"]["root"], "arch")
        self.assertEqual(self.op("source", id="远/not-found")["source"]["origin"], "missing")
        self.assertEqual(self.op("source", id="north/arch/lamp")["origin"], "missing")
        live = {"cell": source["cell"]}
        self.s.runtime = {"scene": MAIN, "content": self.s.doc.content, "entities": {QUALIFIED: live}}
        self.assertTrue(self.op("source", id=QUALIFIED)["present"])
        self.op("select", id=QUALIFIED)
        with self.assertRaises(Problem) as caught:
            self.op("edit", path="/entities/北.1~1arch~1lamp/position", value=[1, 2, 3])
        self.assertEqual(caught.exception.code, "generated_entity")
        live["cell"] = dict(source["cell"], scene=PORT)
        self.assertEqual(self.op("source", id=QUALIFIED)["origin"], "runtime")
        self.assertFalse(self.s.doc.diff())

    def test_graph_is_lazy_and_respects_dirty_edits(self):
        self.assertNotIn("partitions", self.op("scenes"))
        row = self.op("scenes", partitions=True)["partitions"][MAIN]
        self.assertEqual(row["sources"][PIER], {"first": "北.1", "count": 3})
        with patch("apps.studio.partitions.parse_object", side_effect=AssertionError("reparsed")):
            self.op("edit", path="/entities/arch/position", value=[0, 1, 0])
            self.edit(dict(self.spec, cells=self.spec["cells"][1:]))
        self.assertEqual(self.op("scenes", partitions=True)["partitions"][MAIN]["sources"][PIER]["count"], 2)
        self.op("undo")
        self.assertEqual(self.op("scenes", partitions=True)["partitions"][MAIN], row)

    def test_native_query_samples_the_current_frame_and_drops_stale_selection(self):
        cell = self.op("source", id=QUALIFIED)["cell"]
        self.s.runtime = {"scene": MAIN, "content": self.s.doc.content, "playing": True, "entities": {}}
        actual = {**self.s.runtime, "frame": 73, "entities": {QUALIFIED: {"cell": cell}}}
        with patch.object(self.s, "native", Mock()) as player:
            player.inspect.return_value = actual
            result = self.op("source", id=QUALIFIED)
            self.assertEqual(result["instant"]["frame"], 73)
            self.assertTrue(result["present"])
            player.inspect.assert_called_once_with()
        self.s.runtime = {**actual, "playing": False}
        self.op("select", id=QUALIFIED)
        self.spec["cells"][0]["scene"] = PORT
        self.edit(self.spec)
        self.assertFalse(self.s.selection)
        self.assertEqual(self.op("source", id=QUALIFIED)["source"]["origin"], "missing")

    def test_undo_recovery_and_stale_files(self):
        spec = deepcopy(self.spec)
        spec["cells"][2].update(origin=[0, 3, 0], size=[0, 0, 0], center=[-3, 0, 1])
        self.edit(spec)
        changes = self.op("diff")["changes"]
        self.assertEqual(changes, [{"file": MAIN, "path": "/partition", "before": self.spec, "value": spec}])
        other = Session(self.project)
        other.doc.edit({"changes": changes}, "recovery", recovery=True)
        self.assertEqual(other.doc.docs, self.s.doc.docs)
        self.save()
        self.assertEqual(read_object(self.root / MAIN)["partition"], spec)
        self.edit(None)
        self.save()
        self.assertNotIn("partition", read_object(self.root / MAIN))
        self.op("undo")
        self.op("undo")
        self.save()
        for file, raw in self.before.items():
            self.assertEqual((self.root / file).read_bytes(), raw)
        self.edit(spec)
        (self.root / PIER).write_bytes(self.before[PIER] + b"\n")
        with self.assertRaises(Problem) as exc:
            self.save()
        self.assertEqual(exc.exception.code, "source_conflict")
        self.assertEqual((self.root / MAIN).read_bytes(), self.before[MAIN])

    def test_media_budget_is_integer_and_preserves_inheritance(self):
        self.assertEqual(self.op("scenes", partitions=True)["partitions"][MAIN]["prefetchMiB"], 64)
        for value in (-1, 0.125, True, 513):
            with self.assertRaises(Problem):
                self.edit(dict(self.spec, prefetchMiB=value))
        for value in (0, 512):
            self.edit(dict(self.spec, prefetchMiB=value))
            self.save()
            self.assertEqual(read_object(self.root / MAIN)["partition"]["prefetchMiB"], value)
            self.assertEqual(self.op("scenes", partitions=True)["partitions"][MAIN]["prefetchMiB"], value)
        self.edit(self.spec)
        self.save()
        self.assertEqual((self.root / MAIN).read_bytes(), self.before[MAIN])

    def test_reject_invalid_before_mutation(self):
        cell = self.spec["cells"][0]
        for value in (
            [],
            {},
            {"cells": [cell, cell]},
            {"cells": [dict(cell, id="arch")]},
            {"cells": [dict(cell, size=[0, -1, 0])]},
            {"cells": [dict(cell, scene=MAIN)]},
            {"cells": [dict(cell, scene="scenes/../game.json")]},
            dict(self.spec, keepDistance=3),
        ):
            with self.subTest(value=value):
                with self.assertRaises(Problem):
                    self.edit(value)
        self.assertFalse(self.s.doc.diff())
        self.assertFalse(self.s.doc.undo)

    def test_cannot_turn_an_existing_child_into_a_host(self):
        with self.assertRaises(Problem):
            Document(self.project, PIER).edit({"path": "/partition", "value": {"cells": []}}, "cli")
        self.op("scene.open", scene=PIER)
        with self.assertRaises(Problem) as exc:
            self.edit({"cells": []})
        self.assertEqual(exc.exception.code, "nested_partition")
        self.assertFalse(self.s.doc.diff())
        self.op("scene.open", scene=PORT)
        self.edit({"cells": [{"id": "pier", "scene": PIER}]})
        self.save()
        self.assertIn(PORT, self.op("scenes", partitions=True)["partitions"])
        self.assertEqual((self.root / PIER).read_bytes(), self.before[PIER])

    def test_reload_rechecks_reverse_edges_in_undone_edits(self):
        self.op("scene.open", scene=PORT)
        self.edit({"cells": []})
        self.op("undo")
        main = read_object(self.root / MAIN)
        main["partition"]["cells"].append({"id": "entrance", "scene": PORT})
        write_json(self.root / MAIN, main)
        index = SceneIndex(self.project, identify(self.project))
        with self.assertRaises(Problem) as exc:
            check_history(self.s.doc, set(), scene_index=index, graph_changed=True)
        self.assertEqual(exc.exception.code, "history_conflict")
        self.assertFalse(self.s.doc.diff())

    def test_reload_rechecks_restore_of_a_saved_removal(self):
        self.edit(None)
        self.save()
        parent = read_object(self.root / PORT)
        parent["partition"] = {"cells": [{"id": "hall", "scene": MAIN}]}
        write_json(self.root / PORT, parent)
        index = SceneIndex(self.project, identify(self.project))
        with self.assertRaises(Problem) as exc:
            check_history(self.s.doc, set(), scene_index=index, graph_changed=True)
        self.assertEqual(exc.exception.code, "history_conflict")
