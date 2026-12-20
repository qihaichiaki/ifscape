"""External hierarchies remain sparse through edits, copies, reloads and recovery."""

import shutil
import unittest
from unittest.mock import patch

from apps.studio.session import Session
from apps.studio.tests.environment import studio_home
from toolchain.projects.project import ROOT, Problem, Project, read_object, write_json


GATE = "assets/kits/gate.prefab.json"
LAMP = "assets/kits/lamp.prefab.json"
ROOT_ID = "east/01"
CHILD = ROOT_ID + "/beam/lamp~1"
INTENSITY = "/entities/east~101~1beam~1lamp~01/light/intensity"


def make_gate(game):
    path = game.path
    write_json(
        path / LAMP,
        {
            "light": {"color": "#ffc16f", "intensity": 12, "range": 6},
            "mesh": {"model": "@sphere", "materials": {"*": {"color": "#ff9500", "roughness": 0.45}}},
            "position": [0, 1, 0],
        },
    )
    write_json(
        path / GATE,
        {
            "body3d": {"shape": "box", "type": "static", "size": [4, 2, 1]},
            "children": {
                "beam": {
                    "position": [0, 2, 0],
                    "mesh": {"model": "@cube"},
                    "children": {"lamp~1": {"source": LAMP}},
                },
                "panel": {"mesh": {"model": "@cube"}, "position": [0, 0, 1]},
            },
        },
    )
    scene = path / game.game["scene"]
    write_json(
        scene,
        {
            "name": "灯廊",
            "camera3d": {"eye": [6, 5, 10], "target": [0, 1, 0]},
            "prefabs": {"Gate": {"source": GATE}},
            "entities": [
                {"id": ROOT_ID, "prefab": "Gate", "position": [1, 0, 0], "children": {"panel": None}},
                {"id": "west", "prefab": "Gate", "position": [-2, 0, 0]},
            ],
        },
    )
    return scene


