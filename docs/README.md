# 若境文档

第一次接触若境，可以从[工作包](../apps/hub/README.md)开始。刚克隆仓库，请先[准备源码环境](getting-started/source.md)。当前版本和验收状态见[更新记录](../CHANGELOG.md)。

## 开始创作

| 我想做什么 | 从这里开始 |
|---|---|
| 把一个想法做成游戏，或让新的 AI 对话接续 | [和 AI 一起做游戏](getting-started/collaboration.md) |
| 找回工程、区分副本、查看占用 | [若境中心](../apps/hub/README.md) · [工作区与排除目录](manual/workspace.md) |
| 在浏览器里编辑、运行和比较两个版本 | [Studio 操作指南](../apps/studio/README.md) · [网页试玩与退出](manual/sessions.md) |
| 指出游戏里的一次失误，交给开发者 | [试玩与留言](manual/feedback.md) · [用命令行复现反馈](reference/feedback.md) |
| 查存档、反馈和缓存的位置，准备换机 | [文件位置与本机数据](manual/locations.md) |
| 判断一项功能是否适用 | [能力速查](manual/capabilities.md) · [已知限制和复验条件](manual/limitations.md) |

## 动手做一次

- [修改 Lua 规则](tutorials/scripting.md)从「节拍接力」开始，观察得分和脚本重载。
- [调整平台跳跃](tutorials/platformer.md)比较最后能跳的一步和刚刚错过的一步。
- [制作钟摆模型](tutorials/assets.md)配合 [C++ 计数器](reference/cpp.md)，在两端核对动画与点击。
- [实时调试与录制](manual/live.md)介绍暂停、单步、状态查询及重放。

## 查接口

| 要查的内容 | 文档 |
|---|---|
| 创建、构建、测试、截图、对比、打包 | [CLI 命令行](reference/cli.md) |
| `game.json`、场景、实体、回放和断言 | [数据格式](reference/contract.md) |
| 玩法回调、输入、物理、声音与保存 | [Lua 接口](reference/lua.md) · [C++ 接口](reference/cpp.md) |
| 留言、历史版本、提案与并排复验 | [反馈命令和数据](reference/feedback.md) |

## 开发引擎

1. 从[工程结构](architecture/structure.md)查目录职责、代码归属和本机文件位置。修改前阅读[工程约定](../AGENTS.md)与[源码风格](development/style.md)，按需查阅[系统架构](architecture/overview.md)、[设计决策](architecture/decisions.md)和[三类玩家的区别](architecture/players.md)。
2. 准备[在线环境](getting-started/source.md)或[离线开发依赖](development/devkit.md)。用 `python -B -m tests --find audio` 等命令[查找并复用测试](development/testing.md#checks)，需要比较耗时再做[构建与热重载测量](development/iteration.md)。
3. 交付前核对[工作包与本地发行](development/release.md)和[第三方来源与许可](../licenses/README.md)。

## 规划一轮开发

1. 从[长期愿景](design/vision.md)和[能力与缺口](manual/capabilities.md)出发，结合试玩反馈、创意和技术探索[选定本轮目标](design/vision.md#iteration)。
2. 按问题选择[实践与对照方法](design/benchmarks.md)，兼顾[游戏品质与 AI 开发效率](design/ai-development.md)和[工程管理](design/project-management.md)。
3. [分别记录自测、独立复验和创作者的体验判断](design/vision.md#acceptance)，再更新已验证的能力与剩余缺口。
