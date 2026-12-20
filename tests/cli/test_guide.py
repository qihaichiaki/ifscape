"""Keep the offline guide small, attributable and in step with the shipped kit."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from apps.cli import app, guide
from toolchain.projects.project import ROOT, VERSION, Problem
from toolchain.reference import catalog, examples, symbols
from toolchain.reference.cards import detail
from toolchain.reference.search import rank


class GuideTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = catalog.build(app.parser)
        cls.items = cls.data["items"]

    def query(self, *args):
        with patch.object(catalog, "load", return_value=(self.data, None)):
            return guide.dispatch(app._parse(["guide", "--json", *map(str, args)]))

    def test_game_and_player_settings_are_discovered_together(self):
        game = self.items["scene:game"]
        self.assertTrue({"id", "title", "width", "height", "player", "pixelArt", "scene"} <= set(game["fields"]))
        self.assertIn(self.items["scene:player"]["source"], game["also"])
        self.assertIn("cli:hub player", self.items)

    def test_windows_starter_reports_hardware_and_never_suggests_its_code_for_web(self):
        result = self.query("optics", "--limit", 1)["results"][0]
        self.assertEqual(result["id"], "doc:template/optics")
        self.assertEqual(result["requirements"]["dxr"], "1.1")
        self.assertEqual(result["source"], "templates/optics/README.md:1")
        card = self.query("--target", "web", "--detail", result["id"])["item"]
        self.assertEqual(card["requirements"]["platform"], "windows")
        self.assertEqual(card["examples"], 0)
        examples = [
            ex for at, ex in self.data["excerpts"].items() if at.startswith("templates/optics/") and "code" in ex
        ]
        self.assertTrue(examples)
        self.assertTrue(all(example.get("target") == "windows" for example in examples))

    def test_find_evidence_for_common_authoring_questions(self):
        cases = {
            "导入角色": "cli:asset blender",
            "FBX 重导入": "cli:asset blender",
            "批量导入": "cli:asset blender",
            "导入过期": "cli:asset audit",
            "团队清单": "cli:package",
            "骨架匹配": "cli:asset retarget-plan",
            "角色 落脚": "lua:footing3D",
            "分区": "cli:asset partition",
            "材质": "lua:material3D",
            "材质样球": "cli:asset swatch",
            "星仪陈列室": "doc:template/optics",
            "玻璃折射": "doc:template/optics",
            "帧诊断": "cli:benchmark",
            "点击": "lua:mousePresses",
            "鼠标误触": "doc:pointer",
            "拾取": "lua:pointerRay3D",
            "关节": "scene:joints3d",
            "给网格换材质": "scene:mesh.materials",
            "c.footing3D": "lua:footing3D",
            "windowsTextures": "scene:player",
            "d3d12": "scene:player",
            "frozen": "lua:context",
        }
        for terms, key in cases.items():
            with self.subTest(query=terms):
                result = self.query(*terms.split(), "--limit", 3)
                self.assertIn(key, [r["id"] for r in result["results"]])
                self.assertLess(len(catalog.encode(result)), 2048)
        self.assertEqual(self.query("--kind", "lua", "关节")["results"][0]["id"], "lua:joint3D")
        self.assertEqual(self.query("not_an_ifscape_symbol")["total"], 0)
        self.assertEqual(self.query("--check")["format"], catalog.FORMAT)

    def test_bounded_cards_link_real_complete_snippets(self):
        self.assertNotIn(str(ROOT).replace("\\", "\\\\").encode(), catalog.encode(self.data))
        self.assertLess(len(catalog.encode(self.data)), 2 * 1024 * 1024)
        for key, row in self.items.items():
            with self.subTest(key=key):
                if not key.startswith("cli:"):
                    file, line = row["source"].split(":")
                    self.assertTrue((ROOT / file).is_file())
                    self.assertGreater(int(line), 0)
                for target in ("windows", "web"):
                    card = detail(self.data, key, target, None, False)
                    self.assertLessEqual(len(catalog.encode(card)), 6144)
                    if not card["examples"]:
                        continue
                    ex = card["example"]
                    self.assertTrue(ex["code"].strip())
                    if ex["language"] == "json":
                        json.loads(ex["code"])
                    elif key.startswith("lua:") and key != "lua:context":
                        self.assertIn(key, [k for k, _, _ in examples.lua_calls(ex["code"], "test", 1)])
        self.assertEqual(self.query("--detail", "lua:context")["item"]["requiredHooks"], ["update"])
        self.assertIn("id", self.items["scene:game"]["fields"])
        self.assertIn("roughness", self.items["scene:mesh.materials"]["fields"])
        self.assertIn("keepDistance", self.items["scene:partition"]["fields"])
        self.assertIn("motor", self.items["scene:joints3d"]["fields"])

    def test_signature_only_for_corresponding_formals(self):
        card = self.query("--detail", "lua:footing3D")["item"]
        self.assertEqual(card["signature"], "c.footing3D(actor, feet, options)")
        self.assertEqual(card["optional"], ["options"])
        self.assertIn("script3d.hpp:", card["declaration"])
        self.assertNotIn("signature", self.items["lua:joint3D"])
        self.assertNotIn("lua:collision3D", self.items)  # C++ only
        self.assertIn(
            "c.footing3D(", self.query("--detail", "lua:footing3D", "--example", 2)["item"]["example"]["code"]
        )

    def test_read_only_pages_and_hybrid_project_route(self):
        first = self.query("--kind", "lua", "--limit", 2)
        second = self.query("--kind", "lua", "--limit", 2, "--offset", first["nextOffset"])
        self.assertFalse({r["id"] for r in first["results"]} & {r["id"] for r in second["results"]})
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"IFSCAPE_HOME": tmp}):
            project = Path(tmp) / "项目 甲"
            project.mkdir()
            (project / "game.json").write_bytes((ROOT / "templates/basic3d/game.json").read_bytes())
            opts = app._parse(["guide", "--project", str(project), "--detail", "scene:game"])
            with patch.object(catalog, "load", return_value=(self.data, {"luaPlayers": ["windows"]})):
                self.assertEqual(guide.dispatch(opts)["project"]["route"], "prebuiltLua")
                opts.target = "web"
                self.assertEqual(guide.dispatch(opts)["project"]["route"], "compiler")
                opts.target = "windows"
                (project / "src").mkdir()
                (project / "src/game.cpp").touch()
                result = guide.dispatch(opts)
                self.assertEqual(result["project"]["route"], "compiler")
                self.assertTrue(result["project"]["cpp"])
                self.assertIn("windows-cpp", result["checkTarget"])
            self.assertEqual(list(Path(tmp).iterdir()), [project])

    def test_target_specific_usage_and_workshop_command(self):
        for name in ("benchmark", "build", "studio open"):
            key = "cli:" + name
            native = detail(self.data, key, "windows", None, False)
            web = detail(self.data, key, "web", None, True)
            self.assertTrue(native["example"]["code"].startswith("python ifscape.py "))
            self.assertTrue(web["example"]["code"].startswith(".\\Ifscape.Cli.exe "))
            self.assertIn("web", web["example"]["code"])
            self.assertNotIn("--profile", web["example"]["code"])
        web = self.query("--detail", "cli:benchmark", "--target", "web")["item"]
        self.assertIn("--profile", web["unsupportedOptions"])
        self.assertNotIn("d3d12", self.query("--target", "web", "--detail", "scene:player")["item"]["example"]["code"])
        self.assertEqual(
            self.items["cli:benchmark"]["options"]["--warmup"]["default"], app._parse(["benchmark"]).warmup
        )
        self.assertIn(
            "windowsTextures", self.query("--target", "web", "--detail", "scene:player")["item"]["ignoredFields"]
        )

    def test_explicit_project_locations_and_literal_argument_vector(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"IFSCAPE_HOME": tmp}):
            project = Path(tmp) / "工作 & 甲"
            scripts = project / "assets/scripts"
            scripts.mkdir(parents=True)
            (project / "game.json").write_bytes((ROOT / "templates/basic3d/game.json").read_bytes())
            code = "--[=[\nc.footing3D()\n]=]\nctx.footing3D('private', feet)\n"
            (scripts / "main.lua").write_text(code, encoding="utf-8")
            (scripts / "large.lua").write_bytes(b" " * (512 * 1024 + 1))
            result = self.query("--project", project, "--detail", "lua:footing3D")
            direct = result["project"]["directCalls"]
            self.assertTrue(direct["limited"])
            self.assertEqual(direct["at"], ["assets/scripts/main.lua:4"])
            self.assertNotIn(b"private", catalog.encode(result["project"]))
            example = self.query("--project", project, "--detail", "cli:build")["item"]["example"]
            self.assertIn(str(project), example["argv"])
            self.assertEqual(app._parse(example["argv"][2:]).directory, str(project))
            self.assertNotIn("argv", self.query("--project", project, "--detail", "cli:package")["item"]["example"])
            self.assertEqual(list(Path(tmp).iterdir()), [project])

    def test_unknown_usage_has_actionable_errors(self):
        for argv, code in (
            (("--limit", 9), "usage"),
            (("--detail", "lua:unknown"), "guide_id"),
            (("--example", 1), "usage"),
            (("--check", "q"), "usage"),
            (("--detail", "lua:footing3D", "--example", 10000), "guide_example"),
        ):
            with self.subTest(argv=argv), self.assertRaises(Problem) as caught:
                self.query(*argv)
            self.assertEqual(caught.exception.code, code)

    def test_source_drift_is_not_silently_guessed(self):
        def renamed(path):
            return (ROOT / path).read_text(encoding="utf-8").replace('op=="footing3D"', 'op=="typo3D"')

        with self.assertRaisesRegex(Problem, "registry"):
            dict(symbols.lua(renamed))
        for lang, text in (
            ("lua", 'c.unknownMethod("x")'),
            ("json", "{"),
            ("powershell", "python ifscape.py asset unknown"),
            ("powershell", "python ifscape.py benchmark --unknown-option"),
        ):
            with self.subTest(text=text), self.assertRaises(Problem):
                examples.markdown(dict(self.items), {}, "docs/test.md", f"# Test\n```{lang}\n{text}\n```\n")
        self.assertFalse(list(examples.lua_calls('-- c.typo()\nlocal s="c.other()"', "test", 1)))
        self.assertEqual(rank(self.items, "c.footing3D", "lua")[0], "lua:footing3D")

    def test_workshop_integrity_and_detached_lookup(self):
        with tempfile.TemporaryDirectory() as tmp:
            kit = Path(tmp) / "离线 工具"
            engine = kit / "Engine"
            file = engine / catalog.INDEX
            file.parent.mkdir(parents=True)
            (kit / "Ifscape.Cli.exe").touch()
            raw = catalog.encode(self.data)
            file.write_bytes(raw)
            sha = hashlib.sha256(raw).hexdigest()
            info = {"version": VERSION, "luaPlayers": ["windows"], "sha256": {"Engine/" + catalog.INDEX: sha}}
            (kit / "package.json").write_bytes(catalog.encode(info))
            with patch.object(catalog, "ROOT", engine):

                def unavailable():
                    self.fail("Looking up a shipped guide must not construct the full command tree")

                self.assertEqual(catalog.load(unavailable)[0], self.data)  # no bindings, docs or templates on disk
                changed = {**self.data, "inputs": {**self.data["inputs"], "docs/materials.md": "edit"}}
                with patch.object(catalog, "build", return_value=changed), self.assertRaises(Problem) as drift:
                    catalog.load(app.parser, check=True)
                self.assertEqual(drift.exception.details["files"], ["docs/materials.md"])
                file.write_bytes(raw + b" ")
                with self.assertRaises(Problem) as checksum:
                    catalog.load(unavailable)
                self.assertEqual(checksum.exception.code, "guide_drift")
