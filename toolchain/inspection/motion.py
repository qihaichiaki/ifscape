"""Verify both immutable references before reporting differences along their common input."""
from __future__ import annotations

from copy import copy
import math

from toolchain.inspection.compare import differences
from toolchain.inspection.intervals import require, normalized
from toolchain.projects.project import Problem, Project
from toolchain.inspection.replay import lookup, pointer


def file_changes(a, b):
    """Report paths only. A different executable gets its own category."""
    rows = []
    for kind in ("scripts", "resources"):
        x, y = a[kind], b[kind]
        for k in sorted(x.keys() | y.keys()):
            if x.get(k) != y.get(k):
                action = "added" if k not in x else "removed" if k not in y else "changed"
                rows.append({"kind":kind, "path":k, "change":action})
    for k in ("engine", "engineSha256", "codeSha256"):
        if a[k] != b[k]:
            rows.append({"kind":"program", "path":k, "change":"changed"})
    return rows


def behavior(snapshot):
    # Each replay has already matched its own hashes. Keep loaded file names
    # here, and expose changed hashes separately from motion in file_changes.
    script = snapshot.get("script")
    if isinstance(script,dict) and isinstance(script.get("files"),dict):
        return {**snapshot,"script":{**script, "files":sorted(script["files"])}}
    return snapshot


class Track:
    def __init__(self, ticks):
        self.ticks = ticks

    def receive(self, points, report):
        require(not report.get("audioOverflow") and isinstance(report.get("audioEvents"), list),
                "Sound history is incomplete.", "missing_audio")
        self.raw = {p["tick"]:p["snapshot"] for p in points}
        self.points = {p["tick"]:{**p,"snapshot":behavior(p["snapshot"])} for p in points}
        self.events = report["audioEvents"]
        self.final = behavior(normalized(report["final"]))
        require(set(self.ticks) <= self.points.keys(), "The test host skipped a sample.", "missing_history")

    def crossed(self, path, threshold, start, end):
        prior = None
        for tick in range(max(0, start-1), end+1):
            x = lookup(self.raw[tick], path)
            require(type(x) in (int, float), "Choose a numeric event field.", "bad_event", path=path, tick=tick)
            if tick >= start and x > threshold and (prior is None or prior <= threshold):
                return tick
            prior = x
        return None


def slices(a, b, start, end):
    ranges = []
    paths = set()
    truncated = False
    total = frames = 0
    for t in range(start, end+1):
        x, y = a.points[t], b.points[t]
        diff = differences(x["snapshot"], y["snapshot"], 0, 128)
        total += diff["compared"]+1
        if not diff["ok"] or x["generation"] != y["generation"]:
            if not ranges or ranges[-1]["end"]+1 != t:
                ranges.append({"start":t, "end":t})
            ranges[-1]["end"] = t
            frames += 1
            if x["generation"] != y["generation"]:
                paths.add("/generation")
            paths.update(d["path"] for d in diff["differences"])
            truncated |= diff["changed"] > len(diff["differences"])
    return {"start":start, "end":end, "samples":end-start+1, "compared":total, "changedTicks":frames,
            "ranges":ranges, "paths":sorted(paths)[:128], "partialPaths":truncated or len(paths)>128,
            "sameAtEnd":not ranges or ranges[-1]["end"] < end}


def moment(a, b, tick, paths):
    x, y = a.points[tick], b.points[tick]
    result = {"tick":tick, "generations":[x["generation"], y["generation"]],
              "frames":[x["frame"], y["frame"]], "scenes":[x["scene"], y["scene"]],
              "comparison":differences(x["snapshot"], y["snapshot"], 0, 12)}
    if paths:
        result["selected"] = {p:[lookup(track.raw[tick],p) for track in (a,b)] for p in paths}
    return result


def compare(args, record, store):
    from toolchain.inspection.feedback import _replay
    from toolchain.inspection.cues import cue_changes
    data = record.data
    require("revision" in data, "Choose a feedback package containing a proposal.", "missing_revision")
    iv = data.get("interval", {})
    limit = data["anchor"]["ticks"]
    start = iv.get("start", limit) if args.start is None else args.start
    end = iv.get("end", limit) if args.end is None else args.end
    extra = set(args.at or [])
    require(0 <= start <= end <= limit and all(0 <= t <= limit for t in extra),
            "Choose times within the recording.", "interval_bounds")
    require(end-start <= 600 and len(extra)<=32, "Use windows up to 600 steps with up to 32 extra instants.",
            "comparison_limit", start=start, end=end)
    require((args.event is None and args.above is None) or
            (pointer(args.event) and args.above is not None and math.isfinite(args.above)),
            "Use --event /numeric/field together with --above NUMBER.", "bad_event")
    require(all(map(pointer, args.select or [])), "Use JSON Pointers for --select.", "bad_pointer")
    ticks = set(range(max(0,start-1),end+1)) | extra
    original, proposal = Project.load(args.project), Project.load(args.proposal)
    require(original.copy_id != proposal.copy_id, "Choose separate original and proposal copies.", "same_copy")
    tracks, verified = [], []
    for is_revision, project in enumerate((original, proposal)):
        track = Track(ticks)
        run = copy(args)
        run.revision = bool(is_revision)
        run.select = None
        run.project = str(project.path)
        run.build_dir = args.proposal_build_dir if is_revision else args.build_dir
        try:
            receipt = _replay(run, record, store, track)
        except Problem as exc:
            exc.details.update(side="proposal" if is_revision else "original", verified=verified)
            raise
        verified.append({"id":receipt["verifiedId"], "copy":project.copy_id, "matched":receipt["reproduced"],
                         "checkpoints":receipt.get("interval",{}).get("checks",[])})
        tracks.append(track)
    a,b = tracks
    window = slices(a,b,start,end)
    event = None
    marked = extra | {start,end}
    if start <= iv.get("focus",-1) <= end:
        marked.add(iv["focus"])
    for row in window["ranges"][:6]:
        marked.update((max(0,row["start"]-1),row["start"],row["end"],min(end,row["end"]+1)))
    if args.event:
        x,y = [q.crossed(args.event, args.above, start, end) for q in tracks]
        event = {"path":args.event, "above":args.above, "original":x, "proposal":y, "available":None not in (x,y)}
        if event["available"]:
            event.update(deltaTicks=y-x, deltaMs=round(1000*(y-x)/60,3))
            marked.update((x,y))
    return {"id":data["id"], "project":data["project"], "status":record.summary()["status"],
            "platform":args.platform, "verified":verified, "originalVerified":True, "proposalVerified":True,
            "recordedTicks":limit, "seed":data["recording"]["seed"], "boundary":"inclusive-after-events",
            "files":file_changes(data["versions"], data["revision"]["versions"]), "window":window,
            "event":event, "moments":[moment(a,b,t,args.select) for t in sorted(marked)],
            "last":differences(a.final, b.final, 0, 12),
            "audio":{"comparison":differences(a.events,b.events,0,16), "counts":[len(a.events),len(b.events)],
                     "changes":cue_changes(a.events,b.events,start,end),
                     "original":a.events[:128], "proposal":b.events[:128],
                     "partialEvents":max(len(a.events),len(b.events))>128}}
