"""Build the co-creation report only from a completed local test batch."""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
from pathlib import Path
from statistics import median
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from toolchain.build.package import sha256
from toolchain.projects.project import ROOT, VERSION, read_object, write_json
from scripts.evidence import PLATFORMS, require

EXAMPLES = {"skyway": ("pilot", "delivered", 1, 0, 62), "tidal": ("lotus1", "board", 22, 6, 24)}
LABELS = {"windows": "Windows", "web": "Web"}
GAMES = {"skyway": "云笺驿站", "tidal": "潮汐花园", "tide": "汐光游记", "vale": "风铃谷",
         "lumenrelay": "星灯回路"}


def collect(root):
    """Cross-reference distinct runs. The capture-time hash must precede export."""
    inputs, images, packages = {}, {}, {}

    def load(file, *, version=VERSION):
        report = read_object(root / file)
        require(report.get("ok", True) and (not version or report.get("version") == version),
                f"Wrong version or failed test: {file}")
        inputs[file] = sha256(root / file)
        return report

    def picture(name, digest):
        require(name.endswith(".png") and images.setdefault(name, digest) == digest,
                f"Conflicting capture records: {name}")

    build = load("build.json")
    revision = build["revision"]
    require(load("compatibility.json")["revision"] == revision, "Mismatched external test batch")
    legacy = load("legacy.json")
    examples = load("examples/build.json")
    require(examples["revision"] == revision and all(p["emptyBuildDirectory"] for p in examples["packages"].values()),
            "Use fresh, same-revision example builds")
    runs = load("examples/packages.json")
    scripts = load("alpha/alpha.json")
    reloads = load("alpha/examples/examples.json")
    data = load("data/data-reload.json")
    cache = load("build-checks/build-cache.json", version=None)
    identity = load("build-checks/build-identity.json")
    live = load("live-cycles.json")
    require(set(live["mailbox"]) == {"tide", "vale"} and all(
        c["shortLockFrame"] == 1 and c["longLockRejected"] and c["nextFrame"] == 2
        and not any(c["released"].values()) for c in live["mailbox"].values()), "Live request retry failed")
    beta = load("beta/beta.json")
    boundaries = load("beta/boundaries.json")
    experiments = load("experiments.json")
    checks = [c for results in experiments["platforms"].values() for probe in results.values()
              for c in probe["frameComparisons"]]
    require(len(checks) == experiments["comparedFrames"] == 2*(6*experiments["runs"]+2)
            and experiments["exactFrames"] == sum(c["exactRGBA"] for c in checks)
            and all(c["sameAlpha"] and c["meanRGB"] <= .0001 and c["maxChannel"] <= 1
                    and c["exactRGBA"] == (c["changedPixels"] == 0) for c in checks),
            "Unexpected experiment frame deltas")
    offline = load("devkit.json")
    require(beta["simulatedOnly"] and beta["games"].keys() == EXAMPLES.keys() and scripts["parity"]["ok"],
            "Incomplete developer examples")
    require(runs["replays"] == 28 and runs["assertions"] > 0 and len(runs["comparisons"]) == 6,
            "Expected all eight ordinary and development packages")
    require(len(offline["players"]) == 8, "Rebuild all four examples on both hosts from Source")
    native = identity["platforms"]["windows"]
    require(native["refused"]["interrupted"] == "incomplete_build" and native["builds"]["resume"]["compiled"]
            and not native["builds"]["afterResume"]["compiled"]
            and native["interrupt"]["restoredObject"] != native["interrupt"]["partialObject"],
            "Verify interrupted compilation before release")
    for host in PLATFORMS:
        require(len(cache["platforms"][host]["changes"]) == 5 and identity["platforms"][host]["ok"],
                f"Missing cache validation: {host}")
        for game in ("tide", "vale"):
            key = game + "-" + host
            case = data["players"][key]
            require(case["cycles"] >= 20 and not any(case["released"].values()), f"Data reload failure: {key}")
            for name in ("before.png", "reloadData.png", "reload.png", "texture.png"):
                picture(f"data/{key}/{name}", case["png"][name])
        alpha = scripts["platforms"][host]
        require(alpha["frames"]["lastEqual"] == 47 and alpha["frames"]["firstDifferent"] == 48
                and alpha["stress"]["cycles"] >= 50 and "1000" in alpha["dependencies"]
                and all(alpha["failures"][k] for k in ("syntax", "initialization", "update"))
                and not any(alpha["script"]["released"].values()), f"Incomplete scripting tests: {host}")
        for name in ("before.png", "after.png", "approach.png"):
            picture(f"alpha/{host}/{name}", alpha["png"][name])
        probes = experiments["platforms"][host]
        require(not probes["rewind"]["arbitraryLosslessRestoreDemonstrated"]
                and not probes["switch"]["inPlaceSwitchDemonstrated"]
                and not probes["rewind"]["stateOnly"]["sameSimulation"], f"Review experiment outcome on {host}")
        for probe in probes.values():
            require(probe["ok"], f"Failed experiment: {host}")
            for artifact in probe["artifacts"]:
                name, digest = artifact["file"], artifact["sha256"]
                require(name.startswith(f"experiments/{host}/") and ".." not in name and "\\" not in name
                        and ":" not in name and sha256(root / name) == digest, f"Changed experiment artifact: {name}")
                if name.endswith(".png"):
                    picture(name, digest)
        for game, (entity, field, old, new, tick) in EXAMPLES.items():
            ordinary, dev = f"{game}-{host}", f"{game}-dev-{host}"
            for key in (ordinary, dev):
                item = runs["packages"][key]
                require(item["sha256"] == examples["packages"][key]["sha256"], f"Wrong example build: {key}")
                require(item["dev"] == (key == dev) and item["cases"]["win"]["phase"] == (
                    "complete" if game == "skyway" else "won") and all(
                        c["assertions"] and not any(c["released"].values()) for c in item["cases"].values()),
                    f"Failed package replay: {key}")
                packages[key] = {"sha256": item["sha256"]}
                shot = item["victory"]
                require(shot["file"] == f"{key}/victory.png", key)
                picture("examples/" + shot["file"], shot["sha256"])
            source = offline["handoff"][dev]
            boundary = boundaries["players"][dev]
            sample = beta["games"][game]["platforms"][host]
            require(legacy["packages"][ordinary]["sha256"] == packages[ordinary]["sha256"]
                    and source["sha256"] == packages[dev]["sha256"] == boundary["archive"]["sha256"]
                    == sample["archive"]["sha256"], f"Different ZIPs used for {game} on {host}")
            require(source["target"] in PLATFORMS and source["target"] != host and source["frame"] == tick
                    and source["comparison"]["ok"] and boundary["originalVerified"]
                    and boundary["invalidSelectionRejected"] and boundary["corners"], f"Failed handoff: {dev}")
            imported = boundary["reviewImport"]
            require(imported["missingFrameRejected"] and imported["brokenPngRejected"]
                    and (host != "web" or imported["retainedDraft"]), f"Broken proposal damaged play: {dev}")
            require((sample["selected"], sample["field"], sample["old"], sample["new"]) == (entity, field, old, new)
                    and sample["frames"] == [tick, tick] and sample["ticks"][0] == tick < sample["ticks"][1]
                    and sample["savedNote"] and len(sample["marks"]) == 2 and not any(sample["released"].values())
                    and sample["simulatedDecision"] == ("accepted" if host == "windows" else "changes")
                    and sample["revisionCheck"]["ok"] and sample["beforeVsAfterRgb"] > .001
                    and all(sample[k] for k in ("versionMismatchRejected", "staleBuildRejected",
                                               "missingContentRejected", "acceptBeforeReviewRejected",
                                               "failedReviewRetained", "highlightAndGpuChecked")), dev)
            replays = sample["originalReplays"]
            require(len(replays) == 3 and {x["platform"] for x in replays} == set(PLATFORMS)
                    and all(x["comparison"]["ok"] for x in replays), f"Bad original replay: {dev}")
            if game == "skyway":
                require(sample["sandboxWriteChecked"] and sample["faultCaptureChecked"]
                        and sample["wrongMiddleTickRejected"], f"Missing edge case: {dev}")
            for name in ["before.png", "after.png"] + (["editor.png", "review.png"] if host == "web" else []):
                picture(f"beta/{game}/{host}/{name}", sample["png"][name])
            trial = reloads["games"][game][host]
            require(trial["ok"] and reloads["games"][game]["parity"] and not any(trial["released"].values()),
                    f"Missing example script reload: {ordinary}")
            for name in ("opening.png", "before.png", "after.png"):
                picture(f"alpha/examples/{game}/{host}/{name}", trial["png"][name])
    require(packages.keys() == runs["packages"].keys() == examples["packages"].keys()
            and len(offline["handoff"]) == len(boundaries["players"]) == 4,
            "Unexpected development package inventory")
    for name, digest in images.items():
        require(sha256(root / name) == digest, f"Changed original image: {name}")
    comparison = load("iteration/comparison.json", version=None)
    current = load("iteration/current.json", version=None)
    baseline = load("iteration/before/small.json", version=None)
    require(current["mode"] == "daily" and current["runs"] >= 3 and current["engine"]["ref"] == revision,
            "Measure the same release build with tests/performance/iteration.py --daily --ref")
    for host in PLATFORMS:
        key = host + "-1"
        sample = baseline["results"][key]["samples"][0]
        for trial in current["results"][key]["samples"]:
            require(trial["inputSha256"] == sample["inputSha256"] and trial["playerVersion"] == VERSION
                    and all(case["rgbSha256"] == sample["cases"][phase]["rgbSha256"]
                            and case["observed"] == sample["cases"][phase]["observed"]
                            for phase, case in trial["cases"].items()), f"Iteration input or image drift: {host}")
    require(comparison["ok"] and comparison["before"]["ref"] == baseline["engine"]["ref"], "Wrong comparison")
    return {"ok": True, "version": VERSION, "revision": revision, "packages": packages, "images": images,
            "inputs": inputs, "simulatedOnly": True,
            "scope": "Developer tests. Human decisions are simulated. Independent review and user play remain open."}


