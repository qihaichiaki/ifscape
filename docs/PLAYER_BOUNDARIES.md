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
