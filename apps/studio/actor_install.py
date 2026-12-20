"""Publish a rehearsed character scene behind a single reversible entry switch."""

from __future__ import annotations

from contextlib import suppress
import json
import os

from toolchain.assets.relocate_paths import Inputs
from toolchain.assets.relocate_store import history
from toolchain.build.identity import digest, fingerprint
from toolchain.projects.project import Problem, parse_object
from toolchain.workspace import locations
from toolchain.workspace.workspace import policy

from . import actor_scene, asset_desk, writeback
from .document import require


def receipts(session):
    # Key by the installed manifest, so closing Studio and later revising the
    # generated scene or scripts does not prevent restoring the old entry.
    folder = session.folder / "history" / session.project.copy_id / "controllers"
    policy().guard(folder)
    require(not locations.overlap(folder, session.project.path), "入口回执目录不能在游戏工程内。", "protected_path")
    return folder


def restore(session):
    current = session.doc.raw["game.json"]
    folder = receipts(session) / digest(current)
    rules = policy()
    rules.guard(folder)
    evidence = folder / "game.json"
    if not evidence.is_file():
        return None
    rules.guard(evidence)
    raw = evidence.read_bytes()
    key = fingerprint([session.project.copy_id, digest(current), digest(raw)])
    receipt = folder / (key + ".json")
    rules.guard(receipt)
    if not receipt.is_file():
        return None
    original = parse_object(raw, "game.json")
    # Never allow a changed receipt to redirect the project to an unknown entry.
    saved = parse_object(receipt.read_bytes(), "scope.json")
    require(
        saved.get("copy") == session.project.copy_id
        and saved.get("before") == digest(raw)
        and saved.get("after") == digest(current)
        and original.get("id") == session.project.id
        and isinstance(original.get("scene"), str)
        and isinstance(original.get("script"), str),
        "找不到与当前入口匹配的原始配置，请手动检查本地回执。",
        "bad_receipt",
    )
    game = session.doc.docs["game.json"]
    info = dict(
        revision=session.revision,
        receipt=key,
        previous=dict(scene=game["scene"], script=game["script"]),
        next=dict(scene=original["scene"], script=original["script"]),
        resetHistory=actor_scene.reset_history(session),
        files=saved["files"],
    )
    return actor_scene.Scene({}, raw, info)


def review(session):
    pack = restore(session)
    return {"restore": pack.report if pack else None}


def remember(session, original, updated, files):
    before, after = digest(original), digest(updated)
    key = fingerprint([session.project.copy_id, after, before])
    folder = receipts(session) / after
    scope = {"copy": session.project.copy_id, "before": before, "after": after, "files": list(files)}
    for path, data in (
        (folder / "game.json", original),
        (folder / (key + ".json"), json.dumps(scope, indent=2, ensure_ascii=False).encode()),
    ):
        policy().guard(path)
        if not path.exists():
            locations.install_bytes(path, data)
        require(path.read_bytes() == data, "入口回执已存在且内容不同。", "bad_receipt")
    return key


class Switch(asset_desk.Proposal):
    """Only the exact player that passed its spawn test can propose a new entry."""

    def __init__(self, session, args):
        require(
            session.native and not session.doc.overrides,
            "请先保存当前场景，再切换入口。",
            "unsaved",
        )
        asset_desk.current(session)
        self.stamp = session.stamp
        self.inputs = Inputs(session.project)
        self.original = session.doc.raw["game.json"]
        self.inputs.checked("game.json", writable=True)
        options = dict(args)
        reset = options.pop("resetHistory", False)
        if "receipt" in options:
            pack = restore(session)
            require(
                pack and options == {"receipt": pack.report["receipt"]},
                "game.json 已更改，请手动检查游戏入口。",
                "stale_plan",
            )
            script = self.inputs.checked(pack.report["next"]["script"])
            require(
                actor_scene.blank_entry(script.read_bytes()),
                "旧入口脚本已被改写。请审查脚本后手动恢复入口。",
                "source_conflict",
            )
        else:
            trial = getattr(session, "actor_trial", None)
            require(
                trial
                and trial.spawn["ok"]
                and trial.pack.report["revision"] == session.revision
                and trial.pack.report["canInstall"]
                and trial.client == session.client
                and options == {"token": trial.token, "planHash": trial.pack.report["planHash"]},
                "请在当前场景重新选择出生点，并通过落地检查。",
                "stale_plan",
            )
            pack = trial.pack
        self.pack = pack
        self.open_scene = pack.report["next"]["scene"]
        self.reset = pack.report["resetHistory"]
        require(
            not self.reset or reset is True,
            "请确认变更入口需要重读场景并清空其撤销历史。",
            "history_reset_required",
            scenes=self.reset,
        )

    def snapshot(self, root):
        super().snapshot(root)
        for name, data in self.pack.files.items():
            self.inputs.checked(name, absent=True)
            dest = root / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            with dest.open("xb") as output:
                output.write(data)
        writeback.substitute(root / "game.json", self.original, self.pack.manifest, root)

    def prepare(self, session):
        pending = super().prepare(session)
        if pending.versions != self.pack.versions(session):
            pending.work.cleanup()
            raise Problem("source_conflict", "试载过程中工程已变动，请先检查资源更新。")
        return pending

    def publish(self, session, target):
        project = session.project
        pack, report = self.pack, self.pack.report
        lock = self.inputs.rules.guard(history(self.inputs) / "write.lock")
        with locations.lock(lock):
            writeback.check_version(project, self.stamp)
            manifest = self.inputs.checked("game.json", writable=True)
            writeback.verify_file(manifest, self.original, project.path)
            if pack.files:
                key = remember(session, self.original, pack.manifest, pack.files)
            else:
                key = report["receipt"]
            created = []
            try:
                # The game still uses its original entry until each new asset
                # has landed. Never replace a missing or concurrently edited file.
                for name, data in pack.files.items():
                    dest = self.inputs.checked(name, absent=True)
                    locations.install_bytes(dest, data)
                    created.append((name, dest.stat(), data))
                versions = pack.versions(session)
                versions["resources"]["game.json"] = digest(self.original)
                writeback.check_version(project, fingerprint(versions))
                writeback.substitute(manifest, self.original, pack.manifest, project.path)
            except Exception:
                # Delete only files just created here that are still identical.
                for name, stat, data in reversed(created):
                    with suppress(OSError, Problem, ValueError):
                        path = self.inputs.checked(name)
                        if os.path.samestat(path.stat(), stat) and path.read_bytes() == data:
                            path.unlink()
                raise
        return dict(
            kind="controller",
            count=len(pack.files) + 1,
            stamp=target,
            receipt=key,
            restored=not pack.files,
            files=report["files"],
            previous=report["previous"],
            next=report["next"],
        )
