# 从源码开始

以下命令在 Windows x64 的 PowerShell 中执行，工作目录是含 `ifscape.py` 的仓库根目录。已有独立工作包时，先看安装目录里的 `README.md`，用同包的 `Ifscape.exe` 和 `Ifscape.Cli.exe`。

## 准备开发机

- 安装带 pip 的 Python。离线依赖包和桌面工作包制作使用标准 CPython 3.14 x64。
- 安装 Visual Studio 的「使用 C++ 的桌面开发」工作负载、MSVC x64、Windows SDK、CMake 3.22+ 和 Ninja。构建脚本通过 vswhere 查找 Visual Studio 和配套工具。
- Windows 画面需要 OpenGL 3.3 Core。Studio、Web 游戏和浏览器自动化使用支持 WebGL 2 的桌面 Chrome 或 Edge。

有配套依赖 ZIP 时，按源码包里的 `docs/development/devkit.md` 离线安装。联网安装用下面的命令。只开发 Windows 原生游戏可以省略 `--web`。已有兼容的 Emscripten SDK 时，可在当前终端设置 `IFSCAPE_EMSDK` 指向其根目录。

```powershell
python scripts/bootstrap.py --python --web
python ifscape.py --version
python ifscape.py list --json
```

确认命令成功。新安装可以没有任何游戏，`list` 返回空列表也能新建工程。`.local/` 保存源码开发所需的本机依赖、构建和报告。若已有自定义设置，用 `python ifscape.py paths --json` 核对[实际位置](../manual/locations.md)。

## 打开工作台

```powershell
python ifscape.py studio open
```

省略路径时直接打开随引擎提供的平台动作模板。模板是新工程的原稿，想保存改动请先[创建副本](#创建自己的工程)。也可以双击 [scripts/Studio.cmd](../../scripts/Studio.cmd)，或把可信工程目录拖到它上面。首次编译需要一些时间。浏览器里选「游戏」，按 F5 并点击画面，按住右方向键并用空格跳跃。按 F8 可回看和标记。离开时用「文件 → 关闭工作台」。更多操作见[工作台指南](../../apps/studio/README.md)。

要直接运行游戏，可选一条命令。开发体验版支持 F8，使用临时存档。Web 版通过 HTTP 访问，第一次点击或按键后启声。关闭最后一个游戏页面后留有短暂的重连时间。

```powershell
python ifscape.py run templates/platformer --dev
python ifscape.py run templates/3d -p web --dev
```

已有打包好的 Web 游戏时，将解压后含 `index.html` 的目录拖到 [scripts/Play-Web.cmd](../../scripts/Play-Web.cmd) 上，也可以运行 `python ifscape.py serve "解压目录"`。请明确指定目标目录。

## 用回放验证安装

```powershell
python ifscape.py build templates/2d --tests --json
python ifscape.py inspect templates/2d --script collect.json --select /state/score --json
python ifscape.py screenshot templates/2d -p web --script collect.json --out .local/reports/finish.png
```

第一条命令构建 Windows 示例并运行内核测试。第二条执行[收集与重置](../../templates/2d/tests/collect.json)，核对三颗星的分数和重置后的零分。最后一条取得同一路线的 Web 画面，需要 Web 工具链。失败时先看第一条报错，检查[构建参数](../reference/cli.md#构建与迭代)。

## 创建自己的工程

```powershell
$game = python ifscape.py hub create '月落 星港' --template platformer --json | ConvertFrom-Json
if (!$game.ok) { throw $game.error.message }
python ifscape.py test "$($game.path)" --json
python ifscape.py studio open "$($game.path)"
```

创建服务返回工程目录、ID 和副本编号。源码默认在 `games/` 下创建，也可传 `--parent` 指定独立父目录。选择与存档、反馈、安装和现有工程分开的新位置。保留 `game.json` 中的 ID，交接时给出完整路径。

想自己指定 ID，也可以用 `python ifscape.py new firefly --template 2d --title "萤火"`。模板区别见[命令行](../reference/cli.md)，下一步可尝试[平台动作](../tutorials/platformer.md)或[制作钟摆](../tutorials/assets.md)。

<a id="scratch"></a>

## 给教程准备临时目录

部分源码教程和测试用到 `$job` 和 `$reports`。请在新的 PowerShell 窗口中准备一套独立的本机设置、临时文件和报告。每轮使用新目录，执行每条命令后检查 `$LASTEXITCODE`。出现问题先保留输入与报告。

```powershell
$tag = [guid]::NewGuid().ToString('N').Substring(0, 8)
$job = (New-Item -ItemType Directory -Path ".local/temp/$tag").FullName
$reports = (New-Item -ItemType Directory -Path ".local/reports/$tag").FullName
$env:IFSCAPE_HOME = (New-Item -ItemType Directory -Path "$job/home").FullName
$env:TMPDIR = $env:TEMP = $env:TMP = (New-Item -ItemType Directory -Path "$job/temp").FullName
python -B ifscape.py paths --json
```

`IFSCAPE_HOME` 隔离本次设置与默认资料，`new ID` 的父目录仍需单独核对。给测试工程传完整路径。上面设置只作用于当前终端及其子进程，结束后关闭终端。

已安装的工作包可以使用自己的数据根。检查工作包时请另用独立安装和模拟资料。
