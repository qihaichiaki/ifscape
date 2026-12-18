"""Check paired runs and write a compact review for the build milestone."""
from __future__ import annotations

import argparse
from pathlib import Path
from statistics import median
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.support.host import require
from tests.performance.iteration import PHASES
from toolchain.projects.project import read_object, write_json

LABELS = dict(clean="干净构建", unchanged="无改动", game="玩法 C++", public="公共头文件", json="JSON", asset="单个素材")

# The archived and report-free v0.1.1 tags have identical benchmark inputs.
V011_REFS = {
    "a28b216fccf1a013ae73107c18272c2130f095eb",
    "7289952f5c89c7d7c3789650ad7aecfd98cf439c",
}


def read(folder):
    runs = {}
    source = None
    for name in ("small", "scale"):
        data = read_object(folder / f"{name}.json")
        require(data.get("mode", "isolated") == "isolated", "Do not mix shared and isolated builds")
        if source is None:
            source = data["engine"]
        require(source == data["engine"], "Small and scale runs were made from different source trees")
        require(data["ok"] and data["runs"] >= 3, f"Incomplete trials for {name}")
        for ident, item in data["results"].items():
            require(ident not in runs and len(item["samples"]) == data["runs"], ident)
            runs[ident] = data, item["samples"]
    return runs


def validate(group, phase, before, after):
    require(len(before) == len(after), "Different sample counts")
    for old, new in zip(before, after):
        require(("playerVersion" not in old or old["playerVersion"] == "0.1.1") and new["playerVersion"] == "0.1.2",
                "Incorrect player versions")
        require(all(old[key] == new[key] for key in ("inputSha256", "sources", "assetFiles", "projectBytes")),
                f"Different generated inputs {group}")
        a = old["cases"][phase]
        b = new["cases"][phase]
        require(a["rgbSha256"] == b["rgbSha256"] and a["observed"] == b["observed"], f"Frame mismatch {group} {phase}")
        require(a["browser"] == b["browser"], "Different browser builds")
        work = b["buildDetails"]["resources"]
        linked = phase in ("clean", "game", "public")
        require(b["playerLinked"] == linked, f"Incorrect link decision {group} {phase}")
        require((b["objects"] > 0) == linked and (phase != "game" or b["objects"] == 1), (group, phase))
        require(work["fontBaked"] == (phase == "clean"), "Unexpected font work")
        require(work["dataPacked"] == (group.startswith("web-") and phase in ("clean", "json", "asset")),
                f"Unexpected data packing {group} {phase}")
        if phase != "clean":
            require(work["copied"] == int(phase in ("json", "asset")), f"Unexpected copies {phase}")


def summarise(samples, phase):
    items = [s["cases"][phase] for s in samples]
    fields = ("buildMs", "untilRenderedMs", "peakCommitBytes", "objects")
    result = {k: median(i[k] for i in items) for k in fields}
    result.update(maxCommitBytes=max(i["peakCommitBytes"] for i in items), linked=items[0]["playerLinked"])
    return result


def table(row):
    return "| " + " | ".join(str(s) for s in row) + " |"


def seconds(sample):
    return f"{sample/1000:.3f}"


