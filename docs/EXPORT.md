# 若境 Studio · 本地导出与离线复查

开发自测、规划师独立验收和用户试玩各自保留原件。新版本交付前后都不自动迁移长期数据或清理旧发行包。

## v0.4.0 开发候选

在干净的源码提交上按 [AGENTS](../AGENTS.md) 设置独立的临时目录和报告位置。把 `$work` 设为外置游戏工作区，其下的 `Projects` 是游戏目录。按顺序执行，任一步失败先检查输出。始终选择新的工作包目录。

```powershell
$batch = "v0.4.0-candidate-$(git rev-parse --short HEAD)"
$pair = Join-Path $PWD "dist/$batch"
$install = Join-Path $work "Ifscape-$batch"
python -B tools/export.py --source-only --dest "$pair"
python -B tools/desktop/package.py --source "$pair/Ifscape-v0.4.0-Source.zip" --studio "$pair/Ifscape-v0.4.0-Studio.zip" --dest "$install" --workspace-config "$job/workspace.json"
python -B tests/desktop_workbench.py "$install" --scratch "$job"
$cli = Join-Path $install 'Ifscape.Cli.exe'
& $cli --version
& $cli hub verify --json
& $cli paths get games --json
& $cli list --json
```

执行打包前，根据外部工作区指定的范围写好[本机配置](WORKSPACE.md)，上例为 `$job/workspace.json`。该文件只用于新安装的本机设置，首次启动前即生效。无需特定工作区的全新安装可省略 `--workspace-config`。制作包与原有工程目录分开保留。

在交付前的独立测试安装中复验桌面行为。用两个唯一工程 ID 代入 `$a`、`$b`。先确认其普通 Web 包、配置和来源可信。脚本使用隔离桌面，直接渲染若境中心的 WPF 控件。复制路径与打开浏览器的请求由测试接收，不写入系统剪贴板，不使用人的浏览器。播放模式仅在会话登记为空的新安装中运行，为这两个工程分配独立端口，比较两项服务的内存开销，再对本次常驻试玩分别演练取消和确认停止。

```powershell
python -B tests/isolated_desktop.py --timeout 180 tests/desktop_hub.py "$install" --games $a $b --mode gallery --work "$job/gallery" --reports "$reports/gallery"
python -B tests/isolated_desktop.py --timeout 180 tests/desktop_hub.py "$install" --games $a $b --mode play --work "$job/play" --reports "$reports/play"
```

对新包的临时测试设置，先把 data、build 和 cache 分别隔离到本批 TMPDIR 的独立子目录，再用同样的方式运行 `--mode create`，另选新工作和报告目录，超时设为 900 秒。若为全新的 Studio 构建目录，可额外传 `--fail-first`，验证创建后遇到未托管缓存时工程仍保留、从原条目重试成功。用 `tests/hub_identity.py "$install" --work "$job/identity" --reports "$reports/identity"` 代替上述测试入口，可核对双端发行 ZIP、移动工程、改名和保留存档。脚本只修改自己创建的工程，安装仍须在交接前核对恢复初始配置。

打包会对比 Source 里的桌面源码、图标和说明，发现不一致时在创建目标目录前退出。校验安装只读取本机清单、启动器、基础模板、关键工具与 Studio 文件，不核对整个 SDK，也不代替运行测试。若出现差异，请先保留本地修改，到新目录组装同版工作包核对。

给 `$game` 赋外置游戏的绝对路径，`$id` 取自其 `game.json`。每个游戏、平台各用新的测试与普通玩家构建目录。`$p` 取 `windows` 或 `web`。工作包只从自身读取运行时与工具链设置，测试输出位置单独指定。

```powershell
$dest = Join-Path $game "play/$batch"
& $cli validate "$game" --json
& $cli build "$game" -p $p --build-dir "$job/tests/$id/$p" --json
& $cli test "$game" -p $p --no-build --build-dir "$job/tests/$id/$p" --report "$reports/$id/$p/tests.json" --json
& $cli package "$game" -p $p --build-dir "$job/players/$id/$p" --dest "$dest" --json
```

