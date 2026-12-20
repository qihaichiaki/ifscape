"""FBX relinking, import ownership and the optional real Blender round trip."""

from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import struct
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tests.cli.test_dcc import model
from toolchain.assets import art, blender, fbx, fbx_binary, preflight
from toolchain.assets.models import _metadata
from toolchain.build.content import sha256
from toolchain.projects.project import ROOT, Problem, read_object, scratch_dir, write_json


def binary(version=7400, *, image=None, marker="", secondary=None, notice=""):
    """Tiny container metadata. Geometry is supplied by the fake Blender process."""
    buf = bytearray(fbx_binary.MAGIC + struct.pack("<I", version))
    header = struct.Struct("<QQQB" if version >= 7500 else "<IIIB")

    def value(v):
        if isinstance(v, str):
            raw = v.encode()
            return struct.pack("<cI", b"S", len(raw)) + raw
        return struct.pack("<ci", b"I", v) if abs(v) < 2**31 else struct.pack("<cq", b"L", v)

    def emit(key, props, children=()):
        start = len(buf)
        raw = b"".join(value(v) for v in props)
        buf.extend(bytes(header.size) + key.encode() + raw)
        for child in children:
            emit(*child)
        if children:
            buf.extend(bytes(header.size))
        header.pack_into(buf, start, len(buf), len(props), len(raw), len(key))

    axes = fbx_binary.axis_settings("Y", "-Z")
    emit("FBXHeaderExtension", [], [("SceneInfo", [], [("MetaData", [], [("Copyright", [notice])])])])
    emit("GlobalSettings", [], [("Properties70", [], [("P", [k, "int", "", "", v]) for k, v in axes.items()])])
    objects = [
        ("Model", [1, "tip", "LimbNode"]),
        (
            "AnimationStack",
            [2, "wave", ""],
            [("Properties70", [], [("P", ["LocalStop", "KTime", "", "", 23093079000])])],
        ),
    ]
    for n, path in enumerate(filter(None, (image, secondary))):
        objects.append(
            (
                "Video",
                [n + 3, "image", "Clip"],
                [
                    ("Filename", [path]),
                    ("RelativeFilename", [path]),
                    ("Properties70", [], [("P", ["Path", "KString", "", "", path])]),
                ],
            )
        )
    emit("Objects", [], objects + [("Model", [77, "pin", "Mesh"])])
    emit("Creator", [marker])
    buf.extend(bytes(header.size))
    return bytes(buf)


