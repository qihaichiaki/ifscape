"""Check navigation and source entry points without a compiler or network."""
import ast
from pathlib import Path
import re
import subprocess
import sys
from types import SimpleNamespace
import unittest
from urllib.parse import unquote, urlsplit

from tests.style import CPP, owned
from tests.support.git import git
from toolchain.paths import ROOT


class LayoutTests(unittest.TestCase):
    def tracked(self):
        if not (ROOT / ".git").exists():
            self.skipTest("Requires the source checkout")
        return {Path(p) for p in git("ls-files", "-z").split("\0") if p}

    def test_first_party_source_text(self):
        extensions = CPP | {".py", ".cs", ".js", ".css", ".html", ".lua", ".cmake", ".vert", ".frag", ".glsl"}
        for path in sorted(self.tracked()):
            if not owned(path) or (path.suffix not in extensions and path.name != "CMakeLists.txt"):
                continue
            with self.subTest(source=path):
                data = (ROOT / path).read_bytes().decode("utf-8")
                self.assertFalse(data.startswith("\ufeff"), "Use UTF-8 without a BOM")
                self.assertTrue(not data or data.endswith("\n"), "Missing final LF")
                for number, line in enumerate(data.split("\n"), 1):
                    if "\r" in line or "\t" in line or line.endswith(" "):
                        self.fail(f"{path}:{number} Use LF, spaces and no trailing whitespace")

    def test_toolchain_does_not_import_apps_or_development_scripts(self):
        for file in (ROOT / "toolchain").rglob("*.py"):
            for node in ast.walk(ast.parse(file.read_bytes(), filename=str(file))):
                if isinstance(node, ast.Import):
                    modules = [alias.name for alias in node.names]
                elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
                    modules = [node.module]
                else:
                    continue
                for module in modules:
                    self.assertNotIn(
                        module.split(".")[0],
                        {"apps", "tests", "scripts", "examples", "templates"},
                        f"{file}:{node.lineno} Keep toolchain reusable",
                    )

    def test_local_links(self):
        # Include pending moves in the checkout, but never use ignored local reports.
        files = self.tracked()
        files.update(Path(p) for p in git("ls-files", "--others", "--exclude-standard", "-z").split("\0") if p)
        files.difference_update(Path(p) for p in git("ls-files", "--deleted", "-z").split("\0") if p)
        entries = files | {folder for p in files for folder in p.parents}
        for doc in sorted(files):
            if doc.suffix.lower() != ".md" or doc.parts[0] == "third_party":
                continue
            body = (ROOT / doc).read_text(encoding="utf-8")
            for match in re.finditer(r"""(?:\]\(|(?:href|src)=["'])([^)"'\n]+)[)"']""", body):
                url = urlsplit(match[1].strip("<>"))
                if url.scheme or url.netloc or not url.path:
                    continue
                target = (ROOT / doc.parent / unquote(url.path)).resolve()
                with self.subTest(document=str(doc), link=match[1]):
                    self.assertTrue(target.is_relative_to(ROOT))
                    self.assertTrue(target.relative_to(ROOT) in entries, f"Missing {target}")

    def test_release_commands_exist(self):
        from tests.e2e.release_batch import WORK_NAMES, commands

        # Only construct the command list. No release or external game is required.
        options = SimpleNamespace(
            work=ROOT / "batch",
            dest=ROOT,
            reports=ROOT,
            jobs=1,
            kit=ROOT,
        )
        for step, args in commands(options).items():
            with self.subTest(step=step):
                for arg in args:
                    if isinstance(arg, Path) and arg.is_relative_to(options.work):
                        self.assertIn(arg.relative_to(options.work).parts[0], WORK_NAMES)
                if args[0] == "-m" and args[1] != "unittest":
                    continue
                target = args[args.index("-s") + 1] if args[0] == "-m" else args[0]
                if target.startswith("apps/studio/") and not (ROOT / "apps/studio").is_dir():
                    continue
                path = ROOT / target
                self.assertTrue(path.is_dir() if args[0] == "-m" else path.is_file(), target)

    def test_no_optional_python_packages_required_for_cli(self):
        output = subprocess.check_output(
            [sys.executable, "-I", "-S", "-B", "-c",
             "import sys; sys.path.insert(0, sys.argv[1]); from apps.cli.app import parser; parser()",
             str(ROOT)], cwd=ROOT)
        self.assertEqual(output, b"")
