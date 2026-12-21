# 画面研读 · study

想确认翅膀展开的那一刻，镜头是不是跟得太快？先找到事件前后几帧，保留相机、角色和声音的记录。改完参数，再让玩家在同一段输入下比较。

## 第一次打开

在 Windows 工作包目录中运行。命令返回的 `page` 可以直接双击，`sheet` 是整张预览图。

```powershell
$r = .\Ifscape.Cli.exe study .\Engine\templates\basic3d --script initial.json --at 0,30,60 --entity cube --json | ConvertFrom-Json
if ($r.ok) { Start-Process -FilePath $r.page }
```

在源码根目录可以用《风铃谷》试玩拾取羽毛的瞬间。下面两次观察使用同一条操作路线，第二次把跟随镜头拉远。每次自动生成新目录，原工程与回放都留在原处。

```powershell
$a = python ifscape.py study vale --script wind.json --event feather.found --around 20 --entity courier --select /state/wind --json | ConvertFrom-Json
$b = python ifscape.py study vale --script wind.json --against (Split-Path $a.report) --set /config/cameraDistance=7 --json | ConvertFrom-Json
if ($b.ok) { Start-Process -FilePath $b.page }
```

- 方向键切换画面，按 **C** 启用或关闭对照。拖动分界线查看左边的参考图和右边的当前图。也可从下拉框选择同一轮里的两个时刻。
- 「原点」显示实体的世界原点投影。轨迹图按场景会话分开，三维可切换俯视、正视与侧视。原点在画面内，实体仍可能被遮挡。
- 展开「事件与声音」下的整段记录，有截图的时刻可以跳转到对应原图。「绘制与混音」记录采样时的配乐、主音量和各循环声的目标增益、声像与播放速率。淡入淡出过程中，实际音量与目标值会有差异。
- 在 Windows 上加 `--wav`，研读页就能播放游戏的整段离线混音。点「听这一刻」或任一事件的时刻，可从约半秒前回听两秒。没有截图也能听。「交给 AI」同时标出 `mix.wav` 内的起始采样帧，便于精确检查。只采集游戏内部声音。
- 「标点」后点击想讨论的位置，再用「交给 AI」写下感受。复制内容，附上工程和研读目录路径。标点和输入的备注只留在当前页面，关页前请自行保留。页面离线运行，不会发送内容。
- 研读目录包含操作、截图、状态与备注，分享前请核对。要在游戏内保存带完整原始上下文的反馈，仍可在 Studio 按 **F8**。

## 从像素追到模型和布光

Windows 版可加 `--pixel X Y`，左上角为 (0, 0)，最多选 16 点。若要在图上随意取样，加 `--surfaces`。这两个选项会使用 D3D12 开发播放器。常规游戏与发行包无需准备额外的图层。

```powershell
$p = .\Ifscape.Cli.exe study .\Engine\templates\basic3d --at 30 --pixel 640 360 --json | ConvertFrom-Json
$p.pixels[0].samples
$sample = (Get-Content -Raw -Encoding utf8 $p.report | ConvertFrom-Json).moments[0].surfaces.samples[0]
$sample.surface
$r = .\Ifscape.Cli.exe study .\Engine\templates\basic3d --at 30 --surfaces --entity cube --pixel 640 360 --json | ConvertFrom-Json
if ($r.ok) { Start-Process -FilePath $r.surfaces[0] }
```

