"""Pair a trusted second project with a specific immutable proposal, without switching the editor."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import secrets
from types import SimpleNamespace

from toolchain.inspection import feedback as fb
from toolchain.workspace import locations
from toolchain.build.identity import fingerprint, identify
from toolchain.inspection.motion import file_changes
from toolchain.projects.project import Project, Problem
from toolchain.inspection.replay import validate_replay
from . import records
from .document import require


@dataclass
class Candidate:
    key: str
    project: Project
    binary: Path
    versions: dict
    ref: str
    revision: str
    digest: str

    def summary(self, original):
        return {"key":self.key, "stamp":fingerprint(self.versions), "copy":self.project.copy_id,
                "path":str(self.project.path), "title":self.project.game["title"], "revision":self.revision,
                "files":file_changes(original,self.versions)}


def mount(session, args):
    from .session import project_host
    key, path, reference = args.get("revision"), args.get("project"), args.get("ref")
    require(isinstance(path, str) and path.strip(), "选择可信任的提案工程副本。")
    info = records.get(session, reference)
    if "blocked" in info:
        error = info["blocked"]
        raise Problem(error["code"], error["message"])
    packet = info["record"]
    require("revision" in packet and packet["revision"]["id"] == key, "提案已变化，请重新打开。", "revision_changed")
    proposal = packet["revision"]
    project = Project.load(path)
    require(project.copy_id != session.project.copy_id, "请保留原工程，选择另一个副本。", "same_copy")
    require(project.id == session.project.id, "提案不属于当前游戏。", "project_mismatch")
    fb._match(proposal["versions"], identify(project))
    validate_replay(project, fb._recording(packet), "proposal")
    folder = args.get("buildDir")
    skip = args.get("noBuild", session.args.no_build)
    require(folder is None or isinstance(folder, str) and folder.strip(), "构建目录无效。")
    require(type(skip) is bool, "构建选项无效。")
    options = SimpleNamespace(target="web", build_dir=folder, no_build=skip, jobs=None if skip else session.args.jobs)
    binary, versions = project_host(project, options)
    fb._match(proposal["versions"], versions)
    fb._match(packet["versions"], identify(session.project))
    session.candidate = Candidate(secrets.token_hex(12),project,binary,versions,reference,key,
                                  fingerprint({**fb._base(packet),"revision":proposal}))
    return {"mounted":session.candidate.summary(session.versions)}


def decide(session, args):
    """A decision requires a user confirmation for the reviewed copy and the currently pending proposal."""
    c = session.candidate
    state = session.interval or {}
    pair = state.get("compare") or {}
    require(c and state.get("verified") and pair.get("verified") and c.key == pair.get("key") == args.get("key")
            and args.get("revision") == c.revision and not pair.get("takeover"),
            "请先复现并核对两侧工程，返回对照后再决定。", "unverified_proposal")
    status, note = args.get("status"), args.get("note")
    require(args.get("confirmed") is True and status in ("accepted", "changes")
            and isinstance(note,str) and len(note)<=16000, "需要明确确认和有效的文字。", "confirmation_required")
    require(not session.doc.overrides, "请先结束编辑并重新核验。", "unsaved")
    fb._match(session.versions,identify(session.project))
    fb._match(c.versions,identify(c.project))
    store = records.store(session)
    with locations.lock(store/".ifscape-feedback.lock"):
        data = fb._resolve(c.ref,store).data
        require(data.get("revision",{}).get("id")==c.revision and "decision" not in data and
                fingerprint(data)==c.digest and data["id"]==state.get("id"),
                "意见、提案或决定已变化，请重新打开。", "revision_changed")
        members = fb._members(store,data["id"])
        current = fb._group(members) if members else None
        require(not current or not any(row.get("parent")==c.revision and row["status"] in ("changes","accepted")
                                       for row in current.timeline), "这份提案已有决定。", "already_reviewed")
        packet = {**data, "decision":{"id":"dc-"+secrets.token_hex(12), "status":status,
                                      "createdUtc":records.utc(), "note":note}}
        fb._validate(packet)
        target = store/fb._filename(packet)
        fb._group(members,(packet,target))
        fb._new_file(target,fb._encode(packet)+b"\n")
    return {"receipt":fb.Record(packet,target,[]).summary(), "decision":packet["decision"]}
