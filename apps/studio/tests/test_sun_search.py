"""Local sunlight suggestions must survive a paired, same-surface control."""

from math import acos, degrees, hypot
from types import SimpleNamespace
from unittest import TestCase

from apps.studio.sun_search import choose, directions, patch
from apps.studio.transforms import dot
from toolchain.projects.project import Problem


class Search(TestCase):
    def test_ring_at_poles_and_cropped_patches(self):
        for axis in ([0, 3, 0], [0, -1, 0], [-1.12, 1, -0.44]):
            ring = list(directions(axis, 6))
            self.assertEqual(ring[0], axis)
            self.assertEqual(len(set(map(tuple, ring))), 7)
            for v in ring[1:]:
                self.assertAlmostEqual(hypot(*v), 1)
                self.assertAlmostEqual(degrees(acos(dot(v, axis) / hypot(*axis))), 6, places=4)
        self.assertEqual(patch([0, 0], (1280, 720)), [[0, 0], [2, 0], [0, 2]])

    def trial(self, focused, straight, *, moved=False):
        axis = [0, 1, 0]
        ring = list(directions(axis, 6))
        self.calls = []

        def capture(direction, focus, points):
            index = ring.index(direction)
            self.calls.append((index, focus))
            center, neighbors = (focused if focus else straight).get(index, (1, 1))
            surface = dict(id=7, entity="deck", material="wood", receiveShadow=True)
            rows = [
                dict(hit=True, surface=surface, direct=[center if i == 0 else neighbors] * 3, instance=2)
                for i, p in enumerate(points)
            ]
            # A neighboring blade of grass must not become part of the meter.
            rows[-1] = dict(rows[-1], instance=4, direct=[100] * 3)
            if moved and not focus:
                rows[0]["instance"] += 1
            return SimpleNamespace(samples=lambda: rows, report={}, direction=direction)

        selected = choose({}, axis, [320, 240], [640, 480], capture)
        self.assertEqual(selected.direction, selected.before.direction)
        stats = selected.report["searchSun"]
        self.assertEqual(len(stats["points"]), 4)
        self.assertEqual(len(self.calls), stats["draws"])
        self.assertEqual(self.calls[:7], [(n, True) for n in range(7)])
        return stats

    def test_keep_reference_if_only_center_or_unfocused_light_improves(self):
        trial = self.trial({1: (10, 0.9), 2: (0.5, 10), 3: (10, 10), 4: (2, 2)}, {3: (10, 10), 4: (3, 3)})
        self.assertEqual(self.calls[7:], [(0, False), (3, False), (4, False)])
        self.assertFalse(trial["improved"])
        self.assertFalse(trial["changes"])
        self.assertEqual(trial["initial"], trial["best"])

    def test_prefer_added_focus_over_absolute_brightness(self):
        trial = self.trial({1: (11, 9), 2: (4, 2), 3: (2, 2)}, {1: (10, 9), 2: (1, 1)})
        self.assertEqual(self.calls[7:], [(0, False), (1, False), (2, False)])
        self.assertTrue(trial["improved"])
        self.assertAlmostEqual(trial["best"]["gain"], 2)
        self.assertEqual(trial["changes"], [dict(path="/environment/direction", value=trial["best"]["direction"])])

    def test_no_improvement_needs_one_control_and_changed_instance_fails(self):
        self.assertEqual(self.trial({}, {})["draws"], 8)
        with self.assertRaises(Problem) as error:
            self.trial({}, {}, moved=True)
        self.assertEqual(error.exception.code, "stale_frame")
