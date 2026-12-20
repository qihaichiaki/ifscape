"""The fast parser must expose the same commands, arguments and diagnostics."""

from __future__ import annotations

import argparse
from contextlib import redirect_stdout
import io
import subprocess
import sys
import unittest

from apps.cli import app
from toolchain.projects.project import ROOT, Problem


def children(parser):
    return next((a.choices for a in parser._actions if isinstance(a, argparse._SubParsersAction)), {})


def help_tree(parser):
    return parser.format_help(), {name: help_tree(sub) for name, sub in children(parser).items()}


def outcome(parse, argv):
    output = io.StringIO()
    with redirect_stdout(output):
        try:
            return vars(parse(argv))
        except Problem as exc:
            return exc.code, str(exc), exc.details
        except SystemExit as exc:
            return exc.code, output.getvalue()


class StartupTests(unittest.TestCase):
    def test_every_command_and_nested_help_matches_full_discovery(self):
        registered = children(app.parser())
        self.assertTrue(app._MODULES.keys() <= registered.keys())
        for name, sub in registered.items():
            with self.subTest(name=name):
                self.assertEqual(help_tree(sub), help_tree(children(app.parser(name))[name]))

    def test_global_options_local_flags_and_errors_use_the_same_grammar(self):
        full = app.parser().parse_args
        for args in (
            [],
            ["--help"],
            ["--version"],
            ["--help", "build"],
            ["--json", "-h", "hub"],
            ["--json", "--json", "hub", "settings"],
            ["--json", "guide", "角色", "落脚", "--target", "windows"],
            ["guide", "--detail", "cli:asset partition", "--json", "--example", "2"],
            ["guide", "--json", "--check"],
            ["hub", "--json", "settings"],
            ["build", "--json", "-p", "web", "demo"],
            ["--json", "build", "demo", "--no-build"],
            ["inspect", "--renderer", "gl43", "--select", "/scene", "--frames", "3", "demo"],
            ["run", "demo", "--renderer", "d3d12", "--detach"],
            ["new", "远景", "--title", "--json"],
            ["--json", "new", "--", "--build"],
            ["--project", "demo", "validate"],
            ["--json", "--unknown", "asset"],
            ["--json", "biuld"],
            ["--json", "asset", "mistake"],
            ["--", "hub", "settings"],
            ["studio", "open", "--help"],
            ["--json", "hub", "doctor", "--require", "unknown"],
            ["package", "--dev", "--test-host"],
            ["--json", "build", "--platform", "native"],
        ):
            with self.subTest(argv=args):
                self.assertEqual(outcome(full, args), outcome(app._parse, args))

    def test_short_requests_do_not_load_the_editor_or_web_preview(self):
        script = (
            "import sys;from apps.cli.app import _parse;"
            "_parse(['--json','hub','settings']);_parse(['build','--json','project']);"
            "from toolchain.sessions.runner import png_size;"
            "print('\\n'.join(sys.modules))"
        )
        data = subprocess.check_output([sys.executable, "-B", "-c", script], cwd=ROOT, timeout=30)
        modules = set(data.decode("utf-8").splitlines())
        self.assertIn("apps.cli.hub", modules)
        self.assertFalse(
            modules.intersection(
                {
                    "apps.cli.studio",
                    "apps.cli.guide",
                    "toolchain.reference.catalog",
                    "toolchain.sessions.web",
                    "toolchain.build.package",
                    "toolchain.sessions.web_preview",
                    "toolchain.assets.art",
                    "toolchain.projects.validate",
                }
            )
        )
