# 若境中心 · 网页试玩

Hub 和同一工作包的 CLI 管理同一组本机 Web 试玩。正式 Web 包仍可由普通静态服务器独立托管。

## 在中心试玩

1. 选择已有工程，核对工程目录和 Web 版本。只有能与此副本关联的 Web 发行目录才显示试玩入口。多套版本时先选一套。
2. 启动后在运行列表查看地址、连接页数、负责人和剩余时间。重开同一场试玩可增加一个标签页。在同一个浏览器配置中，浏览器存档随协议、主机和端口保存。换端口后可能看不到原来的进度。
3. 普通试玩离开最后一页后有 6 秒重连时间。刷新、切到后台或关闭其中一页不结束其余页面。首次 45 秒没有页面连接则退出。关闭 Hub 不会中断已经打开的游戏。
4. 需要一直保留地址时明确选择常驻。请在运行列表停止。关闭游戏页面或 Hub 都不会结束常驻托管。

若原端口被占用，先核对本机地址和正在运行的会话。保留其他程序、已有玩家页和用户浏览器。在原地址可用后重试，或明确接受另一个存档来源后选择其他端口。

同一项试玩在 Hub 和 CLI 同时启动时会合并请求。若另一项启动耗时较长并返回 `session_busy`，请先刷新会话列表。重复启动也会重新校验磁盘文件，若出现 `site_changed`，原页面仍能使用已核验的内容。请保留本地改动，将正确的导出放入新目录并核对版本。

启动器收到地址后会自动确认启动。若启动器异常中断或挂起，服务最多等待 5 秒确认，首次连接时限和测试总时限更短时按较早的时间取消。收到 `starting` 表示还不能复用或移交，稍后刷新再试。正常启动后仍按所选模式运行。

## 更换或复制工作包

移动安装前，先在原工作包确认负责人和仍需保留的体验。需要结束的试玩由原负责人正常停止。新工作包请保留自己的会话目录。复制了旧的 `.ifscape-sessions` 也不会取得原服务的控制权。

若运行页显示“来自其他安装位置的试玩登记”，表示本地记录的启动位置不同。该提示的状态为 `unknown`，原因为 `foreign_install`。当前工作包不会探测原位置或连接该实例，也无法据此判断服务是否仍在运行。普通试玩可关闭最后一个页面等待退出。常驻服务请原负责人回到启动时的安装核对并停止。原位置不可用时保留登记，核实可恢复的原工作包，勿按端口或 PID 结束程序。

## 用同包 CLI 交接

在工作包目录打开 PowerShell。把 `$game` 设为可信工程副本的完整目录。项目需有带匹配 `.manifest.json` 的正式 Web 导出。命令默认只返回地址，`--open` 可启动默认浏览器。脚本验证使用独立浏览器配置及临时端口。

```powershell
$cli = '.\Ifscape.Cli.exe'
$task = 'qa-' + [guid]::NewGuid().ToString('N').Substring(0,8)
$reply = & $cli session start "$game" --mode test --owner $task --no-open --json | ConvertFrom-Json
if (!$reply.ok) { throw $reply.error.message }
$run = $reply.session
$run | Select-Object id, copy, path, site, state, mode, url, owner, revision
& $cli session list --project "$game" --json
& $cli session list --id $run.id --json
```

测试默认总时限 600 秒，`--serve-seconds` 可显式指定。浏览器打开 `$run.url` 后，协作者可以把这一次测试交给 Hub 中的人继续试玩。

```powershell
& $cli session transfer $run.id --owner $task --revision $run.revision --to hub --json
& $cli session list --owner $task --active --json
```

交接保留地址、进程和现有页面。接手的测试转为普通试玩，取消原测试总时限。控制版本随交接递增。原任务的停止请求将得到 `ownership_changed`，不能据新列表擅自换成别人的负责人或控制版本。交接后由接手者在 Hub 停止，或离开最后一页等待退出。

**如果选择结束测试、未交接**，用自己启动时保留的对象停止。

```powershell
& $cli session stop $run.id --owner $task --revision $run.revision --json
```

重复停止同一个已退出实例会返回退出结果。旧端口上的新服务有自己的实例标识。控制命令按完整实例及负责人校验，不按进程名、PID、游戏 ID 或端口停止服务。

## 参数与返回值