核实[普通游戏](TESTING.md#v040-二维实践与普通玩家)从 ZIP 重新解压后可启动、保存和重开。Web 预览用 `& $cli serve "$dest/$id-web" --port 18441`，之后用相同来源继续存档。两份外置工程由各自仓库保管。`--source-only` 导出 Source 与 Studio 及其清单，未执行完整离线发行核验。

## v0.3.0 发行归档

以下历史版本按对应 Source 或标签中的流程复查。

## 交付目录

每个压缩包配有同名 `.manifest.json`。根目录 `SHA256SUMS.txt` 覆盖本批 19 个 ZIP 和配套清单。完整目录可另保留解压的游戏入口。

| 文件 | 用途 |
| --- | --- |
| 五款游戏各两个正式包 | 《汐光游记》《风铃谷》《星灯回路》《云笺驿站》《潮汐花园》的 Windows 与 Web 玩家 |
| 云笺、花园各两个开发体验包 | F8 反馈与复验。试玩数据随本机配置独立保留 |
| `Ifscape-v0.3.0-Windows.zip` 与 `Ifscape-v0.3.0-Web.zip` | 《汐光游记》《风铃谷》经典双游合集 |
| `Ifscape-v0.3.0-Source.zip` | 指定 Git 提交的源码与可重建组件。排除本地报告、验收、发行、缓存与用户数据 |
| `Ifscape-v0.3.0-Studio.zip` | 可选工作台，含启动器、服务、前端、依赖锁、校验记录及复测脚本。按[离线安装](DEVKIT.md)配合对应引擎 |
| `Ifscape-v0.3.0-Review.zip` | 本批自测证据、原图和离线入口。外置工程、反馈库、提案原件及规划师报告另行保留 |

## 对现有交付核验

在同版 Source 根目录或同版仓库根目录运行。换机器时将下面的路径指向实际文件。此步仅用标准 Python，无需 Git、编译器、浏览器或原始报告目录。

```powershell
$dist = 'dist/v0.3.0'
$kit = 'dist/v0.1.1/Ifscape-v0.1.1-DevKit-win64-py314.zip'
python -B -S tools/export.py --verify-only --dest $dist --kit $kit
```

校验 CRC、逐文件长度、SHA-256、合集与游戏内容、Studio 与源码文件、离线依赖身份。独立解开 Review，重算原始记录和页面，检查全部相对链接与原图。若保留了原始开发报告，追加 `--reports reports/v0.3.0` 逐项核对。复用的 DevKit 可以移位，散列须与源码中锁定的内容吻合。

打开解压后 `Ifscape-v0.3.0-Review/index.html` 查看两款游戏的双路画面、操作与测量。`games.html` 展示经典游戏，`COCREATION.html` 展示共创流程。`STUDIO.md` 可供文本阅读。`EVIDENCE.json` 给出受测与导出提交、玩家包与组件、共享工具链和每份报告的校验信息。包内原图保持原始字节。文件位置截图使用工作台自带的隐藏路径选项。负面测试在记录诊断时用 `data/` 表示玩家数据目录。导出和解压复查会检查文本中的 Windows 绝对路径。页面可以直接离线打开，游戏 Web 包须通过 HTTP 运行。

## 从新批次导出

1. 准备干净的 Git 提交，按[完整批次](TESTING.md#v030-evidence)指定本次工作、发行和报告位置。先为原有自动化建立同源测试宿主。再建立独立正式包，用双端实际键鼠与持久化结果检查成品。保留构建证据、版本与资源身份。测试宿主不列入交付清单。
2. 由同一批次验证旧录制、脚本回退、加载、反馈、工程副本、编辑与动态对照。每项实测结束立即登记对应原图。工作台交接通过合成反馈和预先指定的测试修改复现，外置试玩入口在本机另存。
3. 用真实 Source ZIP 离线恢复。在无 Studio 时构建、测试、打包双端，再安装单独组件，核对重新构建结果和实际启动。以下是完整批次最后几步，需已有同批记录。逐步检查退出码。

```powershell
python -B tools/export.py --source-only --dest $dist
python -B tests/offline.py --kit $kit --source "$dist/Ifscape-v0.3.0-Source.zip" --studio "$dist/Ifscape-v0.3.0-Studio.zip" --dist $dist --reports $reports --jobs 8
python -B tools/cocreation.py --reports $reports
python -B tools/review.py --reports $reports
python -B tools/studio_report.py --reports $reports
python -B tests/review.py --reports $reports --screens "$job/layouts"
python -B tools/export.py --reports $reports --dest $dist --kit $kit
python -B tools/export.py --verify-only --dest $dist --kit $kit --reports $reports
```

`tools/export.py` 核对已提交源码和工作区。测试与导出提交之间只允许指定文档变化，源码归档内容变化后仍需重新验证对应的离线 ZIP。批次入口约束更严，整个批次保持一个提交。已存在同名异内容文件时导出停止，另用新位置。不得通过修改原始报告、跳过校验或临时提交报告补齐凭证。

## 证据与归档

- 开发结果使用 `build.json`、`development.json`、`compatibility.json`、`devkit.json`、`studio/` 等同批资料。`tools/evidence.py`、`tools/cocreation.py` 和 `tools/studio_evidence.py` 核对记录、PNG、包身份和测量。`EVIDENCE.json` 为工具保留名称。
- 启动前端、命令示例和页面说明随源码维护。原始结果留在本机。Review 使用大小写一致的相对路径。不要将玩家标注原件、会话地址、决定或其他批次资料混入报告。
- 完成校验后复制至尚未使用的正式版本目录。逐文件核对副本，再从另一位置解压 Source 和 Review 复查。确认长期入口不依赖批次目录后，按[文件管理](../AGENTS.md)清理本次中间产物。保留所有历史发行物，后续整理另行授权。

<a id="desktop-workbench"></a>

## Windows 桌面工作包

面向实际制作游戏的本机安装目录，见 [使用说明](../tools/desktop/README.md)。打包脚本从同一批 Source 和 Studio ZIP 及配套清单核对版本和文件，编译两个 Windows 入口，按运行需要装入引擎、工作台、Python 和 Web 工具链。引擎版本、源提交、组件和启动器散列见安装目录的 `package.json`。桌面工作包单独复验，完整发行批次的 19 份 ZIP 仍按原流程交付。

在可信且已按 [DevKit](DEVKIT.md) 准备好的 Windows x64 仓库执行。使用带 Tcl/Tk 的标准 CPython 3.14 x64 和系统 .NET Framework 4.x 编译器。下例的 `$pair` 指向同批 ZIP 所在目录，`$work` 为用户指定的外置游戏工作区。按 AGENTS.md 先配置本次任务的进程临时目录。安装目标须为新目录，准备工作包不改动已有安装。使用中的软件、个人数据与工程单独保留。

```powershell
$install = Join-Path $work 'Ifscape'
python -B tools/desktop/package.py --source "$pair/Ifscape-v0.3.0-Source.zip" --studio "$pair/Ifscape-v0.3.0-Studio.zip" --dest "$install"
python -B tests/desktop_workbench.py "$install"
```

外置工程默认在安装目录旁的 `Projects`，已通过受支持的设置写入本机，换位置后核对该设置。随包附带的 Python 和 Emscripten 用于本机开发。浏览器、CMake、Ninja、MSVC 和 Windows SDK 仍使用本机安装。

1. 从用户日常目录双击 Ifscape.exe，检查「我的工程」、内置示例、无工程空状态、中文标题和预览。新建、刷新并从 game.json 打开可信工程。检查首次编译、运行、停止、关闭工作台后返回启动器。工作台默认关闭本机协作。
2. 通过同目录 Ifscape.Cli.exe 对外置游戏各跑一次 Windows 与 Web 构建、回放和画面对照。检查 CMake 记录的引擎与 Web 工具链来自安装包。用该入口导出独立玩家，单独启动玩家，检查画面与操作提示。
3. 升级时验证旧工程、设置、个人反馈和存档均未被覆盖。迁移或删除原件仍须单独授权。验证更新后再切换默认入口。记录本机独立复测范围，暂不将手工试用计入发行批次覆盖。
