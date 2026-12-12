"""Exercise the v0.3 Studio component with real optional sources and tiny delivery fixtures."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from tools import export
from tools.cli.project import ROOT, Problem, read_object, scratch_dir, write_json
from tools.cli.package import sha256


@unittest.skipUnless((ROOT/"studio/build.py").is_file(), "Optional installation not present")
class StudioComponentTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="component-", dir=scratch_dir())
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.commit = "a" * 40

    def source(self, wrong=False):
        from studio.build import sources
        path = self.root/(export.SOURCE+".zip")
        with zipfile.ZipFile(path, "w") as archive:
            for name, data in sources().items():
                if wrong and name == "studio/web/app.js":
                    data += b"\n"
                archive.writestr(export.PREFIX+"/"+name, data)
            archive.write(ROOT/"tools/requirements.txt", export.PREFIX+"/tools/requirements.txt")
        return export.archive_info(path)

    def test_independent_component_inventory_and_repeated_build(self):
        from studio.build import assemble
        source = self.source()
        first = export.studio_component(self.root, source, self.commit, create=True)
        self.assertEqual(first, export.studio_component(self.root, source, self.commit, create=False))
        self.assertEqual(first[export.STUDIO+".zip"], assemble()["sha256"])
        self.assertEqual(sha256(self.root/(export.STUDIO+".zip")), first[export.STUDIO+".zip"])
        with self.assertRaisesRegex(ValueError, "Studio manifest"):
            export.studio_component(self.root, source, "b"*40, create=False)
        with zipfile.ZipFile(self.root/(export.STUDIO+".zip"), "a") as archive:
            archive.writestr("studio/debug.log", b"extra")
        with self.assertRaisesRegex(ValueError, "Incomplete Studio"):
            export.studio_component(self.root, source, self.commit, create=False)

    def test_same_version_wrong_component_refused(self):
        with self.assertRaisesRegex(ValueError, "differs from Source"):
            export.studio_component(self.root, self.source(wrong=True), self.commit, create=True)

    def test_installed_frontend_is_checked_before_launch(self):
        from studio import service
        from studio.build import assemble
        path = self.root/"component.zip"
        assemble(path)
        with zipfile.ZipFile(path) as archive:
            archive.extractall(self.root)
        receipt = self.root/"Studio.json"
        expected = read_object(receipt)
        static = self.root/"studio/web"
        with patch.object(service, "STATIC", static):
            service.check_component()
            write_json(receipt, {**expected, "version": "0.0.1"})
            with self.assertRaises(Problem) as caught:
                service.check_component()
            self.assertEqual(caught.exception.code, "studio_version")
            write_json(receipt, expected)
            (static/"timing.js").write_text("changed", encoding="utf-8")
            with self.assertRaises(Problem) as caught:
                service.check_component()
            self.assertEqual(caught.exception.code, "studio_incomplete")


if __name__ == "__main__":
    unittest.main()
