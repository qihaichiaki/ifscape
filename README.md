<h1 align="center">
  <img src="apps/hub/branding/banner.svg" width="100%" alt="Ifscape · 若境游戏引擎">
</h1>

<p align="center"><strong>让想象成为可以亲身体验的世界。</strong></p>

<p align="center">
  <a href="VISION.md">研发愿景</a> ·
  <a href="AGENTS.md">工程原则</a> ·
  <a href="licenses/README.md">许可与来源</a>
</p>

**若境（Ifscape）** 是一款面向人与 AI 共同创作的游戏引擎。用 Lua 写玩法，用 C++ 扩展能力。当前优先发展 Windows 原生 3D 游戏，也支持 2D 工程和可选的 Web 交付。Studio、输入回放、画面研读与协作工具共用工程数据。不同目标可以采用各自的渲染技术和内容预算。

[当前交付与已知问题](docs/RESUME.md) · [问题清单](docs/issues.md)

## 从一次跳跃开始

> 起跳的时候，能不能像有一阵风托了我一下？

在 Studio 里按 **F8**，回到刚才那一跳。圈出脚尖离地的位置，标出你想让风出现的那一刻。保存反馈，把工程路径和反馈编号交给能访问本机工程的 AI，它就能找到这段操作。

你想让角色在最高点多停一瞬。AI 也许会提议，保持跳跃轨迹不变，让风声先起，脚边的草叶跟着向上飞。

把两种想法都做成可玩的版本，在 Studio 里重放同一段输入，再亲手试试。**哪一种更像你心里的那阵风，由你决定。**

## 第一次打开若境

### 已有 Windows 工作包

1. 双击 **Ifscape.exe**，在若境中心点「新建工程」。选择 2D 或 3D，也可以从「示例工程」起步。
2. 填写名称，确认保存位置，点「创建并打开工作台」。下次可以从「工程库」继续。
3. 在 Studio 按 **F5** 打开独立游戏窗口。回到工作台按 **F8** 回看，按 **Shift + F5** 停止。

首次体验可选「第三人称运动」。用 **WASD** 移动、**Shift** 冲刺、**空格** 跳跃，按住鼠标左键转动镜头，**Tab** 查看步态。支持预编译播放器的 Lua 工作包可以直接创建、运行和导出支持的平台。C++ 工程需另备本机开发工具链。见[工作包说明](apps/hub/WORKSHOP.md)。

### 从源码启动

在 Windows x64 上准备 Python 3.14（含 pip）、Visual Studio 的「使用 C++ 的桌面开发」工作负载、含 x64 DXC 的 Windows SDK、CMake 3.22+ 和 Ninja。Studio 的界面使用本机浏览器。Windows 游戏优先在具备 DXR 1.1 的独显上使用 [Direct3D 12](docs/native-gpu.md)，其余设备使用 OpenGL 4.3。Web 目标另需 WebGL 2 和 Web SDK。

在仓库根目录打开 PowerShell。首次安装依赖后，从[模板](templates/)新建一个独立工程。

```powershell
python scripts/bootstrap.py --python
python ifscape.py new ../MyGame --auto-id --template locomotion --title "我的游戏"
python ifscape.py studio open ../MyGame
```

选择 Web 交付时，再准备 Web SDK 并显式选择目标。

```powershell
python scripts/bootstrap.py --web
python ifscape.py studio open ../MyGame --target web
```

| 想做的事 | 开发入口 |
| --- | --- |
| 离线查接口和真实用法 | [按意图检索](docs/guide.md) · [Lua 接口](docs/lua.md) |
| 组织场景、替换资源、检查项目体积 | [地形](docs/terrain.md) · [分区加载](docs/partition.md) · [静态实例](docs/instances.md) · [预制件](docs/prefabs.md) · [跨场景](docs/scenes.md) · [资源审计](docs/asset-audit.md) |
| 导入角色、配置动作和碰撞 | [PMX 转换](docs/pmx.md) · [动作](docs/animation3d.md) · [重定向](docs/retarget.md) · [落脚](docs/footing3d.md) · [骨链随动](docs/spring3d.md) · [受击](docs/reaction3d.md) · [动态布料](docs/cloth3d.md) · [刚体与接触](docs/dynamics3d.md) · [静态网格](docs/mesh3d.md) · [导航](docs/navigation3d.md) |
| 制作画面与空间声音 | [光照](docs/lighting.md) · [材质](docs/materials.md) · [风格化渲染](docs/illustration.md) · [声音事件](docs/soundbank.md) · [声学场景](docs/acoustic-scenes.md) |
| 与 AI 一起修改、检查和交付 | [Studio](docs/studio-3d.md) · [画面研读](docs/study.md) · [帧分析](docs/frame-profile.md) · [构建与交付](docs/build.md) |

运行 `python ifscape.py --help` 查看命令，运行 `python -B -m tests --list` 查看可用测试。
测试默认在仓库的 `.local` 中建立独立工作目录和报告。设置 `IFSCAPE_TEST_ROOT` 可把本次测试的 `temp/` 和 `reports/` 一起放到其他磁盘或隔离工作区，仍复用仓库内的依赖和工具。

第三方代码、工具和字体的来源见[许可清单](licenses/README.md)。引擎、示例及其原创内容的对外许可由所有者决定。

---

<p align="center"><em>山水有相逢，若境亦有期。</em></p>
