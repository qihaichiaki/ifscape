"""Check navigation and source entry points without a compiler or network."""
from pathlib import Path
import re
import subprocess
import sys
from types import SimpleNamespace
import unittest
from urllib.parse import unquote, urlsplit

from toolchain.paths import ROOT


class LayoutTests(unittest.TestCase):
    def test_local_links(self):
        # Only versioned files count. A local report can conceal a broken link.
        if not (ROOT / ".git").exists():
            self.skipTest("Requires the source checkout")
        files = {Path(p) for p in subprocess.check_output(
            ["git", "ls-files", "-z"], cwd=ROOT).decode().split("\0") if p}
        entries = files | {folder for p in files for folder in p.parents}
        for doc in sorted(files):
            if doc.suffix.lower() != ".md" or doc.parts[0] == "third_party":
                continue
            body = (ROOT / doc).read_text(encoding="utf-8")
            for match in re.finditer(r"\]\(([^)\n]+)\)", body):
                url = urlsplit(match[1].strip("<>"))
                if url.scheme or url.netloc or not url.path:
                    continue
                target = (ROOT / doc.parent / unquote(url.path)).resolve()
                with self.subTest(document=str(doc), link=match[1]):
                    self.assertTrue(target.is_relative_to(ROOT))
                    self.assertIn(target.relative_to(ROOT), entries, f"Missing {target}")

    def test_release_commands_exist(self):
        from tests.e2e.release_batch import commands
        # Only construct the command list. No release or external game is required.
        options = SimpleNamespace(work=ROOT, dest=ROOT, reports=ROOT, jobs=1, kit=ROOT, review=ROOT,
                                  previous=ROOT, studio_previous=ROOT, old=ROOT, iteration=ROOT,
                                  seconds=1200, interval=60, desktop=False)
        for step, args in commands(options, "0" * 40).items():
            with self.subTest(step=step):
                if args[0] != "-m":
                    self.assertTrue((ROOT / args[0]).is_file(), args[0])
                elif args[1] == "unittest":
                    self.assertTrue((ROOT / args[args.index("-s") + 1]).is_dir())

    def test_no_optional_python_packages_required_for_cli(self):
        output = subprocess.check_output(
            [sys.executable, "-I", "-S", "-B", "-c",
             "import sys; sys.path.insert(0, sys.argv[1]); from apps.cli.app import parser; parser()",
             str(ROOT)], cwd=ROOT)
        self.assertEqual(output, b"")
