# 工作包与本地发行

> **发行流程迁移中，请勿按下方旧流程签收。** 用 `python -B tests/e2e/release_batch.py --list` 只读查看当前计划。新输入为当前模板、`tests/fixtures/motion` 与[当前 DevKit](devkit.md)。原型、历史升级包和旧报告已退出主计划。
>
> 接手时先对齐 `scripts/review.py`、`tests/e2e/review.py` 与 `scripts/evidence.py` 的报告接口，再同步发行、证据、目录测试和下方操作说明。新工作包、独立离线还原和全链路复验均待完成。本机包的 SDK 用法见[工作区](../manual/workspace.md#本机-web-sdk)。

## 迁移前的记录

同一份源码可以生成三种交付物。先选要验证的内容。

| 用途 | 所需材料 | 交付前要检查什么 |
|---|---|---|
| 给玩家试玩 | 一份可信的游戏工程 | [游戏 ZIP](../reference/cli.md#本地交付与回归)解压后能否启动、游玩、存档和重开。带 F8 的共创体验版分开验证。 |
| 安装候选工作包 | 同一 Git 提交生成的 Source、Studio 和清单 | 若境中心、CLI、Studio、Python 与 Web SDK 是否配套。工作包单独安装，保留现有版本。 |
| 复查完整发行 | 外置工程、历史版本、原始资料和同批测试结果 | [完整批次](testing.md#batch)须包含离线重建、升级、独立游戏和证据校验。 |

`--source-only` 仅导出配套源码和 Studio。完成候选打包或单个游戏测试，都不足以确认整版发行。

<a id="desktop-workbench"></a>

## 组装 Windows 工作包

在干净提交上按[离线依赖说明](devkit.md)准备带 Tcl/Tk 的标准 CPython 3.14 x64、Python 包和 Emscripten SDK。启动器编译还要使用系统 .NET Framework 4.x 工具。安装后仍需本机浏览器、CMake、Ninja，Windows 原生游戏另需 MSVC 和 Windows SDK。

按[测试准备](testing.md#scratch)设置独立目录。将 `$work` 设为准备安装候选包的独立工作区，`Projects` 为其中的游戏目录。以下命令每步核对退出码，遇错停止。`$job/workspace.json` 是预先准备的本机配置，见[工作区设置](../manual/workspace.md)。无需指定工作区的全新安装可省略 `--workspace-config` 和对应的参数值。

```powershell
$batch = "v0.4.0-candidate-$(git rev-parse --short HEAD)"
$pair = Join-Path $PWD "dist/$batch"
$install = Join-Path $work "Ifscape-$batch"
python -B scripts/export.py --source-only --dest "$pair"
python -B apps/hub/package.py --source "$pair/Ifscape-v0.4.0-Source.zip" --studio "$pair/Ifscape-v0.4.0-Studio.zip" --dest "$install" --workspace-config "$job/workspace.json"
python -B tests/e2e/desktop_workbench.py "$install" --scratch "$job"
$cli = Join-Path $install 'Ifscape.Cli.exe'
& $cli --version
& $cli hub verify --json
& $cli paths get games --json
& $cli list --json
```

## 检查工作包

在交付前的独立测试安装中复验桌面行为。用两个唯一工程 ID 代入 `$a`、`$b`。先确认其普通 Web 包、配置和来源可信。脚本使用隔离桌面，直接渲染若境中心的 WPF 控件。复制路径与打开浏览器的请求由测试接收，不写入系统剪贴板，不使用人的浏览器。播放模式仅在会话登记为空的新安装中运行，为这两个工程分配独立端口，比较两项服务的内存开销，再对本次常驻试玩分别演练取消和确认停止。

```powershell
python -B tests/support/isolated_desktop.py --timeout 180 tests/e2e/desktop_hub.py "$install" --games $a $b --mode gallery --work "$job/gallery" --reports "$reports/gallery"
python -B tests/support/isolated_desktop.py --timeout 180 tests/e2e/desktop_hub.py "$install" --games $a $b --mode play --work "$job/play" --reports "$reports/play"
```

对新包的临时测试设置，先把 data、build 和 cache 分别隔离到本批 TMPDIR 的独立子目录，再用同样的方式运行 `--mode create`，另选新工作和报告目录，超时设为 900 秒。若为全新的 Studio 构建目录，可额外传 `--fail-first`，验证创建后遇到未托管缓存时工程仍保留、从原条目重试成功。用 `tests/e2e/hub_identity.py "$install" --work "$job/identity" --reports "$reports/identity"` 代替上述测试入口，可核对双端发行 ZIP、移动工程、改名和保留存档。脚本只修改自己创建的工程，安装仍须在交接前核对恢复初始配置。

打包会对比 Source 里的桌面源码、图标和说明，发现不一致时在创建目标目录前退出。校验安装只读取本机清单、启动器、基础模板、关键工具与 Studio 文件，不核对整个 SDK，也不代替运行测试。若出现差异，请先保留本地修改，到新目录组装同版工作包核对。

## 从工作包导出游戏

给 `$game` 赋外置游戏的绝对路径，`$id` 取自其 `game.json`。每个游戏、平台各用新的测试与普通玩家构建目录。`$p` 取 `windows` 或 `web`。工作包只从自身读取运行时与工具链设置，测试输出位置单独指定。

```powershell
$dest = Join-Path $game "play/$batch"
& $cli validate "$game" --json
& $cli build "$game" -p $p --build-dir "$job/tests/$id/$p" --json
& $cli test "$game" -p $p --no-build --build-dir "$job/tests/$id/$p" --report "$reports/$id/$p/tests.json" --json
& $cli package "$game" -p $p --build-dir "$job/players/$id/$p" --dest "$dest" --json
```

核实[普通游戏](testing.md#普通玩家的真实按键)从 ZIP 重新解压后可启动、保存和重开。Web 预览用 `& $cli serve "$dest/$id-web" --port 18441`，之后用相同来源继续存档。保留用于生成游戏包的工程版本。

## 完整发行与离线核对

[完整批次](testing.md#batch)从同一个干净提交运行，分开构建回放宿主、共创包和正式游戏。保留本批测试用的原始输入、版本、屏幕图像和报告。让 Source 在没有 Studio 的情况下完成双端构建、回放和打包，再装入同版组件检查启动。发行批次中的测试宿主只供核对。

核对完整交付时，`$dist` 指向包含各 ZIP、对应清单与 `SHA256SUMS.txt` 的目录，`$kit` 指向匹配的 DevKit。请使用交付物对应版本的源码和脚本。

```powershell
python -B -S scripts/export.py --verify-only --dest "$dist" --kit "$kit"
```

需要和原始开发报告逐项对照时，另加 `--reports "$reports"`。校验包括归档 CRC、长度、SHA-256、游戏和合集的一致性、Studio 与源码配对、依赖身份、离线报告和原图。只拿到 Source 与 Studio 时，可先完成工作包检查。完整发行的核验仍须等其余材料齐全。

<a id="evidence"></a>

## 证据与归档

- `scripts/evidence.py`、`scripts/cocreation.py` 和 `scripts/studio_evidence.py` 核对报告、包身份、原图与测量记录。离线报告用大小写一致的相对路径，`EVIDENCE.json` 由工具生成。验证失败时保留输入与失败记录，在新位置复查。
- 开发自测、独立技术验收、创作者的实际试玩结论分别记录。保留版本标识、清单、校验值和正式报告。Git 保存可重建的输入、方法与决定，原始报告和发行物留在本机。公开或交接前排除私人路径、存档、反馈原件、会话地址和密钥。
- 完整发行校验后再复制到尚未使用的目标目录，逐文件核对副本，并从另一位置解压复查。保留最近一份通过独立验收与创作者试玩的完整发行版。升级不自动迁移私人数据，历史发行物的整理另行确认范围。
