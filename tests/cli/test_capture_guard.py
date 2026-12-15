"""Window privacy checks with simulated Win32 geometry. Never read desktop pixels."""
import ctypes as ct
from ctypes import wintypes as wt
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tools.cli.project import ROOT


class CaptureGuard(unittest.TestCase):
    def setUp(self):
        with patch.object(sys, "path", [str(ROOT/"tests"), *sys.path]):
            import showcase

        def owner(window, pointer):
            ct.cast(pointer, ct.POINTER(wt.DWORD))[0] = 123
            return 88

        def rect(window, pointer):
            # A tiny popup, entirely between the corner and center probes.
            box = wt.RECT(8, 9, 13, 12) if window == 2 else wt.RECT(0, 0, 800, 600)
            ct.cast(pointer, ct.POINTER(wt.RECT))[0] = box
            return True

        api = self.api = object.__new__(showcase.Windows)
        api.desktops = SimpleNamespace(current=lambda thread: 3, name=str, thread=lambda: 88, input_name=lambda: "3")
        api.owner = owner
        api.visible = lambda window: True
        api.iconic = lambda window: False
        api.client = api.rect = rect
        api.to_screen = lambda window, pointer: True
        api.foreground = lambda: 1
        api.at_point = lambda point: 1
        api.top = lambda parent: 1
        api.neighbor = lambda window, direction: 1
        api.awareness = lambda dpi: -4
        images = patch.object(showcase.ImageGrab, "grab", return_value=SimpleNamespace(size=(800, 600)))
        self.grab = images.start()
        self.addCleanup(images.stop)

    def test_own_visible_foreground_client_only(self):
        self.assertEqual(self.api.capture(1, 123).size, (800, 600))
        self.grab.assert_called_once_with(window=1)

    def test_reject_before_reading_pixels(self):
        with self.assertRaisesRegex(AssertionError, "ownership"):
            self.api.capture(1, 456)
        for target, key, value in ((self.api.desktops, "input_name", lambda: "other"),
                                   (self.api, "foreground", lambda: 2),
                                   (self.api, "top", lambda parent: 2),
                                   (self.api, "iconic", lambda window: True),
                                   (self.api, "at_point", lambda point: 2)):
            with self.subTest(key=key), patch.object(target, key, value), self.assertRaises(AssertionError):
                self.api.capture(1, 123)
        self.grab.assert_not_called()

    def test_lost_focus_during_capture_discards_frame(self):
        with patch.object(self.api, "foreground", side_effect=[1, 2]), self.assertRaisesRegex(
                AssertionError, "foreground"):
            self.api.capture(1, 123)
        self.grab.assert_called_once_with(window=1)


if __name__ == "__main__":
    unittest.main()
