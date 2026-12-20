"""An explicit Studio FBX import uses the SDK conversion, then the standard player transaction."""

from __future__ import annotations

from hashlib import sha256 as digest
from mmap import ACCESS_READ, mmap
import shutil
import time
from types import SimpleNamespace

from toolchain.assets import blender
from toolchain.assets.relocate_paths import Inputs
from toolchain.assets.relocate_store import history
from toolchain.build.content import sha256
from toolchain.projects.project import Problem
from toolchain.workspace import locations
from . import asset_desk, writeback
from .document import require


class Conversion:
    """Hold only an approval for this client and revision while Blender runs outside the session lock."""

    def __init__(self, session, args):
        review = session.fbx_review
        require(
            session.target == "windows" and (session.blender or review and review.check_only) and session.client,
            "请在本机 Windows 工作台中导入。",
            "local_only",
        )
        require(
            review and args == {"ticket": review.nonce},
            "请先检查当前 FBX，再确认导入。",
            "stale_plan",
        )
        self.session, self.review, self.project = session, review, session.project
        self.reply = None
        self.check()
        require(not session.converting, "已有模型正在转换，请稍后重试。", "import_busy")
        require(
            not session.requests and not session.interval and not session.draft,
            "请先结束当前操作或回看。",
            "viewport_busy",
        )
        require(session.route == session.doc.scene, "请回到当前编辑场景。", "wrong_scene")
        session.fbx_review = None
        session.converting = True

    def check(self, *, accepting=False):
        s, review = self.session, self.review
        require(
            not s.closed
            and s.client == review.client
            and s.project is self.project
            and s.project.copy_id == review.copy
            and s.stamp == review.stamp
            and s.revision == review.revision
            and (accepting or time.monotonic() - s.last_browser < 5),
            "导入期间工作台已切换或内容有变化。请重新核对。",
            "stale_plan",
        )
        require(review.recipe.exists() == review.existing, "源配方已变化。请重新检查。", "stale_plan")

    def run(self):
        s, review = self.session, self.review
        try:
            args = SimpleNamespace(
                project=self.project.path,
                recipe=review.recipe,
                blender=review.binary,
                check_only=review.check_only,
                expected=review.expected,
                status=False,
                reimport=True,
                replace=None,
                imports=review.imports,
            )
            blender.dispatch(args, staged=self.stage, draft=review.value)
            require(self.reply, "文件已被其他窗口更新，请重新检查。", "stale_plan")
            return self.reply
        finally:
            with s.lock:
                s.converting = False

    def stage(self, file, target, report, publish):
        s = self.session
        with s.lock:
            self.check()
            plan = Import(self, file, target, report, publish)
            if plan.after == plan.previous:
                # A recipe-only edit can regenerate identical bytes. The mounted
                # GLB is already exact. Refresh the SDK receipt without a reload.
                update = plan.publish(s, s.stamp)
                self.reply = {"revision": s.revision, "result": {"asset": update}}
                return
            if plan.previous and s.doc.changes:
                from toolchain.assets.fbx_changes import protect_draft
                from .fbx_sources import live_bindings

                protect_draft(live_bindings(s.doc, plan.name), plan.name, target, file)
            task = s.reload_resources({}, management=lambda session, args: plan)
        self.reply = s.wait(task["pending"])


class Import(asset_desk.Proposal):
    reset = ()

    def __init__(self, conversion, file, target, report, publish):
        self.conversion, self.commit = conversion, publish
        s, review = conversion.session, conversion.review
        self.inputs = Inputs(asset_desk.current(s))
        self.file = file
        self.name = review.value["output"]
        self.after = report["sha256"]
        self.previous = review.previous
        self.trial = None
        require(
            self.inputs.checked(self.name, absent=not self.previous, writable=bool(self.previous)) == target
            and self.inputs.hashes.get(self.name) == self.previous,
            "模型目标已变化，请重新检查。",
            "stale_plan",
        )

    def snapshot(self, root):
        super().snapshot(root)
        dest = root / self.name
        dest.parent.mkdir(parents=True, exist_ok=True)
        # Only this throwaway copy is replaced. The signed original remains
        # mounted until the new GLB and the scene draft have both loaded.
        shutil.copyfile(self.file, dest)
        require(sha256(dest) == self.after, "模型在试载前已发生变化。", "source_conflict")

    def prepare(self, session):
        pending = super().prepare(session)
        resources = {**session.versions["resources"], self.name: self.after}
        if pending.versions != {**session.versions, "resources": resources}:
            pending.work.cleanup()
            raise Problem("source_conflict", "工程已经变化，请先检查资源更新。")
        pending.preload = [self.name]
        self.trial = pending.binary / "data" / self.name
        return pending

    def backup(self, folder):
        if not self.previous or self.previous == self.after:
            return None
        archive = self.inputs.rules.guard(folder / "imports" / (self.previous + ".glb"))
        if not archive.exists():
            path = self.inputs.checked(self.name)
            with path.open("rb") as reader, mmap(reader.fileno(), 0, access=ACCESS_READ) as raw:
                require(digest(raw).hexdigest() == self.previous, "原件已被修改。", "source_conflict")
                locations.install_bytes(archive, raw)
        require(
            archive.stat().st_nlink == 1 and sha256(archive) == self.previous,
            "原模型备份校验未通过，已取消更新。",
            "bad_receipt",
        )
        return str(archive)

    def publish(self, session, target):
        folder = history(self.inputs)
        lock = self.inputs.rules.guard(folder / "write.lock")
        with locations.lock(lock):
            self.conversion.check(accepting=self.trial is not None)
            if self.trial:
                require(
                    sha256(self.inputs.rules.guard(self.trial)) == self.after, "试载文件已变化。", "source_conflict"
                )
            writeback.check_version(session.project, self.conversion.review.stamp)
            backup = self.backup(folder)
            report = self.commit()
        return {
            "kind": "fbx",
            "count": 1,
            "files": [self.name],
            "stamp": target,
            "recipe": self.conversion.review.recipe.relative_to(session.project.path).as_posix(),
            **({"imports": report["imports"]} if "imports" in report else {}),
            "status": report["status"],
            **({"checkOnly": True} if report.get("checkOnly") else {}),
            "copyright": report.get("copyright", ""),
            "backup": backup,
            "warnings": report.get("warnings", [])[:16],
        }
