# 检查正在运行的游戏

运行中的 Lua 可在 `/script/files` 查看模块和版本。用 `reloadData` 载入更改，`/generation` 增加、场景帧归零后即可重放同一段输入。Web 页面重载、文件补丁、恢复和参数生效时机见[修改一条规则](../tutorials/scripting.md)。

若要直接在游戏里暂停标注，用 `python ifscape.py run skyway --dev` 或 `python ifscape.py live skyway --dev --start --paused`。后续查询和关闭同一进程仍需 `--dev`。运行时的 `/playtest` 只在共创交互会话中可见。操作与复验见[游戏内反馈](feedback.md)。

## Windows

普通游戏不会打开控制通道。要连续调试同一进程，先在仓库根目录执行以下 PowerShell 命令。只测逻辑或要求可重复的整局测试时，直接用 [CLI](../reference/cli.md) 的 `test` 即可。

```powershell
python ifscape.py live tide --start --hidden --paused --select /frame --json
try {
  '{"steps":[{"op":"tap","key":"ENTER"},{"op":"key","key":"D","down":true},{"op":"step","frames":78},{"op":"key","key":"D","down":false},{"op":"capture","name":"reef"}]}' |
    python ifscape.py live tide --script - --select /frame --select /state --json
  '{"steps":[{"op":"step","frames":1},{"op":"assert","path":"/frame","eq":81}]}' |
    python ifscape.py live tide --script - --select /state/pearls --json
} finally {
  python ifscape.py live tide --close --select /frame --json
}
```

- `--start` 启动一个开发玩家，挂载原项目和引擎着色器。加 `--no-build` 复用已有二进制。改动 C++ 需要关闭玩家后重建。
- `--hidden` 创建隐藏的真实 OpenGL 窗口，音频回调在混音后静音。查看 `/audio/signalPeak` 和 `/audio/mixedFrames` 可验证混音。去掉该参数可在桌面直接观察游戏。
- `--paused` 让玩家从第 0 帧等待。单独发送 `{"op":"pause","value":false}` 后按真实时间推进。不中断渲染或音频。游戏内部的菜单和暂停有自己的规则，见 `/state` 和 `/frozen`。
- `--script` 只接收含 steps 的对象，保持当前会话。不传操作即查询。也可多次传 `--op` 加单个 JSON 对象。示例用 stdin 避免部分终端的引号转义问题。脚本、参数和断言格式见 [回放协议](../reference/contract.md)。
- 在一次请求里发送多个操作可以避免实时帧插入。每个请求都有唯一目录，返回的 `captures[].file` 指向该帧 PNG。可重复传 `--select` 按 JSON Pointer 缩小输出。
- `--close` 触发正常退出，返回 `released`。同一个构建目录只跟踪一位开发玩家。其本地文件信箱在 `.local/build/<id>/windows/live/<session>/`，使用原子改名，未开网络端口。超时不代表操作已撤销，先查询帧号再决定是否重发。
- Windows 中控制请求改名后若暂时被占用，玩家会在后续帧重试读取，最长约半秒。读取失败会明确回复错误。已经执行的操作不会因这次重试而重复执行。
- 开发玩家的存档保存在进程内。正常双击游戏或交互式 `run` 才会读写玩家存档。

## 在若境中心只读核对

在若境中心的运行页切换到 Windows 调试视图，按 F5 更新。也可以在同一工作包的 PowerShell 中执行以下操作。查询不会发出 `inspect`、步进或退出请求，不会创建构建或打开游戏。

```powershell
& .\Ifscape.Cli.exe hub live --json
& .\Ifscape.Cli.exe hub live --project skyway --json
& .\Ifscape.Cli.exe hub live --build-dir "$build" --json
```

默认只找本安装当前构建根目录下各工程的 `windows` 与 `windows-dev` 登记，每个构建只有最近一次登记。构建目录另有指定，或工作包改过构建位置时，传入实际的 `--build-dir` 就只核对那一个构建。`--project` 可按游戏 ID、`copy` 或完整目录筛选。同 ID 的两个副本分开显示。排除项、个人数据目录和重定向路径不能加入查询。普通玩家、桌面上的其他进程和未登记的调试窗口均不在范围内。

