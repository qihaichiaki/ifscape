"""Generate the Studio landing page and a portable, human-readable test report."""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from toolchain.projects.project import ROOT, VERSION, read_object
from scripts.evidence import PLATFORMS, require
from scripts.studio_evidence import check_handoff

TITLES = {"ash": "灰烬长桥", "skyway": "云笺驿站", "tidal": "潮汐花园",
          "tide": "汐光游记", "vale": "风铃谷", "lumenrelay": "星灯回路"}
GAMES = ("ash", "skyway")
METRICS = {
    "browserBootMs": "浏览器进程启动", "firstSceneMs": "新服务到首帧", "selectMs": "选择到属性更新",
    "editMs": "修改到提交预览", "feedbackOpenMs": "读取并核验意见", "firstSeekMs": "首次定位",
    "backwardsMs": "向前回看", "single.loopBackMs": "单路循环回起点", "double.loopBackMs": "双路循环回起点",
    "mountMs": "提案载入与核验", "single.frameMs": "单路步进提交", "double.frameMs": "双路步进提交",
    "single.workMs": "单路一轮提交合计", "double.workMs": "双路一轮提交合计", "closeMs": "关闭服务"}
LAYOUTS = {"workspace": "主工作区", "1080p": "1080p", "1440p": "2K", "4k": "4K", "scaled-125": "125%",
           "scaled-150": "150%", "scaled-200": "200%", "narrow": "窄窗口", "compact": "紧凑窗口", "detached": "独立窗口",
           "locations": "目录关系"}
STAGES = {"human": "手工修改", "intent": "指定区间", "paired": "同步播放", "detail": "局部细看",
          "events": "共同事件", "aligned": "事件对齐", "takeover": "接管试玩", "timing": "现场计时"}
LABELS = {"ash": ["变化前", "原版睁眼", "重点", "提案睁眼", "区间末尾"],
          "skyway": ["变化前", "顺风分歧", "原版投递", "提案投递", "区间末尾"]}


def metric(game, key):
    row = game["summary"]
    for field in key.split("."):
        row = row[field]
    return [row[k] for k in ("count", "median", "slow")]


def measure(root):
    def load(path):
        return read_object(root / (path + ".json"))

    builds, retail, baseline, notes, seeks = map(load, ("build", "retail", "studio/parity",
                                                        "studio/motion/performance", "studio/seek"))
    when = datetime.fromisoformat(load("devkit")["finishedUtc"]).astimezone(timezone(timedelta(hours=8)))
    device = notes["device"]
    data = {"version": VERSION, "revision": builds["revision"], "date": when.date().isoformat(),
            "device": device, "runs": notes["runs"], "cycles": notes["cycles"], "metrics": METRICS,
            "games": {}, "layouts": LAYOUTS, "stages": STAGES, "players": [],
            "baseline": {k: baseline[k] for k in ("pairs", "assertions", "values", "checkpoints", "changed")}}
    screens = load("studio/shell/shell")["desktop"]
    upgrade = load("studio/v030/upgrade")
    data["upgrade"] = {**upgrade["counts"], "binaryChanges": sorted(
        key for key, item in upgrade["previousPackages"].items() if not item["samePrograms"])}
    timing = retail["packages"]["vale-windows"]["timing"]
    data["vale"] = {key: [sum(row["phase"] == "won" for row in timing[key]["cases"][:19]),
                          sum(row["phase"] == "won" for row in timing[key]["cases"][19:])]
                    for key in ("fixed", "live")}
    if screens["tested"]:
        def describe(key):
            view = screens[key]
            return f"{view['size'][0]} × {view['size'][1]}（{view['ratio']*100:g}%）"
        data["layouts"] = {**LAYOUTS, "second-inspector": "副屏检查器", "second-tree": "副屏右键菜单"}
        data["displays"] = (f"Windows 主屏 {describe('primary')}，副屏 {describe('inspector')}。"
                            "在副屏编辑，主屏撤销并找回检查器。主窗口移到副屏后，层级树和右键菜单在同一屏展开。")
    else:
        data["displays"] = "本批没有在两块显示器间移动窗口。"
    for game in GAMES:
        folder = root/"studio/motion"/game
        check_handoff(root/"studio", game, notes, seeks)
        author, worker, review = [read_object(folder/(name+".json")) for name in ("author", "handoff", "review")]
        player = notes["games"][game]
        trial = player["trials"][0]
        sample = read_object(folder/"compare-web.json")
        data["games"][game] = {
            "name": TITLES[game], "event": sample["event"], "range": sample["window"]["ranges"][0],
            "endEqual": sample["window"]["sameAtEnd"], "limit": sample["recordedTicks"], "request": worker["note"],
            "ticks": worker["range"], "bytes": player["bytes"], "browser": trial["browser"], "renderer": trial["renderer"],
            "images": [{"tick": int(t), "title": label, "mean": round(pair["meanRGB"], 6),
                        "changed": pair["changedPixels"], "max": pair["maxChannel"]}
                       for (t, pair), label in zip(review["examples"].items(), LABELS[game])],
            "measurements": {key: metric(player, key) for key in METRICS},
            "freshBuildSeconds": round(author["coldBuildAndServerMs"]/1000, 2),
            "readSeconds": round(worker["readAndReproduceMs"]/1000, 2),
            "proposalSeconds": worker["proposalSeconds"],
            "compareSeconds": {k: round(v/1000, 2) for k, v in worker["compareMs"].items()},
            "extra": player["summary"]["extraWorkMsPerCycle"],
            "seekError": max(v["mean"] for item in seeks["games"][game].values() for v in item["images"])}
        for image in STAGES:
            require((folder/(image+".png")).is_file(), "Missing " + image)
    for game in ("skyway", "tidal", "tide", "vale", "lumenrelay"):
        for platform in PLATFORMS:
            stem = game + "-" + platform
            row = retail["packages"][stem]
            data["players"].append({"id": stem, "name": TITLES[game], "platform": platform, "bytes": row["zipBytes"],
                                    "delta": row["deltaBytes"], "saved": bool(row["saved"]),
                                    "mean": row["reference"]["meanRGB"]["victory"], "sha": row["sha256"]})
    return data


