"""Project-relative FBX receipts, explicit membership, handoff and rollback."""

from argparse import ArgumentParser
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from tests.cli.test_dcc import model
from tests.cli.test_fbx import binary
from tests.support.workspace import isolated_home
from toolchain.assets import art, blender, fbx_batch
from toolchain.assets.relocate import Plan
from toolchain.build.content import sha256
from toolchain.projects.project import Problem, Project, read_object, scratch_dir, write_json


class Batch(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=scratch_dir())
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.game = self.home / "工程"
        self.folder = self.game / "art"
        self.index = self.folder / "imports.json"
        self.lock = self.folder / "imports.lock.json"
        self.tool = self.home / ("blender.exe" if os.name == "nt" else "blender")
        self.tool.touch()
        self.parser = ArgumentParser()
        art.register(lambda name, text: self.parser)
        self.enterContext(
            patch.dict(os.environ, IFSCAPE_HOME=str(self.home), IFSCAPE_BLENDER=str(self.tool), TMPDIR=str(self.home))
        )
        write_json(self.game / "game.json", {})
        self.names = ["一", "二"]
        self.populate(self.names)
        self.process = self.enterContext(patch.object(blender, "_run", side_effect=self.fake))

    def populate(self, names):
        write_json(self.index, {"imports": [name + ".json" for name in names]})
        for name in names:
            write_json(
                self.folder / (name + ".json"), {"source": Path(name).name + ".fbx", "output": f"assets/{name}.glb"}
            )
            (self.folder / (name + ".fbx")).write_bytes(binary())

    def fake(self, binary_path, folder, job):
        def convert(item):
            file = Path(item["source"])
            self.assertTrue(file.is_relative_to(folder))
            self.assertFalse(file.is_relative_to(self.game))
            data = model(endpoint=1 if b"revision" in file.read_bytes() else -1)
            Path(item["destination"]).write_bytes(data)
            return {
                "version": "test",
                "fps": 30,
                "fbx": {
                    "actions": [{"source": "wave", "name": "wave", "duration": 0.5}],
                    "textures": {},
                    "rigs": [{"name": "rig", "roots": ["tip"]}],
                    "roots": ["pin", "tip"],
                },
            }

        return {"batch": [convert(it) for it in job["batch"]]} if "batch" in job else convert(job)

    def call(self, *args, file=None):
        return art.dispatch(self.parser.parse_args(["blender", str(file or self.index), *map(str, args)]))

    def register(self, name, *args):
        recipe = self.folder / (name + ".json")
        return art.dispatch(self.parser.parse_args(["fbx-register", str(recipe), *map(str, args)]))

    def fails(self, code, *args):
        with self.assertRaises(Problem) as caught:
            self.call(*args)
        self.assertEqual(code, caught.exception.code)
        return caught.exception.details

    def snapshot(self, folder=None):
        root = folder or self.game
        return {f.relative_to(root): (sha256(f), f.stat().st_mtime_ns) for f in root.rglob("*") if f.is_file()}

    def change(self, name):
        original = self.folder / (name + ".fbx")
        stamp = original.stat().st_mtime_ns
        original.write_bytes(binary(marker="revision"))
        os.utime(original, ns=(stamp, stamp))

    def move_fixture(self):
        workspace = self.home / "author"
        isolated_home(workspace)
        os.environ["IFSCAPE_HOME"] = str(workspace)
        script = self.game / "assets/scripts/main.lua"
        script.parent.mkdir(parents=True)
        script.write_text("return {}\n", encoding="utf-8")
        scene = "scenes/main.json"
        write_json(
            self.game / "game.json",
            dict(id="handoff", title="交接", width=640, height=360, scene=scene, script="assets/scripts/main.lua"),
        )
        write_json(
            self.game / scene, {"name": "main", "entities": [{"id": "first", "mesh": {"model": "assets/角色/一.glb"}}]}
        )
        self.populate(["角色/一", "角色/二"])
        self.call("--reimport")
        return Project.load(str(self.game))

    def test_move_updates_portable_paths_in_one_lock_and_undo_restores_all_bytes(self):
        project = self.move_fixture()
        before = {name: row[0] for name, row in self.snapshot().items()}
        plan = Plan(project, "assets/角色", "assets/models/cast")
        self.assertFalse(plan.blocked)
        rows = plan.edits["art/imports.lock.json"]
        self.assertEqual([row["kind"] for row in rows].count("fbxLock"), 1)
        self.assertIn("/entries/角色~1一.json/inputs/recipe", {row["at"] for row in rows})
        saved = plan.apply(plan.hash)
        self.assertEqual(
            read_object(self.game / "scenes/main.json")["entities"][0]["mesh"]["model"], "assets/models/cast/一.glb"
        )
        clone = self.home / "另一份"
        shutil.copytree(self.game, clone)
        current = self.call("--reimport", file=clone / "art/imports.json")
        self.assertEqual(current["summary"]["current"], 2)
        self.assertEqual(self.process.call_count, 1)
        undo = Plan(Project.load(str(self.game)), undo=saved["receipt"])
        undo.apply(undo.hash)
        self.assertEqual(before, {name: row[0] for name, row in self.snapshot().items()})

    def test_move_preserves_a_dirty_source_and_reimports_only_the_new_target(self):
        project = self.move_fixture()
        self.change("角色/一")
        old, new = "assets/角色/一.glb", "assets/models/主角.glb"
        plan = Plan(project, old, new)
        plan.apply(plan.hash)
        self.assertEqual(self.call("--status")["changes"][0]["changes"], ["source"])
        previous = sha256(self.game / new)
        self.assertEqual(self.call("--reimport")["summary"]["current"], 1)
        self.assertNotEqual(sha256(self.game / new), previous)
        self.assertFalse((self.game / old).exists())

    def test_move_rejects_untracked_or_modified_actors_and_custom_lookalikes(self):
        project = self.move_fixture()
        old, new = "assets/角色/一.glb", "assets/models/主角.glb"
        recipe = self.folder / "角色/一.json"
        for file, data in (
            (self.lock, None),
            (self.lock, read_object(self.lock) | {"digest": "0" * 64}),
            (self.index, {"imports": ["角色/二.json"]}),
            (recipe, read_object(recipe) | {"copyright": "edited"}),
            (self.game / old, model(endpoint=1)),
            (self.folder / "custom.json", {"output": old}),
        ):
            with self.subTest(file=file, missing=data is None):
                saved = file.read_bytes() if file.exists() else None
                if data is None:
                    file.unlink()
                elif isinstance(data, bytes):
                    file.write_bytes(data)
                else:
                    write_json(file, data)
                before = self.snapshot()
                plan = Plan(project, old, new)
                self.assertTrue(plan.blocked)
                with self.assertRaises(Problem):
                    plan.apply(plan.hash)
                self.assertEqual(before, self.snapshot())
                if saved is None:
                    file.unlink()
                else:
                    file.write_bytes(saved)

    def test_incremental_handoff_preserves_inputs_and_unchanged_outputs(self):
        before = self.snapshot()
        status = self.call("--status")
        self.assertEqual(self.snapshot(), before)
        self.assertFalse(self.lock.exists())
        self.assertEqual(status["summary"]["missing"], 2)
        first = self.call("--reimport", "--expect", status["inputSha256"])
        self.assertEqual(first["summary"]["created"], 2)
        self.assertEqual(self.process.call_count, 1)
        self.assertNotIn(str(self.game), str(read_object(self.lock)))
        unchanged = self.snapshot()
        self.assertEqual("current", self.call("--reimport")["status"])
        self.assertEqual(unchanged, self.snapshot())
        preview = self.call("--status")
        self.change("二")
        self.fails("changed", "--reimport", "--expect", preview["inputSha256"])
        delta = self.call("--reimport")
        self.assertEqual(delta["summary"]["current"], 1)
        self.assertEqual(delta["changes"][0]["changes"], ["source"])
        self.assertEqual(self.process.call_count, 2)
        name = Path("assets/一.glb")
        self.assertEqual(self.snapshot()[name], unchanged[name])
        clone = self.home / "异地 副本"
        shutil.copytree(self.game, clone)
        for file in clone.rglob("*.json"):
            file.write_bytes(file.read_bytes().replace(b"\n", b"\r\n"))
        alt = self.home / "另一台"
        alt.mkdir()
        binary_copy = alt / self.tool.name
        shutil.copyfile(self.tool, binary_copy)
        self.index = clone / "art/imports.json"
        original = self.snapshot(clone)
        os.environ["IFSCAPE_HOME"] = str(alt)
        os.environ["IFSCAPE_BLENDER"] = ""
        self.assertFalse(self.call("--status")["blenderReady"])
        self.assertEqual(self.call("--reimport")["summary"]["current"], 2)
        os.environ["IFSCAPE_BLENDER"] = str(binary_copy)
        self.assertEqual("current", self.call("--reimport")["status"])
        self.assertEqual(self.process.call_count, 2)
        binary_copy.write_bytes(b"v2")
        self.assertEqual(self.call("--status")["changes"][0]["changes"], ["blender"])
        self.assertEqual(original, self.snapshot(clone))

    def test_invalid_membership_conflicts_and_unknown_files_are_never_adopted(self):
        self.fails("invalid_recipe")
        self.fails("invalid_recipe", "--replace", "0" * 64)
        second = self.folder / "二.json"
        spec = read_object(second)
        write_json(second, spec | {"output": "assets/一.glb"})
        self.fails("invalid_recipe", "--reimport")
        write_json(second, spec)
        for entries in (["*.json"], ["../一.json"], ["一.json", "一.json"], ["imports.json"], []):
            write_json(self.index, {"imports": entries})
            self.fails("invalid_recipe", "--reimport")
        self.populate(self.names)
        user = self.game / "assets/一.glb"
        user.parent.mkdir()
        user.write_bytes(model())
        self.assertEqual(self.call("--status")["summary"]["untracked"], 1)
        self.fails("changed", "--reimport")
        self.process.assert_not_called()
        self.call("--replace", sha256(user), file=self.folder / "一.json")
        self.assertEqual(self.call("--reimport")["summary"]["created"], 1)
        user.write_bytes(model(endpoint=1))
        locked = self.snapshot()
        self.fails("changed", "--reimport")
        self.assertEqual(self.snapshot(), locked)
        self.lock.write_text("{}", encoding="utf-8")
        self.fails("invalid_import_lock", "--reimport")
        self.assertEqual(self.lock.read_bytes(), b"{}")

    def test_group_failure_or_late_edit_never_installs_a_partial_batch(self):
        def change(*args):
            result = self.fake(*args)
            self.change("一")
            return result

        self.process.side_effect = change
        self.fails("changed", "--reimport")
        self.assertFalse((self.game / "assets").exists())
        self.assertFalse(self.lock.exists())
        self.process.side_effect = self.fake
        self.call("--reimport")
        old = self.snapshot()
        for key in self.names:
            self.change(key)
        write_json(self.folder / "二.json", {"source": "二.fbx", "output": "assets/二.glb", "budget": {"triangles": 0}})
        self.fails("preflight_failed", "--reimport")
        for file in (Path("assets/一.glb"), Path("assets/二.glb"), Path("art/imports.lock.json")):
            self.assertEqual(old[file], self.snapshot()[file])

    def test_lost_socket_aborts_member_and_batch_before_installing_any_outputs(self):
        self.call("--reimport")
        scene = self.game / "scenes/main.json"
        write_json(
            scene,
            dict(
                name="main",
                entities=[
                    dict(id="second", mesh=dict(model="assets/二.glb")),
                    dict(id="lamp", parent="second", parentNode="pin"),
                ],
            ),
        )
        for key in self.names:
            self.change(key)
        previous = self.snapshot()

        def missing(binary_path, folder, job):
            report = self.fake(binary_path, folder, job)
            item = job["batch"][-1] if "batch" in job else job
            Path(item["destination"]).write_bytes(model(endpoint=1, edit=lambda d: d["nodes"][0].update(name="rod")))
            return report

        self.process.side_effect = missing
        for recipe in (self.index, self.folder / "二.json"):
            with self.assertRaises(Problem) as failed:
                self.call("--reimport", file=recipe)
            self.assertEqual(failed.exception.code, "fbx_bindings")
            issue = failed.exception.details["issues"][0]
            self.assertEqual(
                (issue["file"], issue["path"], issue["name"]), ("scenes/main.json", "/entities/1/parentNode", "pin")
            )
            self.assertEqual(self.snapshot(), previous)
        self.process.side_effect = self.fake
        self.call("--reimport")
        self.assertNotEqual(self.snapshot()[Path("art/imports.lock.json")], previous[Path("art/imports.lock.json")])

    def test_register_verified_singles_without_blender_or_absolute_paths(self):
        self.index.unlink()
        for name in self.names:
            self.call("--reimport", file=self.folder / (name + ".json"))
        self.process.reset_mock()
        os.environ["IFSCAPE_BLENDER"] = ""
        original = self.snapshot()
        preview = self.register("一")
        self.assertEqual(preview["status"], "pending")
        self.assertEqual([row["action"] for row in preview["files"]], ["create", "create"])
        self.assertEqual(original, self.snapshot())
        ready = self.register("一", "--apply", preview["planHash"])
        self.assertEqual(ready["status"], "registered")
        self.assertFalse(ready["preview"])
        first = read_object(self.lock)["entries"]["一.json"]
        prior = self.snapshot()
        self.assertEqual(self.register("一")["files"], [])
        self.assertEqual(prior, self.snapshot())
        # Hand formatting, line endings, model bytes and prior lock entries survive.
        raw = '{\r\n  "imports" : [\r\n    "一.json"\r\n  ]\r\n}\r\n'.encode()
        self.index.write_bytes(raw)
        preview = self.register("二")
        self.assertEqual([row["action"] for row in preview["files"]], ["append", "update"])
        self.register("二", "--apply", preview["planHash"])
        self.assertEqual(
            self.index.read_bytes(), raw.replace('"一.json"'.encode(), '"一.json",\r\n    "二.json"'.encode())
        )
        self.assertEqual(read_object(self.lock)["entries"]["一.json"], first)
        self.assertNotIn(str(self.home), str(read_object(self.lock)))
        self.assertEqual({k: self.snapshot()[k] for k in original}, original)
        checkout = self.home / "工作室 乙" / "项目"
        shutil.copytree(self.game, checkout)
        previous = self.snapshot(checkout)
        self.assertEqual(self.call("--status", file=checkout / "art/imports.json")["summary"]["current"], 2)
        self.assertEqual(self.call("--reimport", file=checkout / "art/一.json")["status"], "current")
        self.assertEqual(self.snapshot(checkout), previous)
        self.process.assert_not_called()

    def test_register_refuses_stale_approval_changed_inputs_or_untracked_models(self):
        self.index.unlink()
        self.call("--reimport", file=self.folder / "一.json")
        self.process.reset_mock()
        token = self.register("一")["planHash"]
        write_json(self.index, {"imports": ["二.json"]})
        before = self.snapshot()
        with self.assertRaises(Problem) as stale:
            self.register("一", "--apply", token)
        self.assertEqual(stale.exception.code, "stale_plan")
        self.assertEqual(before, self.snapshot())
        clone = self.home / "异地"
        shutil.copytree(self.game, clone)
        with self.assertRaises(Problem) as missing:
            art.dispatch(self.parser.parse_args(["fbx-register", str(clone / "art/一.json")]))
        self.assertEqual(missing.exception.code, "unverified_import")
        self.change("一")
        before = self.snapshot()
        with self.assertRaises(Problem) as changed:
            self.register("一")
        self.assertEqual(changed.exception.code, "unverified_import")
        self.assertEqual(before, self.snapshot())
        self.process.assert_not_called()

    def test_registration_rolls_back_only_its_own_manifest_edit(self):
        self.index.unlink()
        self.call("--reimport", file=self.folder / "一.json")
        self.process.reset_mock()
        before = self.snapshot()

        def denied(*args):
            raise Problem("locked", "temporary write failure")

        def race(*args):
            write_json(self.index, {"imports": ["other.json"]})
            denied()

        for create, fail in ((True, denied), (False, denied), (False, race)):
            if not create:
                write_json(self.index, {"imports": ["二.json"]})
                raw = self.index.read_bytes()
            plan = self.register("一")
            with patch.object(fbx_batch.Plan, "save", side_effect=fail), self.assertRaises(Problem) as caught:
                self.register("一", "--apply", plan["planHash"])
            self.assertFalse(self.lock.exists())
            self.assertEqual({k: self.snapshot()[k] for k in before}, before)
            if fail == race:
                self.assertEqual(caught.exception.code, "import_recovery")
                self.assertEqual(read_object(self.index), {"imports": ["other.json"]})
                self.assertEqual(Path(caught.exception.details["original"]).read_bytes(), raw)
            elif create:
                self.assertFalse(self.index.exists())
            else:
                self.assertEqual(self.index.read_bytes(), raw)
        self.process.assert_not_called()

    def test_registration_rejects_aliases_and_distinct_case_on_windows(self):
        self.index.unlink()
        self.call("--reimport", file=self.folder / "一.json")
        old = self.snapshot()
        with self.assertRaises(Problem):
            self.register("一", "--imports", self.home / "foreign.json")
        with self.assertRaises(Problem):
            self.register("一", "--imports", self.folder / "一.json")
        if os.name == "nt":
            with self.assertRaises(Problem) as caught:
                art.dispatch(self.parser.parse_args(["fbx-register", str(self.folder / "一.JSON")]))
            self.assertEqual(caught.exception.code, "bad_path")
        alias = self.home / "alias.glb"
        os.link(self.game / "assets/一.glb", alias)
        with self.assertRaises(Problem):
            self.register("一")
        self.assertEqual(self.snapshot(), old)

    def test_individually_verified_files_can_join_the_shared_lock_without_reconversion(self):
        self.index.unlink()
        for name in self.names:
            self.call("--reimport", file=self.folder / (name + ".json"))
        write_json(self.index, {"imports": [name + ".json" for name in self.names]})
        self.process.reset_mock()
        self.assertEqual(self.call("--status")["status"], "stale")
        self.assertEqual(self.call("--reimport")["status"], "updated")
        self.assertTrue(self.lock.is_file())
        self.assertEqual(self.call("--status")["status"], "current")
        self.process.assert_not_called()

    def test_member_in_sparse_checkout_can_move_and_reimport_on_its_own(self):
        project = self.move_fixture()
        plan = Plan(project, "assets/角色/一.glb", "assets/models/行者.glb")
        plan.apply(plan.hash)
        clone = self.home / "新副本"
        shutil.copytree(self.game, clone)
        sibling = read_object(self.lock)["entries"]["角色/二.json"]
        recipe = clone / "art/角色/一.json"
        target = clone / "assets/models/行者.glb"
        manifest = clone / "art/imports.json"
        lock = clone / "art/imports.lock.json"
        for name in ("二.json", "二.fbx"):
            (recipe.parent / name).unlink()
        (clone / "assets/角色/二.glb").unlink()
        recipe.write_bytes(recipe.read_bytes().replace(b"\n", b"\r\n"))
        previous = self.snapshot(clone)
        self.process.reset_mock()
        with patch.dict(os.environ, IFSCAPE_BLENDER=""):
            status = self.call("--status", file=recipe)
            self.assertEqual(status["imports"], "art/imports.json")
            self.assertEqual(status["status"], "current")
            self.assertFalse(status["blenderReady"])
            self.assertEqual(self.call("--reimport", file=recipe)["status"], "current")
        self.assertEqual(self.snapshot(clone), previous)
        self.process.assert_not_called()
        source = recipe.with_suffix(".fbx")
        source.write_bytes(binary(marker="revision"))
        status = blender.fbx_status(clone, recipe, read_object(recipe), self.tool)
        self.assertEqual(status["changes"], ["source"])
        report = self.call("--reimport", "--imports", manifest, "--expect", status["inputSha256"], file=recipe)
        self.assertEqual(report["status"], "updated")
        self.assertEqual(self.process.call_count, 1)
        self.assertNotEqual(sha256(target), previous[target.relative_to(clone)][0])
        self.assertEqual(read_object(lock)["entries"]["角色/二.json"], sibling)
        self.assertEqual(self.call("--status", file=recipe)["status"], "current")

    def test_single_shared_commit_requires_the_previewed_manifest_lock_and_model(self):
        self.call("--reimport")
        recipe = self.folder / "一.json"
        self.change("一")
        previous = self.snapshot()
        status = self.call("--status", file=recipe)
        args = self.parser.parse_args(["blender", str(recipe), "--reimport", "--expect", status["inputSha256"]])
        with self.assertRaises(Problem) as caught:
            blender.dispatch(args, staged=lambda *args: None)
        self.assertEqual(caught.exception.code, "import_cancelled")
        self.assertEqual(self.snapshot(), previous)
        for file in (self.lock, self.index, recipe):
            original = file.read_bytes()

            def racing(staged, target, report, publish):
                file.write_bytes(original + b"\n")
                publish()

            with self.assertRaises(Problem) as caught:
                blender.dispatch(args, staged=racing)
            self.assertEqual(caught.exception.code, "changed")
            self.assertEqual(file.read_bytes(), original + b"\n")
            file.write_bytes(original)
        with patch.object(fbx_batch, "substitute", side_effect=Problem("locked", "try later")):
            with self.assertRaises(Problem) as caught:
                blender.dispatch(args)
            self.assertEqual(caught.exception.code, "locked")
        self.assertEqual({k: v[0] for k, v in self.snapshot().items()}, {k: v[0] for k, v in previous.items()})
        output = self.game / "assets/一.glb"
        output.write_bytes(model(endpoint=1))
        with self.assertRaises(Problem) as caught:
            blender.dispatch(args)
        self.assertEqual(caught.exception.code, "changed")
        self.assertEqual(self.call("--status", file=recipe)["status"], "modified")

    def test_explicit_manifest_and_unregistered_singles_never_guess_a_different_owner(self):
        recipe = self.folder / "一.json"
        other = self.folder / "演员.json"
        self.index.rename(other)
        write_json(self.index, {"imports": ["二.json"]})
        self.assertNotIn("imports", self.call("--status", file=recipe))
        with self.assertRaises(Problem) as caught:
            self.call("--status", "--imports", self.folder / "missing.json", file=recipe)
        self.assertEqual(caught.exception.code, "missing_imports")
        for index in (self.index, self.game / "game.json", self.home / "foreign.json"):
            with self.assertRaises(Problem) as caught:
                self.call("--status", "--imports", index, file=recipe)
            self.assertEqual(caught.exception.code, "invalid_recipe")
        status = self.call("--status", "--imports", other, file=recipe)
        self.assertEqual(status["imports"], "art/演员.json")
        self.assertEqual(status["status"], "missing")
        self.call("--reimport", "--imports", other, file=recipe)
        self.assertFalse(self.lock.exists())
        self.assertEqual(set(read_object(other.with_suffix(".lock.json"))["entries"]), {"一.json"})
        second = self.folder / "二.json"
        write_json(second, read_object(second) | {"output": "assets/一.glb"})
        with self.assertRaises(Problem) as caught:
            self.call("--replace", sha256(self.game / "assets/一.glb"), "--imports", other, file=second)
        self.assertEqual(caught.exception.code, "invalid_recipe")
        self.assertEqual(self.process.call_count, 1)

    def test_linked_manifest_recipe_source_output_and_receipt_never_authorize_writes(self):
        self.call("--reimport")
        twin = self.home / "linked"
        for file in (
            self.index,
            self.folder / "一.json",
            self.folder / "一.fbx",
            self.game / "assets/一.glb",
            self.lock,
        ):
            with self.subTest(path=file.name):
                try:
                    os.link(file, twin)
                except OSError as exc:
                    self.skipTest(str(exc))
                before = self.snapshot()
                self.fails("linked_path", "--reimport")
                self.assertEqual(before, self.snapshot())
                twin.unlink()

    def test_failed_lock_commit_restores_old_models_and_withdraws_new_ones(self):
        self.call("--reimport")
        before = self.snapshot()
        self.populate([*self.names, "三"])
        self.change("一")
        with patch.object(fbx_batch.Plan, "save", side_effect=Problem("blocked", "Busy lock")):
            self.fails("blocked", "--reimport")
        self.assertFalse((self.game / "assets/三.glb").exists())
        self.assertEqual(before[Path("assets/一.glb")][0], sha256(self.game / "assets/一.glb"))
        self.assertEqual(before[Path("art/imports.lock.json")], self.snapshot()[Path("art/imports.lock.json")])
        result = self.call("--reimport")
        self.assertEqual(result["summary"]["created"], 1)
        self.assertEqual(result["summary"]["updated"], 1)
        write_json(self.index, {"imports": ["一.json"]})
        self.assertEqual("stale", self.call("--status")["status"])
        detached = self.call("--reimport")
        self.assertEqual("updated", detached["status"])
        self.assertEqual(detached["detached"], ["三.json", "二.json"])
        self.assertTrue((self.game / "assets/三.glb").exists())
        self.assertTrue((self.game / "assets/二.glb").exists())

    def test_batches_are_bounded_and_errors_name_the_authoring_recipe(self):
        self.populate([f"item{i:02d}" for i in range(17)])
        self.assertEqual(self.call("--reimport")["blenderRuns"], 2)
        self.assertEqual([len(row.args[2]["batch"]) for row in self.process.call_args_list], [16, 1])
        self.change("item07")
        self.process.side_effect = Problem("blender_failed", "Cannot import", index=0)
        self.assertEqual(self.fails("blender_failed", "--reimport")["recipe"], "item07.json")

    def test_rollback_cannot_overwrite_a_later_manual_edit(self):
        self.call("--reimport")
        user = self.game / "assets/一.glb"
        previous = user.read_bytes()
        self.change("一")

        def edit():
            user.write_bytes(b"newer manual work")
            raise Problem("blocked", "A late conflict")

        with patch.object(fbx_batch.Plan, "save", side_effect=edit):
            details = self.fails("import_recovery", "--reimport")
        self.assertEqual(user.read_bytes(), b"newer manual work")
        original = Path(details["files"][0]["original"])
        self.assertTrue(original.is_relative_to(self.home))
        self.assertEqual(original.read_bytes(), previous)

    def test_rules_change_can_recheck_a_new_checkout_without_blender(self):
        self.call("--reimport")
        clone = self.home / "复查"
        shutil.copytree(self.game, clone)
        lock = clone / "art/imports.lock.json"
        previous = read_object(lock)["entries"]
        self.index = clone / "art/imports.json"
        os.environ["IFSCAPE_BLENDER"] = ""
        actual = fbx_batch.fbx.tools(None)
        models = {file: (sha256(file), file.stat().st_mtime_ns) for file in (clone / "assets").glob("*.glb")}
        with patch.object(fbx_batch.fbx, "tools", return_value=actual | {"validation": "5" * 64}):
            preview = self.call("--status")
            self.assertFalse(preview["blenderReady"])
            self.assertTrue(preview["checkOnly"])
            self.assertTrue(all(row["checkOnly"] for row in preview["changes"]))
            verified = self.call("--reimport", "--expect", preview["inputSha256"])
            self.assertEqual(verified["blenderRuns"], 0)
            self.assertIn("recheckMs", verified["timing"])
            updated = read_object(lock)["entries"]
            for key in previous:
                self.assertEqual(updated[key]["inputs"], previous[key]["inputs"] | {"validation": "5" * 64})
            self.assertEqual(self.call("--status")["status"], "current")
            self.assertTrue(all((sha256(p), p.stat().st_mtime_ns) == before for p, before in models.items()))
        self.process.assert_called_once()

    def test_budget_failure_prevents_earlier_dirty_models_from_launching_blender(self):
        self.call("--reimport")
        self.change("一")
        other = self.folder / "二.json"
        spec = read_object(other)
        write_json(other, spec | {"budget": {"triangles": 0}})
        previous = self.snapshot()
        self.fails("preflight_failed", "--reimport")
        self.process.assert_called_once()
        self.assertEqual(self.snapshot(), previous)
        write_json(other, spec | {"budget": {"triangles": 4}})
        final = self.call("--reimport")
        self.assertEqual(final["blenderRuns"], 1)
        self.assertEqual(len(self.process.call_args.args[-1]["batch"]), 1)
        self.assertEqual(self.snapshot()[Path("assets/二.glb")], previous[Path("assets/二.glb")])

    def test_explicit_audit_ties_stale_imports_to_scenes_without_using_local_receipts(self):
        from apps.cli.app import parser
        from toolchain.assets.audit import dispatch

        self.move_fixture()
        os.environ["IFSCAPE_BLENDER"] = ""
        model = "assets/角色/一.glb"

        def audit(*args):
            command = parser("asset").parse_args(["asset", "audit", str(self.game), *args])
            return dispatch(command)

        approved = ("--imports", "art/imports.json", "--why", model)
        current = audit(*approved)
        self.assertTrue(current["ok"])
        self.assertEqual(current["why"]["import"]["source"], "art/角色/一.fbx")
        self.assertEqual(current["imports"]["models"], 2)
        self.assertFalse(audit(*approved, "--max-bytes", "0")["ok"])
        old = self.lock.read_bytes()
        self.lock.unlink()
        self.assertEqual(audit(*approved)["why"]["import"]["status"], "untracked")
        self.lock.write_bytes(old)
        self.change("角色/一")
        report = audit(*approved)
        self.assertFalse(report["ok"])
        self.assertEqual(report["imports"]["issueCount"], 1)
        issue = report["imports"]["issues"][0]
        self.assertEqual(issue["recipe"], "art/角色/一.json")
        self.assertEqual(issue["changes"], ["source"])
        self.assertEqual(issue["scenes"], ["scenes/main.json"])
        self.assertNotIn("imports", audit("--why", model))
        self.process.assert_called_once()

    def test_checked_package_preserves_previous_zip_on_late_source_changes(self):
        from toolchain.build import package

        project = self.move_fixture()
        output = self.home / "交付"
        binary = self.home / "bin"
        binary.mkdir()
        (binary / "handoff.exe").write_bytes(b"player")
        resources = {}
        files = {"handoff.exe": sha256(binary / "handoff.exe")}
        for key in ("一", "二"):
            name = f"assets/角色/{key}.glb"
            source = self.game / name
            target = binary / "data" / name
            target.parent.mkdir(exist_ok=True, parents=True)
            shutil.copyfile(source, target)
            files["data/" + name] = resources[name] = sha256(source)
        self.enterContext(patch.object(package, "_payload", return_value=(files, "build", resources)))

        def publish(*manifests):
            return package.package(project, "windows", binary, output, zip_only=True, imports=manifests)

        manifest = "art/imports.json"
        ordinary = publish()
        self.assertNotIn("imports", ordinary)
        with patch.object(fbx_batch, "sha256", wraps=sha256) as hashed:
            verified = publish(manifest)
        # The first pass reuses the project's already verified resource map.
        # A second pass checks the actual GLB again just before installation.
        model = self.game / "assets/角色/一.glb"
        self.assertEqual(sum(call.args[0] == model for call in hashed.call_args_list), 1)
        self.assertEqual(ordinary["sha256"], verified["sha256"])
        receipt = read_object(Path(verified["manifest"]))
        self.assertEqual(receipt["imports"], verified["imports"])
        self.assertEqual(set(receipt["imports"]), {"models", "manifests", "identity"})
        old = self.snapshot(output)
        archive = package._archive

        def change(*args):
            result = archive(*args)
            self.change("角色/一")
            return result

        with patch.object(package, "_archive", side_effect=change):
            with self.assertRaises(Problem) as caught:
                publish(manifest)
        self.assertEqual(caught.exception.code, "stale_imports")
        self.assertEqual(self.snapshot(output), old)
        with patch.object(package, "_archive", side_effect=AssertionError("stale source was archived")):
            with self.assertRaises(Problem) as caught:
                publish(manifest)
        self.assertEqual(caught.exception.code, "stale_imports")
        self.assertEqual(self.snapshot(output), old)

    def test_import_review_rejects_external_or_duplicate_owners(self):
        from toolchain.assets.import_audit import ImportAudit

        project = self.move_fixture()
        for path in (self.home / "imports.json", "art/../game.json", "game.json", "art/imports.lock.json"):
            with self.assertRaises(Problem):
                ImportAudit(project, [path])
        write_json(self.folder / "other.json", {"imports": ["角色/一.json"]})
        with self.assertRaises(Problem) as caught:
            ImportAudit(project, ["art/imports.json", "art/other.json"])
        self.assertEqual(caught.exception.code, "invalid_recipe")
        alias = self.home / "redirect"
        alias.hardlink_to(self.folder / "角色/一.fbx")
        with self.assertRaises(Problem) as caught:
            ImportAudit(project, ["art/imports.json"])
        self.assertEqual(caught.exception.code, "linked_path")

    def test_verified_inputs_fail_before_compile_and_must_match_player_data(self):
        from apps.cli import app, commands
        from toolchain.assets.import_audit import ImportAudit

        project = self.move_fixture()
        original = ImportAudit(project, ["art/imports.json"])
        recipe = self.folder / "角色/一.json"
        recipe.write_bytes(recipe.read_bytes().replace(b"\n", b"\r\n"))
        checked = ImportAudit(project, ["art/imports.json"])
        self.assertEqual(original.proof, checked.proof)
        with self.assertRaises(Problem) as changed:
            original.verify()
        self.assertEqual(changed.exception.code, "changed_imports")
        with self.assertRaises(Problem) as mismatch:
            checked.require(resources={**checked.assets, "assets/角色/一.glb": "0" * 64})
        self.assertEqual(mismatch.exception.code, "changed_imports")
        self.change("角色/一")
        args = app.parser("package").parse_args(
            ["package", str(self.game), "-p", "windows", "--imports", "art/imports.json"]
        )
        with patch.object(commands, "build", side_effect=AssertionError("started compiler before checking inputs")):
            with self.assertRaises(Problem) as stale:
                commands.dispatch(args, None)
            self.assertEqual(stale.exception.code, "stale_imports")

    def test_no_tool_does_not_hide_changed_inputs(self):
        self.call("--reimport")
        os.environ["IFSCAPE_BLENDER"] = ""
        self.change("一")
        before = self.snapshot()
        self.assertEqual(self.call("--status")["summary"]["stale"], 1)
        self.fails("missing_blender", "--reimport")
        self.assertEqual(before, self.snapshot())
