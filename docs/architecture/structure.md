# 若境工程结构

本文介绍引擎源码仓库。第一次接手先看[目录树](#目录树)，新增功能时查[模块边界](#模块边界)，清理或迁移前核对[本机目录](#本机目录)。

## 目录树

以下列出 Git 管理的顶层目录、主要模块和入口文件。

```text
ifscape/
├── apps/                    面向创作者的应用
│   ├── cli/                 命令行参数与命令分发
│   ├── hub/                 若境中心、工程库界面与应用图标
│   └── studio/              工作台、本机服务与编辑会话
├── engine/                  游戏运行时
│   ├── include/ifscape/     供游戏调用的 C++ 接口
│   ├── src/                 运行时实现与平台入口
│   ├── shaders/             Windows 与 Web 共用的着色器
│   ├── web/                 浏览器中的游戏页面与加载脚本
│   └── tests/               C++ 内核测试
├── toolchain/               开发工具链
│   ├── projects/            读取和校验游戏工程
│   ├── workspace/           工程库、文件位置与安装管理
│   ├── assets/              模型生成与素材处理
│   ├── build/               编译、资源暂存、字形图集与游戏打包
│   ├── sessions/            启动、连接与关闭运行中的程序
│   └── inspection/          回放分析、差异比较与反馈处理
├── scripts/                 环境准备、快捷启动、发行与验收脚本
├── templates/               新建游戏的起始工程
├── examples/                随引擎维护的示例游戏
├── tests/                   命令行、跨模块与交付测试
├── third_party/             随源码提供的第三方代码与资源
├── licenses/                第三方来源与许可
├── docs/                    使用说明、接口、架构与开发文档
├── README.md                项目首页与使用入口
├── AGENTS.md                Agent 长期工作规范
├── CHANGELOG.md             发布与变更记录
├── CMakeLists.txt           Windows 与 Web 构建入口
└── ifscape.py               源码命令行入口
```

根目录还保留编辑器与 Git 配置。日常改动按[源码风格](../development/style.md)检查。Python 规则见 [ruff.toml](../../ruff.toml)，换行和编码见 [.editorconfig](../../.editorconfig)，C/C++ 格式与排除范围见 [.clang-format](../../.clang-format) 和 [.clang-format-ignore](../../.clang-format-ignore)，文件属性与忽略规则见 [.gitattributes](../../.gitattributes) 和 [.gitignore](../../.gitignore)。

## 模块边界

### 创作工具

| 准备改什么 | 从哪里开始 |
| --- | --- |
| 若境中心的工程列表 | 界面在 [Hub](../../apps/hub/)，工程发现、最近打开和存储统计在 [workspace](../../toolchain/workspace/)。 |
| Studio 的视口或编辑操作 | 界面在 [frontend](../../apps/studio/frontend/)，[service.py](../../apps/studio/service.py) 接收本机请求，[session.py](../../apps/studio/session.py) 管理编辑会话。 |
| 命令行或可复用的工具 | [ifscape.py](../../ifscape.py) 启动 [CLI](../../apps/cli/)。参数解析与命令分发留在 CLI，供多个入口复用的工程操作放在 [toolchain](../../toolchain/)。 |
| 打包与发行 | 单款游戏的文件收集与打包见 [package.py](../../toolchain/build/package.py)。若境自身的源码导出、发行与核验见 [scripts](../../scripts/)。 |

从中心打开工程时，[Hub](../../apps/hub/App.cs) 启动命令行，[Studio 命令](../../apps/cli/studio.py) 按需加载工作台，工作台再调用工具链构建 Web 共创体验版。工具链的子目录按职责划分，构建与工程解析会互相调用。

### 游戏与引擎

关卡规则、角色参数和专属素材留在各自的游戏工程。[templates](../../templates/) 决定新建工程的初始内容，[examples](../../examples/) 存放随引擎提供的演示。游戏通过 [C++ 公共接口](../../engine/include/ifscape/) 或 [Lua 接口](../reference/lua.md) 调用引擎。

在 [engine/src](../../engine/src/) 下，按问题定位实现。

| 问题 | 相关模块 |
| --- | --- |
| 一帧怎样推进，世界状态由谁维护 | `runtime` 调度会话，`scene` 管理世界，`core` 提供时钟与摘要，`scripting` 连接 Lua。 |
| 物体怎样运动，素材怎样播放或显示 | `physics`、`animation`、`assets`、`audio`、`rendering` 分别处理物理、动画、运行时资源、声音与绘制。着色器在 [engine/shaders](../../engine/shaders/)，构建时与字形一起暂存到 `data/engine`。 |
| 游戏怎样启动，如何录制和反馈 | `platform` 负责平台入口、循环与存储，`replay` 负责录制和重放，`playtest` 负责观察、标注与反馈。编译范围见[三类运行程序](players.md)。 |

游戏模块和渲染模块都依赖[引擎核心](../../engine/CMakeLists.txt)。[图形程序](../../engine/Player.cmake)链接游戏和渲染模块，无窗口模拟程序只直接链接游戏模块。正式游戏不包含 Studio 和共创面板。构建过程与运行原理见[系统架构](overview.md)。

### 怎样让花朵上方的微光多停留半秒？

在[示例游戏](../../examples/tidal/src/game.cpp)中，花朵上方的微光和花朵之间的光流都调用 `spark`，最后一个参数决定粒子寿命。只想延长前者，就把带有 `hex(cream)` 的那次调用从 `.59f` 调到 `1.09f`。光流仍按原来的速度消散。

如果多款游戏都出现粒子过早消失的问题，可以沿着粒子的生命周期排查。

1. 从 [Particle](../../engine/include/ifscape/ifscape.hpp) 确认字段含义，在 [Context::emit](../../engine/src/runtime/interaction.cpp) 检查粒子是否成功发射。
2. 在 [runtime.cpp](../../engine/src/runtime/runtime.cpp) 核对年龄更新和到期移除。验证寿命规则可参考[内核测试](../../engine/tests/core_tests.cpp)对粒子数量的断言。
3. 如果粒子仍在却提前看不见，检查 [Canvas::particles](../../engine/src/rendering/canvas.cpp) 如何随时间改变颜色与尺寸。在 Windows 和 Web 重放同一段操作，比较画面。

### 测试放在哪里？

游戏回放放在各自工程的 `tests/`，内核测试和 Studio 专用测试分别放在 [engine/tests](../../engine/tests/) 和 [apps/studio/tests](../../apps/studio/tests/)。命令行、集成、端到端、回归、兼容、性能和画面测试集中在[仓库根目录的 tests](../../tests/)。执行 `python -B -m tests --list` 查看日常入口。[测试目录与路径建议](../../tests/catalog.py)负责发现用例，[tests/support](../../tests/support/)保存复用的宿主和样本。运行方法见[测试与复验](../development/testing.md#checks)。

## 本机目录

这些位置按需创建，默认由引擎仓库的 Git 忽略。用 `python ifscape.py paths --json` 核对本机实际设置。

| 源码工作区默认位置 | 内容与处理方式 |
| --- | --- |
| `.local/build/`、`.local/cache/`、`.local/temp/` | 构建、缓存和临时文件。停止相关任务后可按批次清理。 |
| `.local/tools/`、`.local/dependencies/` | 已安装的工具和下载缓存。移除后可能需要重新安装或下载。 |
| `.local/reports/`、`.local/reviews/` | 开发报告与独立验收资料。清理前核对是否仍需复验。 |
| `dist/` | 本地发行物。与构建缓存分开管理。 |
| `games/`、`userdata/` | 个人游戏工程与长期数据。游戏请独立备份或建库，保留存档、反馈和工作台设置。 |

源码可以打开仓库外的游戏。Windows 工作包默认把工程放在安装目录旁的 `Projects/`。位置调整、迁移和清理见[文件位置与本机数据](../manual/locations.md)。

新增顶层目录、改变模块职责或移动入口时，更新这张地图。模块内部的日常文件增减无需逐项登记。
