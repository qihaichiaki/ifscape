"""Studio and the two co-creation players publish compatible immutable records."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
from pathlib import Path
import secrets
import tempfile
from types import SimpleNamespace

from toolchain.inspection import feedback as fb, intervals
from toolchain.workspace import locations
from toolchain.build.identity import identify
from toolchain.projects.project import Problem, scratch_dir, parse_object
from toolchain.inspection.replay import validate_replay
from .document import require


def store(session):
    return fb._store(session.active_paths["feedback"])


def utc():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def publish(session, args):
    require(not session.doc.overrides and args.get("stamp") == session.stamp and
            args.get("content") == session.doc.content, "保存并重建当前片段后再提交反馈。", "unsaved")
    fb._match(session.versions, identify(session.project))
    note = args.get("note")
    iv = args.get("interval")
    require(isinstance(note, str) and len(note) <= 16000 and isinstance(iv, dict) and
            (note.strip() or iv.get("markers")), "请填写意见或标注对象、区域。", "empty_feedback")
    trace = args.get("recording")
    final = args.get("snapshot")
    require(isinstance(trace, dict) and isinstance(final, dict) and isinstance(trace.get("steps"), list),
            "缺少从开局到按下 F8 时的输入。", "missing_history")
    design = [session.project.game[k] for k in ("width", "height")]
    ticks = trace["recordedTicks"]
    ac = {k: final[k] for k in ("frame", "scene", "seed", "camera2d", "camera3d", "generation")}
    history = [{"ticks": n, "generation": i+1, "stamp": session.stamp} for i, n in enumerate(args["sessionTicks"])]
    trace = {k: trace[k] for k in ("scene", "seed", "recordedTicks", "recordedWith", "steps", "arrival") if k in trace}
    packet = {
        "schema": fb.SCHEMA,
        "id": "fb-" + secrets.token_hex(12),
        "createdUtc": utc(),
        "project": session.project.id,
        "platform": session.target,
        "note": note,
        "versions": session.versions,
        "anchor": {**ac, "ticks": ticks, "design": design, "viewport": design, "fit": [0, 0, *design]},
        "history": history,
        "requiresHistory": False,
        "recording": trace,
        "recent": trace["steps"][-32:],
        "selection": None,
        "marks": [],
        "screenshot": args["screenshot"],
        "snapshot": intervals.normalized(final),
        "interval": {
            **iv,
            "schema": intervals.SCHEMA,
            "boundary": intervals.BOUNDARY,
            "edits": session.recent.get("changes", []),
        },
    }
    fb._validate(packet)
    validate_replay(session.project, fb._recording(packet), "studio")
    fb._origin(packet)
    # Old single-frame players only understand explicit selection in the
    # player view at the recording endpoint. Never promote inferred targets.
    for m in iv["markers"]:
        if m["tick"] != ticks or iv["views"][m["view"]]["origin"] != "game":
            continue
        if m["kind"] in ("rect","arrow"):
            packet["marks"].append({k:m[k] for k in ("kind","from","to")})
        elif m.get("hit"):
            key = m["hit"]["id"]
            linked = final["state"].get("entities")
            if "region" in m["hit"]:
                packet["selection"] = {"id":key, "kind":"region", "entity":None, "resources":[],
                                       "state":linked.get(key) if isinstance(linked,dict) else None,
                                       **final["regions"][key]}
                continue
            e = final["entities"][key]
            resources = [e[k][f] for k in ("sprite","mesh") for f in ("texture","model") if e.get(k,{}).get(f)]
            packet["selection"] = {"id":key, "state":linked.get(key) if isinstance(linked,dict) else None,
                                   "entity":e, "resources":resources, "bounds":m["hit"]["bounds"]}
    fb._validate(packet)
    fb._origin(packet)
    return write(session, packet)


def write(session, packet):
    target = store(session) / fb._filename(packet)
    raw = fb._encode(packet) + b"\n"
    with locations.lock(target.parent / ".ifscape-feedback.lock"):
        record = fb._group(fb._members(target.parent, packet["id"]), (packet, target))
        fb._new_file(target, raw)
    return {"receipt":{**record.summary(), "sha256":hashlib.sha256(raw).hexdigest(), "bytes":len(raw)}}


def listing(session):
    return fb._list(SimpleNamespace(project=session.project.id, status=None), store(session))


def import_file(session, text):
    require(isinstance(text, str), "请选择完整的反馈文件。")
    raw = text.encode("utf-8")
    require(len(raw) <= fb.MAX_BYTES, "文件超过 48 MiB。", "feedback_limit")
    data = parse_object(raw, "feedback")
    require(data.get("project") == session.project.id, "请切换到所属工程。", "project_mismatch")
    with tempfile.TemporaryDirectory(dir=scratch_dir(), prefix="import-") as tmp:
        file = Path(tmp) / ("import" + fb.SUFFIX)
        file.write_bytes(raw)
        return {"receipt":fb._import(file,store(session))}


def get(session, ref):
    require(isinstance(ref, str) and ref, "需要反馈 ID 或反馈包。")
    rec = fb._resolve(ref,store(session))
    data = rec.data
    require(data["project"] == session.project.id, "请切换到所属工程。", "project_mismatch")
    info = {"record":data, "meta":rec.summary(), "history":rec.timeline}
    try:
        trace = fb._recording(data)
        fb._origin(data)
        fb._match(data["versions"], session.versions)
        fb._match(session.versions, identify(session.project))
        require(not session.doc.overrides, "存在未保存修改，只能查阅原件。", "unsaved")
        validate_replay(session.project, trace, "feedback")
    except Problem as error:
        info["blocked"] = {"code":error.code, "message":str(error)}
    return info