| 调用 | 说明 |
| --- | --- |
| `session start <工程目录> --owner 负责人` | `--mode play` 默认随页运行，`test` 增加总时限，`persistent` 常驻。同一负责人、用途、工程副本、导出和端口重复启动，返回已在运行的实例和 `reused: true` |
| `--site <Web目录>` | 仅选定当前工程下的一个已登记导出。若返回 `ambiguous_site`，在 `error.sites` 中选择实际版本 |
| `--port N` | 人工和常驻默认使用工作区给这个工程目录配置的端口。未配置或选择测试时默认使用临时端口。显式 `0` 选择临时端口 |
| `--first-page-seconds N` 和 `--grace-seconds N` | 分别设置首次连接时限和最后一页离开的重连宽限期，以秒计。常驻模式不自动关停 |
| `session list` | 返回 `sessions` 数组。可按 `--id`、`--owner` 或 `--project` 过滤。工程过滤接受目录、游戏 ID 或副本编号。同 ID 的工程保留各自的路径与 `copy`。加 `--active` 只列可响应的活动实例 |
| `session transfer <id> --owner 负责人 --revision N --to 新负责人` | 交接成功时读取返回的 `session.owner` 和 `session.revision`。同一条已成功的交接可安全重试 |
| `session stop <id> --owner 负责人 --revision N` | 正常停止并等待退出。若返回 `stop_pending`，查询同一实例确认结果 |

控制版本是 `revision`。游戏导出版本看 `version` 和 `identity`，托管软件看 `engine`、`engineHome` 和工作包的 `engineRevision`。同一游戏可以有不同工程副本，每次重新启动也有独立的 `id`。游戏别名或副本编号不等于实例标识。

Windows 上，`session list` 查询已确认的活动服务时还能看到服务进程的当前工作集、工作集峰值和累计处理器用时。各项[计量口径](live.md#在若境中心只读核对)与本机调试玩家相同。`running` 统计此次筛选中处于等待、运行或重连状态的服务，`measured` 统计测到工作集的服务，`workingSetBytes` 合计当前工作集。只计算这些服务进程，不含浏览器、游戏标签页和显存。旧记录、已退出或身份未确认的会话不显示实时读数。

| `state` | 含义与建议 |
| --- | --- |
| `waiting` | 等第一个页面接入。请尽快访问 `url` |
| `running` | 服务运行中。看 `tabs` 区分已连接页面与空闲常驻 |
| `grace` | 刚离开最后一页。可在 `remainingSeconds` 内重新打开 |
| `stopping` | 正在收尾。等结果再重新启动 |
| `exited` | 端口已由此服务释放。原因含 `no_page`、`last_page`、`timeout`、`cancelled` 或 `stopped` |
| `stale` | 原进程已消失或不匹配，仅剩登记，不发停止指令 |
| `unknown` | 登记损坏或身份无法核对。保留现场并复查工作包版本、原目录与启动时间 |

## 边界和复查

- 启动时校验清单中的公开文件及 SHA-256，只向网页提供核验后的四个游戏文件。单实例在内存保留一份网页字节，后续磁盘编辑在下一次全新启动生效。清单只能核对内容一致性，请自行确认工程来源可信。
- 本机 HTTP 响应临时插入连接脚本。每个页面只维持自己的连接，使用浏览器原生 [WebSocket 控制帧](https://developer.mozilla.org/en-US/docs/Web/API/WebSockets_API/Writing_WebSocket_servers) 和 [pagehide](https://developer.mozilla.org/en-US/docs/Web/API/Window/pagehide_event)。页面关闭或崩溃断线可独立释放。服务累计收到的原生心跳回应见 `pongs`，约每页每 15 秒一次。页数与回应数可检查后台连接，不能据此推断渲染正常。禁用脚本、阻止本机 WebSocket、浏览器丢弃休眠标签或使用限制严格的内容安全策略都可能影响保活。
- 登记位于本工作包 `.ifscape-sessions/web/`。控制请求只到回环地址，使用登记中的私有密钥双向校验，拒绝来自浏览器页面的操作。页面连接标识不具有控制权。登记中的本地密钥不放入网页、列表或交接材料。按同一个本机账户下可信操作者设计，任务名与控制版本用于防误停，不能隔离能读写安装目录的恶意程序。
- 旧入口及脚本仍由原启动者负责。前台 `serve`、`run -p web` 默认随页面退出，`--no-open` 只抑制自动打开。加 `--persistent` 或 `--serve-seconds N` 原样静态托管，前台可按 Ctrl+C。以上前台服务不加入 Hub 控制列表。Studio 仍用自己原有的协作开关。
- 在源码目录执行 `python -B -m unittest discover -s tests/cli -p test_sessions.py -v` 检查小样本。实机脚本使用两个已核对的 Web 导出，第二款需支持 Enter 开始即存档。先按工作区规则配置范围和排除项，再按[测试准备](../getting-started/source.md#scratch)设置临时与报告目录。脚本仅在自己启动的无界面浏览器里模拟冻结与渲染进程崩溃，退出后复核并移除本批测试登记。

```powershell
python -B tests/integration/session_preview.py "$firstGame" "$secondGame" --install "$candidate" --scratch "$job" --reports "$reports/web-sessions"
```
