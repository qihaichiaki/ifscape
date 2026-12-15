# 若境 v0.4.0 · 独立验收入口

2026-12-15 · 保留[第五批](../plans/v0.4.0.md)开发者的复验方法与自测数据。候选独立技术验收有条件通过，创作者已试玩。浏览器常速显示存在复测差异，完整离线发行仍待核验。见[独立复验与试玩结论](../ROADMAP.md#engine-040)。

## 用哪一套

- 玩家、工作包、Source 与 Studio 配对归档的引擎提交均为 `c34022a`，批次 `v0.4.0-candidate-c34022a`。源码 `5599c18` 另加[可选短片工具](TESTING.md#截取带声音的短片)，后续交接不改变四个玩家。已安装 v0.3.0 和较早候选 `f18297f` 均缺少定稿接口。
- 外置游戏工作区下用 `Ifscape-<批次>/Ifscape.Cli.exe`，工程位于 `Projects/<ID>/`。每作的 `play/<批次>/` 含 Windows、Web 普通玩家目录、ZIP、清单与本机 `play-web.cmd`。双击 Windows 目录内同名 EXE。Web 用 HTTP，两个快捷入口分别使用回环端口 18441、18442。单独携带 Web 包可用其他静态服务。
- 本机开发证据在仓库的 `reports/v0.4.0/c34022a/index.html`，含四段短片、镜头对照、双端原图及模拟摘要。`evidence/products.json` 给出完整提交、内容身份、大小和散列。控制台原始报告在 `reports/local/v040-main-a89493ab/v0.4.0-candidate-c34022a/`。正式开发报告不入 Git。新克隆可用下列方法重新采样。

| 工程 | 先玩哪里 | 固定步参考与待验问题 |
|---|---|---|
| 风栖小狐 · `motion_lab` · `c0671f5` | 空格出发，按住跳高，贴墙再跳。第三章按方向再按 X。R 就近重试，Tab 选段 | 30 段主路 19,439 步，约 5 分 24 秒。另用 `routes/embers.json` 全星 21,425 步。关注第七段教学、方向与冲刺稍有错位、上升船借力和末段落点 |
| 长夜回灯 · `action_lab` · `871f9e7` | 回车出发，空格跳，J 连击，K 翻滚，F 回灯，E 互动，M 旅图，R 重试 | 24 间、三灯、七封信、白狼回程共 17,145 步，约 4 分 46 秒。直达塔顶更短。关注预兆能否读清、白狼支线发现率、三阶段首领与失败重试 |

## 从空白批次复查

在引擎源码根按 [AGENTS](../AGENTS.md) 准备新的隔离临时目录与独立验收目录，分别以 `$job` 和 `$review` 指向它们。将 `$work` 设为外置游戏工作区，`$id` 每次取一作。只用可信工程和模拟数据。每条命令核对退出码。使用源码时将 `& $cli` 换为 `python -B ifscape.py`，更换构建与输出目录。

```powershell
$cli = Join-Path $work 'Ifscape-v0.4.0-candidate-c34022a/Ifscape.Cli.exe'
$game = Join-Path $work "Projects/$id"
$out = Join-Path $review $id
& $cli --version
git -C "$game" rev-parse HEAD
& $cli validate "$game" --json
foreach ($p in 'windows','web') {
    $b = "$job/build/$id/$p"
    & $cli build "$game" -p $p --build-dir "$b" --json
    if ($LASTEXITCODE) { throw "build $p" }
    & $cli test "$game" -p $p --no-build --build-dir "$b" --report "$out/$p/tests.json" --json
    if ($LASTEXITCODE) { throw "test $p" }
}
python -B tests/paired_reports.py "$out/windows/tests.json" "$out/web/tests.json" --report "$out/parity.json"
```

1. 每端小狐 37 条、548 处断言，长夜 13 条、362 处断言。两端 113 个检查点共 44,417 个模拟值一致。核对 `finish.json` 的输入、断言与末态，另抽查 `failure`、`prejump`、`fast_wall`、`interrupt`、`retry` 和 `tower-retry`。
2. 使用 [inspect](CLI.md#常速检查一段回放) 的 `--script finish.json --track-audio --trace /events`。小狐加 `--pace 8170:8530 --trace-start 8170 --trace-end 8530 --capture-at 8321,8340`。长夜加 `--frames 169 --pace 15785:17314 --trace-start 15785 --trace-end 17314 --capture-at 16645,16702,17314`。每端各用独立的 `--out`、`--report`。开发样本两个区间无丢步、漏显或临时补载。图像边缘有平台差异。53 对实帧最大全图平均通道差 0.669 / 255，局部最大差 205 / 255。
3. [前后取舍](BENCHMARKS.md#practice-040)与游戏内 `VERIFY.md`、`DESIGN.md` 给出判例。小狐第 63 步可跳，第 64 步排队。首场交锋第 102 步按 J 先命中，103 步则被打断。Windows 单独运行 `--script finish.json --frames 169 --mix-audio --headless` 检查长夜的超限采样是否保持为 0。
4. [普通包检查](TESTING.md#普通玩家的真实按键)从 ZIP 解压到隔离目录，勿接触真实进度。长夜换成 `--script finish.json --until 571 --expect /lamplight/room=2 --resume-key ENTER`。Windows 只用隔离桌面的目标窗口事件，画面用引擎取帧。Web 续玩另看页面。声音与新玩家时长需真人判断。
5. 发行前独立复验[路径切换](../studio/tests/location_switch.py)、[双玩家](../tests/path_players.py)、[旧版升级](../tests/upgrade_studio.py)、[声音对照](../studio/tests/audio_changes.py)和真实系统目录选择器。四款旧游戏的跨端回归与 v0.3.0 升级按开发阶段分别完成，见[开发交接](../memory/DEVELOPER.md)。保留原安装、用户资料和既有归档。
