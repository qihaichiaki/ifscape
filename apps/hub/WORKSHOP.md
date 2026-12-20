## 第一次启动

1. 把整个工作包解压到可写位置，保留同层的 **Ifscape.exe**、**Ifscape.Cli.exe**、**Engine** 和 **Runtime**。尽量选短路径，避免 Windows 旧工具的路径长度限制。
2. 双击 **Ifscape.exe**，点「开发环境」查看每项工具的状态，再点「校验安装」。校验按本地清单检查文件，只报告问题，不替换文件。
3. 想先看看成品，选「内置游戏 → 咕噜 · A Flying Minnow」，点「Windows 原生试玩」。按住空格或鼠标左键让小鱼鼓腮，松开吹出泡泡，划过泡泡奏出声音。按 **F8** 暂停标记。本局游戏存档仅保留到退出。
4. 选择「新建工程 → 示例工程 → 第三人称运动」，填一个新名字，确认父目录，点「创建并打开工作台」。新建的独立副本会出现在「我的工程」。按 **Ctrl + O** 也可以打开其他可信工程的 `game.json`。打开工程会运行其中的构建代码和脚本。
5. 「Windows 工作台」用浏览器显示 Studio 界面，使用原生 Windows 播放器运行游戏。按 **F5** 运行，**F8** 暂停并标记画面，**Shift + F5** 停止。若要在同一工程中检查 Web 版本，从「文件 → 关闭工作台」返回工程库，改选「Web 工作台」。原生精简包只显示 Windows 入口。

默认工程库为工作包旁的 `Projects`。例如 `创作\Ifscape\Ifscape.exe` 创建的工程会保存在 `创作\Projects`。可以在「开发环境」另选新建工程的父目录。已创建的工程位置保持不变。

### 系统工具

| 要做的事 | 需要准备 |
| --- | --- |
| 启动 Hub 和 CLI | Windows x64、.NET Framework 4.x。已附带 Python 和 Python 依赖 |
| 使用随包 Lua 播放器 | Windows 需支持 OpenGL 4.3 或若境的 Direct3D 12 路径。Web 预览需要支持 WebGL 2 的 Edge 或 Chrome |
| Studio 工作台 | 系统浏览器及对应平台的播放器或编译环境 |
| 编译 Windows C++ 游戏 | Visual Studio Installer 的「使用 C++ 的桌面开发」，勾选 MSVC x64、带 DXC 的 Windows SDK 和 CMake 工具 |
| 编译 Web C++ 游戏 | 带 Web SDK 的工作包、CMake 3.22+ 和 Ninja。可使用 Visual Studio 中的 CMake 工具 |
| 从 Blender 源文件导出 | 自备 Blender，参考 [Blender 导入说明](../../docs/blender.md)。运行随包示例无需 Blender |

纯 Lua 工程在 `game.json` 指定 `script` 入口，例如 `assets/scripts/main.lua`，且 `src` 下没有 `.cpp`。已随包提供对应平台播放器时，试玩、测试和导出直接复用它。脚本与素材更新时会重新核对并打包内容。加入 C++、运行引擎自身的 `build --tests` 或未附该平台播放器时，需要本机编译工具。运行游戏回放请用 `test`。

浏览器不在常见位置时，可在当前 PowerShell 将 `$env:IFSCAPE_BROWSER` 设为其完整路径。需要外置 CMake 与 Ninja 时，可把可执行文件目录加入当前窗口的 `PATH`，从该窗口启动若境中心。检查通过说明已找到依赖，实际运行还会用到本机图形驱动。

编译 Windows 源码时，若境会从 Windows 10/11 SDK 查找 `x64\dxc.exe`。用 `.\Ifscape.Cli.exe hub doctor --require windows-cpp --json` 查看路径与版本。若缺失，在 Visual Studio Installer 中补装含 DXC 的 SDK。已安装独立工具时可将 `$env:IFSCAPE_DXC` 设为 `dxc.exe` 的完整路径，再在同一窗口运行命令。随包 Lua 播放器已嵌入着色器，试玩和导出不需要本机 DXC。图形设备的选择见[Windows 渲染路径](../../docs/build.md)。

### Windows 显卡与实际渲染路径

「作品设置 → Windows 渲染器」默认选「自动」。同一份游戏会在运行的电脑上选择设备。符合 Direct3D 12 要求、支持 DXR 1.1 的非统一内存显卡优先使用 `d3d12`，其余设备走 OpenGL 4.3（`gl43`）。Windows 不再提供 OpenGL 3.3。显式选择 Direct3D 12 需要功能级别 12_0、Shader Model 6.6 和资源绑定层级 3。显式选择失败时会报错。