def markdown(d):
    device, n, loops = d["device"], d["runs"], d["cycles"]
    games, ref, upgrade = d["games"], d["baseline"], d["upgrade"]
    hardware = "、".join(row["Name"] for row in device["graphics"])
    rows = []
    for name, label in METRICS.items():
        fields = []
        for game in GAMES:
            count, mid, slow = games[game]["measurements"][name]
            fields.append(f"{mid:.2f} / {slow:.2f}（{count}）")
        rows.append(f"| {label} | {' | '.join(fields)} |")
    stats = "\n".join(rows)
    times = []
    for game, record in games.items():
        win, web = (record["compareSeconds"][k] for k in PLATFORMS)
        times.append(f"| {record['name']} | {record['freshBuildSeconds']} | {record['readSeconds']} | "
                     f"{record['proposalSeconds']} | {win} | {web} |")
    handoff = "\n".join(times)
    files = "\n".join(f"| [{row['id']}](retail/{row['id']}/victory.png) | {row['bytes']:,} | {row['delta']:+,} "
                      f"| {'已重开' if row['saved'] else '无持久成绩'} | [测量](retail/{row['id']}/play.json) |"
                      for row in d["players"])
    size = "，".join(f"{x['name']} {x['bytes']['original'] / 1048576:.2f} MiB" for x in games.values())
    return f"""# 若境 Studio v{VERSION} · 开发自测

{d['date']} · 受测提交 {d['revision']}

[交互对照](index.html) · [运行时与共创](DEVELOPMENT.md) · [脚本游戏](COCREATION.html) · [经典游戏](games.html)

本页记录开发者自测。意见和决定都是隔离测试数据。规划师的独立验收和用户的实际试玩判断仍需分别进行。

## 复测路径

1. 解压 Source，按源码里的 docs/development/devkit.md 安装同批依赖。使用桌面 Chromium 和 WebGL 2。完整源码可双击 `scripts/Studio.cmd`。纯 CLI 安装可将配套 Studio ZIP 原样解压到引擎根目录，双击根目录的 `Studio.cmd`。两种安装都可运行 `python ifscape.py studio open skyway`。
2. 在工程副本中调一个数值，在播放前保存。从「游戏」视口试玩，按 F8 暂停，回看时设起点、重点和终点，标出对象并留言。启用协作后，CLI 能按会话和副本读回修改。定位使用累计模拟步，边界包含当步已发生的输入。
3. 本轮用自动化模拟人手调参和标注。独立进程只收到工程、内容版本和反馈编号。复现、修改和验证由两个已知样例的确定性脚本完成。它们验证交接可行性，没有测试任意自然语言的自动理解能力。需要人提供想改的动作、幅度和需要保留的行为，无需补帧号、截图、镜头或完整按键历史。
4. 提案准备好后，指定可信的另一份工程一次，或使用 `studio open 原件目录 --feedback 编号 --proposal 提案目录` 直达对照。无需重新走到现场。用时间轴逐步和循环，再切换两边的声音。接管后按 F8 返回原意见。决定独立保存，不会自动合并源文件。
5. 复跑整批见源码里的 docs/development/release.md 和 tests/e2e/release_batch.py。真实工程和历史版本由本机保管。报告不包含用户反馈库、提案文件、决定文件、个人设置或可写会话。

### 工作台操作

在《灰烬长桥》副本中按 V 飞行，左键拖动转向，Esc 保留视角并退出。失焦、切换面板和 F8 要松开按键，游戏录制不应出现飞行指令。[飞行画面](studio/navigation/flight.png) · [输入记录](studio/navigation/navigation.json)

在设置里试一次冲突按键，再改用 B 飞行、I 前进和中键转向，重开后核对。传统操作需要主动开启，恢复默认后用 V 复测。[初始键位](studio/shortcuts/settings.png) · [自定义](studio/shortcuts/custom.png) · [重开](studio/shortcuts/reopened.png) · [结果](studio/shortcuts/bindings.json)

《云笺驿站》用两场协作会话和两份模拟库检查换根、单设、重启和恢复。已打开的会话沿用启动时的位置。[待重启提示](studio/locations/pending-hidden.png) · [切换记录](studio/locations/locations.json)

### 两个例子

- [灰烬长桥](studio/motion/ash/detail.png)保留手工调整后的敲钟距离。第 1191 步回看 441 步，变化只发生在 438–445 步。眼缝停顿增加 5 步，约 83 毫秒。两侧在第 475 步回到相同末态。核过脚本变更、镜头、音效、眨眼、离开和再次靠近。[Windows](studio/motion/ash/compare-windows.json) · [Web](studio/motion/ash/compare-web.json) · [动态复验](studio/motion/ash/review.json)
- [云笺驿站](studio/motion/skyway/paired.png)在重开后按累计步回看，保留移动过的第二个风环，只缩短首个风环的第一次加速。第一封信从 102 步延到 110 步，金戳变为普通戳，提示音随之改变。另核第二次穿环和其他环的加速。[Windows](studio/motion/skyway/compare-windows.json) · [Web](studio/motion/skyway/compare-web.json) · [动态复验](studio/motion/skyway/review.json)

### 单次完整交接用时（秒）

| 样例 | 空构建目录到服务就绪 | CLI 查阅及复现 | 改动并生成提案 | Windows 比较 | Web 比较 |
|---|---:|---:|---:|---:|---:|
{handoff}

包含按需构建和断言，不含人工思考或输入等待。两种修改使用各自的独立副本。[龙醒记录](studio/motion/ash/handoff.json) · [首环记录](studio/motion/skyway/handoff.json)

## 工作台性能

Windows {device['windows']}，{device['cpu']}，{round(device['ramBytes']/1073741824)} GiB，{hardware}。Chromium {games['ash']['browser']}，渲染器 {games['ash']['renderer']}，1920 × 1080，100%。原版 Web 数据包分别为{size}。

每款新开 {n} 次浏览器与服务，每次单路和双路各计 {loops} 个完整循环，先运行到首次回环。表中为中位数 / 最慢样本（样本数），单位毫秒。同一设备的墙钟计时，未清空系统文件缓存。「新服务到首帧」在现成的 Web 构建上测量，单列浏览器启动。步进计时到画面提交，可能一次推进多步，不等同于显示器刷新或 GPU 执行时间。循环中的步进合计不含等待刷新和重建起点的时间。

| 操作 | 灰烬长桥 | 云笺驿站 |
|---|---:|---:|
{stats}

两路玩家的资源释放计数均回到零，会话登记消失，进程已退出。计数覆盖引擎持有的对象，浏览器和驱动自身的缓存不在统计内。倒退仍从开局重建。重复渲染少数边缘像素会有色差，比较保留实测误差。[逐次测量](studio/motion/performance.json) · [媒体复用核对](studio/seek.json) · [工作区](studio/shell/shell.json)

## 正式游戏和测试边界

独立 ZIP 只包含游戏、正常输入与存档、依赖和说明。测试宿主与相应发布包比对内容身份，各自记录程序散列。原生用发给目标窗口的键鼠事件，Web 用浏览器键鼠操作。比较真实结算帧与匹配测试宿主，实时动画、计时和成绩显示可能不同。三款持久化游戏另查重开后的存档。体积变化相对 v0.2.0 同名单包，以字节计。

《汐光游记》的固定步回归继续用原有回放。正式包实时路线会提早冲过第二关水母，再下潜拾珠。[Windows 记录](retail/tide-windows/play.json)还包含匹配测试宿主的 96 组时序扰动检查，每组都收齐九颗珠并通关。两端正式包独立记录每次输入的实际发送时间。

《风铃谷》正式包在可交互距离内停下，避开塔柱。每次按 E 后核对已亮的铃或合奏面板，结算另查画面、存档和重开。Windows 测试宿主把首次 W 的松开时刻前后移动最多 9 步，原输入段与实时路线分别通过 {d['vale']['fixed'][0]}/19 和 {d['vale']['live'][0]}/19。另四组多键扰动分别通过 {d['vale']['fixed'][1]}/4 和 {d['vale']['live'][1]}/4。

[Windows 输入与时序](retail/vale-windows/play.json) · [Web 潮铃](retail/vale-web/tide.png) · [枫铃](retail/vale-web/maple.png) · [雪铃](retail/vale-web/snow.png) · [云门](retail/vale-web/gate.png) · [测试宿主云门参考](retail/vale-web/reference-gate.png)

| 正式游戏 | 本版 ZIP | 增减 | 存档 | 原始记录 |
|---|---:|---:|---|---|
{files}

[残留文件测试](package-edges.json) · [旧反馈](studio/v020/beta.json) · [路径与隔离](studio/paths.json) · [离线恢复](devkit.json) · [启动入口](studio/launch.json)

七个项目副本双端共有 {ref['pairs']} 对同输入回放、{ref['assertions']:,} 条断言、{ref['checkpoints']} 个检查点。比较 {ref['values']:,} 个模拟值，变化 {ref['changed']}。另用 v0.1.1 和 v0.2.0 原始录制对照。比较剔除项见原始摘要。[逐路线](studio/parity.json) · [v0.1.1](legacy.json) · [v0.2.0](legacy-020.json)

### 从 v0.3.0 升级

《汐光游记》在 Windows 与 Web 原正式包用普通按键通关。本版正式包读回成绩，切换静音后保留原成绩。《云笺驿站》用两个版本的共创包各保存一份模拟反馈，按编号读取，分别用匹配版本在双端重放。首次启动新版工作台沿用旧布局，未设个人键位时按 V 飞行。

四条 v0.3.0 原始录制分别交给原版 Source 复建的测试宿主和本版测试宿主。共 {upgrade['replays']} 次回放，比较 {upgrade['compared']:,} 个模拟值，变化 {upgrade['changed']}。复建后程序字节与历史记录不同的宿主为{'、'.join(upgrade['binaryChanges']) or '零个'}。内容身份、两组程序散列和对照方法见[升级记录](studio/v030/upgrade.json)。

## 已知限制

- 工作台是单机桌面浏览器工具，只打开可信项目。后台 Chromium 中已运行八组尺寸与缩放以及独立窗口回收。{d['displays']} 实体鼠标拖动、显示器热插拔、系统目录对话框和其他浏览器组合仍需人工确认。
- 长片段向前回看有重算开销。逐步差异分析限 600 步，超过后缩小区间。深度无法确定时保留屏幕标注。脚本驱动和动态生成的值不保证能直接写回。
- 用户数据按配置保留，不自动从 v0.2.0 搬迁。正式玩家不含录制、回放控制、Studio 或 F8 反馈。共创体验版适合采集，自动化测试宿主不随正式包发布。
"""


def pages(root):
    info = measure(root)
    payload = json.dumps(info, ensure_ascii=False, separators=(",", ":"), allow_nan=False).replace("<", "\\u003c")
    html = (ROOT/"scripts/showcase/studio.html").read_text(encoding="utf8")
    return {"index.html": html.replace("@STUDIO@", payload), "STUDIO.md": markdown(info)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reports", type=Path, required=True)
    args = parser.parse_args()
    for name, body in pages(args.reports).items():
        (args.reports/name).write_text(body, encoding="utf8", newline="\n")
        print(name, len(body.encode("utf8")), "bytes")
