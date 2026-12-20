# 若境 v0.5.0 · 交付与已知问题

2026-12-21 · Windows x64

## 当前交付

| 内容 | 位置与版本 |
| --- | --- |
| 引擎源码 | [若境](../README.md) 的主分支为 `main`。发行标签 `v0.5.0` 对应 `4b70c09`，与发行清单一致。 |
| 本机发行包 | `dist\v0.5.0` 包含 Windows 工作包、源码、Studio 和三份试玩。导览为 `index.html`，版本与校验信息见 `release.json` 和 `SHA256SUMS.txt`。 |
| 本机安装 | `D:\dev\ifscape_games\Ifscape` 的工作包来自 `201a5ad`，与发行源码仅交接文档有差异。桌面入口为 `Ifscape.exe`，命令行入口为 `Ifscape.Cli.exe`。 |
| 独立作品 | 本机默认工程库为 `D:\dev\ifscape_games\Projects`。《浮光纪》来自 `aerolith` 的 `93e6c55`，《第十三声》来自 `chime` 的 `df02f00`。《星仪陈列室》来自引擎的 `templates/optics`。 |

本机发行包、安装目录和独立游戏工程均在引擎仓库的版本管理范围之外。LittleSol 及其别名不在若境工作区的管理和访问范围内。

[工作包](../apps/hub/WORKSHOP.md) 附带 Windows Lua 播放器，纯 Lua 工程可直接试玩和导出。C++ 工程依赖本机 MSVC、带 DXC 的 Windows SDK、CMake 和 Ninja。工作包未附 Web 播放器和 Web SDK。

## 已验证的范围

- 开发验收通过 Windows 核心测试、6 个示例的 13 条回放和 5 次导出。《浮光纪》和《第十三声》分别通过 5 条和 10 条回放。
- 独立验收从解压副本新建第三人称工程，修改 Lua 步速并对照同一段输入。Studio 能保存并重开第 40 帧的反馈，导出的独立玩家包能运行。三份试玩均通过启动与交互抽检。本机报告见 `.local\reviews\Ifscape-v0.5.0-review\README.md`。
- 本机安装校验通过 5,392 个文件和 11 个模板。完整通关、听感、实体手柄、其他整机及 Web 交付不在本次独立验收范围内。

## 已知问题与限制

- [Studio](studio-3d.md) 的 Windows 试玩在独立窗口运行，工作台保留上次检查的画面，无法在网页视口内直接实时操控。
- [角色动作](pose_trace.md)在下行台阶时偶有脚底未贴合，[布料](cloth3d.md)在强烈挤压或倒地时可能穿插。
- [群体导航](navigation3d.md)在门后目标没有空位时可能出现排队。[分区场景](partition.md)远距离跳转时可能短暂停顿。
- 《浮光纪》和《星仪陈列室》指定 [D3D12](native-gpu.md)，需要 FL 12_0、SM 6.6、资源绑定层级 3 和 DXR 1.1。
- 本机安装时 MSVC 曾在写入目标文件时间戳时报告 C1056，重试成功，原因未确定。

安装升级、工作台体验和数据管理方面的反馈见[问题清单](issues.md)。