class PrefabInstances(unittest.TestCase):
    def setUp(self):
        root = studio_home(self) / "灯廊"
        shutil.copytree(ROOT / "templates/basic3d", root)
        self.game = Project.load(str(root))
        self.scene = make_gate(self.game)
        self.files = {file: (root / file).read_bytes() for file in (GATE, LAMP)}
        self.raw = self.scene.read_bytes()
        self.s = Session(self.game)

    def op(self, op, **args):
        s = self.s
        return s.request(
            {"op": op, "args": args, "v": 1, "session": s.id, "copy": s.project.copy_id, "base": s.revision}
        )

    def save(self):
        return self.op("save", stamp=self.s.stamp, content=self.s.doc.content)

    def ui_request(self, op, **args):
        s = self.s
        return {
            "op": op,
            "v": 1,
            "session": s.id,
            "copy": s.project.copy_id,
            "base": s.revision,
            "args": args,
            "draftBase": {
                "content": s.doc.content,
                "stamp": s.stamp,
                "sceneEpoch": s.scene_epoch,
                "resourceEpoch": s.resource_epoch,
            },
        }

    def test_native_view_transfers_children_and_keeps_the_raw_scene_on_the_host(self):
        self.s.runtime = {"content": self.s.doc.content, "entities": {"runtime-only": {}}}
        complete = self.s.state(True)
        compact = self.s.state(True, native_view=True)
        self.assertNotIn("runtime", compact)
        self.assertEqual(complete["runtime"], self.s.runtime)
        original, doc = complete["document"], compact["document"]
        self.assertEqual(doc["rawEntityCount"], len(original["files"][doc["scene"]]["entities"]))
        self.assertGreater(len(doc["values"]["entities"]), doc["rawEntityCount"])
        self.assertNotIn("entities", doc["files"][doc["scene"]])
        self.assertEqual(doc["values"], original["values"])
        self.assertEqual(doc["world"][CHILD], original["world"][CHILD])
        self.assertNotIn(ROOT_ID, doc["world"])
        self.assertIs(doc["world"], doc["originalWorld"])
        self.assertEqual(self.s.state(True)["document"], original)
        before = doc["world"][CHILD]
        for path, value in (
            ("/entities/east~101/rotation", [12, 45, 9]),
            ("/entities/east~101/scale", [-1.3, 2.4, 0.7]),
            (INTENSITY, 21),
        ):
            req = self.ui_request("edit", path=path, value=value)
            delta = self.s.request(req, "ui", native_view=True)["editPatch"]
            self.assertNotIn("entities", delta["files"][doc["scene"]])
            self.assertNotIn(ROOT_ID, delta["world"])
            current = self.s.state(True, native_view=True)["document"]
            self.assertEqual(current["originalWorld"][CHILD], before)
            self.assertEqual(current["world"][CHILD], self.s.doc.packet()["world"][CHILD])
            if path == INTENSITY:
                self.assertEqual(delta["world"], {})
            else:
                self.assertEqual(delta["world"][CHILD], current["world"][CHILD])
        self.assertEqual(self.scene.read_bytes(), self.raw)

    def test_sparse_edits_never_modify_an_immutable_owner_even_on_rejection(self):
        doc = self.s.doc
        east, west = doc.rows[ROOT_ID], doc.rows["west"]
        doc.edit({"path": INTENSITY, "value": 34}, "ui")
        draft = doc.rows[ROOT_ID]
        self.assertIsNot(draft, east)
        self.assertIs(doc.rows["west"], west)
        self.assertEqual(east["children"], {"panel": None})
        self.assertEqual(draft["children"]["beam"]["children"]["lamp~1"]["light"]["intensity"], 34)
        saved = doc.preview()
        self.save()
        self.assertEqual(saved[doc.scene], self.scene.read_bytes())
        with self.assertRaises(Problem):
            doc.materialize({INTENSITY: 55, "/entities/west/scale": [0, 1, 1]})
        self.assertEqual(doc.preview(), saved)
        self.assertIs(doc.rows[ROOT_ID], draft)
        self.assertNotIn("scale", west)
        doc.edit({"path": "/entities/west/position", "value": [-1, 2, 3]}, "ui")
        self.assertIsNot(doc.rows["west"], west)
        self.assertEqual(west["position"], [-2, 0, 0])
        self.assertEqual(draft["children"]["beam"]["children"]["lamp~1"]["light"]["intensity"], 34)
        doc.travel(True)
        self.assertEqual(doc.preview(), saved)
        doc.travel(True)
        self.assertEqual(doc.preview()[doc.scene], self.raw)
        self.assertEqual(self.scene.read_bytes(), saved[doc.scene])

    def test_native_history_reuses_only_a_matching_subject_and_hierarchy(self):
        doc = self.s.doc
        self.op("edit", path="/entities/east~101/position", value=[4, 2, -3])
        for op in ("undo", "redo", "discard"):
            req = self.ui_request(op)
            with patch.object(doc, "packet", side_effect=AssertionError):
                delta = self.s.request(req, "ui", native_view=True)["editPatch"]
            full = doc.packet(native_view=True)
            self.assertEqual(set(delta["values"]["entities"]), {ROOT_ID})
            self.assertEqual(delta["world"][CHILD], full["world"][CHILD])
            for key in ("content", "changes", "history", "redo", "files"):
                self.assertEqual(delta[key], full[key])
        stale = self.ui_request("undo")
        stale["draftBase"]["stamp"] = "wrong"
        self.assertIn("document", self.s.request(stale, "ui", native_view=True))
        self.op("compose", remove={"ids": ["west"], "subtree": True})
        self.assertNotIn("west", doc.current["entities"])
        for op in ("undo", "redo"):
            full = self.s.request(self.ui_request(op), "ui", native_view=True)
            self.assertEqual(full["document"], doc.packet(native_view=True))

    def test_native_heartbeat_delays_at_most_one_duplicate_after_a_direct_reply(self):
        self.s.client = "browser-a"

        def poll(base, **kwargs):
            return self.s.sync(
                {
                    "clientId": self.s.client,
                    "copy": self.s.project.copy_id,
                    "epoch": self.s.scene_epoch,
                    "revision": base,
                    **kwargs,
                },
                native_view=True,
            )

        def edit(value):
            req = self.ui_request("edit", path=INTENSITY, value=value)
            reply = self.s.request(req, "ui", native_view=True)
            self.assertIn("editPatch", reply)
            return req["base"]

        base = edit(27)
        self.assertIsNone(poll(base)["state"])
        # A lost reply is repaired by the next heartbeat without resubmission.
        state = poll(base)["state"]
        self.assertEqual(state["document"]["values"]["entities"][CHILD]["light"]["intensity"], 27)
        self.assertEqual(len(state["document"]["history"]), 1)
        req = {**self.ui_request("select", id=CHILD), "navigation": True}
        self.s.request(req, "ui", native_view=True)
        self.assertIsNone(poll(req["base"])["state"])
        self.assertEqual(poll(req["base"])["state"]["selection"], CHILD)
        base = edit(26)
        self.assertIsNotNone(poll(base - 1)["state"])
        base = edit(25)
        self.s.client = "browser-b"
        self.assertIsNotNone(poll(base)["state"])
        base = edit(24)
        self.assertIsNotNone(poll(base, epoch=-1)["state"])
        self.op("select", id="west")
        self.assertEqual(poll(base + 1)["state"]["selection"], "west")
        base = edit(23)
        self.s.args = object()
        self.s.send_command("step", {"frames": 1})
        result = poll(base)
        self.assertIsNotNone(result["state"])
        self.assertEqual(result["commands"][0]["op"], "step")

    def test_remote_fields_refresh_once_and_only_against_the_exact_native_document(self):
        s = self.s
        s.client, s.native = "browser-a", object()

        def poll():
            return {
                "clientId": s.client,
                "copy": s.project.copy_id,
                "epoch": s.scene_epoch,
                "revision": s.revision,
                "draftBase": s.draft_base(),
            }

        def full(request):
            result = s.sync(request, native_view=True)["state"]
            self.assertEqual(result["document"], s.doc.packet(native_view=True))
            self.assertNotIn("editPatch", result)

        for op in ("edit", "undo", "redo", "discard"):
            request = poll()
            receipt = self.op(op, path="/entities/east~101/position", value=[4, 2, -3])
            self.assertNotIn("editPatch", receipt)
            with patch.object(s.doc, "packet", side_effect=AssertionError):
                state = s.sync(request, native_view=True)["state"]
            self.assertEqual(state["revision"], receipt["revision"])
            delta = state["editPatch"]
            self.assertEqual(set(delta["values"]["entities"]), {ROOT_ID})
            self.assertEqual(delta["world"][CHILD], s.doc.packet()["world"][CHILD])
            full(request)  # Repeated old heartbeat means that the patch was lost.

        for field in ("stamp", "content", "sceneEpoch", "resourceEpoch"):
            request = poll()
            request["draftBase"][field] = "old"
            self.op("edit", path=INTENSITY, value=16 + s.revision)
            full(request)
        request = poll()
        self.op("edit", path=INTENSITY, value=42)
        self.op("edit", path=INTENSITY, value=36)
        full(request)
        request = poll()
        self.op("edit", path=INTENSITY, value=37)
        s.client = request["clientId"] = "browser-b"
        full(request)
        request = poll()
        self.op("edit", path=INTENSITY, value=38)
        state = s.sync(request)["state"]  # Non-native consumers need the full authored rows.
        self.assertEqual(state["document"], s.doc.packet())
        request = poll()
        self.op("edit", path=INTENSITY, value=39)
        request.pop("draftBase")
        full(request)

    def test_edit_patch_equals_full_packet_and_follows_moving_parents(self):
        doc = self.s.doc.packet()
        for path, value, local, world in (
            (INTENSITY, 19, {CHILD}, set()),
            ("/entities/east~101/position", [2, 3, 4], {ROOT_ID}, {ROOT_ID, ROOT_ID + "/beam", CHILD}),
            ("/entities/east~101/rotation", [0, 45, 0], {ROOT_ID}, {ROOT_ID, ROOT_ID + "/beam", CHILD}),
            ("/entities/west/scale", [-2, 1, 1], {"west"}, {"west", "west/beam", "west/beam/lamp~1", "west/panel"}),
            ("/camera3d/eye", [2, 4, 6], set(), set()),
        ):
            result = self.s.request(self.ui_request("edit", path=path, value=value), "ui")
            self.assertNotIn("document", result)
            self.assertNotIn("runtime", result)
            delta = result["editPatch"]
            self.assertEqual(set(delta["values"]["entities"]), local)
            self.assertEqual(set(delta["world"]), world)
            doc = {
                **doc,
                **delta,
                "values": {**delta["values"], "entities": {**doc["values"]["entities"], **delta["values"]["entities"]}},
                "world": {**doc["world"], **delta["world"]},
            }
            self.assertEqual(doc, self.s.doc.packet())
        undo = self.s.request(self.ui_request("undo"), "ui")
        self.assertEqual(undo["document"], self.s.doc.packet())
        self.assertNotIn("editPatch", undo)

    def test_edit_patch_is_opt_in_and_does_not_relax_validation(self):
        for index, key in enumerate(("content", "stamp", "sceneEpoch", "resourceEpoch")):
            request = self.ui_request("edit", path=INTENSITY, value=20 + index)
            request["draftBase"][key] = "outdated"
            result = self.s.request(request, "ui")
            self.assertNotIn("editPatch", result)
            self.assertEqual(result["document"], self.s.doc.packet())
        before, revision = self.s.doc.packet(), self.s.revision
        request = self.ui_request("edit", path=INTENSITY, value=35)
        for field, bad, reason in (("base", revision - 1, "stale_revision"), ("copy", "wrong", "wrong_session")):
            with self.assertRaises(Problem) as error:
                self.s.request({**request, field: bad}, "ui")
            self.assertEqual(error.exception.code, reason)
        with self.assertRaises(Problem):
            self.s.request(
                self.ui_request(
                    "edit",
                    changes=[
                        {"path": INTENSITY, "value": 99},
                        {"path": "/entities/missing/position", "value": [1, 2, 3]},
                    ],
                ),
                "ui",
            )
        self.assertEqual(self.s.revision, revision)
        self.assertEqual(self.s.doc.packet(), before)
        cli = self.s.request(request, "cli")
        self.assertNotIn("editPatch", cli)
        self.assertNotIn("document", cli)

    def test_read_and_sparse_write(self):
        doc = self.op("document")
        self.assertEqual(doc["world"][CHILD]["position"], [1, 3, 0])
        self.assertNotIn(ROOT_ID + "/panel", doc["values"]["entities"])
        self.assertIn("west/panel", doc["values"]["entities"])
        source = self.op("source", id=CHILD)
        self.assertEqual(source["origin"], "scene")
        self.assertEqual(source["instance"]["root"], ROOT_ID)
        self.assertEqual(source["instance"]["path"], "/children/beam/children/lamp~01")
        self.assertEqual(source["instance"]["file"], GATE)
        self.assertEqual(source["fields"], {})
        self.assertEqual(source["sourcePath"], "/entities/0/children/beam/children/lamp~01")
        self.assertEqual(source["origins"], [LAMP + "#", GATE + "#/children/beam/children/lamp~01"])
        lamps = self.op("lighting", query="Gate")["items"]
        self.assertEqual([row["instance"]["root"] for row in lamps], [ROOT_ID, "west"])
        self.assertEqual(self.op("colliders", ids=[ROOT_ID])["items"][0]["inherited"]["size"], [4, 2, 1])
        self.op("select", id=CHILD)
        self.op("edit", path=INTENSITY, value=23)
        self.assertEqual(
            self.op("source", id=CHILD)["origins"][-1], self.game.game["scene"] + "#" + source["sourcePath"]
        )
        self.op("edit", path=INTENSITY.replace("light/intensity", "mesh/materials/*"), value={"roughness": 0.45})
        self.assertEqual(self.op("diff")["changes"][0]["before"], 12)
        self.assertEqual(self.s.doc.current["entities"]["west/beam/lamp~1"]["light"]["intensity"], 12)
        self.save()
        data = read_object(self.scene)
        self.assertEqual(data["prefabs"], {"Gate": {"source": GATE}})
        self.assertEqual(
            data["entities"][0]["children"],
            {
                "panel": None,
                "beam": {
                    "children": {"lamp~1": {"light": {"intensity": 23}, "mesh": {"materials": {"*": {"color": None}}}}}
                },
            },
        )
        self.assertTrue(all((self.game.path / name).read_bytes() == value for name, value in self.files.items()))
        self.op("undo")
        self.op("undo")
        self.save()
        self.assertEqual(self.scene.read_bytes(), self.raw)

    def test_place_copy_edit_remove(self):
        self.assertEqual(self.op("catalog", query="Gate")["items"][0]["source"], "prefab:Gate")
        self.op("compose", add=[{"id": "north", "source": "prefab:Gate", "position": [0, 1, -3]}])
        lamp = "north/beam/lamp~1"
        self.op("edit", path=INTENSITY.replace("east~101", "north"), value=17)
        self.assertEqual(len(self.op("diff")["changes"]), 1)
        self.assertEqual(self.op("document")["created"][lamp]["light"]["intensity"], 12)
        result = self.op("compose", copy={"ids": ["north"], "step": [3, 0, 0]})
        self.assertEqual(len(result["created"]), 1)
        clone = result["created"][0]
        self.assertEqual(self.s.doc.current["entities"][clone + "/beam/lamp~1"]["light"]["intensity"], 17)
        self.assertEqual(self.s.doc.rows[clone]["prefab"], "Gate")
        self.op("compose", remove={"ids": ["north"], "subtree": True})
        self.assertNotIn(lamp, self.s.doc.current["entities"])
        self.op("undo")
        self.assertEqual(self.s.doc.current["entities"][lamp]["light"]["intensity"], 17)
        self.op("select", id=CHILD)
        for request in ({"copy": {"ids": [CHILD]}}, {"remove": {"ids": [CHILD], "subtree": True}}):
            with self.assertRaises(Problem) as caught:
                self.op("compose", **request)
            self.assertEqual(caught.exception.code, "prefab_member")
        self.save()
        self.assertEqual(len(read_object(self.scene)["entities"]), 4)

    def test_historical_ids_and_parent_links(self):
        self.op("compose", add=[{"id": "garden/beam", "source": "@cube"}])
        self.op("compose", remove={"ids": ["garden/beam"]})
        with self.assertRaises(Problem) as caught:
            self.op("compose", add=[{"id": "garden", "source": "prefab:Gate"}])
        self.assertEqual(caught.exception.code, "duplicate_id")
        self.op("undo")
        self.assertEqual(self.s.doc.instances.owner("garden/beam"), "garden/beam")
        self.op("compose", add=[{"id": "ribbon", "source": "@cube", "parent": CHILD}])
        result = self.op("compose", copy={"ids": [ROOT_ID]})
        gate, ribbon = result["created"]
        self.assertEqual(self.s.doc.rows[ribbon]["parent"], gate + "/beam/lamp~1")
        self.op("edit", path=INTENSITY.replace("east~101", gate), value=9)
        restored = Session(self.game).doc
        restored.edit({"changes": self.s.doc.diff()}, "recovery", recovery=True)
        self.assertEqual(restored.docs, self.s.doc.docs)

    def test_changed_dependency_never_silently_rebases(self):
        self.op("edit", path=INTENSITY, value=18)
        node = self.game.path / LAMP
        altered = read_object(node)
        altered["light"]["intensity"] = 24
        write_json(node, altered)
        next_bytes = node.read_bytes()
        self.assertEqual(self.op("resources.scan")["blocked"]["code"], "source_conflict")
        self.op("edit", path="/entities/east~101/position", value=[2, 0, 0])
        self.assertEqual(self.s.doc.current["entities"]["west/beam/lamp~1"]["light"]["intensity"], 12)
        with self.assertRaises(Problem) as caught:
            self.save()
        self.assertEqual(caught.exception.code, "source_conflict")
        self.assertEqual(node.read_bytes(), next_bytes)
        self.assertEqual(self.scene.read_bytes(), self.raw)
        self.assertEqual(Session(self.game).doc.current["entities"][CHILD]["light"]["intensity"], 24)

    def test_direct_file_placement_is_one_reversible_edit(self):
        other = "assets/other/lamp.prefab.json"
        write_json(self.game.path / other, {"source": GATE})
        self.s = Session(self.game)
        cards = self.op("catalog", query="lamp.prefab.json")["items"]
        self.assertEqual([item["label"] for item in cards], ["lamp", "lamp_02"])
        self.assertTrue(all(not row["registered"] for row in cards))
        self.assertNotIn(other, self.s.doc.library.files)
        self.assertEqual(self.op("catalog.preview", source=other)["item"]["memberCount"], 3)
        self.assertNotIn(other, self.s.doc.library.files)
        add = [{"source": other, "id": "arch"}, {"source": "prefab:lamp_02", "id": "arc"}]
        plan = self.op("plan", add=add)
        self.assertEqual(plan["declarations"], {"lamp_02": {"source": other}})
        self.assertNotIn(other, self.s.doc.source_hashes)
        self.assertEqual(self.s.doc.diff(), [])
        self.op("compose", add=add)
        self.assertIn("arc/beam/lamp~1", self.s.doc.current["entities"])
        self.assertIn(other, self.s.doc.source_hashes)
        self.assertEqual(len(self.s.doc.undo), 1)
        self.assertEqual(len(self.s.doc.diff()), 3)
        self.assertEqual(self.op("source", id="arch")["origins"][1], other + "#")
        self.assertEqual(self.op("compose", add=[{"source": other}])["declarations"], {})
        self.op("undo")
        restored = Session(self.game).doc
        restored.edit({"changes": self.s.doc.diff()}, "recovery", recovery=True)
        self.assertEqual(restored.docs, self.s.doc.docs)
        self.op("undo")
        self.assertEqual(self.s.doc.diff(), [])
        self.op("redo")
        self.save()
        self.assertEqual(read_object(self.scene)["prefabs"]["lamp_02"], {"source": other})
        self.op("undo")
        restored = Session(self.game).doc
        restored.edit({"changes": self.s.doc.diff()}, "recovery", recovery=True)
        self.assertEqual(restored.docs, self.s.doc.docs)
        self.save()
        self.assertEqual(self.scene.read_bytes(), self.raw)
        self.assertEqual(read_object(self.game.path / other), {"source": GATE})

    def test_world_transform_group_is_atomic_and_independent_of_order(self):
        doc = self.s.doc
        root = "/entities/east~101/"
        child = INTENSITY.removesuffix("light/intensity")
        # Specify the child first, then move and rotate its parent and
        # change the orientation of the child's non-uniformly scaled axes.
        changes = [
            {"path": child + "position", "value": [4, 6, -1]},
            {"path": child + "scale", "value": [2, 3, 4]},
            {"path": child + "rotation", "value": [0, 45, 0]},
            {"path": root + "rotation", "value": [0, -90, 0]},
            {"path": root + "position", "value": [-1, 2, 0]},
            {"path": root + "scale", "value": [-2, 1, 3]},
        ]
        with patch.object(doc, "materialize", wraps=doc.materialize) as materialize:
            self.op("edit", changes=changes, space="world")
            self.assertEqual(materialize.call_count, 1)
        first = doc.content
        world = doc.packet()["world"][CHILD]
        for item in changes[:3]:
            for actual, target in zip(world[item["path"].split("/")[-1]], item["value"]):
                self.assertAlmostEqual(actual, target, places=5)
        self.op("undo")
        self.op("edit", changes=changes[::-1], space="world")
        self.assertEqual(doc.content, first)
        with self.assertRaises(Problem):
            self.op("edit", changes=changes + [{"path": root + "scale", "value": [0, 1, 1]}], space="world")
        self.assertEqual(doc.content, first)
        self.op("undo")
        self.op(
            "edit",
            changes=[
                {"path": child + "position", "value": [1, 0.0005, 0], "space": "world"},
                {"path": root + "scale", "value": [0.0001] * 3},
            ],
        )
        self.assertAlmostEqual(doc.current["entities"][CHILD]["position"][1], 3)

    def test_browsing_another_file_does_not_block_unrelated_draft(self):
        file = "assets/other/post.prefab.json"
        write_json(self.game.path / file, {"mesh": {"model": "@cube"}})
        self.s = Session(self.game)
        self.op("catalog.preview", source=file)
        self.op("edit", path=INTENSITY, value=22)
        write_json(self.game.path / file, {"mesh": {"model": "@sphere"}})
        self.assertNotIn("blocked", self.op("resources.scan"))
        with self.assertRaises(Problem) as caught:
            self.op("compose", add=[{"source": file}])
        self.assertEqual(caught.exception.code, "source_conflict")
        self.assertEqual(len(self.s.doc.diff()), 1)

    def test_new_asset_exports_current_edited_tree_only(self):
        self.op("edit", path=INTENSITY, value=25)
        self.op("select", id=ROOT_ID)
        plan = self.op("prefab.extract")
        self.assertEqual(plan["file"], "assets/prefabs/01.prefab.json")
        self.assertEqual(plan["nodes"], 3)

        def export(file):
            return self.op("prefab.export", id=ROOT_ID, file=file, content=plan["content"], stamp=plan["stamp"])

        for file, code in (
            (GATE, "exists"),
            ("assets/../a.prefab.json", "bad_output"),
            ("assets/test.json", "bad_output"),
        ):
            with self.assertRaises(Problem) as caught:
                export(file)
            self.assertEqual(caught.exception.code, code)
        result = export(plan["file"])["exported"]
        self.assertEqual(result["target"], self.op("resources.scan")["target"])
        asset = read_object(self.game.path / plan["file"])
        self.assertNotIn("position", asset)
        self.assertNotIn("panel", asset["children"])
        self.assertEqual(asset["children"]["beam"]["children"]["lamp~1"]["light"]["intensity"], 25)
        self.assertEqual(self.scene.read_bytes(), self.raw)
        self.assertEqual(len(self.s.doc.diff()), 1)
        with self.assertRaises(Problem) as caught:
            export(plan["file"])
        self.assertEqual(caught.exception.code, "source_conflict")
        self.assertTrue(all((self.game.path / name).read_bytes() == data for name, data in self.files.items()))