def html(root, date, revision):
    import json
    template = (ROOT / "scripts/showcase/cocreation.html").read_text(encoding="utf-8")
    alpha = read_object(root / "alpha/alpha.json")
    beta = read_object(root / "beta/beta.json")
    runs = read_object(root / "examples/packages.json")
    games = {}
    for name in EXAMPLES:
        item = beta["games"][name]["platforms"]["web"]
        sky = name == "skyway"
        games[name] = {
            "label": ("2D · 纯 Lua" if sky else "3D · C++ 与 Lua") + f"　/　第 {item['frames'][0]} 步",
            "quote": "“" + item["savedNote"].replace("\n", "") + "”",
            "proposal": item["proposal"],
            "field": "已投递信件" if sky else "盛开的莲花",
            "value": (f"{item['old']} 封 → {item['new']} 封" if sky else
                      f"{item['old'].bit_count()} 朵 → {item['new'].bit_count()} 朵"),
            "outcome": ("第 55 步起位置不同。第一封信在第 70 步送到，比原来晚 8 步，金戳变成普通戳。" if sky else
                        "差异在第 1 步出现。原本会打开的 5 号花保持闭合，2 号和 3 号仍然开放。"),
        }
    fields = {"VERSION": VERSION, "COMMIT": revision[:10], "DATE": date, "REPLAYS": runs["replays"],
              "ASSERTIONS": runs["assertions"], "LATENCY": " / ".join(
                  f"{alpha['platforms'][p]['elapsed']['median']['editToPngMs']:.0f}" for p in PLATFORMS),
              "GAMES": json.dumps(games, ensure_ascii=False).replace("<", "\\u003c")}
    for key, value in fields.items():
        template = template.replace(f"@{key}@", str(value))
    return template


