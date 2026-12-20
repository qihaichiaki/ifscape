"""Production root motion, socket reconstruction, malformed authoring data and source protection."""

from argparse import ArgumentParser
import json
from pathlib import Path
import struct
import sys
import tempfile
import unittest

from toolchain.assets import art, preflight
from toolchain.build.package import sha256
from toolchain.paths import ROOT, TOOLS
from toolchain.projects.project import Problem, scratch_dir

sys.path.insert(0, str(TOOLS / "python"))
import numpy as np
from toolchain.assets.retarget_io import Writer, library
from toolchain.assets.retarget_pose import Body, rotate

MODEL = ROOT / "templates/locomotion/assets/models/actor.glb"


def variant(model, target, edit):
    data = model.read_bytes()
    (size,) = struct.unpack_from("<I", data, 12)
    doc = json.loads(data[20 : 20 + size])
    binary = data[20 + size :]
    edit(doc)
    header = json.dumps(doc, separators=(",", ":")).encode()
    header += b" " * (-len(header) % 4)
    target.write_bytes(
        struct.pack("<4sIII4s", b"glTF", 2, 20 + len(header) + len(binary), len(header), b"JSON") + header + binary
    )


def verify(source, output, clips):
    with library(source) as raw, library(output) as cooked:
        assert cooked.doc["meshes"] == raw.doc["meshes"]
        assert cooked.doc["skins"] == raw.doc["skins"]
        assert cooked.nodes == raw.nodes
        assert list(cooked.clips) == list(raw.clips)
        ids = [raw.node(name) for name in ("root", "pelvis", "Head", "hand_l", "foot_r")]
        for name in raw.clips:
            if name not in clips:
                assert cooked.clips[name] == raw.clips[name]
                continue
            phase = np.linspace(0, 1, 157)
            times = phase * raw.length(name)
            before, after = [Body(r, ids, None).fk(r.sample(name, times), len(times)) for r in (raw, cooked)]
            # Extracted axes stay at the authored first frame.
            flat = after[ids[0]].p
            np.testing.assert_allclose(flat[:, [0, 2]] - flat[:1, [0, 2]], 0, atol=2e-5)
            motion = cooked.clips[name]["extras"]["ifscapeRootMotion"]
            curve = np.asarray(motion["keys"])
            if motion["version"] == 2:
                np.testing.assert_allclose(flat[:, 1] - flat[0, 1], 0, atol=2e-5)
                x, y, z, yaw = (np.interp(phase, curve[:, 0], curve[:, i]) for i in (1, 2, 3, 4))
            else:
                np.testing.assert_allclose(flat[:, 1], before[ids[0]].p[:, 1], atol=2e-5)
                x, z, yaw = (np.interp(phase, curve[:, 0], curve[:, i]) for i in (1, 2, 3))
                y = np.zeros(len(times))
            yaw = np.radians(yaw) / 2
            q = np.column_stack((np.zeros(len(times)), np.sin(yaw), np.zeros(len(times)), np.cos(yaw)))
            offset = np.column_stack((x, y, z))
            for node in ids:
                # A local offset also tests rotations, including hands and feet.
                for local in ([0, 0, 0], [0.1, -0.2, 0.3]):
                    restored = rotate(q, after[node].point(local)) + offset
                    np.testing.assert_allclose(restored, before[node].point(local), atol=1e-4, err_msg=name)


