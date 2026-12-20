<h1 align="center">
  <img src="apps/hub/branding/banner.svg" width="100%" alt="Ifscape · 若境游戏引擎">
</h1>

<p align="center"><strong>让想象成为可以亲身体验的世界。</strong></p>

<p align="center">
  <a href="VISION.md">研发愿景</a> ·
  <a href="AGENTS.md">工程原则</a> ·
  <a href="licenses/README.md">许可与来源</a>
</p>

**若境（Ifscape）** 是一款面向人与 AI 共同创作的游戏引擎。用 Lua 写玩法，用 C++ 扩展能力，同一个 2D 或 3D 工程可以在 Windows 和桌面浏览器里运行。

接续本地 0.5 研发请先读[阶段快照、试玩命令与待验证项](docs/RESUME.md)。

## 从一次跳跃开始

> 起跳的时候，能不能像有一阵风托了我一下？

在 Studio 里按 **F8**，回到刚才那一跳。圈出脚尖离地的位置，标出你想让风出现的那一刻。保存反馈，把工程路径和反馈编号交给能访问本机工程的 AI，它就能找到这段操作。

你想让角色在最高点多停一瞬。AI 也许会提议，保持跳跃轨迹不变，让风声先起，脚边的草叶跟着向上飞。

把两种想法都做成可玩的版本，在 Studio 里重放同一段输入，再亲手试试。**哪一种更像你心里的那阵风，由你决定。**

## 第一次打开若境

### 已有 Windows 工作包

1. 双击 **Ifscape.exe**，在若境中心点「新建工程」。选择 2D 或 3D，也可以从「示例工程」起步。
2. 填写名称，确认保存位置，点「创建并打开工作台」。下次可以从「工程库」继续。
3. 在 Studio 的「游戏」视口按 **F5**，点击画面开始操作。按 **F8** 回看，按 **Shift + F5** 停止。

### 从源码启动

在 Windows x64 上准备 Python 3.14（含 pip）、Visual Studio 的「使用 C++ 的桌面开发」工作负载、Windows SDK、CMake 3.22+、Ninja 和支持 WebGL 2 的 Chrome 或 Edge。

在仓库根目录打开 PowerShell。首次运行先安装依赖，再打开平台动作模板。

```powershell
python scripts/bootstrap.py --python --web
python ifscape.py studio open
```

在「游戏」视口按 **F5**，点击画面后按住右方向键，用空格跳跃。想保存自己的改动，可以从[模板](templates/)新建独立工程。

```powershell
python ifscape.py new ../MyGame --auto-id --template platformer --title "我的游戏"
python ifscape.py studio open ../MyGame
```

接下来可以阅读[构建与交付](docs/build.md)、[录制与画面研读](docs/study.md)和 [Studio 3D 工具](docs/studio-3d.md)。

运行 `python ifscape.py --help` 查看命令，运行 `python -B -m tests --list` 查看可用测试。
测试默认在仓库的 `.local` 中建立独立工作目录和报告。设置 `IFSCAPE_TEST_ROOT` 可把本次测试的 `temp/` 和 `reports/` 一起放到其他磁盘或隔离工作区，仍复用仓库内的依赖和工具。

第三方代码、工具和字体的来源见[许可清单](licenses/README.md)。引擎、示例及其原创内容的对外许可由所有者决定。

---

<p align="center"><em>山水有相逢，若境亦有期。</em></p>
