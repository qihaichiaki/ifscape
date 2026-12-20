"""Review a mounted character, trial a private build and commit new files only after acceptance."""

from pathlib import Path
import shutil
from types import SimpleNamespace
from unittest import TestCase

from apps.studio import actors
from apps.studio.session import Session
from apps.studio.tests.environment import ROOT, studio_home
from toolchain.build.content import sha256
from toolchain.projects.project import Problem, Project, read_object


MODEL = "assets/models/行者.glb"
FOLDER = "assets/actors/巡游者"
ENTRY = FOLDER + "/actor.prefab.json"
FIT = dict(out=FOLDER, idle="Idle_Loop", jump="Jump_Loop", clip=["Walk", "Jog", "Sprint"])


class StudioActors(TestCase):
    def setUp(self):
        self.path = Path(studio_home(self)).parent / "角色 制作"
        shutil.copytree(ROOT / "templates/locomotion", self.path)
        shutil.copyfile(self.path / "assets/models/actor.glb", self.path / MODEL)
        self.s = Session(Project.load(str(self.path)))
        self.s.target = "windows"
        self.s.args = SimpleNamespace(collaborate=True)
        self.s.client = "local"
        self.addCleanup(self.s.release_resources)

    def op(self, op="resources.actor", *, actor="ui", **args):
        s = self.s
        data = dict(op=op, args=args, session=s.id, copy=s.project.copy_id, base=s.revision, v=1)
        return s.request(data, actor=actor)

    def pending(self, ticket):
        pending = actors.Create(self.s, {"ticket": ticket}).prepare(self.s)
        self.addCleanup(pending.work.cleanup)
        return pending

    def test_exact_trial_bytes_and_preserved_sources(self):
        before = {p: sha256(p) for p in self.path.rglob("*") if p.is_file()}
        self.assertIn("Walk", self.op(file=MODEL)["clips"])
        fit = dict(FIT, rise=["Crawl_Exit", "GroundSit_Exit"], jab="Punch_Jab")
        review = self.op(file=MODEL, fit=fit)
        self.assertFalse(review["fit"]["written"])
        self.assertEqual(review["fit"]["entry"], ENTRY)
        pending = self.pending(review["ticket"])
        self.assertEqual(pending.preload, [MODEL])
        self.assertFalse((self.path / FOLDER).exists())
        trial = {name: (pending.binary / "data" / name).read_bytes() for name in review["fit"]["files"]}
        pending.accept(self.s, pending.key)
        self.assertEqual(len(trial), 4)
        self.assertEqual(self.s.asset_update["entry"], ENTRY)
        self.assertEqual(read_object(self.path / ENTRY), review["fit"]["prefab"])
        for name, data in trial.items():
            self.assertEqual((self.path / name).read_bytes(), data)
        self.assertEqual({p: sha256(p) for p in before}, before)
        self.assertEqual(self.s.doc.diff(), [])

    def test_preview_is_read_only_and_tickets_do_not_follow_clients(self):
        read = self.op(file=MODEL, fit=FIT, actor="cli")
        self.assertNotIn("ticket", read)
        self.assertFalse((self.path / FOLDER).exists())
        ticket = self.op(file=MODEL, fit=FIT)["ticket"]
        with self.assertRaises(Problem):
            self.op("resources.actor.create", actor="cli", ticket=ticket)
        self.s.client = "other"
        with self.assertRaises(Problem):
            self.pending(ticket)
        self.s.client = "local"
        with self.assertRaises(Problem):
            self.pending(ticket)
        for change in (dict(jump="Walk"), dict(clip=[1, {}]), dict(out="art/subdir"), dict(unused=True)):
            with self.assertRaises(Problem):
                self.op(file=MODEL, fit={**FIT, **change})
        self.assertFalse((self.path / FOLDER).exists())

    def test_preserve_external_changes_during_trial(self):
        pending = self.pending(self.op(file=MODEL, fit=FIT)["ticket"])
        with self.assertRaises(Problem):
            pending.accept(self.s, "wrong")
        self.assertFalse((self.path / FOLDER).exists())
        original = self.s.stamp
        (self.path / FOLDER).mkdir(parents=True)
        (self.path / ENTRY).write_bytes(b"another creator")
        with self.assertRaises(Problem):
            pending.accept(self.s, pending.key)
        self.assertEqual(self.s.stamp, original)
        self.assertEqual((self.path / ENTRY).read_bytes(), b"another creator")
        self.assertEqual(list((self.path / FOLDER).iterdir()), [self.path / ENTRY])
