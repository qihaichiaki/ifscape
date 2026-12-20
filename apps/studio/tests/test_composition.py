"""Placement and structural writeback across undo, recovery and disk revisions."""

from itertools import combinations
import json
from pathlib import Path
import shutil
import sys
from types import SimpleNamespace
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from apps.studio.session import Session
from apps.studio.bounds import model_box
from apps.studio.tests.environment import studio_home, template
from apps.studio.writeback import RowOffsets, patched
from toolchain.build.identity import identify
from toolchain.projects.project import Problem, Project, read_object, write_json


class Composition(unittest.TestCase):
    def setUp(self):
        self.root = studio_home(self) / "场景 布景"
        shutil.copytree(ROOT / "templates/basic3d", self.root)
        self.project = Project.load(str(self.root))
        self.scene = self.root / self.project.game["scene"]
        data = read_object(self.scene)
        data["prefabs"] = {
            "灯~环/01": {
                "light": {"range": 12},
                "mesh": {"model": "@sphere", "materials": {"*": {"color": "#ffad6e", "roughness": 0.4}}},
                "scale": [1, 2, 1],
            },
        }
        data["entities"] = []
        write_json(self.scene, data)
        self.raw = self.scene.read_bytes()
        self.session = Session(self.project)

    def op(self, op, **args):
        s = self.session
        return s.request(
            {"op": op, "base": s.revision, "v": 1, "copy": self.project.copy_id, "session": s.id, "args": args}
        )

    def save(self):
        return self.op("save", stamp=self.session.stamp, content=self.session.doc.content)

    def test_starting_pose_survives_placement_without_changing_other_actors(self):
        name = "assets/models/courier.glb"
        (self.root / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / "templates/thirdperson" / name, self.root / name)
        self.session = Session(self.project)
        motion = {"animation": "wave", "time": 0.15, "loop": False, "blendAnimation": "idle", "blendWeight": 0.25}
        item = {"source": name, "motion": {**motion, "speed": 1}, "id": "a"}
        other = {"source": name, "id": "b"}
        old = self.op("catalog.preview", source=name)
        mesh = self.op("catalog.preview", source=name, motion=motion)["item"]["visual"]["mesh"]
        self.assertEqual(mesh, {"model": name, **motion})
        self.assertEqual(self.op("catalog.preview", source=name), old)
        add = [item, other]
        plan = self.op("plan", add=add)
        self.assertEqual(plan["additions"][0]["mesh"]["animation"], "wave")
        self.assertFalse(plan["additions"][1]["mesh"].get("animation"))
        self.assertFalse(self.op("state")["dirty"])
        for bad in (
            {"source": "@cube", "motion": motion},
            {"source": "prefab:灯~环/01", "motion": motion},
            {"source": name, "motion": {"time": True}},
            {"source": name, "motion": {"blendWeight": 0.2}},
            {"source": name, "motion": {"blendAnimation": "wave", "blendWeight": -1}},
            {"source": name, "motion": {"model": "@sphere"}},
            {"source": name, "motion": {"loop": 1}},
            {"source": name, "motion": {"animation": "wave", "speed": float("nan")}},
        ):
            with self.assertRaises(Problem):
                self.op("compose", add=[item, bad])
        for key in ("animation", "blendAnimation"):
            with self.assertRaises(Problem) as error:
                self.op("compose", add=[item, {**other, "motion": {key: "gone"}}])
            self.assertEqual(error.exception.code, "missing_clip")
            self.assertIn("wave", error.exception.details["clips"])
        self.assertFalse(self.op("state")["dirty"])
        self.assertEqual(self.op("compose", add=add)["created"], ["a", "b"])
        self.save()
        self.assertEqual([row["mesh"] for row in read_object(self.scene)["entities"]], [mesh, {"model": name}])
        self.op("undo")
        self.save()
        self.assertEqual(self.scene.read_bytes(), self.raw)

    def test_offline_attachment_validates_nodes_and_keeps_world_edits_safe(self):
        from toolchain.assets.prefab import extract

        model = "assets/rig.gltf"
        write_json(
            self.root / model,
            {
                "asset": {"version": "2.0"},
                "nodes": [
                    {"name": "hand"},
                    {"name": "same"},
                    {"name": "same"},
                ],
            },
        )
        self.session = Session(self.project)
        actor = {"id": "actor", "source": model}
        prop = {"id": "prop", "source": "@cube", "parent": "actor", "parentNode": "hand"}
        child = {"id": "glow", "source": "@point", "parent": "prop"}
        for key in ("absent", "#5", "same", "*", "", 0):
            with self.assertRaises(Problem):
                self.op("compose", add=[actor, {**prop, "parentNode": key}])
            self.assertFalse(self.session.doc.changes)
        self.op("compose", add=[actor, prop, child])
        doc = self.session.doc
        self.assertEqual(doc.packet()["world"]["glow"], {"unavailable": "attachment_frame"})
        item = self.op("hierarchy", id="prop")["items"][0]
        self.assertEqual(item["parentNode"], "hand")
        self.assertEqual(item["world"], {"unavailable": "attachment_frame"})
        for op, args, expected in (
            ("edit", dict(path="/entities/prop/parentNode", value="#1"), "read_only"),
            ("edit", dict(path="/entities/glow/position", value=[0, 1, 1], space="world"), "attachment_frame"),
            ("compose", dict(reparent={"ids": ["prop"], "parent": ""}), "attachment_frame"),
            ("compose", dict(group={"ids": ["prop"]}), "attached_group"),
        ):
            with self.assertRaises(Problem) as raised:
                self.op(op, **args)
            self.assertEqual(raised.exception.code, expected)
        self.op("compose", reparent={"ids": ["prop"], "parent": "actor", "parentNode": "#1", "local": {}})
        self.assertEqual(doc.rows["prop"]["parentNode"], "#1")
        parts = {key: (i, "", row) for i, (key, row) in enumerate(doc.rows.items())}
        self.assertNotIn("parentNode", extract(parts, "prop", False)[0])
        self.assertEqual(extract(parts, "actor", False)[0]["children"]["prop"]["parentNode"], "#1")
        self.save()
        self.op("undo")
        self.op("undo")
        self.save()
        self.assertEqual(self.scene.read_bytes(), self.raw)

    def test_frame_batches_reuse_a_rig_and_invalidate_when_media_changes(self):
        from apps.studio.socket_frames import Provider

        s = self.session
        s.native = mock.Mock()
        s.native.observe.side_effect = lambda q: {
            "motion": {"nodeFrames": dict.fromkeys(q["motion"]["nodeFrames"], [[1, 0, 0]] * 4)}
        }
        sampler = Provider(s)
        sampler.bind()
        owners = {"a": {"mesh": {"model": "assets/test.glb"}}, "b": {"mesh": {"model": "assets/test.glb"}}}
        rows = {str(i): {"parent": "a" if i < 65 else "b", "parentNode": f"#{i % 65}"} for i in range(130)}
        sampler.fill({**rows, **owners}, rows)
        self.assertTrue(all("parentNodeFrame" in row for row in rows.values()))
        self.assertEqual(s.native.observe.call_count, 2)
        sampler.fill({**rows, **owners}, rows)
        self.assertEqual(s.native.observe.call_count, 2)
        owners["a"]["mesh"]["time"] = 1
        sampler.fill({**rows, **owners}, rows)
        self.assertEqual(s.native.observe.call_count, 4)
        s.stamp = "other"
        sampler.bind()
        sampler.fill({**rows, **owners}, rows)
        self.assertEqual(s.native.observe.call_count, 8)
        entry = {"visual": owners["b"], "members": [{"id": "/tag", "parent": "", "parentNode": "#1"}]}
        preview = sampler.preview(entry)
        self.assertIn("parentNodeFrame", preview["members"][0])
        self.assertNotIn("parentNodeFrame", entry["members"][0])
        self.assertEqual(s.native.observe.call_count, 8)

    def test_projected_image_uses_mounted_source_and_keeps_surface_mask(self):
        from PIL import Image

        texture = "assets/印.png"
        Image.new("RGBA", (32, 16), (230, 100, 100, 192)).save(self.root / texture)
        self.session = Session(self.project)
        for wrong in ("decal:assets/not-mounted.png", "decal:assets/../cover.png"):
            with self.assertRaises(Problem):
                self.op("compose", add=[{"source": wrong}])
        with self.assertRaises(Problem):
            self.op("compose", add=[{"source": "@cube", "decalMask": 2}])
        (key,) = self.op("compose", add=[{"source": "decal:" + texture, "decalMask": 8}])["created"]
        entity = self.op("document")["values"]["entities"][key]
        self.assertEqual(entity["decal"], {"texture": texture, "mask": 8})
        self.assertEqual(entity["scale"], [1, 0.5, 0.12])
        self.op("undo")
        self.assertFalse(self.op("state")["dirty"])
        self.op("redo")
        self.save()
        self.assertEqual(read_object(self.scene)["entities"][0]["decal"], entity["decal"])

    def test_lamp_placement_is_one_validated_reversible_action(self):
        values = {"intensity": 19, "cone": 13.5, "color": "#fface4", "range": 4.5, "shadows": True}
        add = [{"source": "@spot", "position": [4, 2, 3], "rotation": [-18, 25, 0], "light": values}]
        self.op("plan", add=add)
        for broken in (
            {"source": "@cube", "light": values},
            {"source": "@point", "light": {"mistake": 0}},
            {"source": "@spot", "light": {"intensity": False}},
            {"source": "@spot", "light": {"cone": 90}},
            {"source": "@spot", "light": {"cookie": "assets/missing.png"}},
        ):
            with self.assertRaises(Problem):
                self.op("compose", add=add + [broken])
        self.assertFalse(self.op("state")["dirty"])
        (key,) = self.op("compose", add=add)["created"]
        entity = self.op("document")["values"]["entities"][key]
        self.assertEqual(entity["position"], add[0]["position"])
        self.assertEqual(entity["rotation"], add[0]["rotation"])
        self.assertEqual(values, {k: entity["light"][k] for k in values})
        self.op("undo")
        self.assertFalse(self.op("state")["dirty"])
        self.op("redo")
        self.save()
        self.assertEqual(read_object(self.scene)["entities"][0]["light"], values)
        self.op("undo")
        self.save()
        self.assertEqual(self.scene.read_bytes(), self.raw)

    def test_empty_scene_forecast_placement_and_leaf_per_save(self):
        self.assertEqual(self.op("state")["dimension"], "3d")
        self.assertEqual(self.op("catalog", query="灯~")["items"][0]["source"], "prefab:灯~环/01")
        add = [{"id": "a/b~c", "source": "prefab:灯~环/01", "position": [1, 2, 0]}]
        self.assertEqual(self.op("plan", add=add)["selectedIds"], ["a/b~c"])
        self.assertFalse(self.op("state")["dirty"])
        result = self.op("compose", add=add)
        self.assertEqual(result["created"], ["a/b~c"])
        self.assertEqual(result["selectedIds"], result["created"])
        self.assertEqual(self.op("document")["created"]["a/b~c"]["light"]["range"], 12)
        field = "/entities/a~1b~0c/light/range"
        self.op("edit", path=field, value=18)
        self.op("edit", path="/entities/a~1b~0c/mesh/materials/*", value={"roughness": 0.4})
        delta = self.op("diff")["changes"]
        self.assertEqual(len(delta), 1)
        self.assertEqual(delta[0]["path"], "/entities/a~1b~0c")
        self.assertEqual(delta[0]["value"]["mesh"], {"materials": {"*": {"color": None}}})
        self.assertIsNone(delta[0]["before"])
        self.save()
        self.assertFalse(self.op("state")["dirty"])
        self.assertEqual(read_object(self.scene)["entities"], [delta[0]["value"]])
        self.op("edit", path=field, value=8)
        self.assertEqual(self.op("diff")["changes"][0]["path"], field)
        self.op("edit", path=field, restore=True)
        self.assertFalse(self.op("state")["dirty"])
        for _ in range(5):
            reverted = self.op("undo")
        self.assertFalse(reverted["selection"])
        self.assertIsNone(reverted["changes"][0]["value"])
        self.save()
        self.assertEqual(self.scene.read_bytes(), self.raw)
        for _ in range(5):
            replayed = self.op("redo")
        self.assertEqual(replayed["changes"], delta)
        self.assertEqual(replayed["selection"], "a/b~c")

    def test_copy_preserves_hierarchy_prefab_masks_and_world_step(self):
        self.op(
            "compose",
            add=[
                {"id": "anchor", "source": "@cube", "scale": [2, 2, 3], "rotation": [0, 90, 0]},
                {"id": "post", "source": "@cube", "parent": "anchor"},
                {"id": "lamp", "source": "prefab:灯~环/01", "parent": "post", "position": [0, 1, 0]},
            ],
        )
        self.op("edit", path="/entities/lamp/mesh/materials/*", value=None)
        self.save()
        before = self.scene.read_bytes()
        args = {"ids": ["post", "lamp"], "count": 3, "step": [3, 0, 0]}
        forecast = self.op("plan", copy=args)
        result = self.op("compose", copy=args)
        self.assertEqual([v["id"] for v in forecast["additions"]], result["created"])
        self.assertEqual(len(result["created"]), 6)
        doc = self.op("document")
        for i in range(2, 5):
            key = f"lamp_{i:02}"
            row = self.session.doc.rows[key]
            self.assertEqual(row["parent"], f"post_{i:02}")
            self.assertEqual(row["prefab"], "灯~环/01")
            self.assertEqual(row["mesh"]["materials"], {"*": None})
            self.assertAlmostEqual(doc["world"][key]["position"][0], 3 * (i - 1))
        self.save()
        with self.assertRaises(Problem) as error:
            self.op("compose", remove={"ids": ["anchor"]})
        self.assertEqual(error.exception.code, "has_children")
        self.op("compose", remove={"ids": ["anchor"], "subtree": True})
        self.assertFalse(self.op("document")["values"]["entities"])
        self.save()
        self.assertEqual(self.raw, self.scene.read_bytes())
        self.op("undo")
        self.op("undo")
        self.save()
        self.assertEqual(before, self.scene.read_bytes())

    def test_structure_recovery_external_conflict_and_redo(self):
        args = SimpleNamespace(collaborate=True)
        with mock.patch("apps.studio.session.project_host", return_value=(None, identify(self.project))):
            self.session = Session(self.project, args)
            self.op("compose", add=[{"source": "@spot"}, {"source": "@point"}])
            self.op("compose", remove={"ids": ["spot"]})
            self.op("select", id="point")
            self.op("edit", path="/entities/point/light/range", value=26)
            content = self.session.doc.content
            self.session = Session(self.project, args)
        self.assertEqual(self.session.selection, "point")
        self.assertEqual(self.session.doc.content, content)
        self.assertEqual(self.op("discard")["selectedIds"], [])
        self.assertEqual(self.op("undo")["content"], content)
        self.session.runtime = {"content": content}
        self.scene.write_bytes(self.raw + b" \n")
        with self.assertRaises(Problem) as exc:
            self.save()
        self.assertEqual(exc.exception.code, "source_conflict")
        self.assertEqual(self.scene.read_bytes(), self.raw + b" \n")
        self.assertTrue(self.op("state")["dirty"])

    def test_invalid_proposals_are_atomic_and_do_not_poison_ids(self):
        self.session.runtime = {"entities": {"temporary": {}}}
        base = {"source": "@cube"}
        for args in (
            {"add": [base, {"source": "../assets/model.glb"}]},
            {"add": [base, {**base, "parent": "missing"}]},
            {"add": [base, {**base, "id": "cube"}]},
            {"add": [{"source": "assets/empty.glb"}]},
            {"add": [{**base, "id": "temporary"}]},
            {"add": [{**base, "id": "__proto__"}]},
            {"add": [{**base, "scale": [0, 1, 1]}]},
            {"add": [{**base, "position": [0, "?", 0]}]},
            {"add": [base] * 65},
            {"add": [base], "remove": {"ids": ["cube"]}},
            {"remove": {"ids": ["temporary"]}},
            {"copy": {"ids": ["temporary"]}},
        ):
            with self.subTest(args=args), self.assertRaises(Problem):
                self.op("compose", **args)
        self.assertFalse(self.session.revision)
        self.assertFalse(self.op("state")["dirty"])
        self.assertFalse(self.session.doc.undo)
        self.assertEqual(self.op("compose", add=[base])["created"], ["cube"])
        self.op("undo")
        self.assertEqual(self.op("compose", add=[base])["created"], ["cube_02"])
        with self.assertRaises(Problem):
            self.op("edit", path="/entities/cube", value={"id": "cube", "properties": {"bad": 1}})
        self.assertFalse(Session(template("2d")).catalog)

    def test_every_subset_preserves_irregular_surviving_bytes(self):
        snippets = [f'{{ "id" : "e{i}" , "position":[ {i}.00000, -0, 0e9 ] }}' for i in range(6)]
        raw = ('{\r\n  "entities": [\r\n   ' + ", \r\n\t".join(snippets) + '\n ], "other": 1e+0 }\n').encode()
        before = json.loads(raw)
        offsets = RowOffsets(raw)
        for length in range(7):
            for selected in combinations(range(6), length):
                rows = [before["entities"][i] for i in selected]
                for extra in ([], [{"id": "x"}, {"id": "y"}]):
                    after = {**before, "entities": rows + extra}
                    result = patched(raw, before, after)
                    self.assertEqual(patched(raw, before, after, offsets=offsets), result)
                    self.assertEqual(json.loads(result), after)
                    self.assertIn(b'"other": 1e+0', result)
                    for i in selected:
                        self.assertIn(snippets[i].encode(), result)
                    if length == 6 and not extra:
                        self.assertEqual(result, raw)

    def test_offsets_keep_unicode_and_irregular_numeric_spellings_outside_touched_rows(self):
        snippets = [
            f'{{"id":"树🌲{i}","properties":{{"note":"[] , }} "}},"position":[{i}.0000, -0, 1e+2]}}' for i in range(6)
        ]
        raw = ('{"name":"树林", "entities": [ \r\n' + " \n,\t ".join(snippets) + '\r\n ], "other": 1e0}').encode()
        before = json.loads(raw)
        offsets = RowOffsets(raw)
        for subset in ((), (0,), (1,), (5,), (1, 3, 4), (0, 5)):
            rows = [
                {**row, "position": [-i, 1, 7], "properties": {"label": "新枝"}} if i in subset else row
                for i, row in enumerate(before["entities"])
            ]
            after = {**before, "name": "测试", "entities": rows}
            actual = patched(raw, before, after, offsets=offsets)
            self.assertEqual(len(offsets.ends), len(snippets))
            self.assertEqual(actual, patched(raw, before, after))
            for i, snippet in enumerate(snippets):
                if i not in subset:
                    self.assertIn(snippet.encode(), actual)
            spaced = b"\r\n " + raw
            self.assertEqual(patched(spaced, before, after, offsets=offsets), b"\r\n " + actual)
        replaced = {**before, "entities": [*rows[:2], {"id": "replacement"}, *rows[3:]]}
        self.assertEqual(patched(raw, before, replaced, offsets=offsets), patched(raw, before, replaced))
        with self.assertRaises(Problem):
            patched(raw, before, {**before, "entities": list(reversed(rows))}, offsets=offsets)
        with (
            mock.patch("toolchain.projects.json_patch.parse_object", return_value={"mismatch": True}),
            self.assertRaises(Problem),
        ):
            patched(raw, before, after, offsets=offsets)

    def test_saved_removals_recovered_in_original_order(self):
        data = read_object(self.scene)
        data["entities"] = [{"id": key, "mesh": {"model": "@sphere"}} for key in "abcde"]
        write_json(self.scene, data)
        self.session = Session(self.project)
        for key in "cb":
            self.op("compose", remove={"ids": [key]})
        self.save()
        self.op("undo")
        expected = self.op("undo")["content"]
        args = SimpleNamespace(collaborate=True)
        self.session.args = args
        self.session.persist()
        with mock.patch("apps.studio.session.project_host", return_value=(None, identify(self.project))):
            self.session = Session(self.project, args)
        self.assertEqual(expected, self.session.doc.content)
        self.assertEqual(list(self.session.doc.rows), list("abcde"))
        self.op("undo")
        self.assertEqual(list(self.session.doc.rows), list("ade"))
        self.op("redo")
        self.session.runtime = {"content": expected}
        self.save()
        self.assertEqual(read_object(self.scene), data)

    def test_gltf_bounds_follow_parents_rotations_and_active_scene(self):
        model = {
            "nodes": [
                {"translation": [0, 4, 0], "children": [1], "rotation": [0, 0, 1, 1]},
                {"mesh": 0, "scale": [-2, 1, 1]},
                {"mesh": 0, "matrix": [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 10, 3, 0, 1]},
                {"mesh": 0, "translation": [100, 0, 0]},
            ],
            "scenes": [{"nodes": [3]}, {"nodes": [0, 2]}],
            "scene": 1,
            "meshes": [{"primitives": [{"attributes": {"POSITION": 0}}]}],
            "accessors": [{"min": [0, 0, 0], "max": [2, 1, 1]}],
        }
        lo, hi = model_box(model)
        self.assertEqual([round(x, 6) for x in lo], [-1, 0, 0])
        self.assertEqual([round(x, 6) for x in hi], [12, 4, 1])


if __name__ == "__main__":
    unittest.main()