| `live[].state` | 处理建议 |
| --- | --- |
| `running` | 已核对来源副本、安装、就绪回执、进程创建时间、程序路径及构建清单。由原任务继续使用或用原参数正常关闭 |
| `exited` | 原进程已退出且有资源释放回执，保留最后结果 |
| `legacy` | 旧登记缺少启动证据。回到原工作包检查，不能单凭 PID 接管 |
| `modified` | 登记、来源或程序和原先不一致。保留改动，核对副本与构建目录 |
| `stale` | 来源缺失、原进程消失或 PID 已复用，且没有足够证据证明正常退出 |
| `unknown` | 尚未就绪、正在切换或无法核实。先看 `reason` 和 `message`，稍后刷新 |

游戏可在 `running` 时暂停。该结果只确认进程身份和在场，不能判断画面是否仍在更新。`live --start` 仅在本机构建登记增加校验字段，供同安装发现误改与错用副本。可改写登记和清单的本机程序仍能伪造数据。诊断输出不含控制信箱名或录制文件路径。

已确认的实例可显示当前工作集 `workingSetBytes`、启动以来工作集峰值 `peakWorkingSetBytes` 及累计处理器用时 `cpuMs`。工作集以字节计，含共享页。多进程合计可能重复计入共享页。处理器用时包括内核态与用户态，不能直接作为当前 CPU 占比。汇总用 `running` 对照 `measured` 查看多少实例实际取得了当前工作集，缺测项不参与求和。口径参考 Windows [进程内存计数](https://learn.microsoft.com/en-us/windows/win32/api/psapi/ns-psapi-process_memory_counters)与[进程时间](https://learn.microsoft.com/en-us/windows/win32/api/processthreadsapi/nf-processthreadsapi-getprocesstimes)。

实机复验时，在源码根目录[准备测试目录](../getting-started/source.md#scratch)，把 `$candidate` 设为独立测试安装。脚本在隔离桌面上用两路编译生成测试玩家，核对读数、只读查询、旧登记、手改登记和正常退出。只在本次测试目录录入模拟操作。

```powershell
python -B tests/support/isolated_desktop.py --timeout 300 tests/e2e/live_diagnostics.py --install "$candidate" --work "$job" --report "$reports/live.json"
```

## 检查当前内存预算

在工作包目录查询本安装的[网页试玩服务](sessions.md)和默认构建位置的 Windows 调试玩家。只想查看用量时省略 `--memory-mib`。指定正整数 MiB 后，只比较本次查询，不保存设置，也不会限制或停止任何进程。

```powershell
& .\Ifscape.Cli.exe hub budget --json
& .\Ifscape.Cli.exe hub budget --memory-mib 512 --json
& .\Ifscape.Cli.exe hub budget --project skyway --memory-mib 256 --json
```

`--project` 支持游戏 ID、副本编号或工程路径。`processes` 只列已核实的进程，按 PID 和创建时间去重。等待连接和重连中的 Web 服务仍占用内存，计入活动数 `running`。可测工作集的进程数为 `measured`，当前工作集合计为 `workingSetBytes`。每行还列出单个进程的历史工作集峰值与累计处理器时间，缺测字段为 `null`。不计浏览器、显存、编译器、其他安装或未登记进程。不同进程可能共享同一批内存页。

`unknown` 记录身份或运行情况无法核实的登记数量。若一类登记整体无法读取，将该类记作一项未知。已确认退出、进程号已复用和来自其他安装的登记不计入。构建文件缺失时原进程可能还在，仍视为未知。排查时分别查看 `session list` 和 `hub live`。

| `status` | 本次结果 |
| --- | --- |
| `unlimited` | 只读用量，未设置比较值，`budgetBytes` 为 `null` |
| `over` | 已测合计超过预算，即使有缺测也能确认超额 |
| `incomplete` | 尚未测出超额，但有未确认的登记或活动进程缺少工作集读数 |
| `within` | 所选范围内读数完整，合计小于或等于预算 |

超额或缺测仍可正常读取查询结果。自动化脚本应检查 `status`，不能单凭命令退出码判断是否超额。

## 录制

在 `live --start` 或交互式 Windows `run` 后加 `--record .local/reports/local/play.json`。从第零帧开始录制，正常退出时写入未占用的新 JSON 路径。Web 交互页用 `?record=1`，F9 下载，或读取 `window.ifscape.recording()`。`?test=1` 优先于录制模式。两端录制时都使用空的隔离存档，不写入个人进度。

文件含初始场景、种子、`recordedWith`、累计 `recordedTicks` 和 `steps`。只记录传给游戏的输入，包括同一帧内的多次指针移动、滚轮和失焦清空。连续逻辑帧折叠为 `advance`。调试暂停期间的墙钟等待、查询、截图、断言及结束命令不会成为游戏输入。显式控制中的 `set`、`scene`、`reset`、`reload` 和 `reloadData` 会保留。重置后当前帧号可能小于累计帧数。录制保存在内存中，长时间游玩应分段录制。

复现时要使用相同的代码和资源。热替换的文件内容、渲染刷新率、音频采样时刻和操作系统状态不会写进回放。玩家自定义输入可能带有个人信息，共享前请检查文件。

## WebGL 2

`python ifscape.py run tide -p web` 在回环地址打开网页。在地址末尾添加 `?test=1` 并刷新可禁止自动计时并隔离玩家存档。等 `window.ifscape` 就绪后执行以下 JavaScript。

```js
const api = window.ifscape
const r = api.control({steps:[
  {op:'tap',key:'ENTER'},
  {op:'step',frames:45},
  {op:'capture',name:'opened'}
]})
console.log(r.final.frame, r.captures[0].dataUrl.slice(0,30))
console.log(api.inspect().state)
api.patch('game.json', {...JSON.parse(Module.FS.readFile('/data/game.json',{encoding:'utf8'})),seed:17})
console.log(api.stop())
```

`control` 保持会话，`run({seed,steps})` 从头执行脚本。测试模式下 `run` 返回后已释放资源，应读取 `report.final`。再次调用 `inspect` 或 `control` 会启动新会话。静态文件放在当前浏览器内的虚拟文件系统中。`patch` 只替换已存在的 game.json、场景、资源或着色器，参数可为对象、字符串或 Uint8Array。若载入失败，检查返回的 errors。页面刷新会恢复发布目录的内容。

## 热重载与诊断

修改参数、场景或其他数据文件时，可在已暂停的开发玩家运行以下命令。成功后检查 `reload.accepted`、`reload.mode` 和 `final.generation`。这条命令自身不走逻辑步，保持种子、当前场景路径和暂停状态，重建场景到第 0 帧。未通过预检时，原会话可继续。

```powershell
'{"steps":[{"op":"reloadData"}]}' | python ifscape.py live tide --script - --select /frame --select /generation --json
```

Web 可使用 `await ifscape.refresh()` 拉取当前服务器的整个 `game.data`，也可调用 `ifscape.patchFiles({'game.json':cfg,'scenes/sea.json':scene},'reloadData')` 在内存中一次试改多个已存在文件。两种方式在候选失败时均还原原文件。页面刷新后按已构建的资源启动，内存试改随之消失。`refresh('reload')` 强制全量重载。`patch` 与 `patchFiles` 默认全量重载。

以 Windows 开发玩家修改 `game.json` 的配置、场景材质、PNG、WAV、GLB 或 `engine/shaders` 为例，保存后按 F5，或发送 `{"op":"reload"}`。成功后重新执行启动逻辑，场景帧号归零，`generation` 递增。加载失败会保留上一场景。可用 `{"op":"set","path":"/config/speed","value":400}` 在不中断场景的情况下调整每帧读取的数值。游戏在 start 里已复制到成员的参数，要用重载。

F3 切换帧率、耗时和绘制批次数。离线脚本无显示刷新率，请使用 `benchmark` 的分位数。状态字段 `resources.files` 记录读入的文件和字节数，`resources.gpu` 记录纹理和绘制资源，`performance` 包含更新与渲染耗时、物理体数、工作集或 WASM 堆容量。