class FbxImport(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=scratch_dir())
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        (self.home / "workspace").mkdir()
        self.enterContext(patch.dict(os.environ, IFSCAPE_HOME=str(self.home / "workspace")))
        self.game = self.home / "作品 模型"
        self.recipe = self.game / "art/配方.json"
        self.source = self.game / "art/甲.fbx"
        self.target = self.game / "assets/甲.glb"
        write_json(self.game / "game.json", {})
        self.spec = {"source": "甲.fbx", "output": "assets/甲.glb", "sockets": ["tip"]}
        write_json(self.recipe, self.spec)
        self.source.write_bytes(binary())
        exe = self.home / ("blender.exe" if os.name == "nt" else "blender")
        exe.touch()
        self.args = SimpleNamespace(recipe=self.recipe, blender=exe, replace=None, status=False, reimport=False)

    def run_fake(self, cmd, **options):
        for flag in ("--offline-mode", "--disable-autoexec", "--factory-startup", "--background"):
            self.assertIn(flag, cmd)
        cwd = options["cwd"]
        job = read_object(cwd / "job.json")
        self.assertEqual(Path(job["source"]), cwd / "model.fbx")
        self.assertEqual(Path(job["destination"]), cwd / "model.glb")
        self.assertNotIn(str(self.source), str(job))

        def rights(doc):
            if "copyright" in job:
                doc["asset"]["copyright"] = job["copyright"]

        Path(job["destination"]).write_bytes(model(edit=rights))
        write_json(
            cwd / "status.json",
            {
                "version": "test",
                "fps": 30,
                "fbx": {
                    "actions": [{"source": "wave", "name": "wave", "duration": 0.5}],
                    "textures": {},
                    "roots": ["pin", "tip"],
                    "rigs": [{"name": "pin", "roots": ["tip"]}],
                },
            },
        )
        return SimpleNamespace(returncode=0)

    def call(self, **flags):
        return blender.dispatch(SimpleNamespace(**(vars(self.args) | flags)))

    def fails(self, code, **flags):
        with self.assertRaises(Problem) as caught:
            self.call(**flags)
        self.assertEqual(caught.exception.code, code)
        return caught.exception.details

    def test_binary_paths_are_replaced_without_searching_and_offsets_survive(self):
        origin = r"\\server\outside\砖.png"
        for version in (7400, 7500):
            self.source.write_bytes(binary(version, image=origin))
            staged = self.home / "private.fbx"
            meta = fbx_binary.stage(self.source, staged, {"up": "Z", "forward": "-Y"}, sha256(self.source))
            self.assertEqual(meta["axes"]["up"], "Y")
            self.assertNotIn(origin.encode(), staged.read_bytes())
            self.assertEqual(staged.read_bytes().count(b"map0000.png"), 3)
            again = fbx_binary.stage(staged, None, {}, sha256(staged))
            self.assertEqual(meta["importAxes"], again["axes"])
            self.assertEqual(again["takes"], meta["takes"])
        self.assertEqual(self.fails("fbx_textures", status=True)["missing"], ["砖.png"])
        self.source.write_bytes(binary(image=origin, secondary="other/砖.png"))
        self.fails("invalid_fbx", status=True)

    def test_corrupt_or_unsafe_fbx_never_launches_blender(self):
        with patch.object(blender.subprocess, "run") as invoke:
            for data in (
                b"; ASCII FBX 7.4" * 10,
                binary()[:35],
                binary()[:-10],
                binary()[:27] + b"\xff" * 4 + binary()[31:],
            ):
                self.source.write_bytes(data)
                self.fails("invalid_fbx")
            self.source.write_bytes(binary(image="map.png"))
            for bad in (
                {"missing": "bad"},
                {"up": "Y", "forward": "-Y"},
                {"scale": True},
                {"textures": {"map.png": "../map.png"}},
                {"textures": {"map.png": r"C:\map.png"}},
                {"textures": {"map.png": "map.png", "MAP.png": "other.png"}},
                {"rename": {"wave": 3}},
            ):
                write_json(self.recipe, self.spec | {"fbx": bad})
                with self.subTest(bad=bad):
                    self.fails("invalid_recipe")
            invoke.assert_not_called()
        self.assertFalse(self.target.exists())

    def test_incremental_import_tracks_bytes_recipe_tool_and_destination(self):
        with patch.object(blender.subprocess, "run", side_effect=self.run_fake) as invoke:
            self.assertEqual("missing", self.call(status=True)["status"])
            self.assertFalse(self.target.exists())
            invoke.assert_not_called()
            first = self.call(reimport=True)
            self.assertEqual("created", first["status"])
            self.assertEqual("current", self.call(reimport=True)["status"])
            self.fails("exists")
            self.assertEqual(invoke.call_count, 1)
            stamp = self.source.stat().st_mtime_ns
            self.source.write_bytes(binary(marker="revision"))
            os.utime(self.source, ns=(stamp, stamp))
            self.assertEqual(["source"], self.call(status=True)["changes"])
            self.assertEqual("updated", self.call(reimport=True)["status"])
            self.args.blender.write_bytes(b"updated")
            self.assertEqual(["blender"], self.call(status=True)["changes"])
            write_json(self.recipe, self.spec | {"budget": {"triangles": 0}})
            self.fails("preflight_failed", reimport=True)
            self.assertEqual(first["sha256"], sha256(self.target))
            write_json(self.recipe, self.spec)
            self.target.write_bytes(model(endpoint=1))
            self.assertEqual("modified", self.fails("changed", reimport=True)["status"])
            self.assertEqual(invoke.call_count, 3)
            self.call(replace=sha256(self.target))
            record = fbx.receipt(self.recipe, self.target)
            record.write_text("{}", encoding="utf-8")
            self.assertEqual("untracked", self.fails("changed", reimport=True)["status"])
            self.assertEqual(invoke.call_count, 4)

    def test_check_only_does_not_start_blender_rewrite_model_or_change_tool_identity(self):
        with patch.object(blender.subprocess, "run", side_effect=self.run_fake) as invoke:
            self.call(reimport=True)
            old = sha256(self.target), self.target.stat().st_mtime_ns
            receipt = fbx.receipt(self.recipe, self.target)
            stamp = sha256(receipt)
            tool = sha256(self.args.blender)
            with patch.dict(os.environ, IFSCAPE_BLENDER=""):
                write_json(self.recipe, self.spec | {"sockets": ["missing"]})
                self.fails("preflight_failed", reimport=True, blender=None)
                self.assertEqual(sha256(receipt), stamp)
                write_json(self.recipe, self.spec | {"budget": {"triangles": 5}})
                state = self.call(status=True, blender=None)
                self.assertTrue(state["checkOnly"])
                self.assertFalse(state["blenderReady"])
                self.assertEqual(state["changes"], ["recipe"])
                result = self.call(reimport=True, blender=None, expected=state["inputSha256"])
                self.assertTrue(result["checkOnly"])
                self.assertEqual(result["blenderRuns"], 0)
                self.assertEqual(read_object(receipt)["inputs"]["blender"], tool)
                self.assertEqual(self.call(status=True)["status"], "current")
                self.assertEqual(old, (sha256(self.target), self.target.stat().st_mtime_ns))
                for option in ({"copyright": "Creator"}, {"fbx": {"scale": 1.1}}, {"animations": "none"}):
                    write_json(self.recipe, self.spec | option)
                    self.assertNotIn("checkOnly", self.call(status=True, blender=None))
                    self.fails("missing_blender", reimport=True, blender=None)
            invoke.assert_called_once()

    def test_late_recipe_edit_cancels_validation_only_approval(self):
        with patch.object(blender.subprocess, "run", side_effect=self.run_fake) as invoke:
            self.call(reimport=True)
            receipt = fbx.receipt(self.recipe, self.target)
            before = sha256(receipt)
            spec = self.spec | {"budget": {"triangles": 8}}
            write_json(self.recipe, spec)
            args = SimpleNamespace(
                **(vars(self.args) | dict(project=self.game, reimport=True, check_only=True, blender=None))
            )

            def attack(file, target, info, publish):
                self.assertIsNone(file)
                self.assertTrue(info["checkOnly"])
                write_json(self.recipe, self.spec | {"fbx": {"scale": 2}})
                publish()

            with patch.dict(os.environ, IFSCAPE_BLENDER="must-not-fallback.exe"), self.assertRaises(Problem) as failed:
                blender.dispatch(args, draft=spec, staged=attack)
            self.assertEqual(failed.exception.code, "changed")
            self.assertEqual(sha256(receipt), before)
            invoke.assert_called_once()

    def test_texture_inputs_and_links(self):
        self.source.write_bytes(binary(image="../../outside/brick.png"))
        write_json(self.recipe, self.spec | {"fbx": {"textures": {"brick.png": "砖.png"}}})
        image = self.source.with_name("砖.png")
        self.fails("missing_source")
        image.write_bytes(b"1")

        def snapshot():
            return fbx.dependencies(self.recipe, read_object(self.recipe), self.source, self.args.blender)[0]

        first = snapshot()
        image.write_bytes(b"2")
        self.assertNotEqual(first["textures"], snapshot()["textures"])
        os.link(image, self.home / "original.png")
        self.fails("linked_path")

    def test_motion_libraries_never_publish_to_runtime_assets(self):
        motion = self.spec | {"fbx": {"motionOnly": True}}
        write_json(self.recipe, motion)
        self.fails("invalid_recipe", status=True)
        write_json(self.recipe, motion | {"output": "art/source.glb", "animations": "none"})
        self.fails("invalid_recipe", status=True)
        write_json(self.recipe, motion | {"output": "art/source.glb"})
        self.fails("fbx_motion", status=True)  # This source includes a visible mesh.
        self.fails("invalid_recipe", status=True, project=self.game)
        self.assertFalse(self.target.exists())

    def test_authored_library_joint_count_is_independent_of_player_skin_budget(self):
        def skeleton(doc):
            del doc["meshes"], doc["materials"]
            doc["nodes"][0] = {"name": "rig"}
            doc["nodes"].extend({"name": f"aux{i}"} for i in range(256))
            doc["nodes"][1]["children"] = list(range(2, 258))
            doc["skins"][0]["joints"] = list(range(1, 258))

        self.target.parent.mkdir()
        self.target.write_bytes(model(edit=skeleton))
        result = preflight.inspect(self.target, {"fbx": {"motionOnly": True}})
        self.assertEqual(result["joints"], [257])
        with self.assertRaises(Problem):
            art.describe(self.target)
        with self.assertRaises(Problem):
            preflight.inspect(self.target, {"fbx": {"motionOnly": True}, "budget": {"joints": 256}})

    def test_preserve_authored_notice_without_duplicate_or_truncation(self):
        original = "© Studio — 唐\n保留原样  "
        self.source.write_bytes(binary(notice=original))
        write_json(self.recipe, self.spec | {"copyright": "Additional team notice"})
        with patch.object(blender.subprocess, "run", side_effect=self.run_fake):
            result = self.call()
        expected = original + "\nAdditional team notice"
        self.assertEqual(result["copyright"], expected)
        self.assertEqual(preflight.notices(expected, original), expected)
        self.assertEqual(preflight.notices(expected, expected), expected)
        self.assertEqual(result["fbx"]["copyright"], original)

    def test_studio_draft_approval_across_threads_and_cancellation(self):
        path = self.recipe.with_name("新配方.json")
        self.args.recipe = path
        self.args.project = self.game
        preview = blender.fbx_status(self.game, path, self.spec)
        self.assertFalse(preview["blenderReady"])
        self.assertNotIn("inputSha256", preview)
        preview = blender.fbx_status(self.game, path, self.spec, self.args.blender)
        self.args.expected = preview["inputSha256"]
        self.assertFalse(path.exists())
        calls = []

        def accept(file, target, report, publish):
            calls.append(publish)
            self.assertFalse(path.exists())
            self.assertFalse(target.exists())
            self.assertEqual(sha256(file), report["sha256"])
            self.assertEqual(target, self.target)
            with ThreadPoolExecutor(max_workers=1) as pool:
                return pool.submit(publish).result()

        with patch.object(blender.subprocess, "run", side_effect=self.run_fake):
            with self.assertRaises(Problem) as exc:
                blender.dispatch(self.args, draft=self.spec, staged=lambda *_: None)
            self.assertEqual(exc.exception.code, "import_cancelled")
            self.assertFalse(path.exists())
            self.assertFalse(self.target.exists())
            installed = blender.dispatch(self.args, draft=self.spec, staged=accept)
            self.assertEqual(sha256(path), preview["recipeSha256"])
            self.assertEqual(sha256(self.target), installed["sha256"])
            with self.assertRaises(Problem):
                calls[0]()
            self.args.reimport = True
            self.assertEqual("current", blender.dispatch(self.args, draft=self.spec, staged=accept)["status"])
            self.assertEqual(len(calls), 1)
            with self.assertRaises(Problem):
                blender.fbx_status(self.game, path, self.spec | {"budget": {"joints": 0}})
            with self.assertRaises(Problem):
                blender.fbx_status(self.game, self.game / "other.json", self.spec)

    def test_studio_rechecks_source_and_staged_copy_after_trial(self):
        path = self.recipe.with_name("新配方.json")
        self.args.recipe = path
        self.args.project = self.game
        preview = blender.fbx_status(self.game, path, self.spec, self.args.blender)
        self.args.expected = preview["inputSha256"]
        with patch.object(blender.subprocess, "run", side_effect=self.run_fake) as run:
            for subject in ("staged", "source", "preview"):

                def change(file, target, report, publish):
                    (file if subject == "staged" else self.source).write_bytes(binary(marker="revision"))
                    publish()

                with self.subTest(subject=subject), self.assertRaises(Problem) as exc:
                    blender.dispatch(self.args, draft=self.spec, staged=change)
                self.assertEqual(exc.exception.code, "changed")
                self.assertFalse(self.target.exists())
                self.assertFalse(path.exists())
            self.assertEqual(run.call_count, 2)

    def test_concurrent_changes_and_conversion_losses_keep_the_old_glb(self):
        with patch.object(blender.subprocess, "run", side_effect=self.run_fake):
            installed = self.call()

        def change(cmd, **options):
            result = self.run_fake(cmd, **options)
            self.source.write_bytes(binary(marker="newer"))
            return result

        with patch.object(blender.subprocess, "run", side_effect=change):
            self.fails("changed", replace=installed["sha256"])

        def lose(cmd, **options):
            result = self.run_fake(cmd, **options)
            path = options["cwd"] / "status.json"
            data = read_object(path)
            data["fbx"]["actions"] = []
            write_json(path, data)
            return result

        with patch.object(blender.subprocess, "run", side_effect=lose):
            err = self.fails("fbx_conversion", reimport=True)
            self.assertEqual(["wave"], err["issues"][0]["missing"])
        self.assertEqual(installed["sha256"], sha256(self.target))
        self.assertEqual("stale", self.call(status=True)["status"])

    @unittest.skipUnless(os.getenv("IFSCAPE_TEST_BLENDER"), "Set IFSCAPE_TEST_BLENDER for the CC0 FBX round trip")
    def test_real_blender_all_joints_and_takes_and_both_texture_paths(self):
        self.args.blender = Path(os.environ["IFSCAPE_TEST_BLENDER"])
        generator = ROOT / "tests/fixtures/dcc/make_fbx.py"
        fixtures = self.recipe.parent / "原始 文件"
        subprocess.run(
            [
                self.args.blender,
                "--background",
                "--factory-startup",
                "--disable-autoexec",
                "--offline-mode",
                "--threads",
                "2",
                "--python-exit-code",
                "1",
                "--python",
                generator,
                "--",
                fixtures,
            ],
            cwd=self.home,
            check=True,
            timeout=120,
        )
        reference = preflight.inspect(ROOT / "templates/locomotion/assets/models/actor.glb")
        expected = {clip["name"]: clip["duration"] for clip in reference["clips"]}
        spans = []
        grouped = {}
        for name, unit, up in (("厘米", 0.01, "Y"), ("米", 1, "Z")):
            options = {} if up == "Z" else {"textures": {"砖 色.png": "原始 文件/贴图.png"}}
            options["rename"] = {"Armature|Walk": "行走"}
            rule = {
                "source": f"原始 文件/{name}.fbx",
                "output": f"assets/{name}.glb",
                "fbx": options,
                "sockets": ["root", "pelvis", "ball_l", "ball_r"],
                "materials": ["M_Main", "M_Joints"],
            }
            write_json(self.recipe, rule)
            original = sha256(fixtures / (name + ".fbx"))
            result = self.call()
            self.assertEqual(unit, result["fbx"]["metersPerUnit"])
            grouped[name] = rule, result["sha256"]
            self.assertEqual(up, result["fbx"]["axes"]["up"])
            self.assertEqual(["Armature"], result["fbx"]["roots"])
            self.assertEqual(["root"], result["blender"]["fbx"]["rigs"][0]["roots"])
            self.assertCountEqual(reference["skinJoints"][0], result["skinJoints"][0])
            self.assertEqual(result["images"], 1)
            self.assertEqual(result["fbx"]["textures"][0]["embedded"], up == "Z")
            self.assertEqual(
                expected, {("Walk" if c["name"] == "行走" else c["name"]): c["duration"] for c in result["clips"]}
            )
            self.assertEqual(original, sha256(fixtures / (name + ".fbx")))
            doc, _ = _metadata(Path(result["file"]))
            for clip in doc["animations"]:
                for channel in clip["channels"]:
                    if doc["nodes"][channel["target"]["node"]]["name"] in ("root", "Armature"):
                        sampler = clip["samplers"][channel["sampler"]]
                        self.assertNotEqual(sampler.get("interpolation"), "STEP")
            pos = doc["accessors"][doc["meshes"][0]["primitives"][0]["attributes"]["POSITION"]]
            spans.append([round(hi - lo, 4) for lo, hi in zip(pos["min"], pos["max"])])
            self.assertGreater(spans[-1][1], 1.8)
            self.assertLess(spans[-1][1], 1.9)
            self.assertEqual("current", self.call(reimport=True)["status"])
        self.assertEqual(spans[0], spans[1])

        # A separate animation-only FBX must restore the motions on a
        # genuinely static target. Exercise the same commands as a creator.
        performer = "Quaternius — Universal Animation Library (CC0)"
        material = "若境 · 面板贴图"
        motion = {
            "source": "原始 文件/动作.fbx",
            "output": "art/动作.glb",
            "fbx": {"motionOnly": True},
            "copyright": performer,
        }
        write_json(self.recipe, motion)
        bank = self.call()
        grouped["动作"] = motion, bank["sha256"]
        manifest = self.recipe.with_name("imports.json")
        write_json(manifest, {"imports": [name + ".json" for name in grouped]})
        for name, (spec, _) in grouped.items():
            dest = Path(spec["output"]).with_name(f"组-{name}.glb")
            write_json(manifest.with_name(name + ".json"), spec | {"output": dest.as_posix()})
        joint = self.call(recipe=manifest, reimport=True, expected=None)
        self.assertEqual(joint["blenderRuns"], 1)
        self.assertEqual([row["sha256"] for row in joint["changes"]], [signature for _, signature in grouped.values()])
        self.assertEqual(self.call(recipe=manifest, reimport=True, expected=None)["status"], "current")
        texture = fixtures / "贴图.png"
        original = texture.read_bytes()
        texture.write_bytes(original + b"revised")
        delta = self.call(recipe=manifest, status=True)
        self.assertEqual(delta["summary"]["stale"], 1)
        self.assertEqual(delta["changes"][0]["changedTextures"], ["砖 色.png"])
        texture.write_bytes(original)
        self.assertEqual("motionLibrary", bank["assetKind"])
        self.assertEqual([bank[k] for k in ("meshes", "images", "triangles", "draws")], [0] * 4)
        self.assertCountEqual(bank["animations"], expected)
        self.assertEqual("current", self.call(reimport=True)["status"])
        with self.assertRaises(Problem):
            preflight.inspect(Path(bank["file"]))  # Gameplay models still need a renderable mesh.
        write_json(
            self.recipe,
            {"source": "原始 文件/米.fbx", "output": "assets/静态.glb", "animations": "none", "copyright": material},
        )
        rig = self.call()
        self.assertFalse(rig["animations"])
        parser = ArgumentParser()
        art.register(lambda _, text: parser)

        def command(*args):
            return art.dispatch(parser.parse_args(list(map(str, args))))

        profile = self.game / "art/骨架.json"
        inputs = (bank["file"], rig["file"])
        plan = command("retarget-plan", *inputs, "--root", "root", "--out", profile)
        self.assertEqual("ready", plan["status"])
        self.assertEqual(plan["copyright"], {"source": performer, "target": material})
        self.assertEqual(plan["coverage"]["mapped"], len(reference["skinJoints"][0]))
        baked = command("retarget", *inputs, "--profile", profile, "--out", self.target)
        self.assertEqual(baked["copyright"], material + "\n" + performer)
        self.assertCountEqual(baked["animations"], expected)
        root = command(
            "root-motion",
            self.target,
            "--root",
            "root",
            "--yaw",
            "--clip",
            "Turn90_L",
            "--clip",
            "Walk_Loop",
            "--out",
            self.game / "art/轨迹.glb",
        )
        poses = {clip["name"]: clip.get("rootMotion") for clip in root["clips"]}
        self.assertAlmostEqual(poses["Turn90_L"]["yaw"], 90, places=3)
        self.assertAlmostEqual(poses["Walk_Loop"]["translation"][2], 1.3, places=4)
        self.assertEqual(bank["sha256"], sha256(Path(bank["file"])))
        self.assertEqual(rig["sha256"], sha256(Path(rig["file"])))
