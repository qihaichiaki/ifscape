# 查找引用与核对实机资源

[分区场景](partition.md)的 `linkedBytes` 按所有可能加载的子场景取并集。重复放置同一场景不会倍增文件体积。普通跨幕引用单独计算。用 `partition.persistentBytes` 查看主场景与通用依赖的原文件体积，`partition.cellOnlyBytes` 为只在分区中出现的额外素材。要测实际驻留量，沿路线查看回放报告中的 `resources`。

`asset audit` 读取工程目录，不运行游戏、修改文件或裁剪资源。适合在换模型、拆场景、控制体积时问三个问题。一个文件从哪里来，哪些场景受影响，实机还读了哪些文件？

```powershell
$p = '..\MyGame'
python ifscape.py asset audit $p --top 5
python ifscape.py asset audit $p --scene scenes/main.json
python ifscape.py asset audit $p --why assets/models/boat.glb
python ifscape.py asset audit $p --max-bytes 134217728 --json
```

- `--why` 给出直接来源、指向目标的最短引用链、涉及的场景、代码前缀线索及命中过的实现场景。JSON 位置使用原文件里的 JSON Pointer，代码使用行号。可以查询已经丢失但仍被引用的文件。
- `--scene` 分开列出场景链接的文件、公共文件和只在该场景找到的文件。场景之间的传送路径不传递资源成本。场景模板、备用 LOD 和数据表中的同形字符串可能都计入静态结果。
- `--top` 默认为 6。`--full` 解除列表截断并包含挂载文件大小表、逐条引用及各场景的观测文件。机器读取建议配合 `--json`，从 `schema` 识别报告版本。
- `--max-bytes` 只检查构建时收入 `assets/` 的原文件字节总和。超过限制时返回非零退出码和 `budget.overBytes`。包体压缩、游戏代码、场景、引擎、GPU 和解码内存需分别评估。
- 相同长度文件按 SHA-256 比对。`duplicates.extraBytes` 用于估算重复字节，保留独立授权、相对 URI、分发策略和维护需求可能更重要。

## 把运行证据叠上去

```powershell
python ifscape.py inspect $p --platform windows --render --script .\route.json --snapshot-at 1,90,240 --report .\route-report.json --select /scene
python ifscape.py asset audit $p --observed .\route-report.json --json
```

选取真实路线上的模拟步，或省略脚本与快照参数，只检查初次入场。可多次传入 `--observed`。工具读取每个快照及末帧的 `resources.files`，能看到这一刻仍在缓存里的预载和运行时读取文件。已经卸载、从未走到或绕开该缓存的读取可能遗漏。按工程 ID、路径与字节长度匹配，等长改动无法识别，改版后应重新运行。路径或大小对不上会在 `mismatches` 中列出。

`observedOnly` 是静态引用未覆盖的实机缓存，适合确认拼接路径的资源。`noEvidence` 列出本次证据没有覆盖的文件，仍可能被其他分支使用。切勿据此自动删除。

静态扫描包括游戏清单、JSON 字段、声音库、glTF/GLB 外置 URI、常见 Lua 模块和脚本、C++ 字符串。对代码只做词法提示。过大的文本、异常 URIs 或无法分析的文件见 `issues`，缺失目标见 `missing`。完整校验还需运行 `validate`。
