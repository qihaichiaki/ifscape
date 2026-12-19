"""Exercise the Studio evidence boundary without a browser, live players or historical deliveries."""
from pathlib import Path
import tempfile
import unittest

from toolchain.projects.project import ROOT, VERSION, read_object, scratch_dir, write_json
from scripts.evidence import report_files
from scripts.studio_evidence import check_controls, register_captures


class ControlEvidence(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="control-check-", dir=scratch_dir())
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.revision = "a" * 40
        self.projects = {
            "basic3d": {"id": "basic3d", "identity": "b" * 64},
            "2d": {"id": "starter2d", "identity": "c" * 64},
        }
        sample = (ROOT/"templates/2d/assets/pilot.png").read_bytes()

        def add(name, report, images, game="basic3d", **evidence):
            project = self.projects[game]
            write_json(self.base/name/report, dict(ok=True, version=VERSION, browser="Chromium",
                       project=project["id"], stamp=project["identity"], **evidence))
            for image in images:
                (self.base/name/image).write_bytes(sample)
            register_captures(self.base, name, self.revision)

        add(
            "locations",
            "locations.json",
            ["pending-hidden.png"],
            "2d",
            previewConflicts=3,
            rechecked=True,
            draftRetained=True,
            queuedLayout=True,
            oldNotes=2,
            newNotes=1,
            sessions=2,
            privateHidden=True,
            overrides=True,
            restored=True,
            staleIgnored=True,
            previousProjectProtected=True,
        )
        add("navigation", "navigation.json", ["flight.png"],
            playingInput=[{"op": "key", "key": "W", "down": True}, {"op": "clear"}],
            cameraBefore={"eye": [0, 1, 2], "target": [0, 0, 0]},
            cameraAfterEscape={"eye": [1, 1, 2], "target": [0, 0, 0]},
            ticks=7, simulationValues=77, recording=[{"op": "advance", "frames": 7}],
            releasedOn=["windowBlurEvent", "panelFocus", "F8"])
        add("shortcuts", "bindings.json", ["settings.png", "custom.png", "reopened.png"],
            reopened={"fly": "KeyB", "fly.forward": "KeyI", "tool:move": "Digit1", "look": "Mouse1"},
            rightDragIgnored=True, legacyOptIn=True, restored=True, conflicts=True)

    def check(self):
        check_controls(self.base, self.projects, self.revision)

    def test_missing_reports_and_changed_images(self):
        self.check()
        for name in ("navigation/navigation.json", "locations/locations.json", "shortcuts/bindings.json"):
            with self.subTest(name=name):
                path = self.base/name
                original = path.read_bytes()
                path.unlink()
                with self.assertRaisesRegex(ValueError, "Missing Studio report"):
                    self.check()
                path.write_bytes(original)
        (self.base/"navigation/flight.png").write_bytes(b"substitute")
        with self.assertRaisesRegex(ValueError, "changed screenshot"):
            self.check()
        with self.assertRaisesRegex(ValueError, "earlier screenshot"):
            register_captures(self.base, "shortcuts", self.revision)

    def test_different_batch_or_wrong_screenshot_owner(self):
        with self.assertRaisesRegex(ValueError, "Different Studio batch"):
            register_captures(self.base, "navigation", "d"*40)
        receipt = self.base/"captures.json"
        data = read_object(receipt)
        data["steps"]["navigation"].update(data["steps"]["shortcuts"])
        data["steps"]["shortcuts"].clear()
        write_json(receipt, data)
        with self.assertRaisesRegex(ValueError, "screenshot"):
            self.check()

    def test_wrong_copy_and_missing_interaction(self):
        for name, change in (
            ("navigation/navigation.json", {"stamp": "e" * 64}),
            ("navigation/navigation.json", {"releasedOn": ["panelFocus"]}),
            ("navigation/navigation.json", {"recording": [{"op": "clear"}]}),
            ("shortcuts/bindings.json", {"legacyOptIn": False}),
            ("shortcuts/bindings.json", {"conflicts": False}),
            ("locations/locations.json", {"previousProjectProtected": False}),
            ("locations/locations.json", {"oldNotes": 1}),
        ):
            with self.subTest(name=name, change=change):
                path = self.base/name
                original = read_object(path)
                write_json(path, {**original, **change})
                with self.assertRaises(ValueError):
                    self.check()
                write_json(path, original)

    def test_sessions_are_private(self):
        write_json(self.base/".ifscape-sessions/simulated.json", {})
        with self.assertRaisesRegex(ValueError, "Private"):
            report_files(self.base)


if __name__ == "__main__":
    unittest.main()
