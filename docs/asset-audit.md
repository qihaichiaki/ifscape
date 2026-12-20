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

## 查找导入过期的模型

已使用 [FBX 团队清单](blender.md) 的工程可在审计时加 `--imports art/imports.json`。路径相对工程，也可传入这个工程内的绝对路径。多份清单重复传参，确保每份输出只有一个归属。无需 Blender。

```powershell
python ifscape.py asset audit $p --imports art/imports.json --json
python ifscape.py asset audit $p --imports art/imports.json --why assets/models/boat.glb --json
```

`why.import` 给出模型的源 FBX、配方、清单和状态。`imports.issues` 列出不匹配项及静态引用它们的场景。若外置图片变化，`changedTextures` 对应 FBX 内部的图片名，`textureFiles` 指向工程中的实际路径。`checkOnly` 表示只需复查已有模型。

`--why` 或 `--scene` 只影响引用视角，仍会检查指定清单中的所有记录。检查失败或超出 `--max-bytes` 预算时返回非零退出码。请先核对共享锁和签出内容，再处理 `asset blender <清单> --status` 列出的变化。此操作不会转换模型或采用本机缓存替团队登记。

## 把运行证据叠上去

```powershell
python ifscape.py inspect $p --platform windows --render --script .\route.json --snapshot-at 1,90,240 --report .\route-report.json --select /scene
python ifscape.py asset audit $p --observed .\route-report.json --json
```

选取真实路线上的模拟步，或省略脚本与快照参数，只检查初次入场。可多次传入 `--observed`。工具读取每个快照及末帧的 `resources.files`，能看到这一刻仍在缓存里的预载和运行时读取文件。已经卸载、从未走到或绕开该缓存的读取可能遗漏。按工程 ID、路径与字节长度匹配，等长改动无法识别，改版后应重新运行。路径或大小对不上会在 `mismatches` 中列出。

`observedOnly` 是静态引用未覆盖的实机缓存，适合确认拼接路径的资源。`noEvidence` 列出本次证据没有覆盖的文件，仍可能被其他分支使用。切勿据此自动删除。

静态扫描包括游戏清单、JSON 字段、声音库、glTF/GLB 外置 URI、常见 Lua 模块和脚本、C++ 字符串。对代码只做词法提示。过大的文本、异常 URIs 或无法分析的文件见 `issues`，缺失目标见 `missing`。完整校验还需运行 `validate`。

## 移动或改名

`asset move` 处理 `assets/` 中的单个文件或整个目录下的挂载文件。先在 Studio 保存需要保留的草稿，再预演一次。工作包里将 `python ifscape.py` 换成 `.\Ifscape.Cli.exe`。

```powershell
$project = '..\MyGame'
$from = 'assets/rocks/base.png'
$to = 'assets/材质/岩石 底色.png'
$plan = python ifscape.py asset move $project $from $to --full --json | ConvertFrom-Json
$plan | ConvertTo-Json -Depth 10
```

核对 `moves`、`references` 和 `blockers`。每处自动改写给出原文件、JSON Pointer、类型及新旧值。脚本提示给出行号。默认每组最多显示 20 项，完整数量看 `counts`。`--full` 只改变显示范围。目录的目标参数是新目录名，已有文件一律不覆盖。

```powershell
if (-not $plan.ok) { throw '请先处理预演报告中的问题' }
$saved = python ifscape.py asset move $project $from $to --apply $plan.planHash --json | ConvertFrom-Json
if (-not $saved.ok) {
    $saved.error | ConvertTo-Json -Depth 10
    throw '移动未完成'
}
$saved | Select-Object receipt, backup, validated
python ifscape.py build $project --platform windows --dev --json
```

使用预演的 `planHash` 提交。工程副本、文件内容、引用清单或历史位置变化后，请重新预演。命令与 Studio 保存共用本机写锁，先备份原件，再放入目标、更新引用、撤下旧文件，最后校验项目并复核内容。隐藏文件、空目录和未挂载的原始美术素材留在原处。多个文件按顺序发布，协作者应等命令完成后再刷新资源、构建或保存。

- 可更新清单预载、场景和预制件的模型、贴图、材质、音频、灯光、实例流与嵌套来源，以及声音库、精灵图集、动画图的已知路径。散布和地形配方中的已知素材字段也会参与核对。仅修补对应 JSON 值。移动模型或它的外置文件时，重算 glTF/GLB 图片与缓冲区的相对 URI，保留二进制区块。
- 角色预制件声明 `properties.locomotion.schema = "ifscape.locomotion/1"` 时，`graph` 指向的 `.graph.json` 和 `ragdoll` 指向的 `.ragdoll.json` 可以与模型、步态文件一起移动。其他自定义属性需要人工核对。
- [FBX 导入清单](blender.md)登记的模型在配方、锁文件和 GLB 摘要一致时可同步修改输出路径。预演中的 `fbxOutput`、`fbxRecipe` 和 `fbxLock` 分别对应输出记录、配方及其摘要、整份锁文件的摘要。原图和源文件的摘要保持原值，后续用清单复查。手改的模型、未登记的配方和失效的锁会阻止提交。
- 保持原扩展名及 `.prefab.json` 等格式后缀。避开纯大小写改名、链接、只读原件、Windows 固定图标和 Lua 模块。工具遇到代码线索、动态前缀、回放或自定义数据中的同形路径会指出位置并停止写入。仍需自行核对运行时拼接、第三方脚本、未挂载的制作工程及静态分析未覆盖的路径。

### 撤销与恢复

保留 `receipt`。撤销也先预演，核对后再提交。与移动无关的后续修改可保留。涉及文件被重写、原路径被占用、新增引用或备份不符时，先处理冲突。

```powershell
$undo = python ifscape.py asset move $project --undo $saved.receipt --json | ConvertFrom-Json
$undo | ConvertTo-Json -Depth 10
if ($undo.ok) {
    python ifscape.py asset move $project --undo $saved.receipt --apply $undo.planHash --json
}
```

原稿在 `backup/originals/`，按工程相对路径存放。`scope.json` 记录移动名单、改写位置和前后摘要。每次成功操作都有新的本地回执，撤销时恢复原始字节。历史与当前工程副本和 Studio 历史目录绑定，不随游戏打包。

若写入失败，工具会按逆序恢复能够确认归属的文件。出现 `rollback_conflict` 时请暂停协作写入，保留错误中的 `backup`、`recovery` 和当前工程，按 `files` 对照 `scope.json`。先把其他人的新稿复制到安全位置，再从 `originals/` 逐个比较、合并并检查引用。`recovery` 可能含并发写入或暂存的额外版本，确认无遗漏后再清理。进程异常中止时，查看 Studio 的 `history/<工程副本 ID>/moves/` 与工程根目录的 `.ifscape-move-*`。缺少 `complete` 标记的事务需要人工核对。恢复后运行 `validate`、`asset audit --why` 和相关场景回放。
