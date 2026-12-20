"""Cross-tile authoring is deterministic, additive, and rooted in this project."""

from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from apps.studio.session import Session
from apps.studio import composition, instance_bake, terrain_tiles
from apps.studio.tests.environment import studio_home
from apps.studio.tests.terrain_fixture import fixture, HEIGHT, MAIN, RECIPE
from toolchain.assets import terrain
from toolchain.projects.project import Problem, read_object, write_json


HILL = dict(tool="raise", amount=1.5, radius=4, points=[[0, 0]])
SNOW = dict(tool="paint", layer="峰顶", radius=2, points=[[-2, 0], [2, 0]])


class TerrainSculpt(TestCase):
    def setUp(self):
        self.project = fixture(studio_home(self))
        self.root = self.project.path
        self.value = read_object(self.root / RECIPE)

    def load(self, partition=False, legacy=False):
        if partition:
            self.value["partition"] = dict(loadDistance=90)
            write_json(self.root / RECIPE, self.value)
        plan = terrain.plan(self.project, RECIPE, self.value, scene=MAIN, out="scenes/ridge")
        terrain.publish(plan)
        if legacy:
            (self.root / terrain.origin_file(plan.out)).unlink()
        self.s = Session(self.project)
        self.s.open_scene(dict(scene="scenes/ridge/main.json"))

    def op(self, op="sculpt", *, actor="cli", **args):
        s = self.s
        return s.request(
            dict(v=1, session=s.id, copy=s.project.copy_id, base=s.revision, op="terrain." + op, args=args), actor
        )

    def changed(self, **params):
        with self.assertRaises(Problem) as caught:
            self.op("derive", **params)
        self.assertIn(caught.exception.code, ("source_conflict", "stale_preview", "exists"))

    def test_determinism_undo_and_alternative_paths(self):
        self.load()
        original = self.op(keep=True, samples=[[0, 0]])
        draft = original["draft"]
        grid = self.s.terrain_draft.grid
        before = [
            v.copy() for v in (grid.surface.height, grid.surface.normal, grid.surface.weights, grid.surface.paint)
        ]

        def trial(*rows):
            return self.op(draft=draft, strokes=list(rows), samples=[[0, 0]])

        initial = original["samples"][0]["position"][1]
        work = trial(HILL, SNOW)
        self.assertEqual(len(work["dirty"]), 4)
        self.assertAlmostEqual(work["samples"][0]["position"][1], initial + 1.5, places=3)
        self.assertEqual(work["samples"][0]["layers"], [0, 0, 0, 1])
        paint = grid.surface.paint.copy()
        trial(HILL, dict(SNOW, points=[[-2, 0], [0, 0], [1, 0], [2, 0]]))
        self.assertTrue((grid.surface.paint == paint).all())
        erase = dict(tool="erase", radius=3, points=[[0, 0]])
        restored = trial(HILL, SNOW, erase)
        self.assertEqual(restored["samples"], trial(HILL)["samples"])
        flat = dict(tool="flatten", height=4, radius=2, points=[[0, 0]])
        self.assertAlmostEqual(trial(flat)["samples"][0]["position"][1], 4, places=3)
        trial(flat, dict(tool="smooth", radius=4, points=[[0, 0]]), dict(HILL, tool="lower"))
        self.assertEqual(trial(HILL, SNOW)["ticket"], work["ticket"])
        for args in (
            dict(HILL, points=[[65, 0]]),
            dict(HILL, points=[[0, 0]] * 8193),
            dict(HILL, layer="岩壁"),
            dict(SNOW, layer="无"),
            dict(SNOW, strength=1.2),
            dict(flat, height=19),
        ):
            with self.assertRaises(Problem):
                trial(args)
        self.assertEqual(self.s.terrain_draft.ticket, work["ticket"])
        cleared = trial()
        self.assertEqual(cleared["authored"], 0)
        self.assertFalse(cleared["dirty"])
        for old, new in zip(
            before, (grid.surface.height, grid.surface.normal, grid.surface.weights, grid.surface.paint)
        ):
            self.assertTrue((old == new).all())
        self.assertFalse(self.op("view", release=True, draft="different")["released"])
        self.assertTrue(self.op("view", release=True, draft=draft)["released"])
        with self.assertRaises(Problem):
            trial(HILL)

    def test_incremental_save_matches_fresh_rebuild(self):
        self.load(partition=True)
        first = "scenes/ridge/0_0.json"
        cell = read_object(self.root / first)
        cell["entities"].append(dict(id="other", position=[0, 1, 0]))
        write_json(self.root / first, cell)
        self.s = Session(self.project)
        strokes = [HILL, SNOW, dict(tool="smooth", radius=2, points=[[0, 0]])]
        args = dict(strokes=strokes, scene="scenes/ridge/main.json", out="scenes/path")
        reply = self.op(**args, keep=True, preview=True)
        self.assertTrue(reply["image"].startswith("data:image/png;base64,"))
        self.assertEqual(reply["ticket"], self.op(**args)["ticket"])
        originals = {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        with patch("apps.studio.terrain_tiles.tile_geometry", wraps=terrain_tiles.tile_geometry) as make:
            saved = self.op("derive", **args, draft=reply["draft"], ticket=reply["ticket"])["terrain"]
            self.assertEqual(make.call_count, 4)
        self.assertEqual((saved["rebuilt"], saved["reused"]), (4, 4))
        history = read_object(self.root / saved["strokes"])
        self.assertEqual(history, dict(strokes=strokes, scene="scenes/ridge/main.json", recipe=RECIPE))
        self.assertTrue(all(p.read_bytes() == old for p, old in originals.items()))
        self.assertIn("other", str(read_object(self.root / "scenes/path/0_0.json")))
        self.assertEqual(read_object(self.root / saved["entry"])["entities"][0]["id"], "marker")
        value = read_object(self.root / saved["recipe"])
        self.assertEqual(value["paint"], "paint.png")
        self.assertTrue(value["layers"][1]["relief"].startswith("art/"))
        plan = terrain.plan(self.project, saved["recipe"], value, scene=MAIN, out="scenes/reference")
        for name, raw in plan._files():
            if name.startswith("assets/terrain/reference/"):
                self.assertEqual((self.root / name.replace("reference", "path")).read_bytes(), raw, name)
        self.s = Session(self.project)
        test = self.op(scene=saved["entry"], strokes=[], samples=[[0, 0]])
        self.assertEqual(test["samples"][0]["layers"], [0, 0, 0, 1])
        self.assertEqual(test["recipe"], saved["recipe"])
        self.assertEqual(test["dirty"], [])

    def test_shared_strokes_are_only_a_proposal_until_applied(self):
        self.load()
        first = self.op(actor="ui", keep=True, strokes=[HILL])
        snapshot = self.op("strokes", samples=[[0, 0]])
        self.assertEqual(snapshot["plan"]["strokes"], [HILL])
        self.assertNotIn("draft", snapshot)
        self.assertEqual(snapshot["basis"], first["basis"])
        accepted = self.op("propose", basis=snapshot["basis"], append=[SNOW], label="雪线")
        proposal = accepted["terrainOffer"]["id"]
        response = self.op("strokes", proposal=proposal, samples=[[0, 0]])
        self.assertEqual(response["samples"], snapshot["samples"])
        self.assertEqual(response["plan"], snapshot["plan"])
        self.assertEqual(response["suggested"]["strokes"], [HILL, SNOW])
        self.assertEqual(response["revision"], snapshot["revision"])
        with self.assertRaisesRegex(Problem, "terrain.strokes"):
            self.op(keep=True, strokes=[SNOW])
        with self.assertRaises(Problem):
            self.op("propose", basis=snapshot["basis"], strokes=[])
        with self.assertRaises(Problem):
            self.op("propose", basis=snapshot["basis"], append=[dict(SNOW, layer="未知")], supersede=proposal)
        with self.assertRaises(Problem):
            self.op(draft=first["draft"], strokes=[])
        with self.assertRaisesRegex(Problem, "terrain.propose"):
            self.op("derive", out=first["out"], ticket=first["ticket"], strokes=[HILL])
        self.assertFalse(self.op("view", draft=first["draft"], release=True)["released"])
        host = SimpleNamespace(player=True, content=self.s.doc.content)
        with (
            patch.object(self.s, "native", host),
            patch("apps.studio.terrain_sculpt.render", side_effect=ValueError("frame lost")),
        ):
            with self.assertRaisesRegex(ValueError, "frame lost"):
                self.op("view", actor="ui", draft=first["draft"], ticket=first["ticket"], proposal=proposal)
        self.assertEqual(self.op("strokes", proposal=proposal, samples=[[0, 0]]), response)
        applied = self.op(actor="ui", draft=first["draft"], proposal=proposal, **response["suggested"])
        self.assertNotEqual(applied["basis"], snapshot["basis"])
        self.assertNotIn("terrainOffer", self.op("strokes"))
        with self.assertRaises(Problem):
            self.op("propose", basis=snapshot["basis"], append=[SNOW])
        changed = self.op("propose", basis=applied["basis"], strokes=[])
        self.op("propose", actor="ui", basis=applied["basis"], dismiss=changed["terrainOffer"]["id"])
        self.assertNotIn("terrainOffer", self.op("strokes"))
        self.assertEqual(self.op("strokes")["plan"]["strokes"], [HILL, SNOW])

    def test_selected_props_keep_their_original_clearance_without_moving_the_bridge(self):
        self.load()
        name = "scenes/ridge/main.json"
        path = self.root / name
        scene = read_object(path)
        terrain_y = terrain.plan(self.project, RECIPE, self.value).sample(0.21, -0.16)["position"][1]
        pivot = [0.21, terrain_y + 0.52, -0.16]
        scene["prefabs"] = {"Post": dict(mesh=dict(model="@cube"), position=pivot)}
        scene["entities"] += [
            dict(id="gate", prefab="Post"),
            dict(id="flag", parent="gate", position=[0, 2, 0], mesh=dict(model="@cube")),
            dict(id="bridge", position=[0, 4, 0], mesh=dict(model="@cube")),
            dict(id="player", mesh=dict(model="@cube"), body3d=dict(type="dynamic")),
        ]
        write_json(path, scene)
        self.s = Session(self.project)
        args = dict(scene=name, out="scenes/delta", strokes=[HILL])
        first = self.op(**args, keep=True)
        draft = first["draft"]
        props = first["contacts"]
        self.assertEqual((props["follow"], props["near"], props["total"]), ([], 1, 2))
        row = props["items"][0]
        self.assertEqual(row["id"], "gate")
        self.assertAlmostEqual(row["gap"], 0.02, places=6)
        self.assertEqual(self.s.terrain_draft.grid.contacts.item("flag"), row)
        for invalid in (["player"], ["flag"], ["gate", "gate"], ["terrain_0_0"], ["marker", 1], ["unknown"]):
            with self.assertRaises(Problem):
                self.op(**args, draft=draft, follow=invalid)
        self.assertEqual(self.s.terrain_draft.ticket, first["ticket"])
        follow = ["gate"]
        check = self.op(**args, draft=draft, follow=follow, contacts=dict(query="BRI", limit=1))
        self.assertEqual(check["contacts"]["items"][0]["id"], "bridge")
        self.assertNotEqual(check["ticket"], first["ticket"])
        with self.assertRaises(Problem):
            self.op("derive", **args, follow=[], draft=draft, ticket=check["ticket"])
        saved = self.op("derive", **args, follow=follow, draft=draft, ticket=check["ticket"])["terrain"]
        self.assertEqual(read_object(path), scene)
        self.assertEqual(read_object(self.root / saved["strokes"])["follow"], follow)
        after = read_object(self.root / saved["entry"])
        self.assertEqual(after["entities"][-3:], scene["entities"][-3:])
        self.assertEqual(after["prefabs"], scene["prefabs"])
        ground = terrain.plan(self.project, saved["recipe"], read_object(self.root / saved["recipe"])).sample(
            0.21, -0.16
        )["position"][1]
        self.assertAlmostEqual(after["entities"][-4]["position"][1], ground + 0.52, places=6)

    def test_batched_contact_heights_match_authoritative_surface_samples(self):
        self.load()
        self.op(strokes=[HILL], keep=True)
        from apps.studio.terrain_window import heights
        import numpy as np

        grid = self.s.terrain_draft.grid.surface
        rng = np.random.default_rng(81)
        x = np.r_[rng.uniform(-64, 64, 333), -64, 0, 64]
        z = np.r_[rng.uniform(-32, 32, 333), 32, 0, -32]
        expected = [grid.sample(float(a), float(b))["position"][1] for a, b in zip(x, z)]
        np.testing.assert_allclose(heights(grid, x, z), expected, rtol=0, atol=1e-6)

    def forest(self, partition=False):
        self.load(partition=partition)
        s = self.s
        scatter = dict(
            target="terrain_0_0/surface" if partition else "terrain_0_0",
            surface="terrain",
            strokes=[[[3, 8], [8, 8]]],
            radius=2.1,
            layer="草坡",
            minWeight=0.5,
            count=13,
            spacing=0.2,
            strict=True,
        )
        request = dict(copy=dict(ids=["marker"], scatter=scatter), instances={})
        reply = s.request(dict(v=1, session=s.id, copy=s.project.copy_id, op="plan", args=request))
        group = instance_bake.Candidate(s, dict(**request, ticket=reply["instanceDraft"]["ticket"]), "cli")
        for name, raw in [(group.file, group.payload), (group.author, group.recipe)]:
            file = self.root / name
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(raw)
        path = self.root / s.doc.scene
        scene = read_object(path)
        scene["entities"].append(dict(id=group.id, mesh=dict(**group.mesh, instances=group.file)))
        write_json(path, scene)
        self.s = Session(self.project)
        self.s.open_scene(dict(scene=s.doc.scene))
        return group

    def test_partition_brush_targets_the_host_and_verifies_touched_sources(self):
        self.load(partition=True)
        spec = dict(
            target="terrain_0_0/surface",
            surface="terrain",
            strokes=[[[-39, 2], [38, 2]]],
            radius=7,
            count=108,
            spacing=1,
            seed=941,
        )
        args = dict(copy={"ids": ["marker"], "scatter": spec})
        scene = self.s.doc.scene
        plan = composition.plan(self.s, args)
        info = plan["pattern"]["surface"]
        self.assertTrue(info["partitioned"])
        self.assertEqual(info["tiles"], 8)
        self.assertEqual(info["loaded"], 8)
        source = terrain.plan(self.project, RECIPE, self.value)
        for x, y, z in plan["sites"]:
            self.assertAlmostEqual(y, source.sample(x, z)["position"][1], places=5)
        self.op(strokes=[], keep=True)
        preview = composition.plan(self.s, args, terrain=self.s.terrain_draft.grid)
        self.assertEqual(preview["sites"], plan["sites"])
        self.assertEqual(scene, self.s.doc.scene)
        self.assertEqual(list(self.s.doc.rows), ["marker"])
        name = self.root / "scenes/ridge/0_0.json"
        name.write_bytes(name.read_bytes() + b"\n")
        with self.assertRaises(Problem) as changed:
            composition.plan(self.s, args)
        self.assertEqual(changed.exception.code, "source_conflict")

    def test_derived_grove_stays_editable_even_when_kept_in_place(self):
        group = self.forest()
        args = dict(strokes=[HILL], out="scenes/path")
        first = self.op(**args)
        self.assertEqual(first["groves"]["items"][0]["count"], 13)
        saved = self.op("derive", **args, ticket=first["ticket"])["terrain"]
        self.s = Session(self.project)
        self.s.open_scene(dict(scene=saved["entry"]))
        here = instance_bake.read(self.s, {"id": group.id})
        self.assertNotEqual(here["file"], group.file)
        self.assertEqual((self.root / here["file"]).read_bytes(), group.payload)
        self.assertEqual((self.root / group.author).read_bytes(), group.recipe)

    def test_replant_in_a_partitioned_world_remains_editable(self):
        group = self.forest(partition=True)
        args = dict(strokes=[dict(HILL, points=[[5, 8]], radius=8)], replant=[group.id], out="scenes/path")
        check = self.op(**args, keep=True)
        self.assertEqual(check["groves"]["items"][0]["placed"], 13)
        payload = self.s.terrain_draft.grid.groves.replanted[group.id]
        self.assertNotEqual(payload, group.payload)
        saved = self.op("derive", **args, draft=check["draft"], ticket=check["ticket"])["terrain"]
        self.s = Session(self.project)
        self.s.open_scene(dict(scene=saved["entry"]))
        placed = instance_bake.read(self.s, {"id": group.id})
        self.assertEqual((self.root / placed["file"]).read_bytes(), payload)
        check = composition.plan(self.s, dict(copy=placed["copy"]))
        self.assertEqual(check["pattern"]["copies"], 13)
        self.assertTrue(check["pattern"]["surface"]["partitioned"])
        self.assertEqual((self.root / group.file).read_bytes(), group.payload)

    def test_replant_rejects_no_sites_and_conflicts_without_destroying_last_preview(self):
        group = self.forest()
        args = dict(strokes=[dict(HILL, points=[[5, 8]], radius=8)], replant=[group.id], out="scenes/path")
        check = self.op(**args, keep=True)
        draft = check["draft"]
        self.assertEqual(check["groves"]["items"][0]["placed"], 13)
        old = self.s.terrain_draft
        data = old.grid.groves.replanted[group.id]
        self.assertNotEqual(data, group.payload)
        with self.assertRaises(Problem):
            self.op(draft=draft, replant=["marker"], strokes=[])
        with self.assertRaises(Problem):
            self.op(draft=draft, strokes=[dict(SNOW, points=[[5, 8]], radius=10, hardness=1)])
        self.assertEqual(old.ticket, check["ticket"])
        self.assertEqual(old.grid.groves.replanted[group.id], data)
        self.assertEqual(old.strokes, args["strokes"])
        self.assertEqual(old.grid.surface.sample(5, 8), self.op(**args, samples=[[5, 8]])["samples"][0])
        (self.root / group.author).write_bytes(group.recipe + b"\n")
        with self.assertRaises(Problem) as caught:
            self.op("derive", **args, draft=draft, ticket=check["ticket"])
        self.assertEqual(caught.exception.code, "recipe_conflict")
        self.assertFalse((self.root / "scenes/path").exists())
        self.assertEqual((self.root / group.file).read_bytes(), group.payload)

    def test_author_override_persists_when_visually_identical(self):
        self.load()
        args = dict(strokes=[dict(tool="paint", layer="河床", points=[[0, 0]], radius=0.2)], out="scenes/fixed")
        trial = self.op(**args)
        self.assertEqual(trial["authored"], 4)
        self.assertEqual(trial["dirty"], [])
        published = self.op("derive", **args, ticket=trial["ticket"])["terrain"]
        self.assertEqual(published["rebuilt"], 0)
        self.assertEqual(read_object(self.root / published["recipe"])["paint"], "paint.png")

    def test_remote_camera_groups_and_sparse_comparison(self):
        from apps.studio.terrain_window import Camera, Window, coarse, Block, faces
        from toolchain.assets.terrain_mesh import cells
        import numpy as np

        self.value.update(tile=16)
        self.value.pop("lod")
        self.load(partition=True)
        self.op(keep=True)
        grid = self.s.terrain_draft.grid
        window = Window(grid)
        top = dict(eye=[0, 30, 0], target=[0, 0, 0], up=[0, 0, -1], ortho=True, height=90, near=0.1, far=60)
        cam = Camera(top, 1024, 576)
        missing, blocks = window.select(cam, {})
        self.assertEqual(len(missing), 128)
        self.assertEqual(len(blocks), 32)
        box = Block(6, 2, 4, 1)
        original = coarse(grid.editor, box, original=False)
        grid.editor.set([HILL, SNOW])
        window.update(grid.editor.updated)
        self.assertNotEqual(coarse(grid.editor, box, original=False), original)
        self.assertEqual(coarse(grid.editor, box, original=True), original)
        close = Camera(dict(top, height=8, eye=[42, 30, 19], target=[42, 0, 19]), 1024, 576)
        missing, blocks = window.select(close, {})
        self.assertLess(len(missing), 10)
        self.assertIn((13, 6), missing)
        self.assertFalse(blocks)
        expected = cells(16).reshape(-1, 6)
        actual = faces(16, 16).reshape(-1, 6)
        self.assertTrue(np.array_equal(np.sort(expected, axis=1), np.sort(actual, axis=1)))
        self.assertEqual(faces(16, 5).max(), 17 * 6 - 1)

    def test_stroke_points_project_back_to_original_pixels(self):
        from apps.studio.terrain_window import Camera
        import numpy as np

        self.load()
        self.op(keep=True, strokes=[HILL])
        grid = self.s.terrain_draft.grid
        cam = Camera(self.s.camera_value({}), 1024, 576)
        pixels = [[x, y] for x in range(210, 829, 30) for y in (230, 270, 310, 350)]
        path = cam.trace(grid.surface, pixels)
        self.assertIsNotNone(path)
        for (u, v), (x, z) in zip(pixels, path, strict=True):
            vector = np.array(grid.surface.sample(x, z)["position"]) - cam.eye
            step = (vector @ cam.front) * cam.extent / 288
            self.assertAlmostEqual((vector @ cam.right) / step + 512, u + 0.5, places=4)
            self.assertAlmostEqual(288 - (vector @ cam.up) / step, v + 0.5, places=4)
        away = Camera({**self.s.camera_value({}), "target": [70, 80, 100]}, 1024, 576)
        self.assertIsNone(away.trace(grid.surface, [[512, 288]]))

    def test_legacy_source_proof_and_write_conflicts(self):
        self.load(legacy=True)
        with self.assertRaises(Problem) as error:
            self.op()
        self.assertEqual(error.exception.code, "need_recipe")
        args = dict(strokes=[HILL], recipe=RECIPE, out="scenes/path")
        check = self.op(**args, keep=True)
        self.assertFalse(check["indexed"])
        args.update(ticket=check["ticket"], draft=check["draft"])
        self.changed(**dict(args, strokes=[SNOW]))
        self.changed(**dict(args, out="scenes/other"))
        dest = self.root / "art/terrain/path"
        dest.mkdir()
        self.changed(**args)
        dest.rmdir()
        (self.root / HEIGHT).write_bytes(b"another artist's update")
        self.changed(**args)
        self.assertFalse((self.root / "assets/terrain/path").exists())

    def test_copied_receipt_and_layer_paths_are_not_followed(self):
        self.load()
        marker = self.root / terrain.origin_file("scenes/ridge")
        source = read_object(marker)
        for path in ["art/../other/game.json", str(marker), "art/project:other.json", "art//recipe.json"]:
            write_json(marker, dict(source, recipe=path))
            with self.assertRaises(Problem) as error:
                self.op()
            self.assertEqual(error.exception.code, "bad_terrain_path")
        write_json(marker, source)
        for path in ("../mask.png", "//invalid/asset.png", "D:/invalid.png", "art/../mask.png"):
            write_json(self.root / RECIPE, dict(self.value, paint=path))
            with self.assertRaises(Problem) as error:
                self.op()
            self.assertEqual(error.exception.code, "bad_terrain")
        write_json(self.root / RECIPE, self.value)
        original = self.root / "assets/terrain/ridge/0_0.glb"
        original.write_bytes(original.read_bytes() + b"x")
        self.s = Session(self.project)
        with self.assertRaises(Problem) as error:
            self.op(scene="scenes/ridge/main.json")
        self.assertEqual(error.exception.code, "terrain_mismatch")
