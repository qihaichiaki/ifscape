"""A placement root must frame its actual local envelope, including offset model pivots."""

from itertools import product
from math import dist
from random import Random
import unittest
from unittest.mock import patch

from apps.studio.instance_assets import inspect
from apps.studio.instance_bounds import bound, scalar
from apps.studio.session import Session
from apps.studio.tests.environment import studio_home
from apps.studio.tests.scatter_fixture import fixture, GROUP
from apps.studio.transforms import mul, rotation
from toolchain.assets.instances import HEADER, MAGIC, RECORD, compile_instances
from toolchain.projects.project import Problem


class InstanceBounds(unittest.TestCase):
    def setUp(self):
        self.game = fixture(studio_home(self))

    def test_mounted_envelopes_cache_refresh_and_model_selection(self):
        s = Session(self.game)
        cube = [[-0.5, -0.5, -72.5], [72.5, 36.5, 0.5]]
        self.assertEqual(inspect(s, GROUP, "@cube")["box"], cube)
        with patch("apps.studio.instance_assets.bound", side_effect=AssertionError("recomputed")):
            self.assertEqual(inspect(s, GROUP, "@sphere")["box"], cube)
        alternate = inspect(s, GROUP, "@cube", "assets/larch.gltf")["box"]
        self.assertGreater(alternate[1][1], 38.5)
        self.assertEqual(alternate[0][1], -0.5)
        with self.assertRaises(Problem):
            inspect(s, GROUP, "assets/missing.glb")
        (self.game.path / GROUP).write_bytes(compile_instances([{}]))
        with self.assertRaises(Problem) as caught:
            inspect(s, GROUP, "@cube")
        self.assertEqual(caught.exception.code, "source_conflict")

    def test_transformed_local_model_corners_match_scalar_and_batched_envelopes(self):
        file = self.game.path / GROUP
        rng = Random(217)
        sample = [
            dict(
                position=[rng.uniform(-50, 50) for _ in range(3)],
                rotation=[rng.uniform(-170, 170) for _ in range(3)],
                scale=[rng.uniform(0.1, 4) for _ in range(3)],
            )
            for _ in range(129)
        ]
        box = [[-1.5, 0.5, -5.5], [1, 4, 2]]
        data = compile_instances(sample)
        corners = []
        for row in RECORD.iter_unpack(data[HEADER.size :]):
            turn = rotation(row[3:6])
            for vertex in product(*zip(*box)):
                offset = mul(turn, [a * b for a, b in zip(vertex, row[6:9])])
                corners.append([x + y for x, y in zip(offset, row[:3])])
        expected = [list(map(op, zip(*corners))) for op in (min, max)]
        count = len(sample) * 256
        file.write_bytes(HEADER.pack(MAGIC, count, 64) + data[HEADER.size :] * 256)
        for result in (bound(file, count, box), scalar(file, count, *box)):
            for a, b in zip(result, expected):
                self.assertLess(dist(a, b), 1e-8)