def timing(root):
    base = read_object(root / "iteration/comparison.json")
    current = read_object(root / "iteration/current.json")
    lines = ["| 平台 | 改动 | 0.1.1 | 0.1.2 | 0.1.2 共享 | 0.3.0 共享 | 到验证帧 | 峰值 MiB | 重编对象 |",
             "|---|---|---:|---:|---:|---:|---:|---:|---:|"]
    checks = []
    actions = {"clean": "干净构建", "unchanged": "无改动", "game": "玩法 C++", "public": "公共头",
               "json": "JSON", "asset": "单素材"}
    limits = {("windows", "unchanged"): .5, ("web", "unchanged"): .5, ("windows", "game"): 3, ("web", "json"): 1}
    for host in PLATFORMS:
        key = host + "-1"
        for phase, title in actions.items():
            pair = base["groups"][key][phase]
            new = current["results"][key]["medians"][phase]
            cells = [LABELS[host], title]
            cells.extend(f"{s['buildMs']/1000:.3f}" for s in (
                pair["before"], pair["after"], base["daily"][key][phase], new))
            cells.extend([f"{new['untilRenderedMs']/1000:.3f}", f"{new['peakCommitBytes']/2**20:.1f}",
                          str(new["objects"])])
            lines.append("| " + " | ".join(cells) + " |")
            if (host, phase) in limits:
                limit = limits[host, phase]
                met = "达到" if new["buildMs"] < limit * 1000 else "未达到"
                checks.append(f"{LABELS[host]} {title}{met}低于 {limit} 秒的参考值")
    return "\n".join(lines) + "\n\n" + "。".join(checks) + "。"


