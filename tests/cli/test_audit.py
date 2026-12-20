"""Static asset evidence is useful even when an input is missing or dynamic."""

import json
import hashlib
from pathlib import Path
import tempfile
import unittest

from apps.cli.app import parser
from toolchain.assets.audit import dispatch
from toolchain.projects.project import Problem, scratch_dir, write_json


class AuditTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=scratch_dir())
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.project = self.root / "海 港"
        self.scene = "scenes/bay.json"
        self.model = "assets/models/boat.gltf"
        self.buffer = "assets/geometry/甲 板.bin"
        self.texture = "assets/maps/sea.png"
        self.entry = "assets/scripts/game.lua"
        self.module = "assets/scripts/lib/sail.lua"
        self.bank = "assets/waves.sound.json"
        self.media = "assets/waves.ogg"
        write_json(
            self.project / "game.json", {"id": "bay", "scene": self.scene, "script": self.entry, "preload": [self.bank]}
        )
        write_json(self.project / self.bank, {"events": {"wake": {"files": [self.media]}}})
        write_json(
            self.project / self.scene,
            {
                "entities": [
                    {"mesh": {"model": self.model}},
                    {"mesh": {"model": self.model}},
                ]
            },
        )
        write_json(self.project / "scenes/pier.json", {"sky": self.texture, "portal": self.scene})
        write_json(
            self.project / self.model,
            {
                "buffers": [{"uri": "../geometry/%E7%94%B2%20%E6%9D%BF.bin"}, {"uri": "data:;base64,dA=="}],
                "images": [{"uri": "../maps/sea.png"}],
            },
        )
        self.put(self.entry, '-- require("wrong")\nlocal m=require "lib.sail"')
        self.put(self.module, 'require("game")\nlocal suffix="assets/"..name')
        self.put("src/test.cpp", '// "assets/bad.bin"\n/* "assets/missing.bin" */\nuse("assets/maps/sea.png");')
        self.put(self.media, "wave")
        self.put(self.buffer, "hull")
        self.put(self.texture, "water")
        self.put("assets/spare.bin", "hull")
        self.put("assets/.hidden", "private")
        self.put("userdata/personal", "private")
        self.put("assets/icon.ico", "icon")

    def put(self, name, body):
        file = self.project / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(body, encoding="utf8", newline="\n")

    def audit(self, *args):
        return dispatch(parser().parse_args(["asset", "audit", str(self.project), *map(str, args)]))

    def test_inventory_and_shared_buffers(self):
        result = self.audit("--full")
        self.assertEqual(result, self.audit("--full"))
        self.assertEqual(result["missingCount"], 0)
        self.assertEqual(result["dynamicCount"], 1)
        self.assertNotIn("assets/.hidden", result["files"])
        self.assertNotIn("userdata/personal", result["files"])
        self.assertEqual(result["noEvidence"]["files"], 1)
        self.assertEqual(result["duplicates"]["extraBytes"], 4)
        self.assertEqual(result["duplicates"]["matches"][0]["paths"], [self.buffer, "assets/spare.bin"])
        scene = self.audit("--scene", self.scene)["scene"]
        self.assertEqual(scene["linked"]["files"], 3)
        self.assertEqual(scene["linkedBytes"] - scene["exclusiveBytes"], len("water"))
        self.assertEqual(scene["common"]["files"], 4)
        self.assertEqual(scene["withCommonBytes"], scene["linkedBytes"] + scene["common"]["bytes"])
        self.assertEqual(self.audit("--scene", "scenes/pier.json")["scene"]["files"], 1)
        total = result["assets"]["bytes"]
        self.assertTrue(self.audit("--max-bytes", total)["ok"])
        self.assertFalse(self.audit("--max-bytes", total - 1)["ok"])

    def test_cells_are_loaded_together_but_portals_are_not(self):
        root = "scenes/root.json"
        write_json(self.project / root, {"partition": {"cells": [{"scene": self.scene}, {"scene": self.scene}]}})
        info = self.audit("--scene", root)["scene"]
        local = self.audit("--scene", self.scene)["scene"]
        self.assertEqual(info["linkedBytes"], local["linkedBytes"])
        self.assertEqual(info["partition"]["sourceScenes"], 1)
        self.assertEqual(
            info["partition"]["persistentBytes"] + info["partition"]["cellOnlyBytes"], info["withCommonBytes"]
        )
        why = self.audit("--why", self.buffer)["why"]
        self.assertEqual(why["scenes"], [self.scene, root])
        self.assertTrue(any(path[0]["kind"] == "cell" for path in why["paths"]))

    def test_why_keeps_original_evidence_and_code_separate(self):
        first = self.audit("--why", self.buffer)["why"]
        self.assertEqual(first["scenes"], [self.scene])
        self.assertEqual(first["references"][0]["at"], "/buffers/0/uri")
        self.assertIn([self.scene, self.model], [[step["from"] for step in path] for path in first["paths"]])
        shared = self.audit("--why", self.texture)["why"]
        self.assertEqual(len(shared["scenes"]), 2)
        self.assertIn("L3", {r["at"] for r in shared["references"]})
        self.assertTrue(self.audit("--why", self.media)["why"]["common"])
        self.assertEqual(self.audit("--why", self.module)["why"]["references"][0]["kind"], "module")
        self.assertEqual(self.audit("--why", "assets/icon.ico")["why"]["references"][0]["kind"], "windows")

    def test_missing_never_resolves_through_external_files(self):
        (self.project / self.buffer).unlink()
        outside = self.root / "secret"
        outside.write_bytes(b"secret")
        write_json(
            self.project / "assets/other.gltf",
            {"images": [{"uri": "%2e%2e/%2e%2e/secret"}, {"uri": "https://invalid/"}]},
        )
        write_json(self.project / "assets/references.json", {"q/z~x": self.buffer})
        result = self.audit("--why", self.buffer)
        self.assertEqual(result["issueCount"], 2)
        self.assertEqual(result["missingCount"], 2)
        self.assertIsNone(result["why"]["bytes"])
        self.assertIn("/q~1z~0x", {r["at"] for r in result["why"]["references"]})
        self.assertNotIn(str(outside), json.dumps(result))
        with self.assertRaises(Problem):
            self.audit("--why", "../secret")

    def test_cooked_sampling_counts_the_original_without_trusting_report_paths(self):
        report = self.root / "cooked.json"
        sources = {
            self.texture: hashlib.sha256((self.project / self.texture).read_bytes()).hexdigest(),
            self.model + "#4": "1" * 64,
            "assets/../secret": "0" * 64,
        }
        cache = {"files": {}, "gpu": {"cookedTextures": {"sources": sources}}}
        write_json(report, {"ok": True, "project": "bay", "final": {"scene": self.scene, "resources": cache}})
        result = self.audit("--observed", report)["runtime"]
        self.assertEqual(result["observed"]["bytes"], 5)
        self.assertEqual(result["mismatches"], ["assets/../secret"])
        (self.project / self.texture).write_bytes(b"river")
        self.assertIn(self.texture, self.audit("--observed", report)["runtime"]["mismatches"])

    def test_real_cache_evidence_protects_dynamic_names(self):
        report = self.root / "player.json"
        cache = {"files": {"assets/spare.bin": 4, self.buffer: 7, "engine/font.png": 11}}
        write_json(
            report,
            {
                "ok": True,
                "project": "bay",
                "snapshots": [{"state": {"scene": self.scene, "resources": cache}}],
                "final": {"scene": "scenes/pier.json", "resources": {"files": {self.texture: 5}}},
            },
        )
        result = self.audit("--observed", report, "--observed", report)
        self.assertEqual(result["noEvidence"]["files"], 0)
        self.assertEqual(result["runtime"]["observedOnly"]["bytes"], 4)
        self.assertEqual(result["runtime"]["mismatches"], [self.buffer])
        self.assertEqual(result["runtime"]["observed"]["bytes"], 9)
        write_json(report, {"ok": True, "project": "other"})
        with self.assertRaises(Problem):
            self.audit("--observed", report)
        with self.assertRaises(Problem):
            self.audit("--top", 0)