将下面的路径改成自己的工程。在工作包根目录运行，查看 `device.requested` 中的设置和 `device.path` 中实际启用的路径。

```powershell
.\Ifscape.Cli.exe inspect '..\MyGame' -p windows --render --select /resources/gpu/device/path --json
```

临时排查兼容性可在命令中加 `--renderer gl43` 或 `--renderer d3d12`，无需修改工程。老工程若保留 `"windowsRenderer": "gl33"`，请先备份 `game.json`，将该项改为 `"auto"`，再重新打开并构建。图形驱动由本机提供，校验安装通过后仍需实际试玩。

## 选择起点

在工作包根目录运行 `.\Ifscape.Cli.exe hub templates --json`，可以直接查看每种起点的维度、语言、入口、场景、回放和指南。`compilerFree` 列出当前工作包无需另装编译器的平台，`requirements` 列出特定示例额外需要的平台和显卡能力。这条命令只读随包内容，无需遍历个人工程库，也不检测当前 GPU。

用[离线参考](../../docs/guide.md)查找当前版本的命令、Lua 调用和场景字段。示例来自随包文档和模板。`source` 和 `at` 的文件位置以 `Engine` 目录为准。

```powershell
.\Ifscape.Cli.exe guide 角色 落脚 --limit 3 --json
.\Ifscape.Cli.exe guide --detail lua:footing3D --json
.\Ifscape.Cli.exe guide --detail doc:template/optics --json
.\Ifscape.Cli.exe guide --detail "cli:asset partition" --json
.\Ifscape.Cli.exe guide --check --json
```

| 想做什么 | 新建时选择 | 命令行模板名 |
| --- | --- | --- |
| 从简洁场景起步 | 基础模板 2D 或 3D | `basic2d`、`basic3d` |
| 调整角色动作和相机 | [第三人称运动](../../templates/locomotion/README.md) | `locomotion` |
| 观察玻璃折射和焦散 | [星仪陈列室](../../templates/optics/README.md) · Windows · 需独显 DXR 1.1 | `optics` |
| 学习 C++ 游戏逻辑 | 星点收集、三盏灯 | `2d`、`3d` |
| 学习 Lua 控制与动作 | 节拍接力、平台动作、[云桥信使](../../templates/thirdperson/README.md) | `lua`、`platformer`、`thirdperson` |
| 拆解角色表情和程序化美术 | [咕噜](../../examples/minnow/README.md)、云笺驿站 | `minnow`、`skyway` |

在第三人称运动中，按 **W** 向前走上台阶，按住 **Shift** 加速，**空格** 跳跃，**F** 出拳。按 **Tab** 观察移动数据。更多键鼠和手柄操作见[操作说明](../../templates/locomotion/PLAY.md)。人物与动作使用 Quaternius 的 CC0 资源，工程保留[素材来源和重建步骤](../../templates/locomotion/art/SOURCE.md)，导出的玩家包附有 [NOTICE.txt](../../templates/locomotion/NOTICE.txt)。

星仪陈列室固定使用 Windows Direct3D 12。请先确认独立显卡支持 DXR 1.1，再从「新建工程 → 示例工程」创建副本，按[操作说明](../../templates/optics/PLAY.md)观察光学效果。使用集成显卡或面向 Web 创作时，建议先选基础 3D 场景。

新建时会复制示例并分配独立存档 ID。请修改新工程，保留 `Engine` 内的原例。学习资料包括 [场景](../../docs/scenes.md)、[角色](../../docs/character3d.md)、[形态键](../../docs/morph3d.md)、[导航](../../docs/navigation3d.md)、[材质](../../docs/materials.md)、[光照](../../docs/lighting.md)、[声音](../../docs/audio.md) 和 [Studio 三维编辑](../../docs/studio-3d.md)。资料中的 `python ifscape.py` 在工作包根目录可换成 `.\Ifscape.Cli.exe`，引用引擎自带示例时使用 `.\Engine\examples\…`。

## 从已有作品开始独立试验

先在工作台保存草稿。回到工程库选中作品，点「从此新建」，填写名称与父目录，再点「核对复制内容」。检查包含项、遗漏项、体积和新存档 ID，特别留意美术原件、授权和自定义插件。取消勾选 `art` 会跳过该目录中的全部内容。出现中途修改提示时请重新核对。