def markdown(root, date, revision):
    def load(name):
        return read_object(root / (name + ".json"))
    build, tooling, games = (load(name) for name in ("build", "tooling", "games"))
    scripts, sample = load("alpha/alpha"), load("alpha/examples/examples")
    examples, legacy = load("examples/packages"), load("legacy")["counts"]
    restored, probes = load("devkit"), load("experiments")
    frames = [c for results in probes["platforms"].values() for probe in results.values()
              for c in probe["frameComparisons"]]
    upgrade, soak = load("upgrade-parity"), load("soak")
    host_checks = [case for player in upgrade["players"].values() for case in player["cases"].values()]
    game_checks = sum(p["assertions"] for p in games["packages"].values())
    require(upgrade["previous"] == "0.2.0" and host_checks and all(c["state"]["ok"] for c in host_checks),
            "Expected paired, same-host upgrade tests")
    rendered = [s for c in host_checks for s in c["captures"].values()]
    samples = ["| 平台 | 引擎内替换 ms | 改动至 PNG ms | 千模块往返 ms | C++ 每步 µs | Lua 每步 µs | 云笺驿站至图 ms | 潮汐花园至图 ms |",
               "|---|---:|---:|---:|---:|---:|---:|---:|"]
    experiments, script_targets = [], []
    for host in PLATFORMS:
        alpha = scripts["platforms"][host]
        elapsed = alpha["elapsed"]["median"]
        fields = [elapsed["engineMs"], elapsed["editToPngMs"], alpha["dependencies"]["1000"]["median"]["roundTripMs"],
                  alpha["reference"]["medianMeanUs"], alpha["script"]["medianMeanUs"]]
        for name in EXAMPLES:
            fields.append(median(case["editToPngMs"] for case in sample["games"][name][host]["samples"]))
        samples.append("| " + LABELS[host] + " | " + " | ".join(f"{v:.2f}" for v in fields) + " |")
        script_targets.append(LABELS[host] + (" 达到" if elapsed["editToPngMs"] < 500 else " 未达到"))
        exp = probes["platforms"][host]
        restore = exp["rewind"]["targetsByCumulativeTick"]["371"]["medianMs"]
        switch = exp["switch"]["medianMs"]
        experiments.append(f"- {LABELS[host]} 从重置到累计第 371 步的状态为 {restore['resetToState']:.1f} 毫秒，"
                           f"取回原图共 {restore['resetToPng']:.1f} 毫秒。第二个实例修改至第 62 步状态为 "
                           f"{switch['patchToState']:.1f} 毫秒，取回原图共 {switch['patchToPng']:.1f} 毫秒。")
    performance = ["| 游戏 | 平台 | 纯逻辑 ms | 含绘制 ms | 含绘制 P95 ms | 工作集或堆 MiB |",
                   "|---|---|---:|---:|---:|---:|"]
    for key, case in load("benchmark")["players"].items():
        game, host = key.rsplit("-", 1)
        render = case["render"]
        performance.append(f"| {GAMES[game]} | {LABELS[host]} | {case['logic']['medianMs']:.4f} | "
                           f"{render['medianMs']:.3f} | {render['medianP95Ms']:.3f} | {render['medianBytes']/2**20:.1f} |")
    iteration = load("iteration/current")
    machine = iteration["machine"]
    script_table, runtime_table = "\n".join(samples), "\n".join(performance)
    expense = "\n".join(experiments)
    raw = [("build", "经典合集构建"), ("examples/build", "共创包构建"), ("examples/packages", "八包通关"),
           ("games", "经典项目回放"), ("showcase", "合集启停"), ("input-edges", "输入边界"),
           ("compatibility", "星灯回路"), ("legacy", "旧录制"), ("upgrade-build", "原目录升级"),
           ("upgrade-parity", "双版本对照"), ("recording", "新录制"), ("realtime", "实时键鼠与音频"),
           ("renderer/verification", "渲染"), ("runtime/runtime", "运行时"), ("live-cycles", "实时控制"),
           ("repeatability", "重复通关"), ("soak", "持续运行"), ("tooling", "CLI 与美术"),
           ("templates/summary", "模板"), ("tutorial/summary", "教程"), ("devkit", "离线恢复"),
           ("build-checks/build-cache", "缓存变化"), ("build-checks/build-identity", "版本核对"),
           ("data/data-reload", "数据重载"), ("beta/boundaries", "缩放与拾取")]
    links = "　·　".join(f"[{label}]({key}.json)" for key, label in raw)
    return f"""# 若境 v{VERSION} 共创与运行时 · 开发自测

{date}　·　受测提交 {revision}　·　Windows x64 与桌面 Web

[查看两条反馈的修改前后画面](COCREATION.html)　·　[查看三款经典游戏的双端原图](games.html)　·　[共创证据清单](development.json)

本地交付包含十个正式单包、四个共创体验包、两个经典合集、Studio、Source 和 Review。工作台与正式游戏的实测见[本次交付](index.html)。下列结论来自开发者实际运行。复验操作和文字由测试输入驱动，未代替规划师独立验收或玩家判断。

## 开始试玩

完整解压所选 ZIP。Windows 从 skyway-dev-windows 中启动 skyway.exe，或从 tidal-dev-windows 中启动 tidal.exe。浏览器在对应的 -dev-web 目录运行静态 HTTP 服务。仓库根目录也可用以下命令启动其中一个网页版本。

~~~powershell
python ifscape.py serve dist/v{VERSION}/skyway-dev-web
python ifscape.py serve dist/v{VERSION}/tidal-dev-web
~~~

按 F8 停住，F7 单步，F6 切换慢放。点选对象，画框或箭头，输入想法，再保存。Windows 的反馈在 %LOCALAPPDATA%\\Ifscape\\feedback，浏览器通过下载转交。本次只收录合成测试的观测结果，不归档个人反馈。面板的本局存档只在内存中。

## 两次真实改动

- [云笺驿站](beta/skyway/web/editor.png)用 Lua 实现玩法。按住向右，风环加速从 75 步改为 18 步。第 54 步位置相同，第 55 步开始分歧。第一封信由第 62 步送达改为第 70 步，金戳变普通戳。查看[原图](beta/skyway/web/before.png)、[改后](beta/skyway/web/after.png)与[复验界面](beta/skyway/web/review.png)。
- [潮汐花园](beta/tidal/web/editor.png)由 C++ 绘制交互场景，Lua 负责规则。只改 1 号向 5 号的传递。按 1 后首步棋盘值由 22 变成 6，5 号花保持闭合。第 24 步看[原图](beta/tidal/web/before.png)、[改后](beta/tidal/web/after.png)与[复验界面](beta/tidal/web/review.png)。

交付包保持原始玩法。测试在独立副本里修改规则，无须重新链接游戏或 Wasm 即可看到差异。两款游戏、两个平台分别采集原图、标注和中文，另用同源测试宿主核对同端、跨端与重开后的状态。每条合成意见都生成了对应修改、前后画面和新决定。Windows 模拟接受，Web 模拟继续调整。[反馈回放与失败路径](beta/beta.json)和[规则变化记录](alpha/examples/examples.json)保留原始数据。

双端还导入了两份损坏的提案，一份缺少新画面的帧号，另一份只有截断的 PNG。玩家提示错误后仍可单步。Web 在已有对照中打开坏图，原图、修改图、批注草稿和未提交的复验文字仍可找回。见[面板和导入复测](beta/boundaries.json)。

## 开发自测

- 两款脚本游戏的测试宿主及共创体验版从 8 个 ZIP 独立解压，完成 {examples['replays']} 条回放、{examples['assertions']} 条断言。比较了同端测试宿主与共创体验版的状态和结算帧。{legacy['ordinaryPlayers']} 个测试宿主实际按过 F8，未出现开发面板或采集元数据。
- 《汐光游记》《风铃谷》测试宿主共 {game_checks:,} 条断言。外置《星灯回路》从只读源的副本构建，双端六关和原版录制通过。三款游戏的双端均从 v0.2.0 同端逐一升级，{len(host_checks)} 组配对共检查 {len(rendered)} 对关键图，最大平均通道差为 {max(s['meanRGB'] for s in rendered):.6f} / 255。模拟字段采用零数值容差。
- 取 v0.1.1 的四条真实录制，在旧版和新版双端共运行 {legacy['replays']} 次。升级与跨端比较合计 {legacy['compared']:,} 个值，超出容差 {legacy['changed']} 个。跨端数值容差为 0.0001。六个测试宿主按实时钟运行 {soak['durationSeconds']} 秒并关闭。
- Windows 核心测试每次 {max(x['core']['checks'] for x in build['builds'] if 'core' in x)} 项，CLI {tooling['cli']['tests']} 项，重新生成并核对 {sum(a['files'] for a in tooling['art'].values())} 份素材和场景。另测 Windows 链接中断后还原源码及时间戳、程序被替换、双端文件与目录大小写、删除和重新打包。
- 无 Git 的空源码目录通过共享 DevKit 离线恢复，四个内置项目重建双端并通关。四个开发 ZIP 生成反馈后，另一端使用新工程按 ID 查阅和精确复现。Source SHA-256 为 {restored['source']['sourceSha256']}。使用的共享依赖 SHA-256 为 {restored['devkit']['sha256']}。

## 编辑与实机生效时间

{machine['os']}，{machine['cpu']}，Python {machine['python']}，本次使用 {iteration['jobs']} 个编译任务。使用相同的 2D 模板、种子 7 和十步向右输入。每格为三轮中位数，时间单位为秒。前两列是独立构建，后两列为日常共享缓存。末三列记录本版从编辑到新玩家取回 PNG 的总耗时、构建进程树提交内存峰值和重编数量。

{timing(root)}

性能数字是本机参考。公共头改动、首次构建和 Web 的 C++ 链接成本仍高。每次构建完整校验文件内容，项目规模扩大后仍有扫描成本。详见[四档规模与两版同输入对照](iteration/ITERATION.md)、[本次共享构建](iteration/current.json)与[分档明细](iteration/comparison.json)。

### 同一玩家内更改脚本

小型节拍模板在第 47 步仍一致，第 48 步触发条件分支，得分从 2 变为 3。改动至 PNG 包括提交变更、重载、重放和取图。千模块列只测提交到回应。每步列是同一逻辑的 C++ 与 Lua 调用成本。后两列是示例改动至第 62 或 24 步实机帧。均取五轮中位数。

{script_table}

{'，'.join(script_targets)}低于 0.5 秒的模板参考值。语法、初始化、模块依赖等错误在提交前回退。已提交的回调出错后暂停并保留诊断。各平台连续切换至少 50 次，结束后 Lua 虚拟机和受管资源计数归零。查看[脚本报告](alpha/alpha.json)。

### 发行包运行性能

1280 × 720。三轮独立测试的中位数。含绘制一列使用同步渲染测试。内存为 Windows 进程工作集或 Web 的 Wasm 堆容量，不代表 GPU 占用或浏览器总内存。见[逐轮原始数据](benchmark.json)。

{runtime_table}

## 技术验证和限制

任意时刻无损倒带与同现场即时切换均未交付。实验中累计第 36 与 107 步都可以是场景第 36 帧。只回填玩法状态无法还原实体与 Lua 闭包。可以从开局按累计步重放，也可以保留原实例，用第二实例重载后重放同一段输入。[实验输入、原图与比较](experiments.json)给出方法、时间和内存。以下为三轮中位数。

{expense}

本次实验中，{len(frames)} 对同端重复画面有 {probes['exactFrames']} 对逐像素 RGBA 相同。最大通道差为 {max(c['maxChannel'] for c in frames)}，单对最多 {max(c['changedPixels'] for c in frames)} 个像素不同。每对图的透明度必须相同，RGB 通道差不超过 1，平均差不超过 0.0001 / 255。去掉实验命令的 `--allow-rounding` 可要求逐像素完全相同。模拟状态仍逐项精确比较，原始证据按字节校验。

- 重载会创建新会话并回到场景第 0 帧。反馈包含版本摘要。缺少历史内容、项目不匹配、切换时间或状态偏差时，请查看原始证据，不应认定已复现。
- 桌面键鼠、小型单机场景。中文通过窗口消息和网页文本框往返。真实输入法候选窗口、其他电脑、移动设备和玩家主观体验尚未确认。
- 复测从源码内 docs/development/testing.md 和 docs/development/release.md 开始。只核对现有交付可用 scripts/export.py --verify-only 并传入本版目录和共享 DevKit。重新生成的 PNG 允许微小采样差异，原始证据和打包内容按字节校验。

## 原始数据

{links}
"""


def pages(root, report):
    date = datetime.fromisoformat(read_object(root / "devkit.json")["finishedUtc"]).astimezone(
        timezone(timedelta(hours=8))).date().isoformat()
    return {"COCREATION.html": html(root, date, report["revision"]),
            "DEVELOPMENT.md": markdown(root, date, report["revision"])}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reports", type=Path, required=True)
    root = parser.parse_args().reports.resolve()
    report = collect(root)
    rendered = pages(root, report)
    write_json(root / "development.json", report)
    for name, text in rendered.items():
        (root / name).write_text(text, encoding="utf-8", newline="\n")
    print(len(report["packages"]), "example packages,", len(report["images"]), "co-creation captures verified")


if __name__ == "__main__":
    main()
