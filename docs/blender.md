# 从 FBX 或 Blender 导入角色与场景模型

把源文件和一份 JSON 配方放在游戏的 `art/` 下。若境在临时目录生成自包含 GLB，检查挂点、动作、材质和预算，再写入 `assets/`。玩家只需要导出的 GLB。检查现成 GLB 可直接用 `asset preflight`。

## 导入 FBX 与增量重导

使用 [Blender 5 的原生 FBX 导入器](https://developer.blender.org/docs/release_notes/5.0/pipeline_io/)，已实测 Blender 5.3.1。在工作包根目录运行以下 PowerShell。使用源码时将 `.\Ifscape.Cli.exe` 换为 `python ifscape.py`。

先把模型放在 `MyGame/art/actor/`，在同目录保存 `import.json`。首次检查只需 `source` 和 `output`。把示例文件名改成实际名称。

```json
{
  "source": "厘米.fbx",
  "output": "assets/models/walker.glb"
}
```

```powershell
.\Ifscape.Cli.exe asset blender "..\MyGame\art\actor\import.json" --status --json
```

`--status` 不启动 Blender，也不写工程。`fbx` 给出版本、每个源单位对应的米数、坐标轴、关节数、动作原名和贴图。外置图片缺少映射时，错误 `fbx_textures` 的 `missing` 列出所需文件名，`unused` 列出多余项，`error.fbx` 保留预览。按结果补齐配方。下面的例子用骨架名为 `Armature` 的角色演示。

```json
{
  "source": "厘米.fbx",
  "output": "assets/models/walker.glb",
  "fbx": {
    "textures": {"砖 色.png": "贴图.png"},
    "rename": {"Armature|Walk": "行走"}
  },
  "sockets": ["root", "ball_l", "ball_r"],
  "clips": {"Turn90_L": {"duration": 2}, "行走": {"duration": 1.333333}},
  "budget": {"joints": 65}
}
```

给当前终端指定可信 Blender 的绝对路径，也可每次传 `--blender`。命令不会从工程目录或 `PATH` 猜测可执行文件。以下两步将发布限定在刚检查过的配方、素材、导入器和 Blender 版本上。

```powershell
$env:IFSCAPE_BLENDER = 'C:\Program Files\Blender Foundation\Blender 5.3\blender.exe'
$check = .\Ifscape.Cli.exe asset blender "..\MyGame\art\actor\import.json" --status --json | ConvertFrom-Json
if (!$check.ok -or !$check.inputSha256) { throw '请检查配方、贴图和 Blender 路径' }
.\Ifscape.Cli.exe asset blender "..\MyGame\art\actor\import.json" --reimport --expect $check.inputSha256 --json
```

首次可直接创建，后续 `--reimport` 对比实际文件内容。仅改外置图片也会重导，`changes` 和 `changedTextures` 可定位变更。无变化时复查已有 GLB，跳过 Blender。若 `--status` 返回 `blenderReady: false`，仍可检查 FBX。只有需要转换时才必须指定 Blender。

| `status` | 下一步 |
|---|---|
| `missing` | 目标尚不存在，可以直接创建。 |
| `current` | 本地记录与 GLB、输入都吻合。 |
| `stale` | 目标仍由当前配方管理，输入有变化。可用 `--reimport`。 |
| `modified` 或 `untracked` | 目标被改过，或没有匹配的本地记录。核对并备份后改用新路径，或将目标的 `sha256` 作为 `--replace` 参数。 |

### 只复查预算、动作、材质和挂点

如果模型已有匹配的导入记录，且只改了配方中的 `budget`、`clips`、`materials`、`sockets` 或引擎的 GLB 检查规则，`--status` 会标出 `checkOnly: true`。此时沿用上面两条命令，工具直接检查原 GLB，通过后更新记录，保留上一次转换使用的 Blender 摘要。无需安装 Blender，也不会改写模型。整批操作先执行此类复查，失败时保留旧锁文件并停止后续转换。

`changes` 中的 `validation` 表示 GLB 检查规则有变化。`importer` 表示转换逻辑或依赖 Blender 现场数据的检查发生变化，需要重新转换。旧版记录未区分这两类检查，首次升级需要重导一次。更改署名、动作映射、缩放、轴向、源文件、外置贴图，或指定内容不同的 Blender 程序，也需要重新转换。

### 更新正在使用的模型

已有 GLB 的单件 `--status` 会返回 `bindings`。`clips` 和 `nodes` 分别列出工程中明确引用的动作与节点，各显示前 32 个名字，总数见 `clipCount` 和 `nodeCount`。这些引用来自已保存的场景、预制体、动画层、姿势约束、挂点和 `ifscape.locomotion/1` 角色的动作图、步态与物理配置。`fbx.takes` 是源文件中的动作，导出名称还会受前缀处理和 `fbx.rename` 影响。

若新 GLB 丢失原来可用的动作或节点，`fbx_bindings` 会在写入前中止整批更新。`error.issues` 最多列出 32 个问题，每个名字提供一个 `file` 和 `path` 定位来源，`error.count` 给出总数。`--replace` 也会执行检查。比如 `assets/gait.motion.json` 的 `/clips/1/clip` 仍使用 `Walk`，但源动作改为 `Armature|Stride` 时，可以给配方的 `fbx.rename` 增加 `"Armature|Stride":"Walk"`，再重导。要改游戏里的名字，建议先另存到新输出，迁移引用后执行 `validate` 并试玩。

保留全部骨名也可能改变姿势。[两段 IK](motion3d.md) 和角色预制件的腿部配置会同时检查节点是否沿同一条祖先链排列。遇到不带位移的中间辅助骨时，给 `reach` 同时填写真实转轴 `root` 和 `joint`，再重试。只有整段没有静态偏移且没有平移动画时，工具才会判定它始终为零长度。每帧骨长、手指朝向和角色脚底形状仍用 [inspect --pose](pose_trace.md) 核对。

只有已声明的引用参与校验。Lua 动态选择、`#索引` 仍有效但节点调换、同名动作内容变化都需要实际回放确认。

导入记录放在本机缓存的 `imports/`，按配方和输出绝对路径区分。换机器、移动工程或清空缓存后，已有 GLB 仍可用。重新接管前先核对目标。`--expect` 检查输入，`--replace` 单独保护已有输出。源文件、图片、工具或目标在导出期间变化会中止写入。

### 单位、轴、动作和贴图

- 默认读取文件元数据，导出 Y 向上的米制 GLB。`fbx.scale` 是额外倍率（0.001 至 1000）。仅在源轴标记有误时同时指定 `fbx.up` 和 `fbx.forward`，如 `"Z"` 与 `"-Y"`。轴名可用带负号的 X、Y、Z，须互相垂直。报告保留原轴 `axes` 和实际导入轴 `importAxes`。
- `fbx.textures` 的键是 FBX 记录的图片文件名，值是相对配方目录的 PNG 或 JPEG。内嵌图无需配置。若不同目录里有同名图片，请先在制作端消除歧义。不要填写磁盘绝对路径或 `..`。
- FBX 整文件导入，省略 `collection`。默认导入全部动作，把 `Armature|Walk` 这类确实带有场景对象名前缀的动作还原为 `Walk`。`fbx.rename` 的键使用预览中的完整原名。重名、动作遗漏和过大的时长变化会阻止发布。`animations: "none"` 只导入静态内容。
- 为保留根运动，若境保留逐帧采样，避免 Blender 将近似常量曲线简化为阶跃关键帧。文件可能变大，可用 `budget.bytes` 约束。检查 `blender.fbx.actions`、`rigs`、`textures` 与 GLB 的 `clips`、`skinJoints`、`warnings`，核对速度和落脚点时再运行 `asset gait`、`asset root-motion`。导入不会自动重算游戏的步态或动作图。
- FBX 标准 `MetaData/Copyright` 原文会保留到 GLB 的 `asset.copyright`。可在配方顶层用 `copyright` 追加一段署名，`.blend` 也能使用。动作重定向将目标和源动作的署名原文一并保留。工具不判断授权范围，请按实际要求另附完整许可和项目 `NOTICE.txt`。
- 只导入来自可信制作方的二进制 FBX 7.1–7.x，单文件上限 512 MiB。外部缓存、音频和跨文件引用需先处理。若境重写暂存副本中的图片路径，使用临时目录和离线后台模式，禁用脚本自动执行。此流程没有提供系统级沙箱。复杂材质节点、动画层、约束和驱动器需先烘焙，并在目标玩家里检查。

源码仓库附有可重建的实测样例。它复用第三人称模板中的 [Quaternius Universal Animation Library](https://quaternius.com/packs/universalanimationlibrary.html)（CC0）和程序生成的面板贴图，在指定的**新目录**生成 `厘米.fbx`、`贴图.png` 和使用内嵌图的 `米.fbx`。前者可直接用上面的完整配方，后者需修改 `source` 并去掉 `textures`。

```powershell
& $env:IFSCAPE_BLENDER --background --factory-startup --disable-autoexec --offline-mode --python-exit-code 1 --python tests/fixtures/dcc/make_fbx.py -- "..\MyGame\art\actor"
```

## 只有骨架和动作的 FBX

下载资源时常能选择只含骨架和动作的 FBX。用 `fbx.motionOnly` 建立可复用的动作库。游戏需要带网格的角色，故这类源动作库和配方都保存在工程 `art/` 下。工作台导入模型时仍要求可见网格。上面的样例生成器还会写出 `动作.fbx`，可把下面的配方保存为 `art/actor/动作.json`。

```json
{
  "source": "动作.fbx",
  "output": "art/actor/动作.glb",
  "fbx": {"motionOnly": true},
  "sockets": ["root", "pelvis"],
  "clips": {"Turn90_L": {"duration": 2}}
}
```

在工作包中沿用前面指定的 `IFSCAPE_BLENDER`，用 `--recipe` 告诉预检这里需要骨架和动作，不要求网格。成功时 `assetKind` 为 `motionLibrary`。纯动作来源可以超过每套蒙皮 256 个关节，可另设 `budget.joints`。常规模型仍须提供网格并满足玩家预算。源动作和角色可各自更新，重定向会另写一份有网格、可直接播放的 GLB。

```powershell
$p = '..\MyGame'
.\Ifscape.Cli.exe asset blender "$p\art\actor\动作.json" --reimport --json
.\Ifscape.Cli.exe asset preflight "$p\art\actor\动作.glb" --recipe "$p\art\actor\动作.json" --json
.\Ifscape.Cli.exe asset retarget-plan "$p\art\actor\动作.glb" "$p\assets\models\walker.glb" --root root --clip Turn90_L --prefix bank_ --out "$p\art\actor\转身.json" --json
```

检查 `status`、`coverage`、`pairs` 和 `warnings`。确认骨架匹配后再烘焙。`--prefix` 避免碰到目标原有的同名动作。下面的输出保留目标材质和原动作，并新增 `bank_Turn90_L`。跨体型或需要绑定手脚时参阅[动作重定向](retarget.md)。

```powershell
.\Ifscape.Cli.exe asset retarget "$p\art\actor\动作.glb" "$p\assets\models\walker.glb" --profile "$p\art\actor\转身.json" --out "$p\assets\models\turner.glb" --json
```

## 多人签出与批量重导

团队清单是可选的，既能登记可见角色，也能登记纯动作库。文件都留在工程里，供已有的版本管理流程使用。

### 从已导入的模型开始

在完成单件导入的工作站运行下列命令。第一步只预演。核对 `output`、`sha256` 和 `files` 后，第二步才写入文件。使用其他清单时，两步都传 `--imports 路径`。

```powershell
$recipe = '..\MyGame\art\actor\import.json'
$plan = .\Ifscape.Cli.exe asset fbx-register $recipe --json | ConvertFrom-Json
if (!$plan.ok -or !$plan.planHash) { throw '请检查本机导入记录与模型内容' }
$plan.files
.\Ifscape.Cli.exe asset fbx-register $recipe --apply $plan.planHash --json
```

登记不会启动 Blender 或改动模型、配方和原图。首次登记创建 `art/imports.json` 与 `art/imports.lock.json`。后续登记在已有清单末尾追加一项，保留原有顺序和换行。已登记同一内容时 `files` 为空。请在源文件和模型仍与导入记录一致时登记，`unverified_import` 表示需要先在原工作站检查这项导入。若刚改过源件，按单件流程重导后重新预演。`stale_plan` 表示工程副本或输入已变化。若出现 `import_recovery`，保留当前清单，核对 `file` 和可用的 `original` 副本再合并。

### 从配方开始

也可以在已有游戏的 `art/imports.json` 手工列出配方。名称相对清单目录，不递归扫描磁盘，不接受通配符、`..`、重复输出或嵌套清单。每份清单可列出 1–1024 个二进制 FBX 配方。

```json
{"imports":["actor/import.json","actor/动作.json"]}
```

```powershell
$set = '..\MyGame\art\imports.json'
$check = .\Ifscape.Cli.exe asset blender $set --status --json | ConvertFrom-Json
$check.summary
$check.changes
if (!$check.ok -or !$check.inputSha256 -or $check.status -eq 'blocked') { throw '请核对文件和 Blender 路径' }
.\Ifscape.Cli.exe asset blender $set --reimport --expect $check.inputSha256 --json
```

把 `imports.lock.json`、清单、配方、源 FBX、外置图片和生成的 GLB 一起纳入版本管理。锁文件记录相对名称与内容摘要，只适用于可信制作团队。请勿编辑它，也别把本机缓存或 Blender 安装目录提交进工程。

交付前使用 [`asset audit`](asset-audit.md) 的 `--imports art/imports.json` 查清过期模型和受影响的场景。给 [`package`](build.md) 加上同一参数，在源件与输出不一致时中止打包。这两个命令只复核指定的清单，不会启动 Blender。

### 只改一个模型

选中已保存的单件配方时，若境会检查工程的 `art/imports.json`。精确列出的配方会使用共享记录，结果中的 `imports` 给出清单路径。没列入清单的单件继续使用本机记录。若团队按角色或场景分了清单，请显式指定 `--imports`。例如美术只签出了主角的源件和生成物，仍可单独检查、重导。

```powershell
$recipe = '.\Game\art\actors\knight\body.json'
$set = '.\Game\art\actors\imports.json'
$check = .\Ifscape.Cli.exe asset blender $recipe --imports $set --status --json | ConvertFrom-Json
if (!$check.inputSha256 -or $check.status -in 'untracked','modified') { throw '请核对输入、输出和 Blender 路径' }
.\Ifscape.Cli.exe asset blender $recipe --imports $set --reimport --expect $check.inputSha256 --json
```

清单中已登记输出的单件只需自身的配方、源文件和图片，加上清单及锁文件。新输出还要核对同一清单内其他配方声明的目标，不读取其 FBX 和图片。提交只更新这一件的记录，保留其他工作中的条目。新增、移除或统一检查多个配方时仍用整份清单。清单和锁在预检后发生变化，请重新检查。

已登记的模型可以用 [asset move](asset-audit.md) 移到 `assets/` 下的新位置。预演会列出配方、锁文件和场景中需要修改的字段。若移动前已改过 FBX 或贴图，重导仍会检测到这些变化，只更新新路径的结果。源文件、授权和 `art/` 中的动作库留在原处。独立的单件配方需要先加入清单并完成一次 `--reimport` 才能这样移动。

- 签出时用 `--status` 复查。`current` 表示已核对磁盘上的输入和结果。无 Blender 时 `blenderReady` 为 `false`，可核对现有内容和提交 `checkOnly` 复查，无法核对本机 Blender 版本或转换模型。只移动相同的可执行文件或改变 JSON 的换行、缩进不会触发转换。
- `stale` 表示需要生成、更新或登记文件。`summary` 统计整份清单，`changes` 最多列 24 条，`changedTextures` 最多列 12 个贴图名。指定 Blender 后，`--reimport` 仅转换缺失和过期项。同一进程最多处理 16 件，按源文件和图片估算分组，每组约 192 MiB，单件超出时独立处理。`blenderRuns` 给出实际启动次数。
- `blocked` 表示目标被改过或无法确认归属。先核查 `modified` 或 `untracked` 项，再改用新路径，或备份后在**单件配方**上用 `--replace` 确认旧摘要，最后更新整份清单。移出清单的配方列在 `detached`，已生成的文件仍保留。
- 所有转换通过预检后才开始发布，最后更新锁文件。常规写入失败会回退本次写入。若此时另有人改动同一模型，`import_recovery` 会列出 `file` 和可用的旧副本 `original`，请先备份双方版本再手动合并。断电或强制终止后，用版本管理核对 GLB 和锁文件，再检查状态。

## 试一只会振翅的机械燕

在引擎源码根目录运行下面的 PowerShell。第一行改成本机可信的 Blender 可执行文件绝对路径。`$demo` 必须是新目录。脚本从零生成珐琅纹理、黄铜羽片、13 个关节、两个循环和单独的静态停靠架。可直接打开生成的 `swallow.blend` 查看。

```powershell
$blender = 'C:\Program Files\Blender Foundation\Blender 5.3\blender.exe'
$demo = Join-Path $env:TEMP ('ifscape-swift-' + [guid]::NewGuid())
& $blender --background --factory-startup --disable-autoexec --python-exit-code 1 --python tests/fixtures/dcc/make_swift.py -- $demo
python ifscape.py asset blender "$demo/swallow.json" --blender $blender --json
python ifscape.py asset blender "$demo/perch.json" --blender $blender --json
python ifscape.py asset preflight "$demo/assets/swallow/swallow.glb" --recipe "$demo/swallow.json" --json
```

在已安装的开发包中，可将示例里的 `python ifscape.py` 换为 `Ifscape.Cli.exe`。生成机械燕的[示例源文件](../tests/fixtures/dcc/make_swift.py)在引擎仓库。已有作品可以直接从配方开始，检查现成 GLB 无需安装 Blender。

## 一个配方管一次导出

下面的配方放到 `art/swallow/swallow.json`，同目录放 `swallow.blend`。

```json
{
  "source": "swallow.blend",
  "output": "assets/swallow/swallow.glb",
  "collection": "Flight",
  "animations": "tracks",
  "sockets": ["heart", "tip.R", "tip.L"],
  "materials": ["Peacock", "Sunlight"],
  "clips": {
    "flap": {"duration": 0.5, "loop": true},
    "soar": {"duration": 2, "loop": true}
  },
  "budget": {"draws": 6, "triangles": 24000, "joints": 13, "bytes": 1200000}
}
```

- `source` 相对配方目录。`output` 相对最近一层含 `game.json` 的项目根，找不到项目时相对配方目录。用正斜杠，源文件须在配方目录或其子目录，目标必须是 `assets/` 内的 `.glb`。
- `collection` 选取一个集合及其子集合。请将骨架和挂点一起放入，确保当前视图层包含它们。省略时选择活动场景。导出器排除相机、灯和扬声器，会在进程内显示被选对象，忽略视口中的临时隐藏状态。
- `animations` 默认 `actions`，使用活动动作或已放入 NLA 的动作。`tracks` 按 NLA 轨道导出，适合把条带和修改器合成一个片段。`none` 只导出静态姿势且预检要求无动画。片段按场景帧率逐帧采样，起点移至零。参考 [Blender 的 glTF 动画导出说明](https://docs.blender.org/manual/zh-hans/4.5/addons/import_export/scene_gltf2.html)。
- `sockets`、`materials` 和 `clips` 是必需项清单，允许额外内容。挂点用唯一的骨骼或空物体名。时长单位是秒，允许 0.001 秒偏差。`loop` 检查首尾变换与形态键权重的连续性，播放是否循环仍由游戏指定。
- `budget` 按 glTF 默认场景的实际网格实例统计三角形和图元数。`draws` 是主画面逐图元绘制的估算，不含阴影、镜面或额外透明处理。`joints` 看单套蒙皮的最大关节数。以上要求均可省略。

## 保留眨眼、嘴形与展翼

选中集合含相对形态键时，工具自动导出目标、法线、可用的切线和权重轨道，并允许 Blender 省略零增量。`"animations": "none"` 会关闭权重动画。请为对象和形态键分别设置唯一名字，预检报告的 `morphs` 会列出节点名、目标名和初值。[表情与运行时覆盖](morph3d.md)介绍如何在游戏中使用。

有形态键时，导出器必须对整次导出关闭「应用修改器」。本次所选网格若有视口启用的非骨架修改器，工具会指出需要处理的对象。请在制作副本中固定拓扑、烘焙修改器，然后再导出。绝对形态键需先转换成相对形态键。

试一个可重建的样例。在前面的 PowerShell 中沿用 `$blender`。

```powershell
$wink = Join-Path $env:TEMP ('ifscape-wink-' + [guid]::NewGuid())
& $blender --background --factory-startup --disable-autoexec --python-exit-code 1 --python tests/fixtures/dcc/make_morph.py -- $wink
python ifscape.py asset blender "$wink/wink.json" --blender $blender --json
```

## 修改模型后保留已有成果

首次导出只创建新文件。更新时，先确认准备替换的 GLB，再把它的原 SHA256 交给命令。若模型在导出期间被别人改动、配方变更、源文件更新或检查不通过，现有版本会保留。

```powershell
$old = (Get-FileHash -LiteralPath "$demo/assets/swallow/swallow.glb" -Algorithm SHA256).Hash
python ifscape.py asset blender "$demo/swallow.json" --blender $blender --replace $old --json
```

只打开可信的本机作品。导出以 [Blender 后台进程](https://docs.blender.org/manual/zh-hans/5.3/advanced/command_line/arguments.html) 运行，使用出厂设置、禁用文件脚本自动执行，不保存打开的原件。它不提供系统级隔离。依赖自动运行 Python 脚本的驱动器应先烘焙。纹理建议打包，外部依赖不会计入 `sourceSha256`。本流程在 Windows 的 Blender 5.3.1 实测，其他版本的导出选项和二进制结果可能不同。

## 查看检查结果

独立命令 `asset preflight FILE.glb [--recipe RULES.json] --json` 也接受仅包含 `clips`、`materials`、`sockets` 或 `budget` 的检查文件。成功时查看 `clips[].seam`、`skinJoints`、`materialSlots`、预算实测和 `warnings`。失败时查看 `error.path` 或 `error.issues`。例如 `/animations/0/channels/4` 对应第一段动画的第五条轨道，循环问题会给出节点和差值。

- 接受单个二进制块、内嵌 PNG 或 JPEG 的自包含 [glTF 2.0 GLB](https://registry.khronos.org/glTF/specs/2.0/glTF-2.0.html)。此预检流程要求普通三角面和首套 UV，检查索引、属性范围和图像签名。形态增量和权重动画输出允许稀疏访问器，其他稀疏数据或压缩网格请先展开。不会解码每个像素。
- 每套蒙皮上限 256 个关节，每个顶点最多 4 个影响。多出的影响、无效索引、负骨骼权重和全零骨骼权重需要在源模型修正。骨骼权重未归一会给出提醒。角色动画可使用平移、四元数旋转、缩放和形态键权重。形态键允许负值。
- 循环首尾的平移与缩放向量差、每个形态键的权重差各容许 0.001，旋转差容许 0.25°。四元数正负等价，三次样条比较关键值。首尾速度、衣摆碰撞、脚步漂移和实机配色仍需复查。可在[工作台](studio-3d.md)选中模型，查看动作与挂点，再在[运行中跟踪](motion3d.md)关键部位。
