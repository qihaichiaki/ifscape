"""A trial may use any Lua scene. Only the blank 3D starter may switch entries."""

from pathlib import Path
import shutil
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from apps.studio import actor_install, actor_play, actor_scene, writeback
from apps.studio.session import Session
from apps.studio.tests.environment import ROOT, studio_home
from toolchain.projects.project import Problem, Project, parse_object, read_object, write_json


ENTRY = "assets/actor.prefab.json"
SCENE = "scenes/main.json"
SCRIPT = "assets/scripts/main.lua"
POINT = dict(entry=ENTRY, at=[-1, 0, 2], heading=210, surface="ground", solids=["cube"])


def fixture(path):
    shutil.copytree(ROOT / "templates/basic3d", path)
    assets = ROOT / "templates/locomotion/assets"
    (path / "assets/models").mkdir(parents=True, exist_ok=True)
    shutil.copyfile(assets / "models/actor.glb", path / "assets/models/actor.glb")
    for name in ("actor.graph.json", "actor.prefab.json", "actor.ragdoll.json", "gait.motion.json"):
        shutil.copyfile(assets / name, path / "assets" / name)


class ActorPlay(TestCase):
    def setUp(self):
        self.path = Path(studio_home(self)).parent / "角色试跑"
        fixture(self.path)
        self.before = {name: (self.path / name).read_bytes() for name in ("game.json", SCENE, SCRIPT, ENTRY)}

    def session(self):
        s = Session(Project.load(str(self.path)))
        s.target = "windows"
        s.client = "local"
        s.native = SimpleNamespace(spare=False, work=None, close=lambda: None)
        self.addCleanup(s.release_resources)
        return s

    def open(self, s, **overrides):
        draft = actor_scene.plan(s, {**POINT, **overrides})
        s.actor_trial = SimpleNamespace(pack=draft, token="token", spawn={"ok": True}, client="local", host=Mock())
        return {"token": "token", "planHash": draft.report["planHash"]}

    def pending(self, s, approval):
        pending = actor_install.Switch(s, approval).prepare(s)
        self.addCleanup(pending.work.cleanup)
        return pending

    def originals(self):
        self.assertEqual({name: (self.path / name).read_bytes() for name in self.before}, self.before)

    def test_rehearsal_drives_camera_and_copies_only_requested_bodies(self):
        s = self.session()
        review = actor_play.run(s, dict(**POINT, action="plan"), False)
        self.assertTrue(review["canInstall"])
        self.assertNotIn("mantle", review["config"])
        self.assertNotIn("mantle", review["config"]["controls"])
        self.assertEqual(review["config"]["view"]["yaw"], 30)
        self.assertEqual(review["addedColliders"]["ground"], {"type": "static", "shape": "box", "size": [8, 0.3, 8]})
        self.assertEqual(set(review["addedColliders"]), {"ground", "cube"})
        pack = actor_scene.plan(s, {**POINT, "at": [1, -20, 2], "solids": []})
        self.assertNotEqual(pack.report["planHash"], review["planHash"])
        self.assertEqual(pack.report["config"]["resetBelow"], -24)
        rows = parse_object(pack.files[review["next"]["scene"]], "scene")["entities"]
        self.assertNotIn("body3d", next(row for row in rows if row["id"] == "cube"))
        self.assertEqual(rows[-1]["position"], [1, -20, 2])
        self.assertEqual(rows[-1]["rotation"], [0, 210, 0])
        self.assertEqual(actor_scene.plan(s, POINT).report, review)
        for override in (
            {"surface": "missing"},
            {"at": [0, False, 0]},
            {"entry": "../actor.prefab.json"},
            {"solids": [{}]},
            {"extra": "fields"},
            {"entry": "assets/gait.motion.json"},
        ):
            with self.assertRaises(Problem):
                actor_scene.plan(s, {**POINT, **override})
        self.originals()

    def test_no_privilege_for_remote_or_stale_windows(self):
        s = self.session()
        args = self.open(s)
        for action in ("open", "start", "resume", "hold", "status", "close"):
            with self.assertRaises(Problem):
                actor_play.run(s, dict(action=action, token="token"), False)
        with self.assertRaises(Problem):
            s.request(dict(v=1, session=s.id, copy=s.project.copy_id, op="resources.actor.entry", base=0, args=args))
        for bad in ({"token": "foreign"}, {"planHash": "stale"}, {"files": {}}, {"receipt": "invalid"}):
            with self.assertRaises(Problem):
                actor_install.Switch(s, {**args, **bad})
        s.actor_trial.spawn["ok"] = False
        with self.assertRaises(Problem):
            actor_install.Switch(s, args)
        s.actor_trial.spawn["ok"] = True
        s.client = "other"
        with self.assertRaises(Problem):
            actor_install.Switch(s, args)
        s.client = "local"
        s.revision += 1
        with self.assertRaises(Problem):
            actor_install.Switch(s, args)
        self.originals()

    def test_custom_script_and_unsaved_changes_are_preview_only(self):
        s = self.session()
        s.doc.edit({"path": "/entities/cube/position", "value": [4, 3, 2]}, "ui")
        approval = self.open(s)
        draft = s.actor_trial.pack
        self.assertFalse(draft.report["canInstall"])
        rows = parse_object(draft.files[draft.report["next"]["scene"]], "draft")["entities"]
        self.assertEqual(next(row for row in rows if row["id"] == "cube")["position"], [4, 3, 2])
        with self.assertRaises(Problem):
            actor_install.Switch(s, approval)
        self.originals()
        (self.path / SCRIPT).write_bytes(b'error("never run me")\n')
        s = self.session()
        approval = self.open(s)
        self.assertFalse(s.actor_trial.pack.report["canInstall"])
        with self.assertRaises(Problem):
            actor_install.Switch(s, approval)
        self.assertFalse((self.path / "scenes/player.json").exists())

    def test_only_reuse_a_plain_matching_stand_in(self):
        source = read_object(self.path / SCENE)
        source["entities"].append({"id": "actor", "mesh": {"model": "assets/models/actor.glb"}})
        write_json(self.path / SCENE, source)
        pack = actor_scene.plan(self.session(), POINT)
        self.assertTrue(pack.report["replacesStandIn"])
        rows = parse_object(pack.files[pack.report["next"]["scene"]], "draft")["entities"]
        self.assertEqual([row["prefab"] for row in rows if row["id"] == "actor"], ["actor"])
        source["entities"][-1]["properties"] = {"score": 8}
        write_json(self.path / SCENE, source)
        with self.assertRaises(Problem):
            actor_scene.plan(self.session(), POINT)
        self.assertEqual(read_object(self.path / SCENE), source)

    def test_entry_switch_reopens_and_preserves_authored_changes(self):
        s = self.session()
        s.editor_arrival = {"old": True}
        pending = self.pending(s, self.open(s))
        self.assertEqual(pending.command["fromScene"], SCENE)
        self.assertEqual(pending.command["scene"], "scenes/player.json")
        self.originals()
        pending.accept(s, pending.key)
        self.assertEqual(s.doc.scene, s.route)
        self.assertEqual(s.doc.scene, "scenes/player.json")
        self.assertEqual(s.editor_arrival, {})
        self.assertEqual(s.selected_ids, ["actor"])
        key = s.asset_update["receipt"]
        files = s.asset_update["files"]
        for name in files:
            self.assertEqual((s.binary / "data" / name).read_bytes(), (self.path / name).read_bytes())
        # Another session can restore after the author edits the new scene.
        new = self.path / s.doc.scene
        new.write_bytes(new.read_bytes() + b"\n")
        updated = new.read_bytes()
        s = self.session()
        self.assertEqual(actor_install.review(s)["restore"]["receipt"], key)
        undo = self.pending(s, {"receipt": key})
        undo.accept(s, undo.key)
        self.assertEqual((s.doc.scene, s.route), (SCENE, SCENE))
        self.assertIsNone(actor_install.review(s)["restore"])
        self.assertEqual(new.read_bytes(), updated)
        self.assertTrue(all((self.path / name).is_file() for name in files))
        self.originals()
        self.assertEqual(actor_scene.plan(s, POINT).report["next"]["scene"], "scenes/player2.json")

    def test_collision_and_late_manifest_failure_leave_no_partial_files(self):
        s = self.session()
        pending = self.pending(s, self.open(s))
        files = s.actor_trial.pack.files
        with patch.object(writeback, "substitute", side_effect=Problem("write_failed", "busy")):
            with self.assertRaises(Problem):
                pending.accept(s, pending.key)
        self.assertTrue(all(not (self.path / name).exists() for name in files))
        self.originals()
        foreign = self.path / "scenes/player.json"
        foreign.write_bytes(b"other editor")
        with self.assertRaises(Problem):
            pending.accept(s, pending.key)
        self.assertEqual(foreign.read_bytes(), b"other editor")
        self.originals()

    def test_stale_restore_never_overwrites_game_settings(self):
        s = self.session()
        pending = self.pending(s, self.open(s))
        pending.accept(s, pending.key)
        approval = {"receipt": s.asset_update["receipt"]}
        changed = (self.path / "game.json").read_bytes() + b"\n"
        (self.path / "game.json").write_bytes(changed)
        with self.assertRaises(Problem):
            actor_install.Switch(s, approval)
        self.assertIsNone(actor_install.review(self.session())["restore"])
        self.assertEqual((self.path / "game.json").read_bytes(), changed)
