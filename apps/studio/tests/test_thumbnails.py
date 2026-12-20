"""Isolated catalogue rendering should not change or depend on the active game."""

from copy import deepcopy
from itertools import product
from pathlib import Path
import tempfile
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from apps.studio import thumbnails as gallery
from apps.studio.bounds import model_info
from apps.studio.composition import UNIT_BOX
from apps.studio.session import Session
from apps.studio.tests.asset_fixture import fixture
from apps.studio.tests.environment import studio_home
from apps.studio.thumbnail_layout import HEIGHT, WIDTH, picture, sheet
from apps.studio.transforms import mul, pose
from toolchain.build.identity import digest
from toolchain.projects.project import Problem, write_json


class Framing(TestCase):
    def test_stale_file_is_not_mounted_and_surviving_worker_stays_useful(self):
        root = studio_home(self)
        worker = gallery.Gallery()
        self.addCleanup(worker.close)
        worker.work = tempfile.TemporaryDirectory(dir=root)
        worker.version = "fixture"
        worker.player = player = Mock()
        worker.data = Path(worker.work.name) / "data"
        binary = root / "build"
        (binary / "data/assets").mkdir(parents=True)
        files = {"assets/a.glb": b"a", "assets/b.glb": b"b"}
        for name, data in files.items():
            (binary / "data" / name).write_bytes(data)
        request = SimpleNamespace(binary=binary, version="fixture")
        media = {name: digest(data) for name, data in files.items()}
        cost = dict.fromkeys(media, 1)
        (binary / "data/assets/a.glb").write_bytes(b"c")
        errors = worker.stage(request, media, cost)
        self.assertEqual(errors["assets/a.glb"].code, "rebuild_required")
        self.assertFalse((worker.data / "assets/a.glb").exists())
        self.assertEqual((worker.data / "assets/b.glb").read_bytes(), b"b")
        self.assertEqual(worker.staged, 1)
        (binary / "data/assets/a.glb").write_bytes(b"a")
        self.assertEqual(worker.stage(request, media, cost), {})
        self.assertEqual(worker.staged, 2)
        player.close.assert_not_called()

    def test_normalize_full_hierarchy_and_keep_non_uniform_transforms(self):
        for size in (0.00002, 0.1, 3, 1000):
            entry = {
                "kind": "prefab",
                "visual": {"rotation": [15, 42, 0], "scale": [-size, size * 2, size]},
                "members": [
                    {"id": "pot", "position": [1, 0, 0], "mesh": {"model": "@cube"}},
                    {
                        "id": "pot/lid",
                        "parent": "pot",
                        "position": [1, 1, 0],
                        "scale": [0.5] * 3,
                        "rotation": [90, 33, 6],
                        "mesh": {"model": "@cube"},
                    },
                ],
            }
            original = deepcopy(entry)
            target = picture(entry, {}, {}, "a")
            screen = sheet([target] * 12)
            self.assertEqual(entry, original)
            rows = {node["id"]: node for node in screen["additions"]}
            self.assertEqual(len(rows), 36)
            poses, extents = {}, []
            for node in rows.values():
                if "mesh" in node:
                    origin, axes, _ = pose(rows, node["id"], poses)
                    i = int(node["id"].split("p", 1)[0])
                    x, y = (i % 4 - 1.5) * WIDTH / HEIGHT, 1 - i // 4
                    for corner in product(*zip(*UNIT_BOX)):
                        a, b, c = [v + d for v, d in zip(origin, mul(axes, corner))]
                        extents.append(max(abs(a - x) * HEIGHT / WIDTH, abs(b - y)))
                        self.assertLess(abs(c), 10)
            self.assertAlmostEqual(max(extents), 0.4425)

    def test_uri_digest_and_dependent_texture_invalidation(self):
        home = studio_home(self)
        model = home / "assets/chairs/small.gltf"
        model.parent.mkdir(parents=True)
        write_json(
            model,
            dict(
                buffers=[dict(uri="model.bin")],
                images=[dict(uri="../a%20b.png"), dict(uri="data:embedded")],
                meshes=[dict(primitives=[dict(attributes={"POSITION": 0})])],
                accessors=[dict(count=6, min=[-1] * 3, max=[1] * 3)],
                nodes=[dict(mesh=0)],
            ),
        )
        info = model_info(model, root=home)
        self.assertEqual(info["geometry"], {"joints": 0, "triangles": 2})
        self.assertEqual(info["dependencies"], ["assets/chairs/model.bin", "assets/a b.png"])
        path = "assets/chairs/small.gltf"
        digests = {path: "mesh", "assets/chairs/model.bin": "vertices", "assets/a b.png": "paint"}

        def view(path=path):
            return picture(dict(kind="model", visual={"mesh": {"model": path}}), {path: info}, digests, "a")

        first = view()
        self.assertEqual(first.media, digests)
        copy = "assets/second.gltf"
        digests[copy] = "mesh"
        self.assertEqual(first.key, view(copy).key)
        digests["assets/a b.png"] = "patina"
        self.assertNotEqual(first.key, view().key)
        del digests["assets/chairs/model.bin"]
        with self.assertRaises(Problem) as problem:
            view()
        self.assertEqual(problem.exception.code, "missing_resource")

    def test_reject_unknown_sources_and_keep_main_game_private(self):
        s = Session(fixture(studio_home(self)))
        self.addCleanup(s.release_resources)
        with self.assertRaises(Problem) as error:
            gallery.Sheet(s, {"sources": ["@cube"]})
        self.assertEqual(error.exception.code, "unsupported_host")
        s.adapter = SimpleNamespace(process=SimpleNamespace(isolated_media=True))
        s.native = Mock()
        for args in (
            dict(sources=[]),
            dict(sources=["bad"] * 13),
            dict(sources=["@cube"], stamp="old"),
            dict(sources=["@cube"], path="game.json"),
            dict(sources=["@cube"], scene="scenes/z.json"),
        ):
            with self.assertRaises(Problem):
                gallery.Sheet(s, args)
        result = gallery.Sheet(s, dict(sources=["../../test.glb", "missing"])).render()
        self.assertEqual([r["code"] for r in result["items"]], ["unknown_asset"] * 2)
        self.assertIsNone(s.gallery.player)
        self.assertEqual(result["stats"]["draws"], 0)
        self.assertEqual(s.native.mock_calls, [])

    def test_changing_player_renderer_invalidates_the_preview(self):
        s = Session(fixture(studio_home(self)))
        self.addCleanup(s.release_resources)
        s.adapter = SimpleNamespace(process=SimpleNamespace(isolated_media=True))
        s.native = Mock()
        sources = dict(sources=["@cube"])
        initial = gallery.Sheet(s, sources)
        s.project.game["player"] = {"windowsRenderer": "d3d12", "screenshots": True}
        changed = gallery.Sheet(s, sources)
        self.assertEqual(changed.renderer, "d3d12")
        self.assertNotEqual(initial.version, changed.version)
        self.assertNotEqual(initial.rows[0]["key"], changed.rows[0]["key"])
        s.project.game["player"]["screenshots"] = False
        self.assertEqual(changed.version, gallery.Sheet(s, sources).version)

    def test_cache_limits_reap_and_close(self):
        cache = gallery.Gallery()
        with patch.object(gallery, "CACHE_ITEMS", 2), patch.object(gallery, "CACHE_BYTES", 8):
            for name in ["a", "b", "c"]:
                cache.remember(name, ("123", "full"))
            self.assertEqual(list(cache.cache), ["b", "c"])
            cache.remember("b", ("123456", "detail"))
            self.assertEqual(list(cache.cache), ["b"])
            self.assertEqual(cache.bytes, 6)
            player = cache.player = Mock()
            cache.reap()
            player.close.assert_called_once_with()
            self.assertIsNone(cache.player)
            self.assertEqual(list(cache.cache), ["b"])
            cache.close()
            self.assertEqual(cache.bytes, 0)
            self.assertFalse(cache.cache)
