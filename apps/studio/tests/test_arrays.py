"""A proposed layout is a pure query until it becomes one scene edit."""

from math import isclose
import unittest

from apps.studio.session import Session
from apps.studio.tests.environment import studio_home
from apps.studio.tests.test_partitions import fixture, MAIN, TIMBER
from apps.studio.transforms import pose
from toolchain.projects.project import Problem, read_object

GRID = {"columns": 16, "rows": 16, "columnStep": [6, 0, 0], "rowStep": [0, 0.25, 3]}


class Arrays(unittest.TestCase):
    def setUp(self):
        self.game = fixture(studio_home(self))
        self.scene = self.game.path / MAIN
        self.s = Session(self.game)

    def op(self, op, *, ui=False, revision=None, **args):
        s = self.s
        return s.request(
            {
                "op": op,
                "session": s.id,
                "copy": self.game.copy_id,
                "args": args,
                "v": 1,
                "base": s.revision if revision is None else revision,
            },
            "ui" if ui else "cli",
        )

    def save(self):
        self.op("save", stamp=self.s.stamp, content=self.s.doc.content)

    def test_grid_groups_preview_writeback_and_undo(self):
        source = (self.game.path / TIMBER).read_bytes()
        self.op("edit", path="/entities/arch~1lamp/light/intensity", value=19)
        before = self.op("select", id="arch")
        args = {"ids": ["arch"], "grid": GRID}
        plan = self.op("plan", copy=args)
        ui = self.op("plan", copy=args, ui=True)
        self.assertEqual(before["revision"], self.s.revision)
        self.assertEqual(before["content"], self.s.doc.content)
        self.assertNotIn("sites", plan)
        self.assertNotIn("additions", ui)
        self.assertEqual(ui["pattern"], plan["pattern"])
        self.assertEqual(ui["pattern"]["copies"], 255)
        self.assertEqual(ui["pattern"]["nodes"], 255 * 7)
        self.assertEqual(ui["visualCount"], 255 * 7)
        self.assertEqual(len(ui["sites"]), 255)
        self.assertEqual(len(ui["visuals"]), 9 * 7)
        # No orphaned children. Both ends and distant rows are drawn.
        seen = {item["id"] for item in ui["visuals"]}
        self.assertIn("arch_02/lamp", seen)
        self.assertIn("arch_256/lamp", seen)
        for row in ui["visuals"]:
            if row.get("parent"):
                self.assertIn(row["parent"], seen)
            if row["id"].endswith("/lamp"):
                self.assertEqual(row["light"]["intensity"], 19)
        result = self.op("compose", copy=args)
        self.assertEqual(result["pattern"], plan["pattern"])
        self.assertEqual(result["selectedIds"], ["arch_256"])
        self.assertEqual(result["created"], [r["id"] for r in plan["additions"]])
        for i, key in enumerate(result["created"], 1):
            actual = self.s.doc.rows[key]
            self.assertEqual(actual["position"], [6 * (i % 16), 0.25 * (i // 16), 3 * (i // 16) - 2])
            self.assertEqual(actual["children"], {"lamp": {"light": {"intensity": 19}}})
        self.assertEqual(self.op("undo")["content"], before["content"])
        self.assertEqual(self.s.selected_ids, ["arch"])
        self.assertEqual(self.op("redo")["content"], result["content"])
        self.save()
        saved = read_object(self.scene)
        self.assertEqual(saved["entities"][-1]["id"], "arch_256")
        self.assertEqual((self.game.path / TIMBER).read_bytes(), source)
        self.op("undo")
        self.save()
        self.assertEqual(len(read_object(self.scene)["entities"]), 2)

    def test_oversized_groups_keep_late_parent_and_refresh_after_membership_changes(self):
        children = [{"id": f"leg{i}", "source": "@cube", "parent": "stand"} for i in range(63)]
        self.op("compose", add=[*children, {"id": "stand", "source": "@cube"}])
        args = {"ids": ["stand"], "grid": {**GRID, "columns": 3, "rows": 1}}
        before = self.op("plan", ui=True, copy=args)
        self.assertEqual(before["visualCount"], 128)
        self.op("compose", add=[{"id": "lamp", "source": "@point", "parent": "stand"}])
        ui = self.op("plan", ui=True, copy=args)
        self.assertEqual(ui["visualCount"], 130)
        self.assertEqual(len(ui["visuals"]), 64)
        self.assertEqual(ui["visuals"][0]["id"], "stand_02")
        self.assertTrue(all(v["parent"] == "stand_02" for v in ui["visuals"][1:]))
        self.op("undo")
        self.assertEqual(self.op("plan", ui=True, copy=args)["visuals"], before["visuals"])

    def test_bends_rotate_group_at_last_selected_pivot(self):
        self.op(
            "compose",
            add=[
                {"source": "@cube", "id": "leg", "position": [-1, 0, -2], "rotation": [20, 0, 0]},
                {"source": "@sphere", "id": "tip", "parent": "leg", "position": [0, 1, 0]},
            ],
        )
        route = {"points": [[0, 0, 1], [6, 0, 1]], "spacing": 3, "align": True}
        args = {"ids": ["leg", "arch"], "path": route}
        before = self.s.revision
        shape = self.op("compose", copy=args)["pattern"]
        self.assertEqual(shape["pivot"], "arch")
        self.assertEqual(shape["length"], 9)
        self.assertEqual(shape["copies"], 3)
        for i in (2, 3, 4):
            x = (i - 2) * 3
            row = self.s.doc.rows[f"leg_0{i}"]
            self.assertEqual(row["position"], [x, 0, 2])
            self.assertEqual(row["rotation"], [20, 90, 0])
            self.assertEqual(self.s.doc.rows[f"tip_0{i}"]["parent"], f"leg_0{i}")
            self.assertEqual(self.s.doc.rows[f"tip_0{i}"]["position"], [0, 1, 0])
            self.assertEqual(self.s.doc.rows[f"arch_0{i}"]["position"], [x, 0, 1])
        with self.assertRaises(Problem):
            self.op("compose", copy=args, revision=before)
        self.assertEqual(self.s.revision, before + 1)

    def test_spacing_across_vertices_slope_and_seam(self):
        def sites(**options):
            return self.op("plan", ui=True, copy={"ids": ["arch"], "path": options})["sites"]

        self.assertEqual(
            sites(points=[[0, 3, 2], [6, 3, 2]], spacing=2),
            [[0, 1.2, -0.4], [0, 2.4, 1.2], [1, 3, 2], [3, 3, 2], [5, 3, 2]],
        )
        box = [[0, 0, 2], [4, 0, 2], [4, 0, -2]]
        self.assertEqual(sites(points=box, spacing=4, closed=True, align=True), box)
        self.assertEqual(sites(points=[[0, 6, -2]], spacing=3), [[0, 3, -2], [0, 6, -2]])
        self.assertEqual(len(sites(points=[[0.3, 0, -2]], spacing=0.1)), 3)

    def test_parent_space_and_impossible_rigid_turn(self):
        self.op(
            "compose",
            add=[
                {"id": "anchor", "source": "@cube", "position": [0, 0, -2], "rotation": [0, 90, 0], "scale": [2, 2, 3]},
                {"id": "post", "source": "@cube", "parent": "anchor"},
            ],
        )
        route = {"points": [[0, 0, 0], [2, 0, 0]], "spacing": 2, "align": True}
        args = {"ids": ["post"], "path": route}
        with self.assertRaises(Problem) as exc:
            self.op("compose", copy=args)
        self.assertEqual(exc.exception.code, "incompatible_scale")
        self.op("edit", path="/entities/anchor/scale", value=[2, 3, 2])
        ui = self.op("plan", ui=True, copy=args)
        self.assertEqual([v["parent"] for v in ui["visuals"]], ["anchor", "anchor"])
        self.op("compose", copy=args)
        post = self.s.doc.rows["post_03"]
        self.assertEqual(post["parent"], "anchor")
        p, _, axes = pose(self.s.doc.current["entities"], "post_03", {})
        self.assertTrue(all(isclose(x, y, abs_tol=1e-7) for x, y in zip(p, [2, 0, 0])))
        self.assertAlmostEqual(axes[2][2], -1)

    def test_bad_patterns_are_atomic(self):
        grid = {"ids": ["arch"], "grid": GRID}
        line = {"points": [[2, 0, -2]], "spacing": 2}
        errors = [
            {**grid, "step": [1, 0, 0]},
            {**grid, "count": 1},
            {**grid, "path": line},
            {**grid, "ids": ["北.1/arch"]},
            {**grid, "ids": ["arch/lamp"]},
            *[
                {**grid, "grid": {**GRID, **v}}
                for v in (
                    {"columns": True},
                    {"rows": 65},
                    {"rows": 12345},
                    {"rowStep": [0, 0, 0]},
                    {"columnStep": [0, -1, -12]},
                    {"rows": 1, "columns": 1},
                    {"rows": 3.4},
                )
            ],
            *[
                {"ids": ["arch"], "path": {**line, **v}}
                for v in (
                    {"points": []},
                    {"spacing": 0.000001},
                    {"spacing": 4},
                    {"align": 1},
                    {"closed": True},
                    {"spacing": float("nan")},
                    {"points": [[-1, True, 1]]},
                    {"points": [[0, 0, -2]]},
                    {"points": [[0, 2, -2]], "align": True},
                    {"points": [[8, 0, 1]] * 129},
                )
            ],
        ]
        for copy in errors:
            with self.subTest(copy=copy), self.assertRaises(Problem):
                self.op("compose", copy=copy)
        self.assertEqual(self.op("state")["dirty"], False)
        self.assertEqual(self.op("describe")["arrays"]["limits"]["nodes"], 4096)
        self.assertEqual(self.op("compose", copy={"ids": ["arch"], "path": line})["created"], ["arch_02"])
