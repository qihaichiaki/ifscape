# 若境 · Windows 工作包

双击 **Ifscape.exe**。在「我的工程」双击一项，或选择「打开工程」定位已有的 `game.json`。也可以把可信的工程目录或 `game.json` 拖到 EXE 上。首次编译可能需要几分钟，完成后工作台会在默认浏览器打开。选择「文件 → 关闭工作台」结束本次会话。工作台内按 F5 试玩，Shift + F5 停止，V 切换 3D 自由飞行，左键拖动转向。可在设置中改键。

「新建工程」会在配置的游戏目录创建独立文件夹。工作包准备时默认使用同级 `Projects`，通过工作台设置可另选。内置示例存放在 Engine 下，需要长期修改时请先复制到自己的工程目录。打开工程会编译和运行该工程的代码，请使用可信来源。

**Ifscape.Cli.exe** 给开发者和 Agent 使用，与图形入口使用同一个引擎、设置和数据目录。在软件目录打开 PowerShell 即可执行以下命令。

要从跳跃、悬台和空中冲刺开始，在新建工程中选「平台动作 · Lua」。也可运行 `.\Ifscape.Cli.exe new starlight --template platformer --title "星港"`。新项目的 README 说明如何比较早一步和晚一步的起跳。

```powershell
.\Ifscape.Cli.exe list
.\Ifscape.Cli.exe paths get
.\Ifscape.Cli.exe new demo --template 3d --title "我的冒险"
.\Ifscape.Cli.exe test demo -p windows
.\Ifscape.Cli.exe studio open demo
.\Ifscape.Cli.exe package demo -p windows
```

打包给玩家时使用游戏自身的发行目录。软件目录中的 `Engine` 与 `Runtime` 是配套文件，请保留。设置保存在软件目录的 `.ifscape.local.json`，默认长期数据在 `userdata`，构建和缓存分别在 `build` 和 `.cache`。更新软件前请关闭工作台，保留设置、长期数据及外置游戏。换根后，已运行的工作台和玩家继续使用各自启动时的长期目录。新命令和新会话使用新位置。可在设置中核对两处位置，重启后再统一使用新目录。原数据保留在原处。

面向本机的 Windows x64 软件包，自带 Python、Web 编译工具、若境引擎及工作台。需可写的安装目录、Windows 桌面 .NET Framework、支持 WebGL 2 的现代浏览器，以及本机的 CMake 和 Ninja。编译 Windows 游戏还需要 Visual Studio C++ 桌面开发工具与 Windows SDK。源码及组件的具体版本见 `package.json`。
