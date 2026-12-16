# 若境中心 · Ifscape Hub

双击 **Ifscape.exe**。工程库、开发环境、存储空间和网页试玩由若境中心管理。打开可信工程后，浏览器中的 **Ifscape Studio** 负责编辑和运行。无需注册、联网或启动额外的管理服务。

## 三分钟体验

1. **第一分钟，创建自己的工程。** 点右上角「新建工程」，选 2D 或 3D，输入「月落 星港」这样的作品名。确认父目录和完整创建位置，点「创建并打开工作台」。2D 有一块可选中的平面图形，3D 有方块、地面和光源。首次编译可能多花几分钟。想直接玩一段已有玩法，可在「示例工程」中创建星点收集、三盏灯、节拍接力或平台动作。
2. **第二分钟，试着调帧。** 在工作台按 F5。点击游戏视口的帧率读数，依次选自动、30、60，再恢复自动。观察实测画面数、平均间隔和模拟步率。基础场景是静态的，可以看时间轴推进。按 Shift + F5 停止，选择「文件 → 关闭工作台」返回中心。3D 编辑时按 V 可自由飞行。
3. **第三分钟，找回旧作。** 搜索工程名。点「存储空间」查看所选副本、安装与 SDK 用量。回到「工程库」，选一个已有网页版本的工程，点「在浏览器试玩」。再开另一款。在「试玩会话」里对第一款点「再开一页」，关闭一页后应仍可玩。关掉它的最后一页，约 6 秒后服务退出，另一款继续。结束体验时也关掉第二款的所有页面。

## 下次继续

- 双击工程，或用 Ctrl + O 选择已有的 `game.json`。也可把可信工程的目录或配置拖到程序图标上。Ctrl + F 搜索，F5 刷新，Ctrl + N 新建。名称相同请核对路径与副本编号。打开工程可能运行工程里的代码。
- 创建后自动分配存档 ID，保存在 `game.json`。改显示名时保留 `id`。编译失败时，先查看底部的详细信息，再从列表重新打开已创建的工程。同名文件不会被覆盖。
- 「开发环境」可更改新建工程的默认父目录。安装时默认使用同级 `Projects`。「内置游戏」随引擎更新，长期创作请保留独立工程。磁盘统计按普通文件长度计算，工作包目录下能归属到具体副本的缓存只计到该副本。
- 普通网页试玩保留短暂重连时间。**勾选「常驻」后，即使关掉浏览器和中心，服务仍会运行。** 重新打开中心，在「试玩会话」里点「停止服务」。若原端口被占用，请先核对已有服务。浏览器存档与地址、端口和浏览器配置相关。只通过原入口继续已有进度。
- 不再使用工作台时请从「文件」菜单关闭。关闭中心可保留已开的工作台和试玩。工作台默认关闭本机协作，中心不会自动开启它。

## 给开发者和 Agent

在工作包目录打开 PowerShell。**Ifscape.Cli.exe** 使用与中心相同的引擎、设置与工作区排除项。

```powershell
$cli = '.\Ifscape.Cli.exe'
& $cli hub settings --json
& $cli hub list --json
& $cli hub space --json
& $cli session list --json
& $cli hub library --json
```

创建新的 3D 工程时运行以下示例。若已创建同名工程，请选其他名称。

```powershell
$game = & $cli hub create '初雪 庭院' --template basic3d --json | ConvertFrom-Json
if (!$game.ok) { throw $game.error.message }
& $cli validate $game.path --json
& $cli test $game.path -p windows --json
& $cli studio open $game.path
```

工作区配置在本安装的 `userdata/hub/workspace.json`，可与新建父目录不同。没有配置时，仅以游戏目录为默认发现范围。详见 `Engine/docs/WORKSPACE.md`、`Engine/docs/SESSIONS.md` 和 `Engine/docs/CLI.md`。工程库按路径记录最近打开的工程。设置变化不会搬动任何旧工程。

## 安装与保留

Windows x64 工作包自带 Python、Web SDK、引擎和工作台。请放在可写目录，保留 `Engine` 和 `Runtime`。还需本机 .NET Framework、支持 WebGL 2 的现代浏览器、CMake 和 Ninja。构建 Windows 游戏需要 Visual Studio C++ 桌面开发工具和 Windows SDK。版本与来源见 `package.json`。

本机位置设置在 `.ifscape.local.json`，长期数据默认在 `userdata`，构建与缓存在 `build` 和 `.cache`。更新前请关闭工作台、结束相关试玩，保留工程、设置和已有数据。切换位置后，已打开的工作台与玩家继续使用原位置，新会话使用新位置。交付给玩家时只分发从工程导出的独立游戏包。