class RootMotion(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=scratch_dir())
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name)
        self.out = self.path / "in-place.glb"
        self.parser = ArgumentParser()
        art.register(lambda _, help_text: self.parser)

    def bake(self, *extra, source=MODEL, root="root", target=None):
        fields = ["root-motion", str(source), "--root", root, "--out", str(target or self.out), *extra]
        return art.dispatch(self.parser.parse_args(fields))

    def test_reconstructs_original_sockets(self):
        result = self.bake("--yaw")
        clips = {row["name"]: row["rootMotion"] for row in result["clips"]}
        self.assertEqual(result["sourceSha256"], sha256(MODEL))
        with library(MODEL) as original:
            self.assertEqual(set(clips), set(original.clips))
        self.assertTrue({"GroundSit_Exit", "Crawl_Exit", "Counter_Give", "Interact"}.issubset(clips))
        self.assertAlmostEqual(clips["Walk_Loop"]["translation"][2], 1.3, places=6)
        self.assertAlmostEqual(clips["Sprint_Loop"]["translation"][2], 5.5, places=6)
        self.assertAlmostEqual(clips["Turn90_L"]["yaw"], 90, places=4)
        self.assertAlmostEqual(clips["Turn90_R"]["yaw"], -90, places=4)
        self.assertGreater(clips["Sword_Attack"]["keys"], 2)
        verify(MODEL, self.out, clips)

    def test_named_selection_pivot_and_custom_metadata(self):
        source = self.path / "pivot.glb"

        def setup(doc):
            parent = next(node for node in doc["nodes"] if node["name"] == "Armature")
            parent.update(translation=[4, 2, -5], rotation=[0, 2**-0.5, 0, 2**-0.5], scale=[2, 2, 2])
            clips = {row["name"]: row for row in doc["animations"]}
            turn = clips["Turn90_L"]
            turn["extras"] = {"author": "Quaternius", "nested": {"markers": [1, 2, 3]}}
            # Combine the source's own walk and turn, retaining an off-origin pivot.
            self.assertEqual(turn["channels"][0]["target"]["path"], "translation")
            turn["samplers"][0] = clips["Walk_Loop"]["samplers"][0]

        variant(MODEL, source, setup)
        result = self.bake("--yaw", "--clip", "Turn90_L", source=source)
        self.assertEqual([row["name"] for row in result["clips"] if "rootMotion" in row], ["Turn90_L"])
        with library(self.out) as cooked:
            meta = cooked.clips["Turn90_L"]["extras"]
            self.assertEqual(meta["author"], "Quaternius")
            self.assertEqual(meta["nested"], {"markers": [1, 2, 3]})
        verify(source, self.out, {"Turn90_L"})

    def test_translation_only_preserves_the_original_turn(self):
        result = self.bake("--clip", "Turn90_L", "--clip", "Sword_Attack")
        turn = next(row for row in result["clips"] if row["name"] == "Turn90_L")
        self.assertEqual(turn["rootMotion"]["yaw"], 0)
        verify(MODEL, self.out, {"Turn90_L", "Sword_Attack"})

    def test_bind_origin_removes_only_authored_horizontal_start_offset(self):
        source = self.path / "offset.glb"
        name = "Walk_Loop"
        with library(MODEL) as rig:
            writer = Writer(rig)
            sampler = rig.clips[name]["samplers"][0]
            values = rig._rows(sampler["output"], "VEC3") + [0.5, 0.4, -0.8]
            sampler["output"] = writer.accessor(values)
            writer.save(source)
        result = self.bake("--clip", name, "--origin", "bind", source=source)
        np.testing.assert_allclose(result["startOffsets"][name], [0.5, -0.8], atol=1e-6)
        with library(self.out) as baked:
            node = baked.node("root")
            pose = baked.sample(name, np.array([0, 0.45, 1.2]))[node, "translation"]
            np.testing.assert_allclose(pose, [[0, 0.4, 0]] * 3, atol=1e-6)
            curve = baked.clips[name]["extras"]["ifscapeRootMotion"]["keys"]
            np.testing.assert_allclose(curve[-1], [1, 0, 1.3, 0], atol=1e-6)

    def test_vertical_displacement_keeps_all_socket_offsets_and_declares_its_axes(self):
        source = self.path / "rise.glb"
        name = "Walk_Loop"
        with library(MODEL) as rig:
            writer = Writer(rig)
            sampler = rig.clips[name]["samplers"][0]
            values = rig._rows(sampler["output"], "VEC3").copy()
            u = np.linspace(0, 1, len(values))
            values[:, 1] = 0.4 + 1.2 * u + 0.15 * np.sin(2 * np.pi * u)
            sampler["output"] = writer.accessor(values)
            writer.save(source)
        result = self.bake("--clip", name, "--vertical", "--yaw", source=source)
        info = next(row["rootMotion"] for row in result["clips"] if row["name"] == name)
        self.assertTrue(result["vertical"] and info["vertical"])
        np.testing.assert_allclose(info["translation"], [0, 1.2, 1.3], atol=1e-5)
        verify(source, self.out, {name})
        target = self.path / "bound.glb"
        shifted = self.bake("--clip", name, "--vertical", "--origin", "bind", source=source, target=target)
        np.testing.assert_allclose(shifted["startOffsets"][name], [0, 0.4, 0], atol=1e-5)
        with library(target) as baked:
            pose = baked.sample(name, np.array([0, 0.45, 1.2]))[baked.node("root"), "translation"]
            np.testing.assert_allclose(pose, 0, atol=1e-5)
            meta = baked.clips[name]["extras"]["ifscapeRootMotion"]
            self.assertEqual(meta["version"], 2)
            np.testing.assert_allclose(meta["keys"][-1], [1, 0, 1.2, 1.3, 0], atol=1e-5)

    def test_planar_features_cannot_silently_drop_vertical_motion(self):
        self.bake("--vertical", "--clip", "Walk_Loop")
        config = self.path / "match.json"
        profile = dict(left="ball_l", right="ball_r", hips="pelvis", clips=[dict(clip="Walk_Loop")])
        config.write_text(json.dumps(profile), encoding="utf8")
        for fields in [
            ["gait", str(self.out), "--left", "ball_l", "--right", "ball_r", "--clip", "Walk_Loop"],
            ["motion-index", str(self.out), "--profile", str(config)],
        ]:
            with self.subTest(tool=fields[0]), self.assertRaisesRegex(Problem, "without --vertical"):
                art.dispatch(self.parser.parse_args(fields))

    def test_vertical_metadata_needs_an_identity_and_exactly_five_columns(self):
        source = self.path / "invalid-height.glb"
        for version, row in [(2, [0, 0, 0, 0]), (2, [0, 0, 0.1, 0, 0]), (2, [0, 0, False, 0, 0]), (3, [0, 0, 0, 0, 0])]:
            value = {"version": version, "node": "root", "keys": [row, [1, 0, 1, 0, 0]]}
            variant(MODEL, source, lambda d: d["animations"][0].update(extras={"ifscapeRootMotion": value}))
            with self.subTest(row=row), self.assertRaises(Problem) as error:
                preflight.inspect(source)
            self.assertIn("ifscapeRootMotion", str(error.exception.details))

    def test_rejects_bad_target_and_protects_each_source(self):
        original = sha256(MODEL)
        for args in ({"root": "missing"}, {"root": "foot_l"}, {"target": MODEL}):
            with self.subTest(args=args), self.assertRaises(Problem):
                self.bake(**args)
        self.assertEqual(sha256(MODEL), original)
        for args in (("--clip", "absent"), ("--clip", "Walk_Loop", "--clip", "Walk_Loop")):
            with self.subTest(args=args), self.assertRaises(Problem):
                self.bake(*args)
        self.assertFalse(self.out.exists())
        self.bake("--clip", "Walk_Loop")
        digest = sha256(self.out)
        for args in ((), ("--replace", "0" * 64)):
            with self.subTest(args=args), self.assertRaises(Problem):
                self.bake(*args)
            self.assertEqual(sha256(self.out), digest)
        with self.assertRaises(Problem):
            self.bake(source=self.out, target=self.path / "second-pass.glb")
        self.assertFalse((self.path / "second-pass.glb").exists())
        self.bake("--replace", digest, "--yaw")
        self.assertNotEqual(sha256(self.out), digest)

    def test_bad_extras_or_discontinuous_keys_fail_before_publish(self):
        source = self.path / "broken.glb"
        for edit in (
            lambda d: d["animations"][0].update(extras=["non-object"]),
            lambda d: d["animations"][0]["samplers"][0].update(interpolation="STEP"),
        ):
            variant(MODEL, source, edit)
            with self.assertRaises(Problem) as error:
                self.bake(source=source)
            self.assertEqual(error.exception.code, "root_motion")
            self.assertFalse(self.out.exists())

    def test_preflight_rejects_malformed_curves(self):
        source = self.path / "bad.glb"
        for keys in (
            [],
            [[0, 1, 0, 0], [1, 0, 0, 0]],
            [[0, 0, 0, 0], [0.5, 0, 0, 0]],
            [[0, 0, 0, 0], [0, 0, 0, 0], [1, 0, 0, 0]],
            [[0, 0, 0, 0], [1, True, 0, 0]],
        ):
            value = {"version": 1, "node": "root", "keys": keys}
            variant(MODEL, source, lambda d: d["animations"][0].update(extras={"ifscapeRootMotion": value}))
            with self.subTest(keys=keys), self.assertRaises(Problem) as error:
                preflight.inspect(source)
            self.assertIn("ifscapeRootMotion", str(error.exception.details))
