# Ifscape Engine · AI 接手指南

若境以 C++20、Lua、JSON 和可重放输入开发游戏。Windows 原生与浏览器共用逻辑和资源。人类体验请先看 [README](README.md)。接手玩家意见先看[本地反馈流程](docs/FEEDBACK_CLI.md)，用匹配工程核实原始现场，保留玩家的原件和决定。

## 项目记忆与交接

- **接手**　新会话、更换 Agent 或上下文压缩后，先看用户最新要求、[共同记忆](memory/PROJECT.md) 和当前职责的一页。规划与独立验收读 [规划师交接](memory/PLANNER.md)，实现与调试读 [开发交接](memory/DEVELOPER.md)。核对当前分支、工作区和相关代码。涉及规划、研发或验收时，再读[生效路线](ROADMAP.md#milestones)中对应的里程碑与该批任务书。仅在任务需要时查另一角色、历史或本机报告。
- **范围与决策**　遵循[最高设计原则](VISION.md#principles)与[变更权限](ROADMAP.md#change-control)。版本任务引用里程碑及其验收底线。先判断新想法影响当前哪条验收，其余留作候选。任何 Agent 都不得擅自更换方向、调序、削减或后移验收目标。重大投入与兼容性取舍按变更规则交创作者决定。路线获确认不代表新一轮研发已启动。
- **模块与验收**　同步检查[专业制作与 AI 开发能力](docs/AI_DEVELOPMENT.md#module-review)，让正式玩家只承担游戏所需的工作。按[共同验收](ROADMAP.md#acceptance)分别记录开发自测、独立技术验收与人类体验，保留未达标项和发行状态。
- **分工**　规划师维护共同目标、用户已确认的取舍和独立验收结论。开发者维护实施状态、复现入口和可继续执行的下一步。双方各写自己的交接页，跨角色交接引用同一条任务与验收条件。开发自测不能替代独立验收或用户确认。并行工作由负责整合的 Agent 汇总，写前重读，保留他人的改动。
- **写入时机**　关键决定改变、可验证阶段完成、发现会影响后续的阻塞或准备交接时，及时更新相关页面。持续任务不要等到会话结束才记。常规问答和没有改变结论的重复测试无需更新。
- **控制篇幅**　`memory/` 只放可随代码共享的简短 Markdown。每页标明日期和适用基线，区分用户决定、实测事实、建议与待验证项。覆盖过时状态，旧内容可从 Git 查回。技术取舍写 [DECISIONS](DECISIONS.md)，计划写 [ROADMAP](ROADMAP.md)，不在多处重复维护。不得写入聊天全文、私密信息、凭据、机器专属路径或逐轮测试输出。
- **提交**　随相关工作提交有实质变化的文字记忆。提交前确认没有本地报告也能读懂当前状态和下一步，且暂存区未混入报告或其他人的改动。早期开发流水见 [历史记录](DEVELOPMENT_STATUS.md)。

升级指南见[更新记录](CHANGELOG.md)。切换版本后每个平台先普通 `build` 一次。已有游戏保留 ID 和数据，验证后再更换发行包。独立验收项目 `LumenRelay` 保持仓库外部，验证只用副本。发行物保留范围见下方「Git 与正式归档」。

## 在这台机器上

从当前仓库根目录开始。下文的 `dist/`、`reviews/` 等均相对于当前引擎仓库根目录，换机器或克隆到其他目录时随仓库定位。临时脚本、测试副本和调试日志按任务隔离。在仓库根目录运行以下本机 PowerShell 示例，变量只在当前进程和子进程中使用。

```powershell
$batch = 'qa-' + [guid]::NewGuid().ToString('N')
# 本机示例。其他位置按当前电脑的临时根约定调整 $scratch。
$scratch = Join-Path (Split-Path -Parent (Get-Location).Path) 'agent/codex/temp/Ifscape'
$job = Join-Path $scratch $batch
$reports = Join-Path (Get-Location).Path "reports/local/$batch"
New-Item -ItemType Directory -Path $job | Out-Null
$env:TMPDIR = $env:TEMP = $env:TMP = $job
```

保留已有用户改动。付费、私人账户、对外发布、系统级配置和破坏性操作需人类授权。可按可验证的功能阶段提交本地 Git。

## 文件管理与版本收尾

<a id="session-closeout"></a>

### 运行、交接与退出

- **启动**　区分本批临时测试、交给人试玩和明确常驻的服务。按需在本地记下任务、工程副本、版本、实际会话、进程启动信息、端口、产物与停止方法。并行验证用独立输出，避免后台重负载干扰人的试玩。发现写入冲突先核对版本和人工改动。
- **交接**　人或其他 Agent 接手时，说明控制权、入口、留用原因、未完成项和退出办法。只停止本任务仍有权管理的实例，保留已交接的试玩、共享服务、用户浏览器及未保存内容。
- **退出**　临时网页验证用有期限的服务或由测试负责关闭。普通 `serve` 和交互式 Web 试玩关页后仍可能运行。成功、失败、超时和取消都要收尾。优先用对应会话的正常关闭方式，核对进程实际退出、监听释放与登记状态。重试前核对路径、启动时间和会话归属，不能仅凭 PID、程序名或端口操作。无法确认时保留并报告。具体行为见[工程管理指南](docs/PROJECT_MANAGEMENT.md)。

### 本地数据与路径

- **长期数据**　反馈原件、提案、玩家决定和正式存档由用户保管。禁止当缓存清理，不随工程提交、测试报告、离线资料或发行包分发。迁移、合并、清理旧数据各自需要明确授权。
- **v0.3.0 路径约定**　新版本默认把长期数据放在引擎根目录下的 `userdata/`。支持整体换根，也支持按用途单独设置。反馈、存档、Studio 个人设置、编译、缓存、临时文件、报告、独立验收、发行和外置游戏位置见[文件位置](docs/LOCATIONS.md)。本机路径不硬编码进产品、共享工程或发行包。不通过更改全局环境变量或创建目录联接实现。
- **清理保护**　`userdata/` 由 Git 忽略。本机配置和长期数据均需单独保留。清理缓存、清理忽略项、替换或删除工作区前，核对实际路径和重叠关系，保护所有自定义长期目录及唯一副本。切换目录不自动搬迁。新版本不默认向系统应用数据目录写入若境持久数据。
- **历史版本**　v0.2.0 仍使用 `%LOCALAPPDATA%\Ifscape\`。保留当前原件及读写路径。CLI 的 `--store` 只作用于当前反馈命令，不会改变双击 EXE 的保存位置。测试请用隔离的玩家数据目录和 `--store "$job/feedback"`，勿用真实目录做迁移演练。

<a id="storage-closeout"></a>

### 构建与临时文件

- **盘点范围**　盘点外部工作区前先核对创作者指定的根目录及其中的本机 `AGENTS.md`。首次枚举子树前应用排除规则，避免通过直接路径、链接或缓存把排除内容重新纳入。新旧安装、同 ID 不同副本、资料与历史输出均按[存量管理原则](docs/PROJECT_MANAGEMENT.md#inventory)核对。只读发现不授予迁移、运行或删除权限。
- **分清归属**　游戏工程保留源码、资源、制作脚本、许可、场景、回放和测试。编译、试玩、导出与测量使用各自的可配置路径。新一轮日常试玩只维护当前入口，比较时另设批次，分享或正式交付再保留所需 ZIP。现有打包命令会同时生成目录、ZIP 和清单，临时验证显式指定隔离的输出目录。保留已有项目入口和数据，解压到新的空目录，避免同名目录嵌套。
- **分工与统计**　开发者负责本批生成物，规划师负责独立验收和跨批次核对。每版在本地收尾记录中分列引擎仓库、工作包、外部游戏工程的文件数和字节数。区分工具链、构建、试玩与导出、报告、工程内容及 Git 数据，嵌套项目不重复相加。注明统计口径、清理前后变化、保留原因和下次可处理条件。散列相同只说明内容相同，不能直接计为可回收空间。
- **清理前复核**　核对实际绝对路径、进程、引用、配置和本地修改。展开目录逐文件比对对应 ZIP、清单与散列，检查额外文件及嵌套的 `userdata`。候选工作包另核对取代版本、重建来源和启动脚本。跳过链接、目录联接、仍被引用的内容和归属不明的文件。按已获授权的范围逐项处理，复查保留包、入口和数据。历史发行物仍按下方归档规则处理。

- 日常开发复用 `build/<游戏 ID>/<平台>/` 的增量缓存，保留 `.tools/` 和 `.deps/`。干净构建、并行验证、旧版本对照和发行候选各用独立批次。仅设置 `TEMP` 无法隔离构建、报告和打包输出。
- 独立构建显式传 `--build-dir "$job/build/<游戏 ID>/<平台>"`，打包另传 `--dest "$job/dist"`。日常报告和抓帧用 `--report`、`--out` 放到 `$reports/<游戏 ID>/<平台>/`，每条路线单独命名。合集的 `build` 与 `collect` 共用同批 `--work`、`--dest`、`--reports`，测试的 `--dist` 指向该批 `--dest`。不得用已发布目录试打包。
- 每个阶段结束时检查本批临时目录、构建和 `reports/local/`。按[会话收尾规则](#session-closeout)核对使用者，保留必要录制、失败样本及待交付文件。验证完即清理本批无用的解包副本、逐帧图、日志及一次性构建目录，包含其中的 PCH、OBJ、LIB。仍用于验收、比较或打包的批次留到最后一次使用后再清理。
- 每次版本收尾核对 `build/`、`dist/`、`reports/` 和任务目录的占用，记录本次回收量、保留项及原因。不得按 `qa`、`final` 等名称猜测归属或清空共享目录。清理前核对实际路径、批次和最终包的散列。既有版本的交付物与唯一副本不参与自动清理。

### Git 与正式归档

- **GitHub 历史**　首次推送前按用户决定从历史中移除了 `reports/` 和根目录 `ACCEPTANCE.md`，保留各次提交及版本标签。查看历史源码可用同名标签或[提交号对照表](docs/HISTORY.md)。原始 Git 备份在本机 `reports/git-archive/`，核验旧发行清单时单独恢复，勿覆盖当前工作区。
- **历史保护**　长期保留 Git 历史和版本标签、各版发行清单与校验值、正式开发报告、独立验收报告及原图。不要为瘦身重写历史、移动标签或批量取消跟踪。
- **完整发行包**　长期只留最近一个通过独立验收并经用户试玩确认的正式版。新版本开发、打包和验收期间保留原有交付物。另行保留仍被升级对照或离线重建引用的具体文件，例如发行测试引用的 v0.1.1 DevKit 和旧玩家 ZIP。检查引用时也要核对工作包、文档和外部工程。
- **旧版收尾**　核对新包可独立使用、旧版标签和重建所需的外置项目及依赖可用后，在用户明确授权范围内逐项清理可重建的旧包与解压副本。仍用于回归对照的原包和唯一副本继续保留。v0.1.0 文件直接位于 `dist/` 根目录，逐项核对清单，禁止清空根目录。需要旧版时从对应标签在隔离目录重建，不能假定重建包与原包散列相同。
- **两类报告均留本地**　开发自测在 `reports/local/<批次>/` 形成过程数据，需保留的正式开发报告放到 `reports/v<版本>/`。独立验收放在 `reviews/Ifscape-v<版本>-review/`。所有版本的报告连同摘要、清单、图片、日志和录像均在本地保管。不要强制添加被忽略的文件。需要长期复用的结论和复现方法写入文档或测试。
- **Git 边界**　保留源码、必要素材与许可、生成脚本、通用测试与回放、文档及 `memory/`。将影响下一步的结论提炼到文字记忆。值得常规复测的最小用例转入 `tests/` 或项目测试目录。提交前检查文件清单、二进制大小和用途。
- **发布流程**　v0.2.0 起按[本地导出流程](docs/EXPORT.md)指定同批开发报告、发行目录和共享依赖。保留原图与校验，禁止为跑通导出临时提交报告。旧版复现沿用对应标签的流程，在副本中进行。
- **本地发行**　沿用仓库内 `dist/v<版本>/` 归档平台包、源码包、完整离线验收包（报告、原图与数据）、清单和 SHA-256。保持版本化文件名。相同工具链的离线依赖按工具链版本与内容散列复用，记录位置和校验值，确保可离线恢复。
- **本地保留**　新版本的正式开发报告、独立验收和发行包不放入源码包，不纳入临时清理。全新克隆不会带回这些文件。重建或替换工作区前，先核对并保留本地唯一副本。
- **交付检查**　发布前核对清单和散列，独立解压验证启动、回放、离线报告链接与图片，确认交付物脱离临时目录仍可用。归档核验通过后再清理本批暂存副本。未完成时保留必需输入并在交接记录中写明位置及下次清理条件。

## 项目地图与架构

| 位置 | 用途 |
|---|---|
| [公共头文件](engine/include/ifscape/ifscape.hpp) | 游戏只需要的 API、默认字段和单位 |
| [engine/src](engine/src/) | `core` 世界与会话、`physics`、`audio`、`render`、`platform`。共享 GLSL 在 `engine/assets/shaders` |
| [games](games/) | `tide` 与 `vale` 是 C++ 示例。[云笺驿站](games/skyway/) 是纯 Lua，[潮汐花园](games/tidal/) 混用 C++ 和 Lua |
| [templates](templates/) | [2D 收集](templates/2d/src/game.cpp)、[3D 点灯](templates/3d/src/game.cpp) 和 [Lua 节拍接力](templates/lua/README.md) |
| [Studio](studio/README.md) | 本机 Web 工作台、可选协作、场景与参数编辑、回看与动态对照。`python ifscape.py studio open skyway` |
| [tools](tools/) | CLI、CMake 调度、离线依赖、字形、程序化建模、启动器和打包 |
| [tests](tests/) · [记忆](memory/PROJECT.md) | 可复用的测试与跨会话交接。开发报告放在 `reports/`，独立验收放在 `reviews/` |
| `third_party/` · `LICENSES/` | 随库依赖与授权。`.tools/`、`.deps/`、`build/`、`dist/` 是本地生成目录 |

CMake 一次链接一个 `ifscape_game`。有 C++ 源文件时由游戏实现 `ifscape::createGame()`，纯脚本项目使用引擎提供的空对象。平台层宿主驱动 `Runtime`，当前 `Session` 持有世界、游戏对象、脚本、物理和资源。核心不引用项目 ID、剧情或胜利规则。详见 [ARCHITECTURE](ARCHITECTURE.md) 和 [DECISIONS](DECISIONS.md)。

## 快速开始和常用命令

已配好工具时，从仓库根目录先执行上方「在这台机器上」的批次初始化，再在同一 PowerShell 进程中运行下列示例。首次安装见 [README](README.md) 或 [离线安装](docs/DEVKIT.md)。

```powershell
git status --short
python ifscape.py list --json
python ifscape.py validate tide --json
python ifscape.py build tide --tests --json
python ifscape.py test tide --no-build --headless --report "$reports/tide/windows/test.json" --json
python ifscape.py inspect tide --script win.json --select /state/phase --select /frame --report "$reports/tide/windows/win.json" --json
python ifscape.py screenshot vale -p web --script shortcut.json --out "$reports/vale/web/glide.png" --report "$reports/vale/web/glide.json"
python ifscape.py benchmark vale --script shortcut.json --render --frames 600 --report "$reports/vale/windows/benchmark.json" --json
```

`--json` 输出一行 UTF-8。0 表示成功，1 表示执行或断言失败，2 表示用法错误。优先查看 `ok`、`error`、`errors` 和 `cases[].report`，用 `--select` 限制上下文。默认自动增量构建。改完资源或代码先更新构建，再用 `--no-build`。完整参数见 [CLI](docs/CLI.md)。

## 新游戏和核心 API

外部游戏目录由使用者指定，可放在任意合适位置。本机未另行指定时，新建外部游戏优先放在开发目录的 `ifscape_games/` 下。已有项目沿用实际路径。引擎、构建与测试不得要求固定盘符、目录名或与引擎同级。

1. `python ifscape.py new garden --template 3d --title "小园"`。纯 ID 放在 `games/`，外置项目可用 `python ifscape.py new "$gamesRoot/小园" --id garden --template 3d`，其中 `$gamesRoot` 由调用者指定。后续以 ID 或目录调用。每个项目使用独立 ID 以隔离存档和构建。
2. 在 `game.json` 设设计宽高、入口场景、种子、参数和预加载文件。`scenes/*.json` 定义相机、光照、平铺预制体与实体。场景实体用数组，`inspect` 输出用 ID 索引。格式见 [CONTRACT](docs/CONTRACT.md)。
3. 在 `src/*.cpp` 或 `game.json` 指定的 Lua 入口实现 `start/update/afterPhysics/draw/stop`。每步 1/60 秒，`update` 处理输入和速度，`afterPhysics` 读接触和更新任务，`draw` 仅提交 UI，可能重复调用或被跳过。用 `ctx.state` 暴露目标与进度，`state.entities[id]` 关联可拾取对象。见 [C++ API](docs/API.md)、[Lua API](docs/SCRIPT_API.md)与[热重载](docs/SCRIPTING.md)。
4. `art/` 保留生成代码，`assets/` 存 PNG、GLB / glTF、WAV 等成品。`asset model` 检查模型，`asset unpack` 拆出 glTF，`asset atlas` 生成图集。用 [共享几何与骨骼工具](tools/ifscape_art/) 制作素材，记录来源及许可。见 [ASSETS](docs/ASSETS.md)。
5. 用真实输入替换模板的 `tests/*.json`。给初始、过程中断、胜败和重开各留可断言状态。在 `README.md` 写下操作、目标和资源制作命令。

## 修改与验证

- 动手前先跑项目现有回放，在本批报告目录按游戏、平台和路线分别保存 `before.json`。修改后同种子、同输入另存 `after.json`。用 `compare A.json B.json --simulation --json` 对照完整模拟结果，用 `--select /state` 缩小范围。检查热重载时使用默认比较，保留 `/generation`，用 `compare A.png B.png --mean-rgb 1` 检查画面。容差按场景确定。
- `run garden` 交互运行。原生测试宿主 F3 显示性能，F5 重载数据、场景与着色器。`live garden --start --paused`、`live garden --select /frame`、`live garden --close` 操作同一进程。`run garden --record "$reports/garden/windows/try1.json"` 录制新文件。浏览器测试宿主 `?record=1` 后按 F9。见 [LIVE](docs/LIVE.md)。
- 日常测试用 `test garden` 和 `test garden -p web`。核心改动增加 C++ 检查并跑 `build garden --tests`。工具改动运行 `python -m unittest discover -s tests/cli -v`。图形改动需实际帧与重载测试。详见 [TESTING](docs/TESTING.md)。
- 单包示例为 `package garden -p windows --dest "$job/dist"`，Web 改用 `-p web`。验证本批 ZIP，核对清单、启动和退出、存档与资源释放。默认正式游戏。共创加 `--dev`，回放与控制用 `--test-host`，三者使用各自的构建和交付目录。合集有专门的 `tools/release.py`。所有命令经 `python ifscape.py` 或 `.\ifscape.cmd` 进入，验收与美术脚本单独运行。

## 常见问题与限制

- `stale_build` 表示这份产物未通过版本检查。移除 `--no-build` 后重建。`overlap` 表示脚本、截图或报告路径冲突。最后一帧请使用与脚本中间帧不同的文件名。
- 按钮命中用 `ctx.clicked(rect)` 或 `input.mousePressedIn(rect, "RIGHT")`，拖动读 `drag` 和最新 `mouse`。物理变更在下次未冻结的物理步同步。复用实体 ID 会获得新的物理实例。
- 修改输入、物理或生命周期后，执行 `python tests/runtime_edges.py`，重新打包后执行 `python tests/input_edges.py --dist 测试宿主目录`。完整六端兼容性及旧版对照见[测试流程](docs/TESTING.md)。
- Web 空白时先检查是否通过 HTTP、Wasm MIME、资源大小写和 WebGL 2。首次手势前没有音乐。浏览器存档随来源变化。
- 中文缺字时将字符写入 `assets/glyphs.txt` 后重新构建。`--set` 在启动后执行，已经复制到成员的启动参数要改数据再重载。
- 构建归属不符时换空 `--build-dir`。打包目录有本地修改时换 `--dest`。不要清理无关目录。关闭 `live` 后再链接同名程序。
- 当前为单机桌面键鼠、小型场景、基础碰撞体和单个方向光。完整范围见 [KNOWN_ISSUES](KNOWN_ISSUES.md)，结果见[开发交接](memory/DEVELOPER.md)，后续方向见 [ROADMAP](ROADMAP.md)。
