# 玩家能力与测试宿主

## v0.2.0 归档盘点

按 `496c6cd` 的 Windows 与 Web 源码、独立解压后的十个普通单包和四个开发体验包核对。普通程序没有 F8 共创面板，但自动化和开发功能仍在普通程序内。旧版保持原样，复现用该版本配套的工具。新版本把正式游戏的检查和可观察的自动化分开。

| 旧版入口 | 旧测试依赖 | 新版验证位置 |
| --- | --- | --- |
| Windows `--script`、`--headless`、`--report`、`--out` | acceptance、compatibility、upgrade_parity、legacy_inputs、script_packages、offline、benchmark、repeatability、feedback replay | 与游戏同一份源码和资源的测试宿主 |
| Windows `--control-dir`、`--paused`、`--hidden`、`--record`、`--project`、`--engine` | host、input_edges、recording、realtime、live_cycle、soak、增量热改 | 本地测试宿主、共创开发宿主 |
| F3 性能、F5 重载，Web `?record=1` 与 F9 导出 | 录制、增量、错误回退 | 本地测试宿主和共创，正式游戏验证无调试响应 |
| Web `?test=1`、`window.ifscape`、Wasm inspect / control / run / recording / stop、文件挂载与 patch | 自动化脚本、截图、渲染、输入、脚本实验 | 测试宿主提供自动化。正式游戏用真实键鼠、画面及持久化验证 |
| F8、F6、F7、开发版 `--feedback`、浏览器下载及导入 | playtest、playtest_boundaries、offline_handoff | 独立共创体验包。所有测试决定均为模拟 |
| 系统窗口、画布、正常输入、游戏存档 | showcase、玩家试玩 | 最终 ZIP 重新解压，在不依赖编辑器和控制台的环境下验证 |

基线复测先用 [旧版导出核对](EXPORT.md) 检查来源。解压对应 Source，用共享开发依赖恢复，按该 Source 中的 [测试流程](TESTING.md) 执行 `script_packages.py`、`legacy_inputs.py`、`playtest.py` 和 `playtest_boundaries.py`。旧工程和外置项目只读，另建测试副本。新旧以相同输入核对 `compare --simulation`，画面和音频另行验证。只读到旧版标注不能算现版复现通过。

## v0.3.0 三种玩家

| 命令 | 目标 | 默认构建目录后缀 |
| --- | --- | --- |
| `build`、`run`、`test`、`inspect`、`live`、`package --test-host` | 本地自动化，提供录制、回放、诊断和控制。用于同版本反馈复现和旧录制比较 | 平台名 |
| `build --dev`、`package --dev` | 共创，增加 F8、标注与反馈复验。Studio 使用此版本的 Web 画面 | 平台名加 `-dev` |
| `build --release`、`package` | 正式游戏，保留玩法、音画、普通键鼠和存档 | 平台名加 `-release` |

`package --no-build` 只接受前一次 `build --release`。三类构建不能指向同一个工作目录。`--test-host` 默认打包到构建根下的 `test-hosts/`，与正式版沿用相同游戏文件名，传 `--dest` 时请用不同目录。清单的 `profile` 分别为 `test`、`dev`、`release`。更换类型无法覆盖已交付的包。三者共享同一套游戏身份计算，构建记录、目录和进程各自隔离。

正式版以 `IFSCAPE_RELEASE` 编译，不链接 replay.cpp、共创与编辑代码。Windows EXE 不接受额外启动参数。Web 只从 HTTP 静态目录加载 HTML、JS、Wasm 与游戏数据，普通输入回调在模块内部，未公开调试对象和文件挂载控制。玩家仍可使用游戏自身提供的操作。游戏作者应避免在玩法脚本里添加只供开发使用的按键和提示。

打包只从本次核对过的程序、数据清单和许可取文件。游戏目录可提供给玩家的 `PLAY.md`、`NOTICE.txt`、`LICENSE`、`LICENSE.md` 或 `LICENSE.txt`。完整工程 README 留在源码。游戏作者负责审查显式分发的资源和说明。程序内的物理诊断源码路径映射为可移植名称。`tests/package_edges.py` 检查额外文件、过期资源和类型混用。

`tests/retail.py` 分别解开正式游戏和对应测试宿主。正式游戏只接受按进程定位的 Win32 窗口输入或浏览器键鼠。检查正常通关、存档重开、调试快捷键无响应、命令行拒绝、Web 导出、直接 DLL、资源清单和体积差异。测试宿主另跑相同路线并输出参考帧。两份结果按身份和归档散列关联。时间、帧间动画和分数引起的像素差异保留在原图与报告中。
