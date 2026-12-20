"""Summarize intersections without sending per-frame geometry through the CLI."""

from collections import Counter


def summarize(trace: dict) -> dict:
    rows = trace["rows"]
    missing = Counter(r["clothFit"]["missing"] for r in rows if "missing" in r["clothFit"])
    report = {
        "entity": trace["clothFit"],
        "sampled": trace["sampled"],
        "measured": len(rows) - sum(missing.values()),
        "missing": dict(missing),
        "truncated": trace["truncated"],
    }
    for name in ("display", "proxy"):
        frames = [(row, row["clothFit"][name]) for row in rows if name in row["clothFit"]]
        if not frames:
            continue
        crossings = [(r, v) for r, v in frames if v["segments"]]
        result = {"frames": len(frames), "crossingFrames": len(crossings)}
        if crossings:
            row, curve = max(crossings, key=lambda pair: pair[1]["length"])
            result["firstTick"] = crossings[0][0]["tick"]
            result["peak"] = {
                "tick": row["tick"],
                "generation": row["generation"],
                "frame": row["frame"],
                "parent": row["clothFit"]["parent"],
                **curve,
            }
            causes = Counter()
            for _, sample in crossings:
                for joint in sample["joints"]:
                    causes[joint["node"]] += 1
            result["jointFrames"] = dict(causes.most_common(12))
        report[name] = result
    return report
