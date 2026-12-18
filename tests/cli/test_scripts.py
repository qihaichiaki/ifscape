"""Lua templates, project references and coexistence with native gameplay."""
from pathlib import Path
import tempfile
import unittest

from apps.cli.app import parser
from toolchain.projects.project import new_project, Project, scratch_dir, write_json
from toolchain.projects.validate import validate


class ScriptProjects(unittest.TestCase):
    def test_platformer_template_in_its_own_folder(self):
        args=parser().parse_args(["new", "lantern", "--template", "platformer"])
        destination=self.root.parent / "星港 试玩"
        new_project(str(destination),args.template,"lantern","星港")
        project=Project.load(str(destination))
        self.assertTrue(validate(project)["ok"])
        self.assertEqual(project.game["title"],"星港")
        self.assertIn("coyote",project.game["config"]["motion"])
        for name in project.game["preload"]:
            self.assertTrue((destination/name).is_file())
        for route in ("finish","retry","last","late"):
            self.assertEqual(project.script(route+".json").parent,destination/"tests")

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="cli-lua-", dir=scratch_dir())
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "节拍 接力"
        new_project(str(self.root), "lua", "pulse", "节拍接力")
        self.project = Project.load(str(self.root))

    def test_lua_template_and_optional_cpp(self):
        self.assertEqual(parser().parse_args(["new", "pulse", "--template", "lua"]).template, "lua")
        self.assertFalse((self.root / "src").exists())
        self.assertIn("* text=auto eol=lf", (self.root / ".gitattributes").read_text("utf-8"))
        self.assertTrue(validate(self.project)["ok"])
        (self.root / "src").mkdir()
        (self.root / "src/game.cpp").write_text("// fixture", encoding="utf-8")
        self.assertTrue(validate(self.project)["ok"])
        self.project.game.pop("script")
        self.assertTrue(validate(self.project)["ok"])

    def test_reject_incomplete_or_noncanonical_script(self):
        for name in ["../main.lua", "game.json", "assets/scripts/MaiN.lua", "assets/scripts/missing.lua",
                     "assets/scripts//main.lua", "/assets/scripts/main.lua", 3, {}, None]:
            with self.subTest(name=name):
                write_json(self.root / "game.json", dict(self.project.game, script=name))
                result = validate(Project.load(str(self.root)))
                self.assertFalse(result["ok"])
                self.assertIn("/script", [issue["path"] for issue in result["issues"]])
        self.project.game.pop("script")
        self.assertFalse(validate(self.project)["ok"])

    def test_pixel_art_requires_explicit_boolean(self):
        for value in (True, False, "false", 1, 0, [], None):
            with self.subTest(pixelArt=value):
                self.project.game["pixelArt"] = value
                result = validate(self.project)
                self.assertEqual(result["ok"], type(value) is bool)
                if not result["ok"]:
                    self.assertIn("/pixelArt", [issue["path"] for issue in result["issues"]])
