# 查找当前版本的用法

从一个问题开始。下面的命令在引擎源码根目录运行。工作包中，请在解压根目录把 `python ifscape.py` 换成 `.\Ifscape.Cli.exe`。查询无需联网、GPU、编译器或正在运行的工作台。

```powershell
python ifscape.py guide 角色 落脚 --limit 3 --json
python ifscape.py guide --detail lua:footing3D --json
python ifscape.py guide --detail lua:footing3D --example 2 --json
python ifscape.py guide --detail doc:template/optics --json
```

带说明的工程模板可以用 `doc:template/模板名` 查找，来源直接指向该模板的 README。星仪陈列室（`optics`）的 `requirements` 标明 Windows、Direct3D 12 和独显 DXR 1.1。向 Web 查询时仍能查看其说明，示例代码只在 Windows 查询中提供。用 `hub templates --json` 查看每种起点的入口和支持免编译试玩的平台。

`results` 给出有限数量的候选。`id` 是查询详情的精确名称，前缀表示 Lua、场景、命令或文档。`--limit` 可取 1 至 8，继续查看时保留关键词与筛选条件，传入 `--offset` 和上次返回的 `nextOffset`。没有结果时可只保留一个术语，或用 `--kind` 和不带关键词的查询浏览各类入口。

```powershell
python ifscape.py guide 关节 --kind lua --json
python ifscape.py guide --detail scene:joints3d --json
python ifscape.py guide --detail scene:mesh.materials --json
python ifscape.py guide --detail "cli:asset partition" --json
python ifscape.py guide --detail doc:footing3d --json
```

## 如何使用证据

- `source` 是引擎内的相对文件和行号，或实装命令的 `--help`。工作包中的文件位置以 `Engine` 为起点。`item.example` 展示一个引用片段，`at` 指向原处。Lua 代码块可能依赖所在示例的场景、资源、变量或前置步骤。复用时先读 `notes` 和原文；需要别的示例时用 `--example N`，编号从 1 开始。
- `signature` 仅出现在能将 C++ 分派和声明按位置对应的直接调用中。`optional` 列出可省略的尾部参数。重载方法按绑定位置、文档与实际调用查证。`scene:` 的字段来自校验器的一部分，不能替代 `validate`。命令的 `usage` 和 `options` 取自当前参数解析器。命令示例里的 `$p` 等变量由使用者换成实际路径。打开、构建和运行游戏前确认工程可信。
- 检索以名称、字段、标题和少量中英文词组为主。`--json` 适合 Agent 定点读取。示例不切段，过长的内容会给出原处。搜索不调用游戏脚本，也不会修改项目。

## 结合工程和交付目标

```powershell
python ifscape.py guide --project ../MyGame --detail lua:animationGraph3D --json
python ifscape.py guide 帧诊断 --target windows --json
python ifscape.py guide --detail cli:benchmark --target web --json
python ifscape.py guide --check --json
```

`--project` 只接受显式工程路径。`project` 包含落盘的脚本入口、场景入口、是否含 C++ 和该目标所需的构建路径。只含 Lua 的项目可选用工作包内对应的预编译播放器，混合工程仍需编译。`bundledLua` 表示打包清单中声明了当前目标的 Lua 播放器。用返回的 `checkTarget` 命令另查本机依赖。

查询 Lua 方法详情时，`project.directCalls.at` 会列出 `assets/scripts` 中以 `c.` 或 `ctx.` 直接调用该方法的文件与行号。仅作文本定位，不推断别名或运行分支。最多检查 64 个文件、512 KiB 脚本，返回至多四处。遇到链接、不可读文件或达到限额时看 `limited`。查询验证、构建等命令详情时，简单示例会另给 `item.example.argv`，可直接交给进程 API 作为参数数组，无需命令行拼接。查询本身不执行示例。

默认目标为 Windows。`--target web` 筛选可在 Web 目标使用的命令示例，`unsupportedOptions` 标明已知的目标限制。Windows 的 GPU 分阶段测量、时间线和预算门槛不适用于 Web。要比较普通基准，请看[帧分析](frame-profile.md)。要打开 Web 工作台，请显式传 `studio open 工程路径 --target web`。

## 核对参考版本

源码版直接读匹配的绑定、场景校验器、命令声明、文档和随引擎交付的模板。打包时，从本次提取的引擎生成一份独立索引。工作包每次查询核对索引摘要，查询本身无需访问 C++ 实现。`guide --check` 重新提取本机参考并对照包内版本，会报告缺失项和不一致的位置。它检查注册、分派、示例符号和参数名，无法代替实际游戏回放。完整工作包还可用 `hub verify` 检查所有文件。