- 单独用 `--pixel` 时，每点绘制一个 2×2 像素块以保留贴图导数，整帧附加回读至多 4 KiB。JSON 中的 `finalRGB` 是最终成片的 8 位颜色。`position` 为世界坐标，`uv` 已应用材质变换，`normal` 为世界空间着色法线。`instance` 是实例文件内从零起算的位置。内嵌图用 `模型路径#图像序号` 标识。
- 命中[投影贴花](materials.md#投影贴花)时，`decal` 记录最上层生效的贴花实体、优先级、接收层和所用图片。全图的「贴花」层按这些实体分色。透明孔洞、角度被拒绝及图层不匹配处会显示下方的有效贴花。镜面上能看到的画外贴花只影响反射颜色，查询对象仍是镜面。`surface.decalMask` 是接收网格的图层。
- `--surfaces` 生成离线「表面与布光」页。选一层，点「对照成片」拖动分界，点击锁定，方向键微调，Esc 解锁。可复制当前点的 JSON。每个时刻的 `surfaces.entities` 给出所选实体及大面积实体的可见像素、覆盖比例、边界框和平均亮度。`catalog.json` 记录全部可见绘制段。分层 PNG 可直接查看，保留 `tiles` 才能任意取样。每帧上限约 900 万像素，每次共 1,600 万像素。复杂画面可占数十至数百 MB。
- `direct` 包含太阳和局部灯照明，`indirect` 包含环境光、反射和漫反射光场，已乘环境可见度，`emission` 包含自发光与无光照材质的底色。三者相加得到雾效前的线性 RGB。`sunVisibility` 为空表示该点未查询日影。诊断全图中的光照预览按通道压缩亮度后转 sRGB。
- 观察的是当前帧经过抖动的像素中心处的不透明与镂空网格。水面、半透明、天空、特效或界面可能覆盖它。抗锯齿、景深、调色等会进一步改变成片。边缘与镜面高光处，单点与全图也可能因插值精度不同而产生差异。需要精确比较边界时，选全图并保持 `--history` 一致。诊断增加绘制和临时显存，测性能请用常规 `benchmark`。

## 选取时刻

比较不同图形路径时，保留相同工程、脚本和采样位置。`index.json` 的 `host` 区分 `opengl`、`d3d12` 与 `webgl2`，Windows 上用 `device.path` 核对实际使用的路径。`--against` 会保留参照版的设备信息。对两份 `inspect` 报告使用 `compare` 时，默认只把设备列入 `devices` 供核对。要把渲染路径变化本身作为失败条件，可加 `--select /resources/gpu/device/path`。

Windows 可以加 `--history 16`，让每张截图之前的最多 16 个模拟步真正绘制。对开启了[时间抗锯齿](lighting.md)的游戏，在「绘制与混音」中检查历史是否已建立。初次抓取、查看预制件材质、对照单帧反馈时可省略此参数。

```powershell
python ifscape.py study templates/locomotion --script course.json --at 24,25,82,108,150 --history 16 --renderer gl43
```

`screenshot` 和带截图的 `inspect` 也接受 `--history 1..32`。可在回放根部设置 `renderHistory`。每个时刻只输出要求的图片，相邻区间共用已绘制的步骤。游戏的 `draw` 应只提交画面。历史长度和抖动相位依赖实际绘制的帧，做逐像素比较时应固定平台、帧选取和预热长度。此功能用于离线采样，和 `--pace`、基准步骤互斥。

Windows 离线回放使用 `renderHistory` 连续取图时，最多并行编码 8 张 PNG，待编码的原始像素共用 64 MiB 预算。显卡读回、写文件和报告的顺序始终与脚本一致。超出预算会先等待前面的任务，不跳过画面。单张大于预算的图片和表面采样仍同步处理。

要查看 D3D12 [显示插值](build.md#高刷新率下的-3d-运动)，用 `inspect` 运行带 `renderHistory` 的回放，在 `capture` 上指定 `subframe`。数值为从上一步到当前步的比例，范围 0 到 1。下例先取得第 29 步与第 30 步中间的姿势，再取第 30 步。两张图的脚本状态、事件和 HUD 都是第 30 步。没有前一步或发生切镜时均取当前姿势。按比例递增采样才能保留连续的抗锯齿历史。该字段不能与表面分层采样合用。

```json
{
  "renderHistory": 4,
  "windowsRenderer": "d3d12",
  "steps": [
    {"op": "advance", "frames": 30},
    {"op": "capture", "name": "between", "subframe": 0.5},
    {"op": "capture", "name": "end", "subframe": 1}
  ]
}
```

| 选项 | 用法 |
|---|---|
| `--script route.json` | 读取指定路径或工程 `tests/` 下的回放。传 `-` 可从标准输入读取。省略时以无输入运行，默认观察两秒。 |
| `--at 0,40,60:120:15` | 指定回放步或起点、终点、步距。不指定时默认均匀抽取最多六个时刻。 |
| `--mark "73=拾取羽毛"` | 添加一个时刻和说明，可重复。与 `--at` 合并。 |
| `--event feather.found --occurrence 2 --around 8` | 查找第二次同名游戏事件并抽取前后各 8 步。默认第一次、前后各 12 步。先进行一次事件搜索，再核对真实绘制回放的触发时刻。找不到时，错误中返回已见事件名。 |
| `--select /state/wind` | 跟踪一个 JSON Pointer。最多 8 个。可观察 `/camera3d/fov`、`/config/speed` 等。 |
| `--entity courier` | 最多选择 4 个实体，显示世界坐标、逻辑像素坐标、动画和可匹配的场景声明。 |
| `--until 120` | 到第 120 步立即停止并取样。后续命令及断言不执行。 |
| `--frames 60` | 在原有回放后追加 60 步。没有回放时控制整个时长。 |
| `--wav` | Windows，1 步至 1 小时。保存 48 kHz、16 位双声道 PCM，约 11.5 MB/分钟。每个实际推进的固定步产生 800 个采样帧，T1 从第 0 帧开始，T0 指向开头。暂停期间没有推进就不录入额外静音。峰值按量化、限幅前的信号统计。 |
| `--against 目录` | 对照同一工程 ID、输入序列、初始场景、种子与截止条件的旧研读。省略选帧时复用旧时刻。可改变内容、平台或 `--set` 参数。 |
| `-p web` | 在 WebGL 2 测试宿主绘制，默认使用 Windows。 |
| `--out 目录` | 指定全新目录。省略时使用引擎报告目录。 |

**时间基准**以每秒 60 步的 `tick` 为准。第 0 步位于启动和命令行 `--set` 之后，脚本命令之前。其他时刻位于该步更新之后、下一条命令之前。场景切换后 `frame` 可以归零，`tick` 继续累计。脚本自带的截图和快照改由研读统一采样，原有断言继续执行。每次最多采集 16 张图，总计不超过 4000 万像素。

## 接续和复验

在使用[场景声源](acoustic-scenes.md)的工程中，研读页会列出主房间、干湿目标、可听声源、距离和遮挡。`moments[].audio.acoustics` 可对照每张图的声场，`timeline.cues` 用 `emitter3d` 和 `acousticZone` 标明来源。连续改变同一区域的混响增益会合并显示。

AI 可以先读 `index.json` 和 `sheet.png`，只打开有疑问的原图。索引中的 `moments` 给出相机、实体、观察字段、绘制计数和图片路径。按 `tick` 关联 `timeline.events` 与 `timeline.cues`，便能找到抽帧间的一次性触发。实体的 `source` 指向场景 JSON。根级 `sameNames` 仅提供字段和事件的同名代码行，不能证明执行位置。生成的 `replay.json` 可直接交给 `inspect` 复验。

```powershell
python ifscape.py inspect vale --script $a.replay --mix-audio --report .\reports\check.json --out .\reports\check
```

- 选中字段的值超过 1024 字节时，索引保留长度和摘要。事件与音频列表各保留前 256 条，连续调音合并，截断见 `timeline.omitted`、`eventOverflow`、`audioOverflow`。要逐条检查，请读复验报告。
- Windows 记录离线混音峰值，Web 记录音频请求。跨平台像素允许存在差异，`meanRGB` 为 RGB 各通道绝对差的均值，范围 0 到 255。若场景、会话或帧号不同，`reference.aligned` 为假。抽帧数据不代表实时帧率，性能测试请用 `benchmark --render`。
- 参考研读若用 `--event` 找到某次事件，下一轮只需指定 `--against` 并沿用相同回放。页面与命令结果中的 `referenceEvent` 会提示同一次触发是否提前、推迟或未记录到。画面仍按原来的回放步比较。
- 若断言失败或指定字段、实体从未出现，命令返回失败。能完成采样时仍保留页面和错误，供定位问题。`--no-build` 会校验现有构建和源码，内容变化后请重新构建。
