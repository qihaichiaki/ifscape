"""Rehearse asset moves and races entirely inside a private local project."""

from __future__ import annotations

import json
import os
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import quote

from tests.support.cli import cli
from tests.support.workspace import isolated_home
from toolchain.assets import relocate_store as store
from toolchain.assets.relocate import Plan
from toolchain.projects.project import Problem, Project, read_object, scratch_dir, write_json
from toolchain.projects.validate import validate
from toolchain.workspace import locations

TEXTURE = "assets/图层/青 石.png"
MOVED = "assets/材质/岛 #2.png"
MODEL = "assets/模型/arch.glb"
PREFAB = "assets/模型/arch.prefab.json"
SCENE = "scenes/main.json"


def glb(uri):
    doc = {"asset": {"version": "2.0"}, "images": [{"uri": uri}], "buffers": [{"byteLength": 4}]}
    data = json.dumps(doc).encode()
    data += b" " * (-len(data) % 4)
    tail = struct.pack("<I4s4s", 4, b"BIN\0", b"GLTF")
    return struct.pack("<4sIII4s", b"glTF", 2, len(data) + 20 + len(tail), len(data), b"JSON") + data + tail


def snapshot(root):
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


class AssetMove(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=scratch_dir())
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name) / "home"
        isolated_home(self.home)
        env = patch.dict(os.environ, IFSCAPE_HOME=str(self.home))
        env.start()
        self.addCleanup(env.stop)
        self.root = self.home / "games/拱门 01"
        self.root.mkdir()
        write_json(
            self.root / "game.json",
            dict(
                id="gate",
                title="拱门",
                width=640,
                height=360,
                script="assets/scripts/main.lua",
                scene=SCENE,
                preload=[TEXTURE],
            ),
        )
        self.script = self.root / "assets/scripts/main.lua"
        self.script.parent.mkdir(parents=True)
        self.script.write_text("return {}\n", encoding="utf-8")
        png = self.root / TEXTURE
        png.parent.mkdir()
        png.write_bytes(
            bytes.fromhex(
                "89504e470d0a1a0a0000000d4948445200000001000000010804000000b51c0c02"
                "0000000b49444154789c6360f80f00010501012718e3660000000049454e44ae426082"
            )
        )
        uri = quote("../图层/青 石.png")
        write_json(self.root / "assets/base.gltf", {"asset": {"version": "2.0"}, "images": [{"uri": uri[3:]}]})
        write_json(
            self.root / PREFAB,
            {"children": {"gate": {"mesh": {"model": MODEL, "materials": {"x/y~": {"albedo": TEXTURE}}}}}},
        )
        (self.root / MODEL).write_bytes(glb(uri))
        write_json(
            self.root / SCENE,
            {"name": "main", "prefabs": {"gate": {"source": PREFAB}}, "entities": [{"id": "arch", "prefab": "gate"}]},
        )
        self.project = Project.load(str(self.root))
        self.assertEqual(validate(self.project)["issues"], [])
        self.old = snapshot(self.root)

    def test_actor_graph_and_ragdoll_paths_require_a_matching_locomotion_schema(self):
        src, dst = "assets/actors/knight", "assets/actors/守卫"
        config = {"graph": src + "/actor.graph.json", "ragdoll": src + "/actor.ragdoll.json"}
        motion = src + "/gait.motion.json"
        write_json(self.root / config["graph"], {"states": {"rest": {"motion": motion}}})
        write_json(self.root / motion, {})
        write_json(self.root / config["ragdoll"], {})
        prefab = src + "/actor.prefab.json"
        doc = {"mesh": {"model": MODEL}, "properties": {"locomotion": config}}
        for schema in (None, "ifscape.locomotion/2"):
            config["schema"] = schema
            write_json(self.root / prefab, doc)
            self.assertEqual(len(Plan(self.project, src, dst).blocked), 2)
        config["schema"] = "ifscape.locomotion/1"
        write_json(self.root / prefab, doc)
        scene = read_object(self.root / SCENE)
        scene["prefabs"]["actor"] = {"source": prefab}
        write_json(self.root / SCENE, scene)
        before = snapshot(self.root)
        plan = Plan(self.project, src, dst)
        self.assertFalse(plan.blocked)
        saved = plan.apply(plan.hash)
        actor = read_object(self.root / dst / "actor.prefab.json")["properties"]["locomotion"]
        for name in ("graph", "ragdoll"):
            self.assertEqual(actor[name], dst + "/actor." + name + ".json")
        self.assertEqual(read_object(self.root / actor["graph"])["states"]["rest"]["motion"], dst + "/gait.motion.json")
        self.assertEqual(read_object(self.root / SCENE)["prefabs"]["actor"]["source"], dst + "/actor.prefab.json")
        undo = Plan(self.project, undo=saved["receipt"])
        undo.apply(undo.hash)
        self.assertEqual(before, snapshot(self.root))

    def test_material_library_and_overrides_follow_moves(self):
        path, new = "assets/漆/蓝.material.json", "assets/材质/湖蓝.material.json"
        write_json(self.root / path, dict(clearcoat=0.76, clearcoatMap=TEXTURE, roughness=0.36))
        scene = read_object(self.root / SCENE)
        override = {"x/y~": dict(source=path, roughness=0.55)}
        scene["entities"][0]["children"] = {"gate": {"mesh": {"materials": override}}}
        scene["entities"].append(dict(id="rod", mesh=dict(model="@cube", materials=override)))
        write_json(self.root / SCENE, scene)
        prefab = read_object(self.root / PREFAB)
        prefab["children"]["gate"]["mesh"]["materials"] = {"x/y~": dict(source=path)}
        write_json(self.root / PREFAB, prefab)
        before = snapshot(self.root)
        first = Plan(self.project, path, new)
        self.assertFalse(first.blocked)
        self.assertEqual(len(first.edits[SCENE]), 2)
        self.assertIn(PREFAB, first.edits)
        saved = first.apply(first.hash)
        second = Plan(self.project, TEXTURE, MOVED)
        self.assertFalse(second.blocked)
        other = second.apply(second.hash)
        self.assertEqual(read_object(self.root / new)["clearcoatMap"], MOVED)
        self.assertEqual(validate(Project.load(str(self.root)))["issues"], [])
        for receipt in (other["receipt"], saved["receipt"]):
            undo = Plan(Project.load(str(self.root)), undo=receipt)
            undo.apply(undo.hash)
        self.assertEqual(snapshot(self.root), before)

    def test_cli_move_and_undo_exact_bytes(self):
        args = ("asset", "move", self.root)
        plan = cli(*args, TEXTURE, MOVED)
        self.assertEqual(plan["counts"], {"moves": 1, "references": 4, "blockers": 0})
        self.assertEqual(snapshot(self.root), self.old)
        refs = {row["file"]: row for row in plan["references"]}
        self.assertEqual(refs[PREFAB]["at"], "/children/gate/mesh/materials/x~1y~0/albedo")
        self.assertEqual(refs[MODEL]["after"], quote("../材质/岛 #2.png"))
        result = cli(*args, TEXTURE, MOVED, "--apply", plan["planHash"])
        self.assertTrue(result["validated"])
        self.assertEqual((self.root / MOVED).read_bytes(), self.old[TEXTURE])
        self.assertFalse((self.root / TEXTURE).exists())
        self.assertEqual((self.root / MODEL).read_bytes()[-12:], self.old[MODEL][-12:])
        self.assertEqual(read_object(self.root / "assets/base.gltf")["images"][0]["uri"], quote("材质/岛 #2.png"))
        self.assertEqual((self.root / PREFAB).read_bytes(), self.old[PREFAB].replace(TEXTURE.encode(), MOVED.encode()))
        undo = cli(*args, "--undo", result["receipt"])
        self.assertTrue(undo["preview"])
        cli(*args, "--undo", result["receipt"], "--apply", undo["planHash"])
        self.assertEqual(snapshot(self.root), self.old)

    def test_folder_rebases_external_uri_and_scene(self):
        plan = Plan(self.project, "assets/模型", "assets/关卡/北")
        self.assertFalse(plan.blocked)
        self.assertEqual(plan.edits[MODEL][0]["after"], quote("../../图层/青 石.png"))
        result = plan.apply(plan.hash)
        self.assertEqual(read_object(self.root / SCENE)["prefabs"]["gate"]["source"], "assets/关卡/北/arch.prefab.json")
        self.assertIn(b"../../", (self.root / "assets/关卡/北/arch.glb").read_bytes())
        self.script.write_bytes(b"return {} -- independent work\n")
        undo = Plan(Project.load(str(self.root)), undo=result["receipt"])
        undo.apply(undo.hash)
        self.assertEqual(snapshot(self.root), {**self.old, "assets/scripts/main.lua": self.script.read_bytes()})

    def test_conflicting_code_and_opaque_json_are_reported_without_changes(self):
        self.script.write_text(f"-- '{TEXTURE}'\nlocal t='{TEXTURE}'\nreturn {{}}\n", encoding="utf8")
        write_json(self.root / "assets/data.json", {"title": TEXTURE, "prose": "see " + TEXTURE})
        before = snapshot(self.root)
        plan = Plan(self.project, TEXTURE, MOVED)
        self.assertEqual({row["at"] for row in plan.blocked}, {"L2", "/title"})
        with self.assertRaises(Problem):
            plan.apply(plan.hash)
        self.assertEqual(snapshot(self.root), before)

    def test_late_edit_aborts_without_changing_a_source(self):
        plan = Plan(self.project, TEXTURE, MOVED)
        stamp = self.script.stat()
        self.script.write_bytes(b"return{ }\n")
        os.utime(self.script, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
        before = snapshot(self.root)
        with self.assertRaises(Problem) as caught:
            Plan(self.project, TEXTURE, MOVED).apply(plan.hash)
        self.assertEqual(caught.exception.code, "stale_plan")
        with self.assertRaises(Problem):
            plan.apply(plan.hash)
        self.assertEqual(snapshot(self.root), before)

    def test_failed_final_check_reverts_every_file(self):
        plan = Plan(self.project, TEXTURE, MOVED)
        with patch.object(store, "validate", return_value={"ok": False, "issues": []}), self.assertRaises(Problem):
            plan.apply(plan.hash)
        self.assertEqual(snapshot(self.root), self.old)

    def test_replacement_during_recovery_is_never_overwritten(self):
        plan = Plan(self.project, TEXTURE, MOVED)

        def race(project):
            (self.root / PREFAB).write_bytes(b"third-party edit")
            return {"ok": False, "issues": []}

        with patch.object(store, "validate", side_effect=race), self.assertRaises(Problem) as caught:
            plan.apply(plan.hash)
        self.assertEqual(caught.exception.code, "rollback_conflict")
        details = caught.exception.details
        self.assertEqual((self.root / PREFAB).read_bytes(), b"third-party edit")
        self.assertEqual((Path(details["backup"]) / "originals" / PREFAB).read_bytes(), self.old[PREFAB])
        self.assertTrue(Path(details["recovery"]).is_dir())

    def test_locked_project_and_path_aliases_fail_closed(self):
        for name in (
            "../out.png",
            "assets/../out.png",
            "assets/.a/out.png",
            "assets/图层/青 石.PNG",
            "assets/NUL.png",
            "assets/x~1/out.png",
            "assets/out.png:stream",
        ):
            with self.subTest(name=name), self.assertRaises(Problem):
                Plan(self.project, TEXTURE, name)
        plan = Plan(self.project, TEXTURE, MOVED)
        with locations.lock(store.history(plan.inputs) / "write.lock"), self.assertRaises(Problem):
            plan.apply(plan.hash)
        self.assertEqual(snapshot(self.root), self.old)
        os.link(self.root / PREFAB, self.home / "linked")
        with self.assertRaises(Problem):
            Plan(self.project, TEXTURE, MOVED)
        self.assertEqual(snapshot(self.root), self.old)

    def test_new_target_claimed_between_preview_and_publication(self):
        plan = Plan(self.project, TEXTURE, MOVED)
        original = store.install_new

        def publish(source, dest):
            if dest == self.root / MOVED:
                dest.write_bytes(b"occupied during install")
            return original(source, dest)

        with patch.object(store, "install_new", publish), self.assertRaises(FileExistsError):
            plan.apply(plan.hash)
        self.assertEqual(snapshot(self.root), {**self.old, MOVED: b"occupied during install"})

    def test_concurrent_prefab_edit_is_restored_instead_of_the_archived_copy(self):
        plan = Plan(self.project, TEXTURE, MOVED)
        original = store.Transaction.publish

        def publish(tx, name):
            if name == PREFAB:
                (self.root / PREFAB).write_bytes(b"unpublished author changes")
            return original(tx, name)

        with patch.object(store.Transaction, "publish", publish), self.assertRaises(Problem):
            plan.apply(plan.hash)
        self.assertEqual(snapshot(self.root), {**self.old, PREFAB: b"unpublished author changes"})

    def test_redirection_of_destination_parent_during_apply(self):
        plan = Plan(self.project, TEXTURE, MOVED)
        outside = self.home / "outside"
        outside.mkdir()
        redirect = (self.root / MOVED).parent
        original = store.Transaction.publish

        def publish(tx, name):
            if name == MOVED:
                try:
                    redirect.symlink_to(outside, target_is_directory=True)
                except OSError as exc:
                    self.skipTest(str(exc))
            return original(tx, name)

        with patch.object(store.Transaction, "publish", publish), self.assertRaises(Problem):
            plan.apply(plan.hash)
        self.assertEqual(list(outside.iterdir()), [])
        self.assertEqual(snapshot(self.root), self.old)

    def test_external_references_and_changed_archives_prohibit_undo(self):
        plan = Plan(self.project, TEXTURE, MOVED)
        saved = plan.apply(plan.hash)
        project = Project.load(str(self.root))
        scene = self.root / "scenes/new.json"
        write_json(scene, {"name": "new", "entities": [{"id": "new", "sprite": {"texture": MOVED}}]})
        undo = Plan(project, undo=saved["receipt"])
        self.assertEqual(undo.blocked[0]["file"], "scenes/new.json")
        with self.assertRaises(Problem):
            undo.apply(undo.hash)
        before = snapshot(self.root)
        original = Path(saved["backup"]) / "originals" / MODEL
        original.write_bytes(b"tampered backup")
        with self.assertRaises(Problem) as caught:
            Plan(project, undo=saved["receipt"])
        self.assertEqual(caught.exception.code, "bad_receipt")
        self.assertEqual(snapshot(self.root), before)

    def test_link_to_a_project_input_added_during_publication(self):
        plan = Plan(self.project, TEXTURE, MOVED)
        original = store.Transaction.publish
        alias = self.home / "external copy"

        def publish(tx, name):
            if name == PREFAB:
                os.link(self.root / PREFAB, alias)
            return original(tx, name)

        with patch.object(store.Transaction, "publish", publish), self.assertRaises(Problem):
            plan.apply(plan.hash)
        self.assertEqual(snapshot(self.root), self.old)
        self.assertEqual(alias.read_bytes(), self.old[PREFAB])

    def test_live_authoring_recipes_and_sprite_metadata_follow_typed_fields(self):
        terrain = "art/山谷/terrain.json"
        scatter = "art/scatter/grove_path.json"
        atlas = "assets/frames.sprite.json"
        write_json(self.root / terrain, {"height": "原图.png", "size": [16, 1, 16], "layers": [{"albedo": TEXTURE}]})
        write_json(self.root / scatter, {"format": "ifscape.scatter/1", "mesh": {"model": MODEL, "texture": TEXTURE}})
        write_json(self.root / atlas, {"texture": TEXTURE, "columns": 2, "rows": 2, "frames": 4, "fps": 8})
        originals = snapshot(self.root)
        plan = Plan(self.project, TEXTURE, MOVED)
        result = plan.apply(plan.hash)
        self.assertEqual(read_object(self.root / terrain)["layers"][0]["albedo"], MOVED)
        self.assertEqual(read_object(self.root / scatter)["mesh"]["texture"], MOVED)
        self.assertEqual(read_object(self.root / atlas)["texture"], MOVED)
        undo = Plan(Project.load(str(self.root)), undo=result["receipt"])
        undo.apply(undo.hash)
        self.assertEqual(snapshot(self.root), originals)

    def test_late_writes_to_held_files_leave_recoverable_data(self):
        plan = Plan(self.project, TEXTURE, MOVED)
        original = store.validate

        def validate_current(project):
            work = next(self.root.glob(".ifscape-move-*"))
            held = next(work.glob("old-*"))
            held.write_bytes(b"late write")
            (work / "external").write_bytes(b"new data")
            return original(project)

        with patch.object(store, "validate", validate_current):
            outcome = plan.apply(plan.hash)
        files = snapshot(Path(outcome["recovery"]))
        self.assertCountEqual(files.values(), [b"late write", b"new data"])
