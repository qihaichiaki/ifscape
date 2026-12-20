"""Terrain creation is a separate, all-new release of an authoring recipe."""

from base64 import b64decode
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from apps.studio.session import Session
from apps.studio.tests.environment import studio_home
from apps.studio.tests.terrain_fixture import fixture, HEIGHT, MAIN, RECIPE, SMALL
from toolchain.assets import terrain
from toolchain.projects.project import Problem, read_object, write_json


class Terrain(TestCase):
    def setUp(self):
        self.game = fixture(studio_home(self))
        self.root = self.game.path
        self.s = Session(self.game)

    def op(self, op, **args):
        s = self.s
        return s.request(dict(v=1, session=s.id, copy=s.project.copy_id, base=s.revision, op=op, args=args))

    def inputs(self, path):
        reply = self.op("terrain.sources", file=path)
        return {k: reply[k] for k in ("recipe", "value", "out", "source") if k in reply}

    def test_discovery_and_guarded_sources(self):
        self.assertEqual(self.op("describe")["terrain"]["maxSamples"], 128)
        page = self.op("terrain.sources", limit=1)
        self.assertEqual(page["items"], [{"file": RECIPE}])
        self.assertEqual(page["next"], 1)
        images = self.op("terrain.sources", offset=1)
        self.assertEqual({v["file"] for v in images["items"]}, {HEIGHT, SMALL, "art/青峡/河道.png"})
        rock = self.op("terrain.sources", only="images", query="青峡 岩层")["items"][0]
        self.assertFalse(rock["gray"])
        for file in (
            rock["file"],
            "game.json",
            "art/../game.json",
            "art//青峡/terrain.json",
            "art/USERdata/a.png",
            "Art/青峡/terrain.json",
            "art/x:foo.json",
            None,
            123,
        ):
            with self.subTest(file=file), self.assertRaises(Problem):
                self.op("terrain.sources", file=file)
        for args in (dict(limit=0), dict(limit=True), dict(only="game"), dict(query=1), dict(offset=-1)):
            with self.subTest(args=args), self.assertRaises(Problem):
                self.op("terrain.sources", **args)
        new = self.inputs(SMALL)
        self.assertEqual(new["value"]["size"], [128, 8, 64])
        self.assertEqual(new["recipe"], "art/terrain/山坡.terrain.json")
        self.assertEqual(new["out"], "scenes/山坡")
        self.assertFalse((self.root / new["recipe"]).parent.exists())

    def test_mask_size_image_integrity_and_material_guidance(self):
        invalid = self.root / "art/青峡/破损.png"
        invalid.write_bytes((self.root / HEIGHT).read_bytes()[:32])
        for change, expected in (
            ({"mask": "岩层.png"}, "单通道"),
            ({"mask": SMALL}, "像素尺寸"),
            ({"mask": "破损.png"}, "图片完整性"),
            ({"relief": "岩层.png"}, "表面起伏"),
            ({"orm": "岩层.png", "roughness": 0.6}, "粗糙度"),
        ):
            args = self.inputs(RECIPE)
            args["recipe"] = "art/青峡/修订.terrain.json"
            args["value"]["layers"][1].update(change)
            with self.subTest(change=change), self.assertRaises(Problem) as error:
                self.op("terrain.plan", **args)
            self.assertIn("第 2 层", str(error.exception))
            self.assertIn(expected, str(error.exception))
            self.assertIn("diagnostic", error.exception.details)
            self.assertTrue(error.exception.details["path"].startswith("/layers/1"))
        self.assertFalse((self.root / "assets/terrain").exists())

    def test_preview_is_exact_repeatable_and_optional(self):
        args = self.inputs(RECIPE)
        expected = terrain.plan(self.game, args["recipe"], args["value"], out=args["out"])
        pts = [[-64, -32], [0, 0], [24.75, -3.88], [64, 32]]
        result = self.op("terrain.plan", **args, samples=pts, preview=True, keep=True)
        ticket = result["ticket"]
        self.assertEqual(result["report"], expected.report)
        self.assertEqual(b64decode(result["image"].split(",")[1]), expected.preview())
        self.assertEqual([expected.sample(*p) for p in pts], result["samples"])
        self.assertEqual(self.op("terrain.sample", ticket=ticket, samples=pts)["samples"], result["samples"])
        for points in (None, True, [[-65, 0]], [[0, True]], [[1, 2, 3]], [[1, 2]] * 129):
            with self.subTest(points=str(points)[:35]), self.assertRaises(Problem):
                self.op("terrain.sample", ticket=ticket, samples=points)
        self.op("terrain.sample", ticket="stale", release=True)
        self.assertIsNotNone(self.s.terrain_plan)
        self.op("terrain.sample", ticket=ticket, release=True)
        with self.assertRaises(Problem):
            self.op("terrain.sample", ticket=ticket, samples=pts)
        result = self.op("terrain.plan", recipe=RECIPE, out=args["out"], source=args["source"])
        self.assertEqual(result["ticket"], ticket)
        self.assertFalse(result["writeRecipe"])
        self.assertNotIn("image", result)
        self.assertIsNone(self.s.terrain_plan)
        self.assertEqual(self.s.revision, 0)
        self.assertFalse((self.root / args["out"]).exists())

    def test_new_author_file_and_streamed_scene(self):
        args = self.inputs(HEIGHT)
        args["value"].update(partition={"loadDistance": 62}, atlas=64)
        args["scene"] = MAIN
        keep = {k: (self.root / k).read_bytes() for k in (MAIN, HEIGHT, RECIPE, "game.json")}
        preview = self.op("terrain.plan", **args)
        self.assertTrue(preview["writeRecipe"])
        self.s = Session(self.game)  # Fresh CLI invocation with the same copy.
        result = self.op("terrain.create", **args, ticket=preview["ticket"])["terrain"]
        self.assertEqual(result["entry"], "scenes/海拔/main.json")
        self.assertEqual(result["target"], self.op("resources.scan")["target"])
        self.assertTrue(result["newRecipe"])
        self.assertEqual(read_object(self.root / result["recipe"]), args["value"])
        scene = read_object(self.root / result["entry"])
        self.assertEqual([e["id"] for e in scene["entities"]], ["marker"])
        self.assertEqual(len(scene["partition"]["cells"]), 8)
        self.assertEqual(scene["partition"]["loadDistance"], 62)
        self.assertEqual(self.s.doc.scene, MAIN)
        self.assertFalse(self.s.doc.diff())
        self.assertEqual(self.s.revision, 1)
        self.assertTrue(all((self.root / k).read_bytes() == v for k, v in keep.items()))
        with self.assertRaises(Problem):
            self.op("terrain.create", **args, ticket=preview["ticket"])
        again = self.inputs(HEIGHT)
        self.assertNotEqual(again["out"], args["out"])
        self.assertNotEqual(again["recipe"], args["recipe"])

    def test_artist_change_and_stale_draft(self):
        source = self.op("terrain.sources", file=RECIPE)
        original = self.root / RECIPE
        previous = original.read_bytes()
        args = self.inputs(RECIPE)
        args["value"]["layers"][1]["repeat"] = 6
        with self.assertRaises(Problem) as collision:
            self.op("terrain.plan", **args)
        self.assertEqual(collision.exception.code, "exists")
        args["recipe"] = source["newRecipe"]
        result = self.op("terrain.plan", **args)
        original.write_bytes(previous + b"\n")
        with self.assertRaises(Problem) as conflict:
            self.op("terrain.create", **args, ticket=result["ticket"])
        self.assertEqual(conflict.exception.code, "source_conflict")
        original.write_bytes(previous)
        rock = self.root / "art/青峡/岩层.png"
        saved = rock.read_bytes()
        rock.write_bytes(saved + b"\0")
        with self.assertRaises(Problem) as stale:
            self.op("terrain.create", **args, ticket=result["ticket"])
        self.assertEqual(stale.exception.code, "stale_preview")
        rock.write_bytes(saved)
        self.op("edit", path="/entities/marker/position", value=[0, 20, 0])
        with self.assertRaises(Problem) as unsaved:
            self.op("terrain.plan", **args, scene=MAIN)
        self.assertEqual(unsaved.exception.code, "unsaved")
        with self.assertRaises(Problem) as wrong:
            self.op("terrain.create", **args, ticket=result["ticket"])
        self.assertEqual(wrong.exception.code, "stale_preview")
        self.assertFalse((self.root / args["recipe"]).exists())
        self.assertFalse((self.root / "assets/terrain").exists())
        self.assertTrue(self.s.doc.diff())

    def test_keep_unrelated_disk_changes_out_of_reload(self):
        args = self.inputs(RECIPE)
        preview = self.op("terrain.plan", **args)
        publish = terrain.publish

        def concurrent(*a, **kw):
            result = publish(*a, **kw)
            write_json(self.root / "scenes/other.json", dict(name="Other", entities=[]))
            return result

        with patch.object(terrain, "publish", side_effect=concurrent):
            result = self.op("terrain.create", **args, ticket=preview["ticket"])["terrain"]
        self.assertIsNone(result["target"])
        self.assertEqual(self.op("resources.scan")["total"], result["files"] + 1)
        self.assertFalse(result["newRecipe"])
        self.assertTrue((self.root / result["entry"]).is_file())

    def test_collision_when_installing_last_scene_rolls_back_only_our_files(self):
        args = self.inputs(HEIGHT)
        trial = self.op("terrain.plan", **args)
        folder = self.root / args["out"]
        assets = self.root / "assets/terrain" / folder.name
        entry = folder / "main.json"
        mkdir = Path.mkdir
        original = (self.root / HEIGHT).read_bytes()
        unrelated = b'{"entities":[]}'

        def collide(path, *a, **kw):
            mkdir(path, *a, **kw)
            if path == folder and not entry.exists():
                self.assertTrue(any(assets.glob("*.glb")))
                entry.write_bytes(unrelated)

        with patch.object(Path, "mkdir", collide), self.assertRaises(Problem) as error:
            self.op("terrain.create", **args, ticket=trial["ticket"])
        self.assertEqual(error.exception.code, "write_failed")
        self.assertEqual(entry.read_bytes(), unrelated)
        self.assertFalse((self.root / args["recipe"]).exists())
        self.assertFalse(any(p.is_file() for p in assets.rglob("*")))
        self.assertEqual((self.root / HEIGHT).read_bytes(), original)
        self.assertEqual(self.s.doc.scene, MAIN)
        self.assertEqual(self.s.revision, 0)
