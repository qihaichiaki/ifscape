"""Studio and SDK must agree on every checked resource move."""

from unittest import TestCase

from apps.studio import asset_desk
from apps.studio.session import Session
from apps.studio.tests.asset_fixture import ART, NEW, SET, SCENE, KIT, fixture
from apps.studio.tests.environment import studio_home
from toolchain.assets.relocate import Plan
from toolchain.projects.project import Problem, Project, read_object


class AssetDesk(TestCase):
    def setUp(self):
        self.root = fixture(studio_home(self)).path
        self.start()
        self.initial = self.snapshot()

    def start(self):
        self.s = Session(Project.load(str(self.root)))
        self.s.target = "windows"
        self.addCleanup(self.s.release_resources)

    def snapshot(self):
        return {p.relative_to(self.root).as_posix(): p.read_bytes() for p in self.root.rglob("*") if p.is_file()}

    def op(self, op, **args):
        s = self.s
        return s.request(dict(v=1, session=s.id, base=s.revision, copy=s.project.copy_id, op=op, args=args))

    def review(self, **args):
        if not args:
            args = {"source": ART, "target": NEW}
        result = self.op("resources.plan", **args)
        self.assertEqual(result["plan"]["counts"]["blockers"], 0)
        return {**args, "stamp": result["stamp"], "planHash": result["plan"]["planHash"]}

    def stage(self, args):
        move = asset_desk.Move(self.s, args)
        pending = move.prepare(self.s)
        self.addCleanup(pending.work.cleanup)
        return pending

    def publish(self, args):
        pending = self.stage(args)
        pending.accept(self.s, pending.key)
        return self.s.asset_update

    def test_dependency_routes_and_one_page(self):
        folder = self.op("resources.list", folder="assets/图样")
        self.assertEqual({item["file"] for item in folder["items"]}, {ART, SET})
        self.assertEqual(self.op("resources.list", query="信标")["items"], [dict(file=ART, directory=False, count=1)])
        with self.assertRaises(Problem):
            self.op("resources.list", limit=10000)
        info = self.op("resources.why", file=ART)
        self.assertEqual({r["from"] for r in info["references"]}, {"game.json", SCENE, KIT})
        self.assertEqual(info["scenes"], [SCENE])
        self.assertEqual(info["directCount"], 3)
        self.assertIn("lamp", {row.get("entity") for row in info["references"]})
        self.assertTrue(info["common"])
        self.assertEqual(self.op("resources.why", file=ART, limit=1, offset=1)["references"], info["references"][1:2])
        outputs = self.op("resources.why", file=KIT)
        self.assertEqual(outputs["dependencies"][0]["to"], ART)
        self.assertIn(SCENE, {path[0]["from"] for path in outputs["paths"]})
        for file in ("../outside", "game.json", "assets/../game.json", None):
            with self.assertRaises(Problem):
                self.op("resources.why", file=file)
        self.assertEqual(self.snapshot(), self.initial)

    def test_stage_copy_publish_and_reopen_undo(self):
        args = self.review()
        self.assertEqual(args["planHash"], Plan(self.s.project, ART, NEW).hash)
        pending = self.stage(args)
        self.assertEqual(self.snapshot(), self.initial)
        self.assertIn(NEW, pending.versions["resources"])
        self.assertEqual(pending.doc.docs["game.json"]["preload"], [NEW])
        self.assertEqual(pending.doc.docs[SCENE]["entities"][0]["mesh"]["materials"]["*"]["albedo"], NEW)
        pending.accept(self.s, pending.key)
        receipt = self.s.asset_update["receipt"]
        self.assertEqual(self.s.doc.project.path, self.root)
        self.assertEqual(self.s.project.game["preload"], [NEW])
        self.assertEqual((self.root / NEW).read_bytes(), self.initial[ART])
        self.assertNotIn(ART, self.s.versions["resources"])
        self.assertIn(NEW, {row["path"] for row in self.s.files})
        self.assertEqual(read_object(self.root / KIT)["mesh"]["materials"]["*"]["albedo"], NEW)
        self.start()
        self.assertEqual(self.op("resources.moves")["items"][0]["receipt"], receipt)
        restored = self.publish(self.review(undo=receipt))
        self.assertNotEqual(restored["receipt"], receipt)
        self.assertEqual(self.snapshot(), self.initial)
        self.assertEqual(self.s.project.game["preload"], [ART])

    def test_directory_batch_preview_history_and_reverse(self):
        args = dict(source="assets/图样", target="assets/路标")
        trial = self.op("resources.plan", **args, limit=1)
        self.assertEqual(trial["plan"]["counts"], dict(moves=2, references=4, blockers=0))
        self.assertEqual(len(trial["plan"]["moves"]), 1)
        self.assertNotEqual(
            self.op("resources.plan", **args, limit=1, offset=1)["plan"]["moves"], trial["plan"]["moves"]
        )
        self.op("edit", path="/entities/lamp/position", value=[-1, 1, 0])
        with self.assertRaises(Problem) as error:
            self.stage(self.review(**args))
        self.assertEqual(error.exception.code, "unsaved_changes")
        self.op("undo")
        self.assertEqual(self.op("resources.plan", **args)["resetHistory"], [SCENE])
        with self.assertRaises(Problem) as error:
            self.stage(self.review(**args))
        self.assertEqual(error.exception.code, "history_reset_required")
        result = self.publish({**self.review(**args), "resetHistory": True})
        self.assertFalse(self.s.doc.redo)
        self.assertEqual(result["count"], 2)
        self.assertFalse((self.root / SET).exists())
        self.publish(self.review(undo=result["receipt"]))
        self.assertEqual(self.snapshot(), self.initial)

    def test_refuse_unreviewed_target_code_and_late_edits(self):
        args = self.review()
        for changed in (
            dict(target="assets/other.png"),
            dict(moves={ART: NEW}),
            dict(planHash="bad"),
            dict(stamp="bad"),
        ):
            with self.assertRaises(Problem):
                self.stage({**args, **changed})
        pending = self.stage(args)
        script = self.root / "assets/scripts/main.lua"
        script.write_text(f"local sprite = '{ART}'\nreturn {{}}\n", encoding="utf-8")
        altered = self.snapshot()
        with self.assertRaises(Problem) as error:
            pending.accept(self.s, pending.key)
        self.assertEqual(error.exception.code, "source_conflict")
        self.start()
        trial = self.op("resources.plan", source=ART, target=NEW)
        self.assertGreater(trial["plan"]["counts"]["blockers"], 0)
        with self.assertRaises(Problem) as error:
            self.stage(dict(source=ART, target=NEW, stamp=trial["stamp"], planHash=trial["plan"]["planHash"]))
        self.assertEqual(error.exception.code, "move_blocked")
        self.assertEqual(self.snapshot(), altered)
        self.assertFalse(self.op("resources.moves")["items"])
