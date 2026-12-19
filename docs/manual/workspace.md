# 若境中心 · 找工程与核对磁盘占用

双击 **Ifscape.exe** 打开若境中心。工程库用于日常选择，空间页按需核对工作区。两者可以同时使用。盘点只读，旧工程、启动脚本与安装保留原位。

## 从工程库定位到一份副本

1. 先看作品名称与实际路径。验证用的副本可能与原作同名、同 ID。交接时提供完整工程路径和副本编号，避开[短名称歧义](limitations.md#management-review)。
2. 在空间页选择工程，查看创作内容、Git、编译缓存、试玩展开目录、ZIP 与报告。查看工作包时，单独核对 SDK 占用与整个安装目录的文件总量。
3. 若显示「范围内未发现」，先看本次工作区根和待核对项。旧路径失效时，从实际位置重新打开，刷新列表。不需要改写工程 ID，也不必重新解压已有交付物。

在工作包目录打开 PowerShell。同包 CLI 和图形界面复用一份设置与盘点逻辑。

~~~powershell
$cli = '.\Ifscape.Cli.exe'
& $cli hub settings --json
$snapshot = & $cli hub list --json | ConvertFrom-Json
$snapshot.games | Select-Object title, id, copy, path, web
$snapshot.installs | Select-Object title, version, commit, current, status
$usage = & $cli hub space --json | ConvertFrom-Json
$usage.total
$usage.issues
~~~

在源码仓库可用 [ifscape.py](../../ifscape.py) 调用同名命令。不同安装默认使用各自的本机设置。

| 命令 | 返回内容 |
|---|---|
| `hub library` | 首页的工程、最近记录与内置示例。最近记录会重新检查实际路径和排除范围。 |
| `hub list` | 选定工作区的 `games`、`installs`、`materials`、`others` 和 `issues`。跳过工作包的 Engine 与 Runtime 目录，不为刷新首页遍历 SDK。 |
| `hub space` | 在相同范围增加逐文件统计、构建和报告证据、发行校验与缺测说明。不触发编译、运行、移动或删除。 |
| `hub list --project <ID>` | 保留同 ID 的全部可见副本。也可指定工程绝对路径、`game.json` 或 `copy`。找不到指定副本会返回 `no_project`。 |
| `hub space --project <copy>` | `games` 只返回命中副本，`selection` 给出小计。`total`、顶层分类和共享安装仍是整个工作区的统计。 |
| `hub list --root <目录>` | 仅本次改用指定的根，仍执行本机排除。`hub space` 同样支持。 |

`id` 由创作工程的 `game.json` 提供。`copy` 由实际绝对路径生成。移动目录后副本编号会变化，工程 ID 保持。不能仅凭 ID 认领构建或接管会话。

最近列表保留至多 32 个工程位置。临时排除的路径不显示，更新其他记录时仍会保留，恢复可见后可再次找到。`hub forget` 仅移除指定位置。若本机或相邻工作包的设置持续被占用，无法确认保护范围时会停止写入，保留原列表。若工程已打开或创建才遇到写入失败，结果会带有 `warning`，工程仍在原处。解除占用后可重试或用 `hub remember` 重新登记。

## 第一次发现前的本机设置

先核对创作者选定的根目录与本机工作区规则。工作区根决定盘点范围，[游戏目录](locations.md)决定新建工程的默认父目录。两者可以不同。未配置工作区时只默认发现游戏目录中的工程。若需要覆盖同级的安装和资料，请在首次发现前准备本机配置。

**配置位置**　工作包根目录下的 `userdata/hub/workspace.json`。它固定在当前安装，切换存档或个人设置的目录不会改变排除规则。可用 `hub settings` 查看实际 `config` 路径。使用 UTF-8 且不提交到 Git。下列路径和端口仅为示例。

~~~json
{
  "root": "E:/创作",
  "exclude": ["E:/创作/另外管理"],
  "materials": ["E:/创作/场景原画"],
  "ports": {"E:/创作/Projects/庭院": 18080},
  "sites": {"E:/创作/Projects/庭院": "E:/创作/Projects/庭院/play/春季/garden-web"}
}
~~~

- `root` 与 `exclude` 必填。无排除项时使用空数组。只排除指定路径及其后代，其他位置的同名目录仍可发现。其余字段可省略。
- `materials` 指定独立保管的创作资料。`ports` 为指定副本保留本机网页存档来源。`sites` 可指定已发现的兼容 Web 展开目录。多套并存、选择未明确时，`web` 留空，`webs` 列出可选版本。启动前仍须重新核对清单和内容。
- 发现时先排除再读取元数据。跳过链接、目录联接、其他重解析点与多重硬链接。启用排除时在 Windows 使用完整本地路径，避开 DOS 短路径、设备别名、映射盘与网络共享。相关约定见 [Windows 路径命名](https://learn.microsoft.com/en-us/windows/win32/fileio/naming-a-file)与 [DOS 设备映射](https://learn.microsoft.com/en-us/windows/win32/api/fileapi/nf-fileapi-querydosdevicew)。
- 旧安装可能把私人数据放在另一个目录。缩小统计范围、读取最近记录和选取工程时，仍核对已配置工作区中可识别的旧安装与玩家路径设置。即使本安装上级目录名为 `userdata` 或 `saves`，本机设置中的历史保护也有效。若目录设置文件持续被占用，无法核对资料范围，盘点和打开工程都会中止并返回 `invalid_settings`。文件可读后再试。若某处已用于长期数据，请到独立目录创建工程。
- 隔离测试可仅为本进程设置 `IFSCAPE_HUB_CONFIG`，值为另一份完整配置文件的绝对路径。若本安装已有配置，先用安装的排除范围检查该文件位置，再读入临时配置。两份 `exclude` 取并集，工作区根、端口和其余字段使用临时配置。显式指定的文件缺失或任一配置损坏时返回 `workspace_config`，先修复再刷新。
- 打包时 `--workspace-config` 明确指定新安装的本机配置。检查文件位置后仅写入这份配置指定的范围，不把开发机的额外路径写进工作包。
- 临时配置缩小工作区后仍核对原范围登记的私人目录，打开工程时检查 `assets`、`scenes`、`src`、`tests` 与受保护范围的重叠，`validate` 在进入子目录前检查链接。运行 `test` 时，自动选出的回放和 `--script` 指定的文件都会先经过路径检查。保护范围限于若境的工程管理和校验入口，运行游戏代码或调用外部工具时仍需自行确认信任与隔离条件。

## 文件归属与校验

工作区内每份普通文件按逻辑字节计一次。独立副本各自计入。文件系统的磁盘簇、稀疏文件实际分配量和压缩效果不在统计内。盘点期间若仍在编译或写入存档，结果可能跨越多个时点，待任务结束后再刷新。

| 字段 | 判断依据 |
|---|---|
| `files`、`bytes`、`categories` | 按归属汇总。嵌套工程单列，工作包的内置示例、模板和玩家包内的 `data/game.json` 不增加外置工程数量。 |
| `installs[].physical` | 整个安装目录的文件总量，含已分给工程的缓存和报告。不可再加到工作区合计。安装识别依据为路径、启动器和 `package.json`。`status` 不代表已通过独立启动验收。 |
| `games[].evidence`、`installs[].uses` | 构建标记要求工程绝对路径、ID 和平台匹配。报告按目录中的 ID 与副本编号关联。脚本只列位置，未读取或执行。`uses` 列出从该安装找到的副本编号，反映历史关联。当前运行状态另查 `session list`。 |
| `games[].outputs[].expandedSize`、`archiveSize` | 每份有清单的展开目录与 ZIP 分别列文件数和逻辑字节。展开目录内的个人数据单列在工程的 `userdata` 分类。 |
| `games[].outputs[].integrity` | 以匹配的发行清单逐文件核对展开目录与归档的 SHA-256。`absent` 表示该项未发现，`verified` 表示与清单相符，`changed` 表示差异，`protected` 表示另有个人数据。只校验归档本身，不在旧位置解包。 |
| `categories.*.measured`、`reason` | 说明统计范围内是否找到对应文件，以及保留原因。自定义与曾经使用的数据位置、嵌套存档和反馈仅计数量与长度。识别位置时读取路径设置，不读存档、反馈、私人配置正文。 |
| `estimatedBytes` | 仅估算匹配构建标记的目标文件、预编译头和静态库大小。标记为编译中或尚未完成的目录只计入占用。未核实占用者与重建条件。`readOnly` 为真，`reclaimableBytes` 为零。 |
| `issues`、`complete` | 缺清单、手动修改、未确认归属等均提示保留。遇到不可读取的位置或跳过链接时，`complete` 为假。排除范围从不计入。 |

盘点只在所选范围内找证据。范围外的构建、报告或独立验收数据需要在其实际位置单独核对。目录名、版本相同或相同文件散列均不足以判定可以删除。

## 源码侧独立复验

- 合成工作区用例覆盖双副本、嵌套玩家、手动修改、移动、链接、旧登记、保护目录与排除先于访问。运行 `python -m unittest discover -s tests/cli -p test_workspace.py -v`。
- SDK 对照脚本只读取指定工作包内的 Web SDK。先设置同一份本机范围，确认没有正在修改 SDK 的构建任务，再运行 `python tests/performance/sdk_overlap.py "$first" "$second" --json`。可追加多个安装，各自与第一套比较。`identical` 按相同相对路径、长度与 SHA-256 统计，`possibleStateMatches` 单列可能写入的缓存、配置与 Python 字节码。`otherMatches` 仍需验证只读兼容性。此检查不在 Hub 刷新时执行。

### Web SDK 隔离实验

在备好工作包依赖、浏览器和本机 SDK 的 Windows 源码仓中，按[测试准备](../getting-started/source.md#scratch)设置 `$job` 与 `$reports`。为三份源码和 SDK 副本准备数 GB 临时空间。`--work` 必须指向仓库外尚未创建的短路径。可用 `--revision` 选择包含 `basic2d` 和 `3d` 模板的可信提交，脚本会按该提交的目录结构放置工具。

~~~powershell
$sdkWork = Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) ("if-sdk-" + [guid]::NewGuid().ToString('N').Substring(0, 8))
python -B tests/performance/sdk_shared.py --work "$sdkWork" --revision HEAD --jobs 2 --report "$reports/sdk-shared.json"
~~~

实验脚本从同一 Git 提交提取三份源码。A 运行 2D Lua，B 和 C 运行相同的 3D C++ 示例。A、B 使用共享 SDK 副本和各自的 `EM_CACHE`、构建与临时目录，C 使用自带 SDK。先各自冷建、重建和回放，再改动 A 的 Lua。将临时 A 改名使旧路径不可用后，B 和 C 分别改动 C++ 并重建，用浏览器回放及 `compare --simulation` 对照。

Windows SDK 的 Python 启动脚本带 `-E`，可能忽略进程环境中的禁写字节码设置。实验仅给共享副本的启动脚本增加 `-B`，再把现有文件标为只读。另选新工作和报告路径并加 `--stock-launchers` 可复现原脚本的写入。对照 `sharedBefore` 与 `sharedAfter` 的逐文件 SHA-256 汇总、时间戳和文件模式。此检查不监控瞬时写入。`sizes` 中的 `privateSdk` 已含 `cache`。保留报告，核对试验目录和进程后按临时文件规则收尾。正式工作包仍自带完整 SDK。

实际占用以 `hub space` 为准。共享实验只验证同一 SDK 的特定用法，尚未覆盖多版本并行升级与并发写入。