def comparison(before, after, daily=None):
    expected = {p+"-"+str(n) for p in ("windows", "web") for n in (1, 10, 100, 1000)}
    require(before.keys() == after.keys() == expected, "Need all eight groups")
    lines = ["# 构建和更新实测", "", "每一行先运行旧版，再用相同输入测新版。"
             "时间单位为秒。每组至少三轮，表中为中位数。峰值列为整棵构建进程树提交内存峰值的中位数，单位 MiB。"
             "渲染列从编辑完成起计，包含构建、新玩家启动、10 步相同输入、同步绘制、保存 PNG 与退出。"
             "热重载另测，不计入构建。", ""]
    groups = {}
    for ident in sorted(expected, key=lambda i: (int(i.split("-")[1]), i)):
        a, old = before[ident]
        b, new = after[ident]
        require(a["engine"]["ref"] in V011_REFS and
                a["engine"]["treeSha256"] != b["engine"]["treeSha256"], "Expected the v0.1.1 baseline")
        require(a["jobs"] == b["jobs"] and a["machine"] == b["machine"], "Different measurement environment")
        if not groups:
            machine = a["machine"]
            lines += [f"旧版取自 `{a['engine']['ref']}`。新版取自 `{b['engine']['ref']}`。"
                      "各轮实际参与构建的输入树散列见下方原始测量。", ""]
            lines += [f"环境为 {machine['os']}，{machine['cpu']}，{machine['installedBytes']/2**30:.0f} GiB，"
                      f"Python {machine['python']}，{machine['cl']}，{machine['cmake']}，Ninja {machine['ninja']}，"
                      f"{machine['emcc']}。{a['jobs']} 个编译任务。每轮使用独立源码和构建目录，"
                      "保留已安装的 SDK 及系统文件缓存。", "",
                      "小项目直接修改玩法入口。分档项目新增独立函数文件与每个 1 KiB 的二进制素材，"
                      "单点修改落在入口实际调用的一个小函数。公共头文件由引擎和玩法入口引用。"
                      "每轮依次改变 C++ 返回值、公共常量、实际移动速度和背景纹理。"
                      "所有前后配对均核对输入散列、运行时探针值和完整 RGB 散列。", ""]
        sample = new[0]
        label = "Windows" if ident.startswith("windows") else "Web"
        lines += [f"## {label} · {sample['sources']:,} 个源文件，{sample['assetFiles']:,} 个素材",
                  "", table(["变更", "旧构建", "新构建", "旧渲染", "新渲染", "旧峰值", "新峰值", "新对象数", "新链接"]),
                  "|---|---:|---:|---:|---:|---:|---:|---:|---|"]
        groups[ident] = {}
        for phase in PHASES:
            validate(ident, phase, old, new)
            left, right = summarise(old, phase), summarise(new, phase)
            groups[ident][phase] = {"before": left, "after": right, "speedup": left["buildMs"]/right["buildMs"]}
            lines.append(table([LABELS[phase],
                                *[seconds(item[key]) for key in ("buildMs", "untilRenderedMs") for item in (left, right)],
                                *[f"{item['peakCommitBytes']/2**20:.1f}" for item in (left, right)],
                                right["objects"], "是" if right["linked"] else "否"]))
        lines.append("")
    result = {"ok": True, "before": a["engine"], "after": b["engine"], "groups": groups}
    if daily:
        require(daily.get("ok") and daily["mode"] == "daily" and daily["engine"] == b["engine"] and
                daily["machine"] == b["machine"] and daily["jobs"] == b["jobs"], "Different daily build conditions")
        result["daily"] = {}
        lines += ["## 默认目录 · 共享引擎", "", "同一套小项目另在默认路径复测。"
                  "每轮从空的共享库开始，暖构建同时检查引擎和游戏依赖。"
                  "表内为构建秒数，包含启动和资源处理。见 [完整采样](daily.json)。", "",
                  table(["变更", "Windows", "Web"]), "|---|---:|---:|"]
        for phase in PHASES:
            values = []
            for group in ("windows-1", "web-1"):
                samples = daily["results"][group]["samples"]
                validate(group, phase, before[group][1], samples)
                for sample in samples:
                    stage = sample["cases"][phase]["buildDetails"]["engine"]
                    require((stage["compiled"] > 0) == (phase in ("clean", "public")), (group, phase, stage))
                summary = summarise(samples, phase)
                result["daily"].setdefault(group, {})[phase] = summary
                values.append(seconds(summary["buildMs"]))
            lines.append(table([LABELS[phase], *values]))
        lines.append("")
    lines += ["## 原始测量", "", "查看 [旧版小项目](before/small.json)、[旧版分档](before/scale.json)、"
              "[新版小项目](after/small.json)、[新版分档](after/scale.json) 和 [汇总](comparison.json)。"
              "每次构建的编译和链接由 Ninja 日志输出条目变化统计。温度、文件系统缓存和后台负载可能改变实测时间。"
              "各项速度仅作本机开发参考。"]
    return result, "\n".join(lines)+"\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="Contains before/ and after/ with small.json and scale.json")
    out = parser.parse_args().directory
    daily = out / "daily.json"
    result, text = comparison(read(out / "before"), read(out / "after"),
                              read_object(daily) if daily.is_file() else None)
    write_json(out / "comparison.json", result)
    (out / "ITERATION.md").write_text(text, encoding="utf-8", newline="\n")
    print("All paired build actions, generated inputs, observed state and rendered RGB hashes match.")


if __name__ == "__main__":
    main()
