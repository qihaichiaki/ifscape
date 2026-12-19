<h1 align="center">
  <img src="docs/assets/ifscape.svg" width="100%" alt="Ifscape · 若境游戏引擎">
</h1>

<p align="center"><strong>让想象成为可以亲身体验的世界。</strong></p>

<p align="center">
  <a href="apps/hub/README.md">若境中心</a> ·
  <a href="apps/studio/README.md">Studio 工作台</a> ·
  <a href="docs/getting-started/collaboration.md">与 AI 共创</a> ·
  <a href="docs/README.md">文档导航</a>
</p>

**若境（Ifscape）** 是一款面向人与 AI 共同创作的游戏引擎。用 Lua 写玩法，用 C++ 扩展能力，同一个 2D 或 3D 工程可以在 Windows 和桌面浏览器里运行。

## 从一次跳跃开始

> 起跳的时候，能不能像有一阵风托了我一下？

在 Studio 里按 **F8**，回到刚才那一跳。圈出脚尖离地的位置，标出你想让风出现的那一刻。保存反馈，把工程路径和反馈编号交给能访问本机工程的 AI，它就能找到这段操作。

你想让角色在最高点多停一瞬。AI 也许会提议，保持跳跃轨迹不变，让风声先起，脚边的草叶跟着向上飞。

把两种想法都做成可玩的版本，在 Studio 里重放同一段输入，再亲手试试。**哪一种更像你心里的那阵风，由你决定。**

[了解若境的设计理念](docs/design/vision.md) · [从反馈到对照试玩](docs/getting-started/collaboration.md)

## 第一次打开若境

### 已有 Windows 工作包

1. 双击 **Ifscape.exe**，在若境中心点「新建工程」。选择 2D 或 3D，也可以从「示例工程」起步。
2. 填写名称，确认保存位置，点「创建并打开工作台」。下次可以从「工程库」继续。
3. 在 Studio 的「游戏」视口按 **F5**，点击画面开始操作。按 **F8** 回看，按 **Shift + F5** 停止。

### 从源码启动

在 Windows x64 上[准备开发环境](docs/getting-started/source.md)，然后在仓库根目录打开 PowerShell。第一条命令安装开发依赖，第二条命令编译并打开平台动作模板。创作时请先[新建独立工程](docs/getting-started/source.md#创建自己的工程)。

```powershell
python scripts/bootstrap.py --python --web
python ifscape.py studio open
```

## 按任务找入口

| 想做什么 | 从这里开始 |
| --- | --- |
| 做一款游戏 | [工程模板](templates/) · [创建工程](docs/getting-started/source.md#创建自己的工程) · [平台动作教程](docs/tutorials/platformer.md) |
| 编写和验证玩法 | [Lua](docs/reference/lua.md) · [C++](docs/reference/cpp.md) · [命令行与回放](docs/reference/cli.md) |
| 管理工程和存档 | [工程库](docs/manual/workspace.md) · [文件位置](docs/manual/locations.md) |
| 阅读引擎源码 | [工程结构](docs/architecture/structure.md) · [系统架构](docs/architecture/overview.md) · [设计决策](docs/architecture/decisions.md) |
| 参与引擎开发 | [工程约定](AGENTS.md) · [研发阶段](docs/design/vision.md#stage) · [源码风格](docs/development/style.md) · [能力与缺口](docs/manual/capabilities.md) · [如何确定本轮目标](docs/design/vision.md#iteration) |
| 验证引擎改动 | `python -B -m tests --list` 查看现有检查，`python -B -m tests --changed` 按改动选测。见[测试与复验](docs/development/testing.md#checks)。 |

第三方代码、工具和字体的来源见[许可清单](licenses/README.md)。引擎、示例及其原创内容的对外许可由所有者决定。

---

<p align="center"><em>山水有相逢，若境亦有期。</em></p>
