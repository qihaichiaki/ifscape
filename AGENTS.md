# Ifscape Engine · AI 接手指南

若境 v0.1.1 以 C++20、JSON 和可重放输入开发游戏。Windows 原生与浏览器共用逻辑和资源。先读这页，按任务取一份专题文档。人类体验请先看 [README](README.md)。最近完成与待办见 [开发状态](DEVELOPMENT_STATUS.md)。

升级指南见[修复对照](reports/v0.1.1/FIXES.md)。切换版本后每个平台先普通 `build` 一次。已有游戏保留 ID 和数据，验证后再更换发行包。独立验收项目 `LumenRelay` 保持仓库外部，验证只用副本。保留原版标签、`dist/` 已有发行文件和 `reports/` 已交付证据。

## 在这台机器上

仓库 `D:\dev\ifscape`，PowerShell。Codex 创建的临时脚本、测试副本和调试日志放在 `D:\dev\agent\codex\temp\Ifscape\<任务>\`。按任务建立独立目录，避免覆盖。可在当前进程设置临时目录。

```powershell
$job = Join-Path 'D:\dev\agent\codex\temp\Ifscape' ('qa-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $job | Out-Null
$env:TMPDIR = $env:TEMP = $env:TMP = $job
```

正式源码、依赖、构建和报告遵循项目目录。保留已有用户改动。付费、私人账户、对外发布、系统级配置和破坏性操作需人类授权。可按可验证的功能阶段提交本地 Git。

## 项目地图与架构

| 位置 | 用途 |
|---|---|
| [公共头文件](engine/include/ifscape/ifscape.hpp) | 游戏只需要的 API、默认字段和单位 |
| [engine/src](engine/src/) | `core` 世界与会话、`physics`、`audio`、`render`、`platform`。共享 GLSL 在 `engine/assets/shaders` |
| [games](games/) | `tide` 是 2D、`vale` 是 3D。每个项目自带游戏逻辑、数据、素材、制作脚本与测试 |
| [templates](templates/) | [2D 收集](templates/2d/src/game.cpp) 和 [3D 点灯](templates/3d/src/game.cpp) 最小项目 |
| [tools](tools/) | CLI、CMake 调度、离线依赖、字形、程序化建模、启动器和打包 |
| [tests](tests/) · [reports](reports/) | C++ 核心、Python 工具与实机验收。`reports/local` 放日常结果，版本目录保留已交付证据 |
| `third_party/` · `LICENSES/` | 随库依赖与授权。`.tools/`、`.deps/`、`build/`、`dist/` 是本地生成目录 |

CMake 一次链接一个 `ifscape_game`，由游戏实现 `ifscape::createGame()`。平台层宿主驱动 `Runtime`，当前 `Session` 持有世界、游戏对象、物理和资源。核心不引用项目 ID、剧情或胜利规则。详见 [ARCHITECTURE](ARCHITECTURE.md) 和 [DECISIONS](DECISIONS.md)。

## 快速开始和常用命令

已配好工具时直接从仓库根目录执行。首次安装见 [README](README.md) 或 [离线安装](docs/DEVKIT.md)。

```powershell
git status --short
python ifscape.py list --json
python ifscape.py validate tide --json
python ifscape.py build tide --tests --json
python ifscape.py test tide --no-build --headless --json
python ifscape.py inspect tide --script win.json --select /state/phase --select /frame --json
python ifscape.py screenshot vale -p web --script shortcut.json --out reports/local/glide.png
python ifscape.py benchmark vale --script shortcut.json --render --frames 600 --json
```

`--json` 输出一行 UTF-8。0 表示成功，1 表示执行或断言失败，2 表示用法错误。优先查看 `ok`、`error`、`errors` 和 `cases[].report`，用 `--select` 限制上下文。默认自动增量构建。改完资源或代码先更新构建，再用 `--no-build`。完整参数见 [CLI](docs/CLI.md)。

## 新游戏和核心 API

1. `python ifscape.py new garden --template 3d --title "小园"`。纯 ID 放在 `games/`，外部目录可用 `new "D:\games\小园" --id garden --template 3d`。后续以 ID 或目录调用。每个项目使用独立 ID 以隔离存档和构建。
2. 在 `game.json` 设设计宽高、入口场景、种子、参数和预加载文件。`scenes/*.json` 定义相机、光照、平铺预制体与实体。场景实体用数组，`inspect` 输出用 ID 索引。格式见 [CONTRACT](docs/CONTRACT.md)。
3. 在 `src/*.cpp` 实现 `Game::start/update/afterPhysics/draw/stop`。每步 1/60 秒，`update` 处理输入和速度，`afterPhysics` 读接触和更新任务，`draw` 仅提交 UI，可能重复调用或被跳过。用 `ctx.world.get/find/create/destroy` 改对象，`ctx.state` 暴露目标与进度，`ctx.random` 产生可重现的随机数。见 [有可编译例子的 API 指南](docs/API.md)。
4. `art/` 保留生成代码，`assets/` 存 PNG、GLB / glTF、WAV 等成品。`asset model` 检查模型，`asset unpack` 拆出 glTF，`asset atlas` 生成图集。用 [共享几何与骨骼工具](tools/ifscape_art/) 制作素材，记录来源及许可。见 [ASSETS](docs/ASSETS.md)。
5. 用真实输入替换模板的 `tests/*.json`。给初始、过程中断、胜败和重开各留可断言状态。在 `README.md` 写下操作、目标和资源制作命令。

## 修改与验证

- 动手前先跑项目现有回放，保存 `--report reports/local/before.json`。修改后同种子、同输入另存 `after.json`。用 `compare A.json B.json --simulation --json` 对照完整模拟结果，用 `--select /state` 缩小范围。检查热重载时使用默认比较，保留 `/generation`，用 `compare A.png B.png --mean-rgb 1` 检查画面。容差按场景确定。
- `run garden` 交互运行。原生 F3 显示性能，F5 重载数据、场景与着色器。`live garden --start --paused`、`live garden --select /frame`、`live garden --close` 操作同一进程。`run garden --record reports/local/try1.json` 录制新文件。浏览器 `?record=1` 后按 F9。见 [LIVE](docs/LIVE.md)。
- 日常测试用 `test garden` 和 `test garden -p web`。核心改动增加 C++ 检查并跑 `build garden --tests`。工具改动运行 `python -m unittest discover -s tests/cli -v`。图形改动需实际帧与重载测试。详见 [TESTING](docs/TESTING.md)。
- 发布用 `package garden -p windows`、`package garden -p web`。验证 `dist/v0.1.1/` 中的 ZIP，核对清单、启动和退出、存档与资源释放。合集有专门的 `tools/release.py`。所有命令经 `python ifscape.py` 或 `.\ifscape.cmd` 进入，验收与美术脚本单独运行。

## 常见问题与限制

- `stale_build` 表示这份产物未通过版本检查。移除 `--no-build` 后重建。`overlap` 表示脚本、截图或报告路径冲突。最后一帧请使用与脚本中间帧不同的文件名。
- 按钮命中用 `ctx.clicked(rect)` 或 `input.mousePressedIn(rect, "RIGHT")`，拖动读 `drag` 和最新 `mouse`。物理变更在下次未冻结的物理步同步。复用实体 ID 会获得新的物理实例。
- 修改输入、物理或生命周期后，执行 `python tests/runtime_edges.py`，重新打包后执行 `python tests/input_edges.py --dist 发行目录`。完整六端兼容性及旧版对照见[测试流程](docs/TESTING.md)。
- Web 空白时先检查是否通过 HTTP、Wasm MIME、资源大小写和 WebGL 2。首次手势前没有音乐。浏览器存档随来源变化。
- 中文缺字时将字符写入 `assets/glyphs.txt` 后重新构建。`--set` 在启动后执行，已经复制到成员的启动参数要改数据再重载。
- 构建归属不符时换空 `--build-dir`。打包目录有本地修改时换 `--dest`。不要清理无关目录。关闭 `live` 后再链接同名程序。
- 当前为单机桌面键鼠、小型场景、基础碰撞体和单个方向光。完整范围见 [KNOWN_ISSUES](KNOWN_ISSUES.md)，结果见 [ACCEPTANCE](reports/v0.1.1/ACCEPTANCE.md)，后续方向见 [ROADMAP](ROADMAP.md)。
