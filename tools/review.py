"""Build an offline, shareable HTML review from measured release reports and original PNGs."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.cli.compare import pixels
from tools.cli.package import sha256
from tools.cli.project import read_object

TITLES = {"tide": "汐光游记", "vale": "风铃谷"}
LABELS = {
    "menu": "标题", "pearl": "拾珠", "reef": "珊瑚礁", "dash": "冲刺",
    "gate": "海月门", "pause": "暂停", "victory": "通关", "defeat": "重试",
    "guide": "旅人手册", "glide": "滑翔", "trail": "山路", "courier": "信使",
    "bridge": "木桥", "maple": "枫铃", "tide": "潮铃", "snow": "雪铃",
    "echo": "合奏", "home": "归谷", "vista": "远景",
}


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def collect(folder: Path):
    def report(name):
        data = read_object(folder / (name + ".json"))
        require(data.get("ok", True) and data["version"] == build["version"], name)
        return data
    build = read_object(folder / "build.json")
    games, performance, launchers, realtime, traces, checks, bundles = map(
        report, ("games", "benchmark", "showcase", "realtime", "recording", "tooling", "bundles")
    )
    for item in bundles["releases"]:
        entry = launchers[item["platform"]]
        cover = entry["screenshot"]
        require(sha256(folder / cover["file"]) == cover["sha256"], cover["file"])
        require(item["sha256"] == entry["sha256"], item["archive"])
    for game, cycles in report("live-cycles")["games"].items():
        require(cycles and all(cycle["exitObserved"] and not any(cycle["released"].values())
                               for cycle in cycles), game)
    packages = games["packages"]
    frames, measurements = [], []
    for entry in build["builds"]:
        game, platform = entry["project"], entry["platform"]
        name = game + "-" + platform
        metrics = performance["players"][name]
        package = packages[name]
        cases = package["cases"]
        require(metrics["sha256"] == package["sha256"] == entry["sha256"], name)
        require(entry["validation"]["ok"] and not package["failed"] and cases, name)
        require(sum(case["assertions"] for case in cases.values()) == package["assertions"], name)
        require(all(not any(case["released"].values()) for case in cases.values()), name)
        measurements.append({
            "game": TITLES[game], "platform": "Windows" if platform == "windows" else "Web",
            "assertions": package["assertions"], "cases": len(cases),
            "logic": metrics["logic"]["medianMs"], "render": metrics["render"]["medianMs"],
            "p95": metrics["render"]["medianP95Ms"], "bytes": metrics["render"]["medianBytes"],
            "zip": metrics["zipBytes"],
        })
    for game, title in TITLES.items():
        native, web = (packages[game + "-" + p]["captures"] for p in ("windows", "web"))
        require(native.keys() == web.keys(), title)
        for name in native:
            files = []
            for platform, images in (("windows", native), ("web", web)):
                frame = folder / "screenshots" / platform / (name + ".png")
                require(sha256(frame) == images[name]["sha256"], frame.name)
                files.append(frame)
            stats = pixels(*files, 3.0)
            require(stats["ok"] and round(stats["meanRGB"], 6) == games["imageParity"][name]["meanRGB"], name)
            require(native[name]["frame"] == web[name]["frame"], name)
            frames.append({
                "id": name, "game": game, "title": title, "label": LABELS.get(name.split("_", 1)[1], name),
                "frame": native[name]["frame"], "rgb": stats["meanRGB"], "max": stats["maxChannel"],
                "pixels": stats["changedPixels"], "dimensions": stats["dimensions"],
            })
    for trace in traces["results"].values():
        path = folder / "traces" / trace["script"]
        require(path.stat().st_size == trace["bytes"] and read_object(path)["recordedTicks"] == trace["ticks"],
                trace["script"])
    points = [case for table in games["stateParity"].values() for case in table.values()]
    repeat = None
    if (folder / "repeatability.json").is_file():
        repeated = report("repeatability")
        items = repeated["packages"]
        require(items.keys() == packages.keys(), "Repeatability package inventory")
        for name, item in items.items():
            require(item["sha256"] == packages[name]["sha256"] and item["identicalSimulation"] and item["ok"], name)
            require(len(item["framesByRun"]) == repeated["runsPerPlayer"] and
                    all(len(x) == repeated["capturesPerRun"] for x in item["framesByRun"]), name)
        repeat = {"runs": repeated["runsPerPlayer"] * len(items),
                  "captures": repeated["runsPerPlayer"] * repeated["capturesPerRun"] * len(items),
                  "max": max(x["maxima"]["maxChannel"] for x in items.values())}
    has_kit = (folder / "devkit.json").is_file()
    if has_kit:
        restored = report("devkit")["players"]
        require(restored.keys() == packages.keys() and all(x["phase"] == "won" for x in restored.values()),
                "Offline build did not complete all routes")
    return {
        "repeat": repeat, "devkit": has_kit,
        "version": build["version"], "revision": (build.get("revision") or "")[:8],
        "date": games["finishedUtc"][:10], "frames": frames, "players": measurements,
        "assertions": sum(row["assertions"] for row in measurements),
        "runs": sum(row["cases"] for row in measurements),
        "points": sum(item["checkpoints"] for item in points),
        "fields": sum(item["scalarValues"] for item in points),
        "cli": checks["cli"]["tests"], "art": sum(i["files"] for i in checks["art"].values()),
        "traces": len(traces["results"]), "samples": performance["runs"],
        "browsers": [{"name": {"chrome": "Chrome", "msedge": "Edge"}.get(name, name),
                      "version": client["tide"]["browser"]} for name, client in realtime["web"].items()],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reports", type=Path, default=ROOT / "reports/local/release")
    args = parser.parse_args()
    data = collect(args.reports)
    template = (ROOT / "tools/showcase/review.html").read_text(encoding="utf-8")
    encoded = json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False).replace("<", "\\u003c")
    path = args.reports / "index.html"
    path.write_text(template.replace("@EVIDENCE@", encoded), encoding="utf-8", newline="\n")
    print(path, len(data["frames"]), "verified frame pairs")


if __name__ == "__main__":
    main()