点「创建独立工程」后会选中新作品，打开工作台之前不会运行工程代码。新游戏的存档与原作分开，原来的反馈、工作台历史和 Git 仓库不会进入新工程。命令行使用 `.\Ifscape.Cli.exe new '..\蓝港 试验' --from '..\MyGame' --preview --json`。[完整复制范围与确认命令](../../docs/build.md#用现有工程启动独立试验)。

## 构建与导出

第一次交付前，先保存工作台草稿，在「我的工程」选择游戏，点名称旁的「作品设置」。可以用自己的 PNG 或 JPEG 设置程序图标、工程库封面，调整设计分辨率，启用 F11 全屏切换或 F10 截图。调整作品名称会保留存档 ID 和文件夹。预览并保存后可「撤销上次保存」，原稿备份位置在下方详情里。重新打开工作台检查布局，或从设置页直接进入「构建与导出」。[命令行设置和恢复说明](../../docs/build.md#作品设置)。

1. 在 Studio 保存改动。回到工程库，选择你的工程，点「构建与导出」。核对来源路径、存档 ID 和随包说明。玩家操作指南写在 `PLAY.md`，需要随包的署名写在根目录 `NOTICE.txt`。详见[随包文件范围](../../docs/build.md#导出前检查玩家说明和署名)。
2. 选择 Web 或 Windows x64。正式版关闭开发和测试接口，正常保存进度。共创体验版允许按 F8 留下反馈，存档只保留到本次游戏关闭。
3. 选择导出父目录，点「构建并导出 ZIP」。每次都会新建一个子目录，保留以前的同名包。默认同时生成 ZIP、展开后的游戏和校验清单。只需交付压缩包时，勾选「仅导出 ZIP 和校验清单」以节省磁盘空间。
4. 结果卡片显示构建和打包耗时。点「打开所在目录」核对文件，或点「复制 ZIP 路径」交给验收者。构建失败时点下方「查看详情」读取错误和修复建议。

若对方已有完整的 Windows 正式版 ZIP，且两次交付都来自可信的本机工作流程，可用 [差异更新](../../docs/build.md#从旧版-zip-还原新版) 生成 `.ifpatch`。接收端用旧 ZIP 还原新 ZIP，旧版和存档保持原样。

独立解压的 Windows 正式版默认把存档放在游戏旁的 `userdata\saves\游戏ID`，关联引擎后会跟随它的路径设置。Web 正式版按浏览器、站点及游戏 ID 保存进度，切换端口会切换存档。共创体验版的反馈默认位于 Windows 游戏的 `userdata\feedback` 或浏览器下载目录，分享反馈前请检查其中的画面和操作记录。

## 从 PowerShell 或 Agent 创作

在含有 `Ifscape.Cli.exe` 的文件夹打开 PowerShell。用 `--json` 取得结构化结果，用 `--help` 查看选项。先核对当前工作包的 `luaPlayers` 平台清单，再建立一个工程。以下命令以 Windows 为目标。

```powershell
$cli = ".\Ifscape.Cli.exe"
& $cli hub verify --json
$catalog = & $cli hub templates --json | ConvertFrom-Json
$catalog.templates | Select-Object template, language, dimension, compilerFree
& $cli hub doctor --require windows --json
& $cli hub doctor --require studio --json
$created = & $cli hub create "我的飞鱼" --template minnow --json | ConvertFrom-Json
if (-not $created.ok) { throw $created.error.message }
$game = $created.path
& $cli validate $game --json
& $cli build $game -p windows -j 3 --json
& $cli test $game -p windows --render -j 3 --json
& $cli run $game -p windows --dev
& $cli studio open $game --target windows -j 3
& $cli hub export $game -p windows -j 3 --dest .\dist --json
```

只需要 ZIP 和清单时，为 `hub export` 增加 `--zip-only`。返回的 `archive` 是 ZIP 路径，`directory` 为 `null`。详细耗时见 `work`，可对照[构建与交付](../../docs/build.md)排查瓶颈。

随附 Lua 播放器的工作包中，`new` 和 `hub create` 默认创建 3D Lua 基础场景。纯源码版的默认模板分别是 `2d` 和 `basic2d`。自动化时建议显式传入 `--template`。

想把场景中的实体做成[可复用预制件](../../docs/prefabs.md)，可以在一份新的三维基础场景中试试。以下命令会保留场景，另存一个新文件。返回的 `declaration` 可以写入场景的 `prefabs`，已有同名文件会停止写入。

```powershell
$scene = & $cli hub create "预制件练习" --template basic3d --json | ConvertFrom-Json
if (-not $scene.ok) { throw $scene.error.message }
& $cli asset prefab $scene.path --entity cube --out assets/reusable/cube.prefab.json --json
```

「第三人称运动」工程的 `assets/actor.graph.json` 定义了动作切换。修改后用 `test` 运行工程回放，并在工作台检查过渡姿势。详见[动作图](../../docs/animation_graph3d.md)。

Agent 需要逐帧检查时，用 `live $game --dev --start --hidden --paused --json` 单独启动一个 Windows 调试窗口。开始后可在「试玩会话 → Windows」查看状态。普通「Windows 原生试玩」不会接受这类控制请求。使用[工作台的观察协议](../../docs/studio-3d.md)，`observe` 传空 `query` 并设置 `gameOnly` 为 `true`，就能取得包含游戏界面的画面。完成后执行 `live $game --dev --close --json` 关闭调试实例。

`hub library --json` 列出工程和示例，`hub remember $game --json` 将已有工程加入最近列表。重开 PowerShell 时先重新设置 `$cli`，把 `$game` 设为已有工程的完整路径。`hub doctor --require` 可分别检查 `windows`、`web`、`studio-windows`、`studio-web`、`web-test`、`windows-cpp`、`web-cpp` 或 `art`。纯 Lua 试玩无需通过 C++ 编译检查。

命令行默认使用 Windows 工作台，`hub doctor --require studio` 与 `studio-windows` 检查同一组依赖。打开 Web 工作台需显式传入 `--target web`。需要 Web 版本且当前工作包提供对应工具时，可继续。

```powershell
& $cli hub doctor --require web-test --json
& $cli studio open $game --target web -j 3
& $cli test $game -p web --render -j 3 --json
& $cli hub export $game -p web -j 3 --dest .\dist --json
```

Studio 预览、回放和正式包各自使用独立构建，首次启动时允许编译。`hub export` 加 `--dev` 生成共创体验版，`--preview` 只读取来源、设置和说明文件，不执行构建。自动化流程可检查 `documents`，将预览结果的 `expected` 字段传给 `--expect` 再执行，确认工程副本、作品名和随包说明仍一致。导出结果中的 `archive` 指向 ZIP，`sha256` 可用 `Get-FileHash` 核对。解压 Windows 游戏后运行其中的 EXE，保留同层 `data`。Web 游戏应通过静态 HTTP 服务打开。在本机试运行导出的 Web 包可用以下命令，目录替换为导出结果中的 `directory`。

```powershell
& $cli serve "导出目录" --port 8123
```

用内置 Python 制作资源时，无需配置全局 Python 环境。下面的命令在新目录生成小飞鱼模型、泡泡和音效，原工程保持不变。

```powershell
$out = Join-Path $env:TEMP ("minnow-" + [guid]::NewGuid())
.\Runtime\python.exe -E -s -B -X utf8 "$game\art\drops.py" $out
.\Runtime\python.exe -E -s -B -X utf8 "$game\art\minnow.py" "$out\minnow.glb"
```

## 迁移或升级

先关闭工作台和游戏，备份工程、存档、反馈和设置。新版本解压到新文件夹，保留原安装。复制完整工程文件夹后按 **Ctrl + O** 选择新位置的 `game.json`，或在「开发环境」把工程库指向已有父目录。保留 `game.json` 中的 `id` 可继续关联同一游戏的存档。手动设置的库路径是本机绝对路径，搬家后请重新核对。

在旧版和新版分别运行 `.\Ifscape.Cli.exe paths --json`，核对 `saves`、`studio` 和 `feedback` 的实际位置。下列示例先读取旧工作包的存档路径，再预览迁移清单。请将 `..\旧版` 换成原安装目录。

```powershell
$cli = ".\Ifscape.Cli.exe"
$old = & "..\旧版\Ifscape.Cli.exe" paths get saves --json | ConvertFrom-Json
$from = $old.paths.saves.path
& $cli paths migrate saves --from $from --json
```

确认来源与目的地不同且没有冲突，再复制并校验。迁移会保留原件。遇到 `conflict` 请分别备份和检查两份文件。

```powershell
& $cli paths migrate saves --from $from --copy --json
& $cli paths migrate saves --from $from --verify --json
```

迁移反馈和工作台设置时，在查询、预览、复制、校验四步中分别将 `saves` 换为 `feedback` 或 `studio`。浏览器站点数据单独保存在对应浏览器和地址下。编译缓存可以重新生成。

## 随附许可

引擎运行库及字体见 [许可与来源](../../licenses/README.md)。Python 许可见 `Runtime/LICENSE.txt`，各 Python 依赖的许可位于 `Engine\.local\tools\python\*.dist-info\licenses`。独立版 SDK 的许可保留在 `Engine\.local\tools\emsdk-4.0.16` 的组件目录内。对外发布前请核对自己的素材、示例与工具使用授权。
