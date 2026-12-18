"""Build an offline, shareable HTML review from measured release reports and original PNGs."""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from toolchain.inspection.compare import pixels
from toolchain.build.package import sha256
from toolchain.projects.project import read_object
from toolchain.workspace.locations import location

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
    def album(game, title, inventory, parity, directory):
        native, web = (inventory[game + "-" + p]["captures"] for p in ("windows", "web"))
        require(native.keys() == web.keys(), title)
        for name in native:
            files = []
            for platform, images in (("windows", native), ("web", web)):
                frame = folder / directory / platform / (name + ".png")
                require(sha256(frame) == images[name]["sha256"], frame.name)
                files.append(frame)
            stats = pixels(*files, 3.0)
            require(stats["ok"] and round(stats["meanRGB"], 6) == round(parity[name]["meanRGB"], 6), name)
            require(native[name]["frame"] == web[name]["frame"], name)
            if game == "lumenrelay":
                label = "第 " + name[-1] + " 关 · " + ("开局" if name.startswith("start") else "点亮")
            else:
                label = LABELS.get(name.split("_", 1)[1], name)
            frames.append({
                "id": name, "game": game, "title": title, "label": label, "directory": directory,
                "frame": native[name]["frame"], "rgb": stats["meanRGB"], "max": stats["maxChannel"],
                "pixels": stats["changedPixels"], "dimensions": stats["dimensions"],
            })
    for game, title in TITLES.items():
        album(game, title, packages, games["imageParity"], "screenshots")
    for trace in traces["results"].values():
        path = folder / "traces" / trace["script"]
        require(path.stat().st_size == trace["bytes"] and read_object(path)["recordedTicks"] == trace["ticks"],
                trace["script"])
    points = [case for table in games["stateParity"].values() for case in table.values()]
    if (folder / "compatibility.json").is_file():
        legacy = report("compatibility")
        require(legacy["sourceUnchanged"] and legacy["parity"]["ok"], "External game compatibility")
        points.append({"checkpoints": 1, "scalarValues": legacy["parity"]["compared"]})
        for platform in ("windows", "web"):
            name = "lumenrelay-" + platform
            package = legacy["packages"][name]
            metrics = performance["players"][name]
            require(metrics["sha256"] == package["sha256"], name)
            require(package["final"]["complete"] and not any(package["released"].values()), name)
            require(all(not any(c["released"].values()) for c in package["cases"].values()), name)
            measurements.append({
                "game": "星灯回路", "platform": "Windows" if platform == "windows" else "Web",
                "cases": len(package["cases"]) + 1,
                "assertions": package["visualAssertions"] + sum(c["assertions"] for c in package["cases"].values()),
                "logic": metrics["logic"]["medianMs"], "render": metrics["render"]["medianMs"],
                "p95": metrics["render"]["medianP95Ms"], "bytes": metrics["render"]["medianBytes"],
                "zip": metrics["zipBytes"],
            })
        album("lumenrelay", "星灯回路", legacy["packages"], legacy["frames"], "lumen")
    extra = {"DEVELOPMENT.md": "共创开发报告", "development.json": "开发体验包复测",
             "COCREATION.html": "游戏内反馈与修改对照", "iteration/ITERATION.md": "改动到生效",
             "alpha/alpha.json": "脚本与热重载", "beta/beta.json": "反馈复现",
             "legacy.json": "旧录制与测试宿主", "examples/packages.json": "两款共创示例通关",
             "beta/boundaries.json": "拾取与缩放", "experiments.json": "两个技术实验",
             "compatibility.json": "外部游戏升级", "input-edges.json": "输入边界", "soak.json": "启停与释放",
             "sustained.json": "20 分钟采样",
             "runtime/runtime.json": "休眠与场景切换", "regressions/results.json": "六项复现对照",
             "preservation.json": "原版保护清单", "FIXES.md": "修复说明", "PERFORMANCE.md": "性能说明",
             "ACCEPTANCE.md": "本版验收", "renderer/verification.json": "渲染专项",
             "upgrade-parity.json": "新旧包同输入对照", "upgrade-build.json": "原目录升级",
             "regressions/native.json": "原生消息与输出",
             "templates/summary.json": "模板与增量构建", "tutorial/summary.json": "教程复测"}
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
    finished = games["finishedUtc"]
    if has_kit:
        offline = report("devkit")
        restored = offline["players"]
        finished = offline["finishedUtc"]
        scripted = {f"{game}-{host}" for game in ("skyway", "tidal") for host in ("windows", "web")}
        require(restored.keys() == packages.keys() | scripted and all(
                item["phase"] == ("complete" if name.startswith("skyway-") else "won")
                for name, item in restored.items()),
                "Offline build did not complete all routes")
    return {
        "repeat": repeat, "devkit": has_kit, "links": {k: v for k, v in extra.items() if (folder / k).is_file()},
        "version": build["version"], "revision": (build.get("revision") or "")[:8],
        "date": datetime.fromisoformat(finished).astimezone(timezone(timedelta(hours=8))).date().isoformat(),
        "frames": frames, "players": measurements,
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
    parser.add_argument("--reports", type=Path, default=location("reports") / "local/release")
    args = parser.parse_args()
    data = collect(args.reports)
    template = (ROOT / "scripts/showcase/review.html").read_text(encoding="utf-8")
    encoded = json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False).replace("<", "\\u003c")
    path = args.reports / ("games.html" if (args.reports/"studio/captures.json").exists() else "index.html")
    path.write_text(template.replace("@EVIDENCE@", encoded), encoding="utf-8", newline="\n")
    print(path, len(data["frames"]), "verified frame pairs")


if __name__ == "__main__":
    main()
