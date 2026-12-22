"""Synthetic PMX reader, private material selection and GLB conversion."""

from argparse import ArgumentParser
from dataclasses import replace
from pathlib import Path
from struct import pack
import tempfile
import unittest

import numpy as np
from PIL import Image

from toolchain.assets import art, pmx
from toolchain.assets.pmx_glb import PmxScene, texture_path, toon_curve
from toolchain.assets.pmx_physics import animation_appends, rigid_profile
from toolchain.assets.skin_contacts import closest_surface, strain_edges
from toolchain.assets.retarget_io import library
from toolchain.assets.solved_pose import bake_solved
from toolchain.projects.project import Problem, scratch_dir, write_json


def ribbon(version=2.1, utf8=True):
    """An independent three-vertex pennant with a short chain and one morph."""
    def text(s):
        data = s.encode("utf-8" if utf8 else "utf-16-le")
        return pack("<i", len(data)) + data

    def count(n):
        return pack("<i", n)

    data = bytearray(pack("<4sfB8B", b"PMX ", version, 8, utf8, 0, 1, 1, 1, 1, 1, 1))
    data += text("风铃") + text("Bell") + text("") * 2
    data += count(3)
    for point, uv, deform in [
        ((0, 2, 0), (0, 0), bytes([0, 0])),
        ((1, 1, 0), (1, 0), pack("<Bbbf", 1, 0, 1, .3)),
        ((0, 1, 1), (0, 1), pack("<B4b4f", 2, 1, 0, -1, -1, .8, .2, 0, 0)),
    ]:
        data += pack("<8f", *point, 0, 0, -1, *uv) + deform + pack("<f", 1)
    data += count(3) + bytes([0, 1, 2])
    data += count(2) + text("paint\\ink.png") + text("unselected.bmp")
    data += count(1) + text("Silk") + text("")
    data += pack("<4f7fB5f2b3B", *([1.] * 4), *([0.] * 7), 1, *([0.] * 5), 0, -1, 0, 1, 0)
    data += text("") + count(3)
    data += count(2)
    for name, parent, y in (("Top", -1, 2), ("Edge", 0, 1)):
        data += text(name) + text("") + pack("<3fbiH3f", 0, y, 0, parent, 0, 0, 0, -1, 0)
    data += count(1) + text("Curl") + text("") + bytes([1, 1]) + count(1) + pack("<B3f", 2, 0, .25, .5)
    data += count(0) + count(1) + text("Pole") + text("")
    data += pack("<bBHB14fB", 0, 2, 0, 2, .3, 1, 0, 0, 1, 0, 0, 0, 0, 1, .5, .5, 0, .1, 0)
    data += count(0)
    if version > 2:
        data += count(0)
    return bytes(data)


class PmxTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=scratch_dir())
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        self.source = base / "bell.pmx"
        self.dest = base / "assets" / "bell.glb"
        self.recipe = base / "convert.json"
        self.source.write_bytes(ribbon())
        (base / "paint").mkdir()
        Image.new("RGBA", (2, 2), "blue").save(base / "paint" / "ink.png")

    def run_asset(self, *args):
        parser = ArgumentParser()
        art.register(lambda *unused: parser)
        return art.dispatch(parser.parse_args(["pmx", str(self.source), "--json", *map(str, args)]))

    @staticmethod
    def read_array(scene, index, dtype="<f4"):
        accessor = scene.accessors[index]
        view = scene.views[accessor["bufferView"]]
        return np.frombuffer(scene.data[view["byteOffset"]:][:view["byteLength"]], dtype).reshape(accessor["count"], -1)

    def test_formats_and_bind_conversion(self):
        for version in (2., 2.1):
            for utf8 in (True, False):
                self.source.write_bytes(ribbon(version, utf8))
                model = pmx.load(self.source)
                self.assertEqual((model.version, model.name), (version, "风铃"))
                scene = PmxScene(model, scale=.5, origin=(0, 1, 0))
                shape = scene.collider(0)
                np.testing.assert_allclose(shape["a"], (0, -.75, 0))
                np.testing.assert_allclose(shape["b"], (0, -.25, 0))
                scene.add_mesh("Flag", {"Fabric": (scene.triangles(0), {})}, expressions={"Flap": 0})
                part = scene.doc["meshes"][0]["primitives"][0]
                pos = self.read_array(scene, part["attributes"]["POSITION"])
                np.testing.assert_allclose(pos[2], (0, 0, -.5))
                np.testing.assert_allclose(self.read_array(scene, part["indices"], "<u2").ravel(), (2, 1, 0))
                np.testing.assert_allclose(self.read_array(scene, part["targets"][0]["POSITION"])[2], (0, .125, -.25))
                weights = self.read_array(scene, part["attributes"]["WEIGHTS_0"])
                np.testing.assert_allclose(weights[1], (.3, .7, 0, 0))
                np.testing.assert_allclose(weights.sum(axis=1), 1)

    def test_bake_solved_parent_child_and_half_turn(self):
        model = pmx.load(self.source)
        model.rigid_bodies = []
        model.skeleton[1] = replace(model.skeleton[1], flags=0x100, inherit=0, factor=.6)
        scene = PmxScene(model, scale=.1)
        animation_appends(scene, [1])
        scene.add_mesh("Flag", {"Fabric": (scene.triangles(0), {})})
        scene.clip("Preview", [0, 1], {0: [[0, 0, 0, 1]] * 2})
        src = self.source.with_suffix(".glb")
        src.write_bytes(scene.bytes())
        frames = np.zeros((3, 2, 4, 3))
        # Child first. The parent translates while rotating through pi.
        for k, theta in enumerate((0., np.pi/2, np.pi)):
            c, s = np.cos(theta), np.sin(theta)
            basis = [[c, s, 0], [-s, c, 0], [0, 0, 1]]
            frames[k, :, :3] = basis
            frames[k, 1, 3] = [k, 1, 0]
            frames[k, 0, 3] = [k+s, 1-c, 0]
        times = np.arange(3) / 60
        self.dest.parent.mkdir()
        bake_solved(src, self.dest, [1, 0], [("Take", times, frames)])
        with library(self.dest) as rig:
            self.assertNotIn("ifscapeAppend", rig.nodes[1]["extras"])
            self.assertEqual(list(rig.clips), ["Take"])
            pose = rig.sample("Take", times)
            np.testing.assert_allclose(pose[1, "translation"], [[0, -1, 0]] * 3, atol=1.e-6)
            np.testing.assert_allclose(pose[1, "rotation"], [[0, 0, 0, 1]] * 3, atol=1.e-6)
            np.testing.assert_allclose(pose[0, "rotation"][-1], [0, 0, 1, 0], atol=1.e-6)
        with library(src) as original:
            self.assertIn("ifscapeAppend", original.nodes[1]["extras"])
            self.assertEqual(list(original.clips), ["Preview"])
        with self.assertRaisesRegex(Problem, "parent"):
            bake_solved(src, self.dest, [1], [("Take", times, frames[:, :1])])
        frames[0, 0, 0] *= -1
        with self.assertRaisesRegex(Problem, "proper rotation"):
            bake_solved(src, self.dest, [1, 0], [("Take", times, frames)])

    def test_appends_read_authored_components_and_reject_feedback(self):
        model = pmx.load(self.source)
        model.rigid_bodies = []
        model.skeleton[1] = replace(model.skeleton[1], flags=0x100, inherit=0, factor=-.5)
        scene = PmxScene(model, scale=.1)
        animation_appends(scene, [1])
        self.assertEqual(scene.nodes[1]["extras"]["ifscapeAppend"], dict(source="#0", turn=-.5, shift=0))
        with self.assertRaises(ValueError):
            animation_appends(scene, [1])
        model.skeleton[0] = replace(model.skeleton[0], flags=0x200, inherit=1, factor=.75)
        with self.assertRaisesRegex(ValueError, "Cyclic"):
            animation_appends(PmxScene(model, scale=.1), [1, 0])
        model.skeleton[1] = replace(model.skeleton[1], flags=0x380)
        with self.assertRaises(ValueError):
            animation_appends(PmxScene(model, scale=.1), [1])

    def test_jolt_profile_uses_bind_origin_and_preserves_free_axes(self):
        model = pmx.load(self.source)
        body = model.rigid_bodies[0]
        model.rigid_bodies.append(replace(body, bone=1, mode=2, group=15, collision_mask=0x8001, spin_damping=2))
        model.skeleton.append(replace(model.skeleton[0], inherit=1, flags=0x300, factor=.75))
        zero = (0., 0., 0.)
        model.joints = [pmx.Joint("joint", "", 0, 0, 1, (1., 1., 2.), (.2, .3, .4),
                                  (1, 0, -.3), (0, 0, .2), zero, (0, 0, -1), zero, (0, 1, 0))]
        scene = PmxScene(model, scale=.1, origin=(0, 1, 0))
        with self.assertRaises(ValueError):
            animation_appends(scene, [2])
        data = rigid_profile(scene)
        self.assertEqual(data["schema"], "ifscape.rigidRig/1")
        self.assertEqual(data["unit"], .1)
        self.assertEqual(data["bodies"][1]["mask"], 0x8001)
        self.assertEqual(data["bodies"][1]["spin"], 2)
        self.assertEqual(data["grants"], [dict(node="#2", source="#1", shift=.75, turn=.75)])
        joint = data["joints"][0]
        np.testing.assert_allclose(joint["center"], [1, 0, -2])
        np.testing.assert_allclose(joint["yxz"], [-.2, -.3, .4])
        self.assertEqual(joint["minTravel"], [1, 0, -.2])
        self.assertEqual(joint["maxTravel"], [0, 0, .3])
        self.assertEqual(joint["minAngle"], [0, 0, 1])
        self.assertEqual(joint["maxAngle"], [0, 0, 0])
        self.assertNotIn("iterations", joint)
        model.rigid_bodies.append(replace(body, bone=1, mode=1))
        model.joints.append(replace(model.joints[0], a=1, b=2))
        coupled = rigid_profile(scene, coupled_iterations=28)
        self.assertEqual(coupled["joints"][1]["iterations"], 28)
        self.assertEqual(coupled["joints"][0]["priority"], 1)
        self.assertNotIn("priority", coupled["joints"][1])
        self.assertEqual(coupled["iterations"], 10)

    def test_pmx_joint_frames_masks_and_seams(self):
        model = pmx.load(self.source)
        base = model.rigid_bodies[0]
        allow = replace(base, group=1, collision_mask=1 << 2)
        self.assertFalse(base.collides_with(allow))
        self.assertTrue(replace(base, collision_mask=1 << 1).collides_with(allow))
        self.assertEqual(self.run_asset("--details")["details"]["rigidBodies"][0]["collisionMask"], 0)

        # Three strips hang from one support. Tips deliberately have no body.
        model.skeleton += [replace(model.skeleton[1], parent=p) for p in (0, 0, 1, 2, 3)]
        model.rigid_bodies = [replace(allow, bone=i, position=(1, 2, -1)) for i in range(4)]
        zero = (0., 0., 0.)
        joint = pmx.Joint("seam", "", 0, 0, 1, (0., 2., 0.), (0., np.pi/2, 0.),
                          (1, 0, 0), zero, zero, (0, 0, -1), zero, zero)
        self.assertEqual(joint.free_axes(), (True, False, False, False, False, True))
        model.joints = [replace(joint, a=a, b=b) for a, b in [(0, 1), (0, 2), (0, 3), (1, 2), (2, 3)]]
        scene = PmxScene(model, scale=.1, origin=(0, -2, .5))
        frame = scene.mount_frame(0, 1)
        local, moved = scene.collider(0), scene.collider(0, node=1)
        self.assertEqual(moved["nodeA"], "#1")
        for key in ("a", "b"):
            np.testing.assert_allclose(scene.bind[0] + local[key], scene.bind[1] + moved[key])
        with self.assertRaises(ValueError):
            scene.collider(0, node=len(scene.bind))
        for i in range(len(scene.positions)):
            point = scene.skin_point(i)
            self.assertAlmostEqual(sum(p["weight"] for p in point), 1)
            rebuilt = sum(p["weight"] * (scene.bind[int(p["node"][1:])] + p["offset"]) for p in point)
            np.testing.assert_allclose(rebuilt, scene.positions[i], atol=1.e-7)
        with self.assertRaises(ValueError):
            scene.skin_point(-1)
        # Candidate order matters when two folds compete for one probe.
        self.assertEqual(scene.skin_samples([2, 0, 2, 1], .15), [scene.skin_point(2)])
        self.assertEqual(scene.skin_samples(np.array([1, 2, 0, 1]), .1),
                         [scene.skin_point(i) for i in (1, 2, 0)])
        for vertex, spacing in [(3, 1), (-1, 1), (.5, 1), (0, 0), (0, np.nan)]:
            with self.assertRaises(ValueError):
                scene.skin_samples([vertex], spacing)
        self.assertEqual(frame["node"], "#1")
        np.testing.assert_allclose(frame["center"], [.1, 0, .1])
        np.testing.assert_allclose(frame["anchor"], [0, .1, 0])
        np.testing.assert_allclose(frame["frame"], [0, -90, 0])
        with self.assertRaises(ValueError):
            scene.mount_frame(0, 2)
        panel = model.panel((1, 2, 3), (4, 5, 6))
        self.assertFalse(panel.closed)
        self.assertEqual(panel.transverse, [[3, 4]])
        self.assertEqual(panel.spring_chains()[1], ["#2", "#5"])
        model.joints.append(replace(joint, a=1, b=3))
        self.assertTrue(model.panel((1, 2, 3), (4, 5, 6)).closed)
        model.joints.append(joint)
        with self.assertRaises(ValueError):
            model.panel((1, 2, 3), (4, 5, 6))

    def test_strain_edges_measure_changes_in_weights(self):
        vertices = [[0, 0, 0], [.01, 0, 0], [.015, 0, 0], [.016, 0, 0], [.016, 0, 0]]
        joints = [[0, 0], [0, 1], [1, 1], [1, 0], [0, 0]]
        weights = [[.3, .7], [.8, .2], [.4, .6], [1., 0], [.5, .5]]
        # The strongest edge wins, independent of endpoint and face order.
        edges = [[2, 1], [1, 0], [0, 1], [3, 2], [3, 4]]
        def select(pairs, spacing):
            return strain_edges(vertices, pairs, joints, weights, spacing=spacing, min_gradient=1)
        np.testing.assert_array_equal(select(edges, .05), [[1, 2]])
        np.testing.assert_array_equal(select(edges[::-1], .004), [[1, 2], [0, 1]])
        self.assertEqual(select([[2, 3], [4, 3]], 1).shape, (0, 2))
        for bad, spacing in ((edges, 0), (edges, np.nan), ([[-1, 0]], .01), ([[1, 5]], .01)):
            with self.assertRaises(ValueError):
                select(bad, spacing)

    def test_virtual_contacts_interpolate_skinned_triangles(self):
        points = [[0., 0., 0.], [1., 0., 0.], [0., 1., 0.]]
        queries = [[.25, .5, 1.], [1., 1., 0.], [-1., -.1, .2]]
        faces, weights = closest_surface(points, [[0, 1, 2]], queries)
        np.testing.assert_allclose(weights, [[.25, .25, .5], [0, .5, .5], [1., 0, 0]])
        face, w = closest_surface(points, [[0, 0, 2]] * 4096 + [[0, 1, 2]], queries[:1])
        np.testing.assert_array_equal(face, [[0, 1, 2]])
        np.testing.assert_allclose(w, weights[:1])
        face, w = closest_surface(points, [[0, 0, 2]], queries[:1])
        np.testing.assert_allclose(w @ np.asarray(points)[face[0]], [[0, .5, 0]])
        scene = PmxScene(pmx.load(self.source), scale=.1)
        patch = scene.skin_surface([[2, 0, 1], [1, 0, 2]])
        self.assertEqual(patch["vertices"], [scene.skin_point(i) for i in range(3)])
        self.assertEqual(patch["triangles"], [[2, 1, 0], [1, 2, 0]])
        for bad in ([], [[1, 2]], [[0, 0, 1]], [[2, 0, -1]], [[0, 1, 3]], [[0., 1., 2.]]):
            with self.assertRaises(ValueError):
                scene.skin_surface(bad)
        # Distinct rotations make averaging bone weights alone insufficient.
        def pose(terms):
            def transform(name, a):
                return np.asarray(a) if name == "#0" else np.array([-a[1], a[0], a[2]+.13])
            return sum(transform(t["node"], t["offset"])*t["weight"] for t in terms)
        corners = np.stack([pose(scene.skin_point(i)) for i in range(3)])
        for tri, blend in zip(faces, weights, strict=True):
            np.testing.assert_allclose(pose(scene.skin_triangle(tri, blend)), blend @ corners, atol=1.e-7)
        for bad in ([.3, .3, .3], [.5, .6, -.1], [np.nan, 0, 1]):
            with self.assertRaises(ValueError):
                scene.skin_triangle([0, 1, 2], bad)
        with self.assertRaises(ValueError):
            closest_surface(points, [[0, 1, 3]], queries)

    def test_fitted_layers_share_motion_without_repainting_other_joints(self):
        model = pmx.load(self.source)
        scene = PmxScene(model, scale=1)
        scene.positions[1] = scene.positions[0]
        source = model.weights.copy()
        scene.smooth_skin([0, 0, 1, 2], [0, 1], .02)
        for i in (0, 1):
            np.testing.assert_allclose(scene.weights[i, :2], [.65, .35], atol=1.e-6)
            self.assertEqual(scene.joints[i, :2].tolist(), [0, 1])
        np.testing.assert_array_equal(scene.weights[2], source[2])
        np.testing.assert_array_equal(model.weights, source)
        self.assertIsNot(scene.joints, model.bones)

        # A painted shoulder control consumes one of the four slots.
        scene.bind = np.vstack([scene.bind, scene.bind + 1, scene.bind[0] + 2])
        scene.joints[0], scene.weights[0] = [0, 1, 4, 0], [.5, .25, .25, 0]
        scene.joints[1], scene.weights[1] = [2, 3, 0, 0], [.3, .7, 0, 0]
        scene.smooth_skin([0, 1], [0, 1, 2, 3], .03)
        row = dict(zip(scene.joints[0], scene.weights[0]))
        self.assertEqual(set(row), {0, 2, 3, 4})
        self.assertEqual(row[4], .25)
        self.assertAlmostEqual(sum(row.values()), 1, places=6)
        for args in (([-1], [0, 1], 1), ([0], [0, 0], 1), ([0], [0, 1], np.nan)):
            with self.assertRaises(ValueError):
                scene.smooth_skin(*args)

    def test_sparse_skin_and_new_geometry(self):
        model = pmx.load(self.source)
        model.skeleton.extend(replace(model.skeleton[1], name=f"Joint_{i}") for i in range(300))
        model.bones[model.bones == 1] = 301
        scene = PmxScene(model, scale=1)
        copies = scene.duplicate_vertices(np.array([[0, 1, 2]]))
        scene.positions[copies, 1] += .12
        scene.add_mesh("Edge trim", {"Thread": (copies, {})})
        self.assertEqual(scene.doc["skins"][0]["joints"], [0, 301])
        self.assertEqual(len(model.weights), 3)
        scene.clip("Gust", [0, 1], {301: [[0, 0, 0, 1], [0, .1, 0, .99]]})
        self.assertTrue(scene.bytes().startswith(b"glTF"))
        many = scene.duplicate_vertices(np.zeros((86, 3), dtype=int))
        scene.joints[many.ravel(), 0] = np.arange(258)
        with self.assertRaisesRegex(ValueError, "256"):
            scene.add_mesh("Overflow", {"Too many": (many, {})})
        with self.assertRaises(ValueError):
            scene.clip("Invalid", [0, np.nan], {301: [[0, 0, 0, 1], [0, .1, 0, .99]]})

    def test_external_toon_orientation_and_sampling(self):
        model = pmx.load(self.source)
        image = Image.new("RGB", (3, 2), "#101050")
        image.putpixel((1, 0), (255, 255, 255))
        image.putpixel((1, 1), (0, 0, 0))
        image.save(self.source.parent / "paint" / "ink.png")
        row = toon_curve(self.source.parent, model, 0, samples=3)
        np.testing.assert_allclose(row, [[0]*3, [.5]*3, [1]*3])
        with self.assertRaises(ValueError):
            toon_curve(self.source.parent, model, -1)

    def test_read_only_inventory_and_deliberate_conversion(self):
        before = self.source.read_bytes()
        inventory = self.run_asset("--details")
        self.assertEqual(inventory["details"]["bones"][1]["parent"], 0)
        surface = inventory["details"]["materials"][0]
        self.assertEqual((surface["sharedToon"], surface["toon"]), (True, 0))
        self.assertEqual((surface["sphereMode"], surface["sphere"]), (0, -1))
        self.assertFalse(self.dest.exists())
        recipe = {"schema": "ifscape.pmx/1", "scale": .5, "names": {"0": "Root"},
                  "meshes": {"Flag": {"surfaces": {"Fabric": {"source": [0], "texture": 0}},
                                      "expressions": {"Blown": 0}}}}
        write_json(self.recipe, recipe)
        options = ("--profile", self.recipe, "--out", self.dest)
        output = self.run_asset(*options)["output"]
        self.assertEqual((output["triangles"], output["images"], output["joints"]), (1, 1, [2]))
        self.assertNotIn(b"unselected", self.dest.read_bytes())
        with self.assertRaises(Problem):
            self.run_asset(*options)
        self.assertEqual(self.run_asset(*options, "--replace", output["sha256"])["output"], output)
        self.assertEqual(before, self.source.read_bytes())

    def test_bad_input_and_texture_paths(self):
        model = pmx.load(self.source)
        for path in ("..\\outside.png", r"C:\asset.png", r"\outside.png", "ink.png:alt"):
            model.textures[0] = path
            with self.assertRaises(ValueError):
                texture_path(self.source.parent, model, 0)
        data = ribbon()
        for bad in (b"", b"not a model", data[:-4], data[:-33], data + b"unknown"):
            self.source.write_bytes(bad)
            with self.assertRaises(Problem):
                self.run_asset()
        self.assertFalse(self.dest.exists())

    def test_invalid_geometry_and_tracks(self):
        model = pmx.load(self.source)
        for origin in ((1,), (1, 2), (0, np.inf, 0)):
            with self.assertRaisesRegex(ValueError, "origin"):
                PmxScene(model, scale=1, origin=origin)
        scene = PmxScene(model, scale=1)
        with self.assertRaisesRegex(ValueError, "track"):
            scene.clip("Wrong index", [0], {1.5: [[0, 0, 0, 1]]})

        raw = ribbon()
        needle = pack("<B3f", 2, 0, .25, .5)
        for row in (pack("<B3f", 2, 0, np.nan, .5), pack("<B3f", 3, 0, .25, .5)):
            self.source.write_bytes(raw.replace(needle, row))
            with self.assertRaises(Problem):
                self.run_asset("--details")
        self.source.write_bytes(raw.replace(pack("<4f", 1, 1, 1, 1), pack("<4f", 1, 1, 1, np.inf)))
        with self.assertRaises(Problem):
            self.run_asset("--details")
        self.assertFalse(self.dest.exists())
