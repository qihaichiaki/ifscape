"""Present synchronized native frame samples to artists, CI and short-context agents."""

from __future__ import annotations

import json
import math
from pathlib import Path

from toolchain.projects.project import Problem
from toolchain.inspection.replay import graphics_device


def distribution(samples):
    times = sorted(samples)
    if not times:
        return None
    return {
        "meanMs": round(math.fsum(times) / len(times), 5),
        "p50Ms": round(times[math.ceil(len(times) * 0.50) - 1], 5),
        "p95Ms": round(times[math.ceil(len(times) * 0.95) - 1], 5),
        "maxMs": round(times[-1], 5),
    }


def memory_summary(rows):
    """Profile GPU allocation deltas only across consecutive samples on the same device."""
    if not all("memory" in row for row in rows):
        return None
    memory = [row["memory"] for row in rows]
    values = [m["defaultBytes"] for m in memory]
    index = max(range(len(rows)), key=values.__getitem__)

    def position(i):
        return {"sample": i + 1, **{key: rows[i][key] for key in ("scene", "generation", "frame")}}

    result = {
        "startBytes": values[0],
        "endBytes": values[-1],
        "changeBytes": values[-1] - values[0],
        "peak": {**position(index), **memory[index]},
        "devicePeakBytes": max(m["peakBytes"] for m in memory),
        "uploadPeakBytes": max(m["upload"] for m in memory),
        "readbackPeakBytes": max(m["readback"] for m in memory),
    }
    if len(values) > 1:
        i = max(range(1, len(values)), key=lambda i: values[i] - values[i - 1])
        if values[i] > values[i - 1]:
            result["growth"] = {
                **position(i),
                "bytes": values[i] - values[i - 1],
                "parts": {
                    k: memory[i][k] - memory[i - 1][k] for k in ("buffers", "textures", "targets", "acceleration")
                },
            }
    measured = [i for i, m in enumerate(memory) if m.get("localBudget", 0) > 0]
    if measured:
        i = max(measured, key=lambda i: memory[i]["localUsage"] / memory[i]["localBudget"])
        result["pressure"] = {
            **position(i),
            "localUsage": memory[i]["localUsage"],
            "localBudget": memory[i]["localBudget"],
            "measuredFrames": len(measured),
            "overBudgetFrames": sum(memory[j]["localUsage"] > memory[j]["localBudget"] for j in measured),
        }
    return result


def analyze(report, budget=None):
    trace = report.get("frameProfile")
    if not isinstance(trace, dict) or trace.get("schema") != "ifscape.frame-profile/1":
        raise Problem("missing_profile", "Expected Windows render timings. Rebuild the native player.")
    data = report["benchmark"]
    rows = trace["rows"]
    if not rows or len(rows) != data["frames"] or any(not row["phases"] for row in rows):
        raise Problem("missing_profile", "Renderer did not measure every frame.")
    labels = sorted(set().union(*(row["phases"] for row in rows)))
    gpu_rows = [row for row in rows if all(v[1] is not None for v in row["phases"].values())]
    pairs = []
    for name in labels:
        active = [row["phases"][name] for row in rows if name in row["phases"]]
        pairs.append(
            {
                "name": name,
                "frames": len(active),
                "cpu": distribution(cpu for cpu, _ in active),
                "gpu": distribution(gpu for _, gpu in active if gpu is not None),
            }
        )
    pairs.sort(key=lambda phase: -phase["frames"] * (phase["gpu"] or phase["cpu"])["meanMs"])
    worst = max(range(len(rows)), key=lambda i: rows[i]["elapsedMs"])
    row = rows[worst]
    gpu = report.get("final", {}).get("resources", {}).get("gpu", {})
    performance = report.get("final", {}).get("performance", {})
    result = {
        "device": gpu.get("renderer"),
        "graphics": graphics_device(report.get("final")),
        "api": gpu.get("version"),
        "viewport": performance.get("viewport"),
        "validGpuFrames": len(gpu_rows),
        "gpu": distribution(math.fsum(v[1] for v in row["phases"].values()) for row in gpu_rows),
        "cpuSubmit": distribution(math.fsum(v[0] for v in row["phases"].values()) for row in rows),
        "update": distribution(row["updateMs"] for row in rows),
        "wait": distribution(row["waitMs"] for row in rows),
        "worst": {
            "sample": worst + 1,
            "scene": row["scene"],
            "generation": row["generation"],
            "frame": row["frame"],
            "drawCalls": row["drawCalls"],
            "elapsedMs": row["elapsedMs"],
        },
        "phases": pairs,
    }
    if memory := memory_summary(rows):
        result["memory"] = memory
    data["breakdown"] = result
    if budget is not None:
        over = sum(row["elapsedMs"] > budget for row in rows)
        data["budget"] = {"limitMs": budget, "metric": "p95Ms", "overFrames": over, "passed": data["p95Ms"] <= budget}
        if not data["budget"]["passed"]:
            report["ok"] = False
            report.setdefault("errors", []).append(
                f"Frame time P95 {data['p95Ms']:.3f} ms exceeds the {budget:g} ms budget."
            )


def viewer(path: Path, report):
    """Keep the offline viewer self-contained and omit arbitrary game state and logs."""
    html = Path(__file__).with_name("frame_profile.html").read_text("utf-8")
    payload = {key: report[key] for key in ("project", "platform", "benchmark", "frameProfile")}
    encoded = json.dumps(payload, ensure_ascii=True, allow_nan=False, separators=(",", ":"))
    path.parent.mkdir(exist_ok=True, parents=True)
    try:
        with path.open("x", encoding="utf8", newline="\n") as stream:
            stream.write(html.replace("@REPORT@", encoded.replace("<", r"\u003c")))
    except FileExistsError as exc:
        raise Problem("exists", "Choose a new .html path for the frame viewer.", file=str(path)) from exc
