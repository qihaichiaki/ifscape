"""Minimal JSON patches, stale input checks and a recoverable local save."""
from __future__ import annotations

import time
import uuid

from toolchain.workspace import locations
from toolchain.build.identity import digest, fingerprint, identify
from toolchain.projects.json_patch import RowOffsets, insertions, patched
from toolchain.projects.project import Problem, read_object
from toolchain.projects.writeback import substitute, verify_file


def check_version(project, stamp):
    if fingerprint(identify(project)) != stamp:
        raise Problem("source_conflict", "工程、脚本或引擎已在外部修改，请在新会话中核对。")


def commit(doc, stamp, after, actor, studio_folder):
    project = doc.project
    affected = [k for k in after if after[k] != doc.raw[k]]
    if not affected:
        raise Problem("no_changes", "当前没有可写回的修改。")
    folder = studio_folder / "history" / project.copy_id
    key = str(time.time_ns()) + "-" + uuid.uuid4().hex[:8]
    receipt = {"v": 1, "id": key, "actor": actor, "before": stamp, "changes": doc.diff(),
               "files": {k: {"before": digest(doc.raw[k]), "after": digest(after[k])} for k in affected}}
    with locations.lock(folder / "write.lock"):
        for k in affected:
            verify_file(doc.files[k], doc.raw[k], project.path)
        check_version(project, stamp)
        # Keep pristine originals and scope outside the project before any replacement.
        archive = folder / key
        for k in affected:
            locations.install_bytes(archive / k, doc.raw[k])
        locations.atomic_json(archive / "scope.json", receipt)
        done = []
        try:
            identity = identify(project)
            if fingerprint(identity) != stamp:
                raise Problem("source_conflict", "工程已在外部修改。")
            for k in affected:
                substitute(doc.files[k], doc.raw[k], after[k], project.path)
                done.append(k)
                identity["resources"][k] = digest(after[k])
            receipt["after"] = fingerprint(identity)
            check_version(project, receipt["after"])
            locations.atomic_json(archive / "saved.json", receipt)
        except Exception as error:
            failed = []
            for k in reversed(done):
                try:
                    substitute(doc.files[k], after[k], doc.raw[k], project.path)
                except (OSError, Problem):
                    failed.append(k)
            if failed:
                raise Problem("rollback_conflict", "写入时源文件再次变化，已停止回滚。请核对备份。",
                              files=failed, backup=str(archive)) from error
            raise
    return identity, receipt


def recent(project, stamp, studio_folder):
    folder = studio_folder / "history" / project.copy_id
    if folder.is_dir():
        for path in sorted(folder.glob("*/saved.json"), reverse=True):
            try:
                receipt = read_object(path)
                if receipt.get("after") == stamp:
                    return receipt
            except Problem:
                continue
    return {}
