# 若境 Studio · 本地工作台

在 v0.3.0 引擎根目录用 PowerShell 运行。需要已安装的[开发工具链](../docs/DEVKIT.md)和支持 WebGL 2 的桌面浏览器。所有运行资源在本机。先用工程副本试做，打开工程会运行所选工程的代码。

```powershell
python ifscape.py studio open skyway
```

自动准备 Web 共创宿主并打开页面。使用「文件 → 打开工程」切到其他项目，也可以将命令里的 `skyway` 换成外部游戏目录。首次编译可能需要几分钟。检查器里可以预览变换和参数。当前工程、副本路径、会话、修订号见「帮助 → 协作会话」。右上角齿轮和 [paths](../docs/LOCATIONS.md) 共用配置。工作区布局、选择、草稿按本机设置保留。保存前，工程内容只在当前会话中预览。

- F5 运行，F6 暂停，F7 单步，Shift + F5 停止。游戏视口内单击接管输入，切出自动松键。
- 拖动标签到另一个停靠区组合面板。右键标签可以独立成窗。遇到弹窗限制时允许此本机地址的窗口，或继续停靠使用。「布局」能找回窗口和恢复默认。Shift + 空格最大化视口。
- Ctrl + Z 和 Ctrl + Y 撤销与重做。操作失败时查看底部控制台。刷新会尝试从本机服务接回同一时间和修改。新窗口接管同一个地址时原窗口停止播放。
- 「文件 → 关闭工作台」或在终端 Ctrl + C 可以立即停止服务。关掉页面后预留约六秒供刷新。断网不影响本机访问。临时断开时页面暂停。服务退出后需重新启动，只恢复与工程版本相符的个人草稿。

## 连接本地 Agent

默认关闭 CLI 协作。点击顶部「本机协作」，或启动时传 `--collaborate`。请勿公开随机本地地址或个人资料。只在信任的电脑与工程上开启。可用 `--no-open --json` 由本地工具读取首行 URL 后自行启动浏览器。

```powershell
python ifscape.py studio sessions --json
# 从结果选择预期工程的 session 和 copy，分别赋给 $sid 和 $copy
$s = python ifscape.py studio state --session $sid --copy $copy --json | ConvertFrom-Json
python ifscape.py studio op --session $sid --copy $copy --op describe --json
python ifscape.py studio op --session $sid --copy $copy --base $s.revision --op edit --args '{"path":"/config/speed","value":276}' --json
python ifscape.py studio state --session $sid --full --select /runtime/config --select /changes --json
python ifscape.py studio capture --session $sid --view game --out "$reports/game.png" --json
python ifscape.py studio project skyway --op document --select /values/config --json
```

上述调参示例针对《云笺驿站》。用 [AGENTS](../AGENTS.md) 的隔离批次准备 `$reports`。普通 `state` 返回工程内容身份、场景、代次、累计步、场景帧、镜头、工具、选择和修改。加 `--full` 取得文件、资源、历史、模拟和输入。用 `--select` 按 JSON Pointer 精简。画面同步约每 135 毫秒一次。检查 `connected` 及 `content == runtimeContent` 确认已应用。读取结果里的 `v` 为协议版本，`version` 为引擎版本。CLI 以退出码与 `ok`、`error.code` 报错。

`op --request @文件` 或 `--request -` 接受完整请求，包含 `v: 1`、`session`、`copy`、`base`、`op` 和 `args`。`base` 为刚读到的修订号，过期返回 `stale_revision`。先读取新内容再决定是否仍要修改。发生断开或超时也先读回。每个副本单独启动，同 ID 不共享时钟。脱离工作台使用 `project 路径 --op` 操作文档，普通查询或预览不改源文件。关闭或移除 Studio 后仍可用常规 CLI 构建和测试。

## 构建与复测

`python studio/build.py` 在内存中核对依赖和独立组件。加 `--out 新文件.zip` 可以导出，按包内目录结构解压到同版本引擎根。前端使用浏览器原生模块，测试依赖在 [锁定清单](frontend.lock.json) 与 DevKit 中。测试在后台 Chromium 内运行，自动隔离工作台设置。下例变量为已复制的真实工程和独立的报告目录。

```powershell
python studio/tests/shell.py --project "$games/skyway" --reports "$reports/shell"
python studio/tests/sessions.py "$games/ash" "$games/ashold" --reports "$reports/sessions"
```

首项检查实际画面、数据位置、交互、协作和分辨率。第二项需要两个同 ID 工程副本，检查跨副本拒绝和关掉工作台后 CLI 独立测试。已构建当前共创版时可加 `--reuse`。独立窗口可移动到另一块屏幕，物理多屏切换和系统选择器仍需实机操作核实。
