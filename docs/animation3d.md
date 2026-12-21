# 同步步态与动作事件

让角色从走路过渡到跑步时，先在每段动画标出左、右脚接触地面的时刻。播放器让两段动画分别在自己的落脚点采样，声音和命中逻辑只收到一组事件。这个做法借鉴了 [Unreal 的同步标记](https://dev.epicgames.com/documentation/unreal-engine/animation-sync-groups-in-unreal-engine)。若境由玩法保存一条公共相位，换动作、回放和逐帧研读都能指定从哪里开始。

要先体验完整的角色流程，打开[第三人称运动模板](../templates/locomotion/README.md)。按 Tab 查看实际速度、周期行程和落脚信息。沿台阶跑到条纹墙，再对照[姿势脚本](../templates/locomotion/assets/scripts/pose.lua)检查受阻时的步态、声音和足部修正。

要把步态接到起跳、落地、攻击等动作，并在打断时接续当前姿势，可直接把本页的配置接入[角色动画状态图](animation_graph3d.md)。

动作库里已有多方向跑步、启停和转身片段时，可用[动作匹配](motion_matching3d.md)按支撑姿势和目标轨迹搜索合适的起始帧，并查看同一路线上的脚滑与运行成本。

多人使用同一套角色时，C++ 中每个模型与配置只需构造一次播放器或只读动作图。导入时，如果一个片段的骨骼轨道都是线性插值且共享关键帧时间，引擎会合并时间轴，每次采样只查一次区间。关键帧保留原始精度。不同时间轴、阶跃和三次曲线照常按轨道采样，无需为此重烘动作。

多人场景需要降低远处角色的绘制量时，可用 [asset lod](lod.md) 保留骨骼、挂点和动作，先检查冲刺与攻击时的表面偏差，再接入场景的 `lodModel`。

## 把落脚点对齐

在 `assets/gait.motion.json` 中写入下面的配置。示例使用 [Quaternius Universal Animation Library](https://quaternius.com/packs/universalanimationlibrary.html) 的原地片段。角色根节点由[移动控制器](character3d.md)驱动。相位表示已走过的周期比例，譬如长度为 1.2 秒的动作在 0.3 秒落脚，标记值就是 0.25。

```json
{
  "sync": [0, 0.5],
  "clips": [
    {"clip": "Idle_Loop", "speed": 0},
    {"clip": "Walk_Loop", "speed": 0.975, "sync": [0.10, 0.60]},
    {"clip": "Jog_Fwd_Loop", "speed": 5.357, "sync": [0.05, 0.55]},
    {"clip": "Sprint_Loop", "speed": 8.25, "sync": [0.05, 0.60]}
  ],
  "events": [
    {"name": "step", "tag": "ball_l", "phase": 0, "minSpeed": 0.25},
    {"name": "step", "tag": "ball_r", "phase": 0.5, "minSpeed": 0.25}
  ]
}
```

顶层 `sync` 给出公共相位，必须从 0 开始、严格递增、小于 1。各片段按相同顺序填写自己的接触相位。循环片段允许首个接触点晚于第二个，例如 `[0.8, 0.3]` 表示第二次接触跨过了片段开头。两点之间线性映射。片段省略 `sync` 时沿用公共值。仅需偏移整个周期时，顶层可省略，片段写 `"sync":[0.3]` 即可。

在 Lua 的 `update` 中每个固定步调用一次。假设 `c.state.actor` 是 `c.character3D` 的结果。

```lua
local s = c.state
local v = s.actor.velocity
local speed = math.sqrt(v[1]*v[1] + v[3]*v[3])
local f = c.animation3D("hero", "assets/gait.motion.json", {
    phase=s.gait or 0, speed=speed
})
s.gait = f.phase
for _, e in ipairs(f.events) do
    if e.name == "step" and s.actor.grounded then
        c.post("step", {foot=e.tag, floor=s.actor.floorId, fraction=e.fraction})
    end
end
```

可将 `c.post` 换成[声音事件](soundbank.md)的 `c.cue("step", {floor=s.actor.floorId, emitter="hero"})`。实际速度建议从扣除移动平台位移的地面运动求得，撞墙停下时不应继续踩出脚步。急停、加速和转向的平滑由玩法控制。同步只控制采样时刻，复杂地形仍需[足部 IK](footing3d.md)。

### 由动作决定支撑时长

`asset gait` 生成的每个片段带有 `stance`。元素和 `sync` 的标记一一对应，表示从该标记开始保持支撑的时长，占原片段完整周期的比例。允许跨下一个标记或周期末尾。所有片段一起填写或一起省略，限非负速度的循环动作。待机双脚一直触地时填写 `[1,1]`。

运行时 `f.stance` 返回对应的**公共相位跨度**。按距离推进时，播放器先混合各片段在支撑期间走过的距离，再按同步点映射回公共相位，因此两脚交替的时长可以不等。按时间推进时使用源周期的时间比例。即使本步行程为 0 也可以读取。没有这组数据时，Lua 返回值不含该字段，C++ 的 `AnimationFrame3D::stance` 为空。

对上例左、右脚分别用 `i=1` 和 `i=2`，得到的权重可用作 [footing3D](footing3d.md) 的 `plant` 起点。其它同步点布局应取对应的标记相位。

```lua
local u=(f.phase-(i-1)*.5)%1
local fade=.05
local w=math.max(0,math.min(1,(f.stance[i]-u)/fade+.5))
foot.plant=f.stance[i]==1 and 1 or w*w*(3-2*w)
```

### 让肩臂和脚步共用节拍

角色在两三步之间换挡时，可以让双腿立刻改变步幅，肩臂稍晚展开。接上例，假设 `dt` 为本步时长，预留第 1、2 层给上身，其它动作从第 3 层开始。

```lua
local blend=1-math.exp(-12*dt)
s.swing=(s.swing or speed)*(1-blend)+speed*blend
c.syncLayers3D("hero",1,"assets/gait.motion.json",{
    phase=f.phase, speed=s.swing, root="spine_01", modelSpaceRotation=true,
    enabled=math.abs(s.swing-speed)>.002
})
```

`phase` 必填，范围 0 到 1，`speed` 默认为 0。播放器按该速度选相邻片段，各自依据同步点映射相位。两条[普通叠层](motion3d.md)的时钟停在映射后的位置，调用时不会修改基础轨、触发事件或累加根运动。后续每步都要传入新相位。两层都支持 `root`、`exclude` 和 `modelSpaceRotation`，使用相同的遮罩。第一层覆盖有轨道的通道，第二层再按速度权重混合。建议两片段具备一致的目标通道。停用时传一次 `enabled=false`，保留层位并将两层权重置零。

起始层号为 1 至 11，必须覆盖两个已有层或从末尾追加一对。不会插入或挪动其它层。C++ 使用 `AnimationPlayer3D::syncLayers(mesh, first, branch)`，`first` 从 0 开始，`AnimationBranch3D` 与 Lua 参数同名。遮罩节点按每套实际求值的骨架解析，使用 LOD 时也要保留这些节点。

### 用实际行程推进脚步

角色追随控制器时，可在 `afterPhysics` 传入本步的 `distance`。下面的 `old` 是调用 `c.character3D` 前记录的脚下位置，`a` 是调用结果。`dt` 是本步秒数。保留短暂的动作混合过渡，可避免撞墙时跑姿瞬间跳到待机。

```lua
local x=a.feet[1]-old[1]-a.carried[1]
local z=a.feet[3]-old[3]-a.carried[3]
local distance=math.sqrt(x*x+z*z)
s.speed=math.max(distance/dt, (s.speed or 0)-48*dt)
local f=c.animation3D("actor","assets/gait.motion.json",{
    phase=s.phase or 0, speed=s.speed, distance=a.grounded and distance or 0
})
s.phase=f.phase
```

- `speed` 和各片段的速度阈值均须非负，单位一致。`distance` 为这一步实际水平行程，不能为负。倒放使用负 `rate`。移动片段的一个周期名义行程等于速度阈值乘片长。播放器按对应的源片段同步点划分各步的行程，返回当前混合周期的总行程 `stride`。`fraction` 按本步内匀速前进计算。
- 移动期间 `distance=0` 停止步态及脚步事件。纯待机的 `stride=0`，沿用时间时钟保留呼吸，此时仅接受零行程。`seconds=0` 或冻结时保持相位。省略 `distance` 始终使用时间时钟。C++ 对应 `AnimationTick3D::distance`。
- 走跑混合后，脚掌的路径随关节旋转改变。可在较慢的移动片段上填写 `midStride`，指定与下一段等权混合时的周期行程。两端仍使用各自原值，其间做二次插值。为保持行程为正，`midStride` 至少为两段行程均值的一半。下面的分析器可以代为测量。

### 快速换向时延续上身角速度

若脚步需要立刻跟随新输入，上身仍在转动，可在所有叠层之后、落脚 IK 和 [spring3D](spring3d.md) 之前，每个固定步调用一次。

```lua
c.inertia3D("actor", {
    root="Spine", exclude={"AimSocket"}, modelSpaceRotation=true,
    seconds=dt, reset=teleported, halfLife=.06, weight=turnWeight
})
```

`root` 选取子树，省略时选择全身。`exclude` 最多排除 32 棵子树，两个参数均使用实际模型的节点。`modelSpaceRotation=true` 需要指定根，仅根旋转转到模型空间滤波，用于隔离骨盆猛转的影响。子骨在局部空间滤波，保留位置、缩放、根运动和未选部位的原始采样。

`seconds` 默认 1/60，范围 0 到 0.1 秒，0 时保持状态。`halfLife` 为 0 到 1 秒。`weight` 默认为 1，范围 0 到 1。平时把权重或半衰期置零，继续采集动画角速度。转向开始时提高权重，再平滑减到零。首次调用、传送时显式 `reset=true`、更换模型或改变根及其求解空间时直接对齐目标。`c.inertia3D("actor", false)` 删除历史和修正，停止调用会保留修正。限无实例的独立 glTF 实体。

C++ 入口为 [Inertia3D::step](../engine/include/ifscape/inertia3d.hpp)。四元数角速度和临界阻尼直接复用 [Motion-Matching](https://github.com/orangeduck/Motion-Matching) 的 MIT 实现，算法背景见 [Spring-It-On](https://www.theorangeduck.com/page/spring-roll-call)。这里只使用姿态滤波，无需动作检索数据库。

## 从脚部轨迹自动建档

已有原地步行动作或已用下文的 `asset root-motion` 分离根轨迹时，选左右脚各一个接近足底的节点，通常是前脚掌关节。给每种速度选同向、包含左右各一步的完整循环。以下命令适用于下文生成的 `actor.glb`。省略 `--out` 可先检查结果。工具只写新文件。

重名或无名节点可用 `--left "#12" --right "#26"`，序号请从 `asset model 文件.glb --nodes --json` 的 `selector` 读取。左右脚必须指向不同节点。写出的脚步事件 `tag` 沿用命令中的写法，可直接用作 `c.socket` 的关节参数。

```powershell
python ifscape.py asset gait assets/actor.glb --left ball_l --right ball_r --idle Idle_Loop --clip Walk_Loop --clip Jog_Fwd_Loop --clip Sprint_Loop --pace support --out assets/gait.motion.json --json
```

输出文件只有播放器所需的 `sync, clips, events`。动作按速度排序，脚步事件用原节点名作标签。指定 `--idle` 时自动补上零速动作，并把脚步触发下限设在最慢步行速度的四分之一。可手动细调。命令的 JSON 报告另含原件摘要、`profile` 以及各段的 `clips` 数据。

- 默认 `--pace auto` 优先使用作者的每周期行程。`speedSource` 为 `rootMotion` 时来自已提取的曲线，`source` 表示模型姿势中还带有位移。见到 `motionInPose` 警告时，先分离根运动再做控制器驱动。纯原地动作通过支撑脚向后运动的速度估算前进速度，报告会给出 `estimatedSpeed`。
- 用 [`retarget-plan --plant`](retarget.md#让不同身材的角色落脚) 校准过的动作，可直接沿用支撑窗。只有左右挂点在中立姿势下与对应踝部承重点相距不超过 0.1 毫米，报告才会标记 `contactSource: retarget`。其他挂点仍使用 `estimated`。原地动作带有额外控制器行程时，`speedSource: contacts` 表示沿用这段行程。已校准的窗口不受 `--clearance` 影响。
- `--pace support` 适合用控制器决定行程的角色。它对左右脚各自的支撑期拟合向后速度，取二者均值作为该片段的 `speed` 阈值。有根轨迹时，先在各脚最低的一组采样中估计速度，避免原轨迹过快或过慢导致整段承重被剔除。两脚的估计方向与原轨迹偏离超过 30° 时请检查节点和方向。`authoredSpeed` 记录拟合前的行程速度，含已烘焙的[接触行程差](retarget.md#根轨迹与脚下速度不一致)。原片和 `rootDelta` 都保持不变。玩法在这个模式下可以按实速混合，不要再把根增量加到控制器位移上。
- 相邻片段均为原地动作或已分离根运动时，分析器还会在共同支撑区间对实际混合姿势采样。报告 `midpoint` 给出按线性行程和拟合行程估计的两脚累计滑动。拟合能减少滑动且两脚行进方向一致时，才在配置里写入 `midStride`。这个值只在传入 `distance` 时用于推进相位，不改变原有速度阈值和根运动曲线。
- `stride` 为当前速度下一整周期的行程，`directionXZ` 为前进方向。`contacts` 列出各脚接触相位区间 `[start, end)`，跨接缝时 `end` 可大于 1。`slide` 是原始轨迹上标记点在该区间累计走过的水平距离。`controlledSlide` 是按所选速度匀速移动时的估算。纯原地片段两项均为估算。单位为米。`contactSlide` 提醒某一侧 `slide` 超过 4 厘米，`unevenTiming` 提醒两次触地间隔偏离半周期超过 0.1。
- 分析器按每秒约 240 次采样，每段 160 到 4096 个间隔。它结合脚部低位和[脚尖水平速度](https://www.theorangeduck.com/page/inverse-kinematics-foot-locking)寻找稳定区间。`--clearance` 默认 0.011 米，决定从各脚高度第 8 百分位起允许的高度差。接触点偏高时可调小，轨迹噪声造成接触中断时可适当调大。若片段跨多步、双脚同时落地、转弯或脚底滚动很明显，应检查可视姿势并手动选标记。脚掌绕脚趾滚动也会让挂点移动，报告无法单独确定鞋底是否打滑。

## 一次性动作

```json
{
  "loop": false,
  "clips": [{"clip": "Sword_Attack_Standing"}],
  "events": [
    {"name": "hit.begin", "phase": 0.33},
    {"name": "hit.end", "phase": 0.49},
    {"name": "recover", "phase": 1}
  ]
}
```

上面的命中区间是示意值，按角色的武器长度和挥动姿势校准。发起攻击时将相位设为 0，随后逐步保存返回的 `phase`。非循环片段在端点停住，`finished` 表示沿当前方向到达终点。若指定 `sync`，非循环片段的第一个标记也必须是 0。

## 播放契约

- `speed` 默认 0，按速度阈值选择相邻两段，超出范围时使用端点片段。混合权重和每秒周期数均线性插值。实际片长由 glTF 读取。可以用这个参数控制其他一维动作混合。
- `phase` 默认 0。保存每次结果并在下次传回，独立角色各保存一个数。循环时 1 等同 0。`seconds` 默认 1/60 秒，必须非负，传 0 可跳到某相位且不触发事件。`rate` 默认 1，负值倒放，0 暂停。Lua 在 `c.frozen` 时自动按 0 秒采样。
- 返回 `phase, cycles, duration, weight, finished, events`。`cycles` 是这一步有符号的绕圈次数，`duration` 为 1 倍速时当前混合的一周期秒数，`weight` 是第二段的权重。
- 每个事件返回 `name, tag, phase, fraction`。只包含离开起点后直至本步终点的交点，按实际先后排序，同一时刻保留声明顺序。`fraction` 为交点占本步的时间比例。循环接缝用相位 0，首次从 0 出发时不会补发。非循环允许相位 1。`tag` 为可选字符串，`minSpeed` 是可选的触发下限。
- 一个文件含 1 至 64 段按阈值递增排列的动作，最多 32 个同步点、128 条事件。单步至多跨 64 圈、产生 256 个事件。Lua 按模型和配置路径缓存，每个会话最多 256 组、合计 8192 个采样点与事件。修改文件后重载。
- 播放器接管基础两轨的时间和权重。`c.entity(id)` 可查看实际片段与采样时间。[动画层、挂点](motion3d.md)、[形态键](morph3d.md)和 IK 仍独立工作。同一步对同一实体再调用 `c.animate` 会覆盖基础轨设置。

C++ 引入 `<ifscape/animation3d.hpp>`，按模型共享一个只读播放器。通常在 `start` 加载，`update` 里只调用 `step`。C++ 调用者自行检查 `c.frozen`。

```cpp
AnimationPlayer3D gait(c, mesh.model, c.readJson("assets/gait.motion.json"));
auto frame = gait.step(mesh, {.phase = phase, .speed = speed});
phase = frame.phase;
for (const auto& e : frame.events) c.post(e.name, {{"tag", e.tag}});
```

预览某个事件时，可用 `Mesh preview`，令 `preview.model = mesh.model`，然后调用 `player.seekEvent(preview, "pass", speed)`。它按当前速度和 `sync` 映射定位姿势，只修改传入的预览网格。没有匹配的事件或同时有多个同名事件生效时会报错。接触区间请给起点和终点使用不同名称。Lua 可用 [contactApproach3D](contact_fit3d.md#行动前选站位) 直接询问某个事件下的站位和伸手距离。

## 检查动作数据是否复用

同一路径的 glTF 在一个运行会话内共享只读关键帧。渲染、挂点查询和无画面回放使用同一种采样方式，角色各自保留姿势与播放进度。相同的 glTF 文件放在不同目录时，外部缓冲区可能不同，所以不同逻辑路径分别解码。重新载入时，主文件或外部缓冲区变更会使旧数据失效。

在回放快照的 `state.resources.animationLibraries` 中，`indexed` 是索引条目数，`live` 是仍有使用者的动作库数，`owners` 是渲染模型和挂点骨架等使用者总数。若多个角色共用同一模型与挂点骨架，增加角色不需要增加这两份引用。索引仅保留弱引用，分区卸载时移除过期条目，清空后该字段省略。`residentBytes` 只计资源文件内容，不含解码后的关键帧。

不同逻辑路径独立解码，完成后比较整套片段的名称、轨道和目标索引、时间、插值、关键帧、形态布局与根运动。完全相同才共享底层表。渲染姿势、挂点、不同路径的热重载和卸载仍相互独立。异步预取只提供文件字节，动作数据在加载模型时才解析。

`state.resources.animationTracks` 汇总活跃模型的关键帧负载。`sets` 是不同的只读动作表数量，`logicalBytes` 按逻辑模型分别统计时间、数值与根轨迹，`keyBytes` 对共享表只计一次，`sharedBytes` 是两者之差。计数不含索引、容器开销和解码临时分配。以 16 段动作版第三人称模板角色为例，与其[远景模型](lod.md)同时出现时，两份文件各自解码，最终共享一套 2,212,308 字节的关键帧。此时文件缓存中仍然有两份 GLB。

### 让远景角色复用姿势

同一帧内，相同模型、相同远近级别，主片段和混合片段的名称、时间、循环标记与混合权重都相同时，绘制只需计算一次骨骼。变换、颜色和显示节点可以不同。引擎保持时间精度，具有独立相位的角色仍独立播放。附带动作层、约束、形态覆盖、动作图过渡或匹配足端校正的角色会单独求值，即使一层的权重暂为零。远处长期不用的层可在 Lua 中用 `c.layer3D(id, index, false)` 删除。

同一批不透明角色若几何、材质、当前蒙皮矩阵和其他绘制状态一致，还能合并绘制。开启时序抗锯齿时，会分别保存每个角色的上一帧变换并核对历史骨骼。角色刚同步时可能要再等一帧才适合合批。透明物体和逐实体拾取仍单独绘制。

在绘制快照的 `state.resources.gpu.stage.skinning` 查看计数。各项按实际模型请求统计，过渡带内一个角色可能同时请求近景和远景模型。

- `requests` 为本帧动画姿势请求次数，等于实际求值 `evaluated` 加复用次数 `shared`。`independent` 为主动保留独立姿势的请求数。`lodRequests` 和 `lodShared` 只看远景。
- `draws` 为使用骨骼的绘制次数，`savedDraws` 为合批减少的次数，包括阴影和其他渲染通道。`paletteUploads` 和 `paletteBytes` 为当前姿势的 GPU 矩阵上传次数与字节数。时序历史的额外上传另见 `stage.temporal.paletteUploads`，`paletteSplits` 表示上一帧姿势不同而拆开的次数。
- `stage.temporal.paletteSnapshots` 和 `paletteBytes` 表示本帧为下一帧留下的独立骨骼矩阵组数和有效字节数。多个材质或角色可引用同一份历史矩阵，各自的世界变换仍分开记录。该字节数不含另一帧、缓冲预留、材质数据或屏幕纹理。

在引擎源码中运行 `python -B -m tests skinning`，用 32 个 CC0 角色比较逐人计算和自动复用的图像、挂点与绘制数据。两个级别使用同一份模型的不同路径，隔离姿势重用带来的影响。实测重合时含过渡共 42 次姿势请求，独立计算 4 次。含阴影的蒙皮绘制从 252 次降至 24 次。全部角色分散到不同动作相位后，复用数回到零。实际收益取决于相位分布、材质与模型。 本机相同姿势下 84 个参与运动记录的蒙皮表面只需保留 4 份历史骨骼，活跃数据为 16,640 字节。打开历史的对照同时覆盖平移镜头、变焦切镜、重复采集和多重采样。

### 比较人群模拟与绘制

从引擎源码生成一份独立的短程队列测试。输出目录必须是新目录。它复用第三人称模板的 CC0 模型、动作图和步态，按行列分布 1 至 256 人。下例生成 256 人，附加一份从 31 米处开始使用的半面数网格。省略 `--lod 31` 可跳过减面。

```powershell
python -B tests/performance/crowd.py .\CrowdTrial --actors 256 --lod 31
python ifscape.py benchmark .\CrowdTrial --platform windows --dev --renderer d3d12 --render --profile --warmup 18 --frames 48 --report full.json
python ifscape.py benchmark .\CrowdTrial --platform windows --dev --renderer d3d12 --render --profile --warmup 18 --frames 48 --no-build --scene scenes/lod.json --report lod.json
```

同一份构建按以下条件对照。记录每组至少三轮的整帧中位数与 95 分位数，检查 `final.state.check` 和 `final.state.grounded`。使用相同的模拟帧数比较原模型和低模，两项应一致。计时测试采用 640×360，评价轮廓和抖动时请用目标分辨率重看。

| 额外参数 | 观察内容 |
| --- | --- |
| 默认 | 独立速度与步相，逐人导航、至多四个编队邻居、碰撞和动作图。测试使用固定编队，适合观察最初 2 秒 |
| `--set /config/group=true` | 整队共享一次[位置快照](navigation3d.md#一组角色共享位置快照)，由引擎动态选择附近的同伴 |
| `--set /config/socket=true` | 给每个人再读一次右手世界坐标，比较 `updateMs` |
| `--set /config/idle=true` | 保留独立速度和相位的原地慢跑，观察 `gather` 和 `rayGeometry` |
| `--set /config/idle=true --scene scenes/sync.json` | 所有角色播放同一姿势，检查 `final.resources.gpu.stage.skinning` 的 `shared` 与 `paletteUploads` |

[动画预算](https://dev.epicgames.com/documentation/en-us/unreal-engine/animation-budget-allocator-in-unreal-engine)与[动画共享](https://dev.epicgames.com/documentation/en-us/unreal-engine/animation-sharing-plugin-in-unreal-engine)可用于评估远景角色的更新频率和姿势复用。若境默认按完整精度采样。在本测试中，把步相和混合权重分别取整到 32 档和 8 档，24 帧内测得脚掌位置偏差峰值约 94 毫米。远景先用低模减小绘制和光追几何开销，交互角色保留各自的步相和精确挂点。

## 从动作提取位移和转向

突进、转身和翻滚常由动画师给出运动轨迹。先用 `asset root-motion` 把水平位移及可选的升降和转向从视觉姿势中分离出来。游戏只加载输出 GLB。已有原地动作可直接使用前面的步态配置。需要同一动作对准不同落点或手部触点时，可使用[定点动作校准](motion_warp3d.md)。抓点需要持续固定时，接着用[多点接触](contact_fit3d.md)调整姿势。

以下命令使用源目录内的 [Quaternius CC0 样本](../templates/locomotion/art/SOURCE.md)。将输出位置换为目标工程内新的资源路径。

```powershell
python ifscape.py asset root-motion templates/locomotion/assets/models/actor.glb --root root --yaw --out assets/actor.glb
python ifscape.py asset preflight assets/actor.glb
```

- `--root` 用唯一名称或 `"#序号"` 选择运动根。它应是所有可见网格或蒙皮关节的共同祖先，能写入局部 TRS。原始文件保持只读。已有派生文件须用 `--replace` 提供上一版 SHA-256 才能覆盖。
- 默认处理全部片段。可重复指定 `--clip Walk_Loop --clip Jog_Fwd_Loop`，其他片段原样保留。若已对角色做[动作重定向](retarget.md)，在最终角色上提取。切勿在重复提取时使用已经带轨迹的片段。
- 默认提取模型坐标 XZ 位移。`--yaw` 另提取绕 +Y 的转角。`--vertical` 把上下运动也从模型转交给玩法，适合[对准攀爬触点](motion_warp3d.md)。俯仰和倾斜留在骨架上。`asset gait`、`asset motion-index` 和平地支撑限制使用平面轨迹，请对走跑片段省略 `--vertical`。
- 默认 `--origin first` 保留首帧起点。若混合时角色偏离胶囊，检查报告的 `startOffsets`，里面是各片段起点相对绑定姿势的 XZ 偏移，带 `--vertical` 时为 XYZ。`--origin bind` 会在这些轴上把每段动作移回绑定点，保留相对行程。
- 报告中 `clips[].rootMotion` 包含根节点、关键帧数、整段平移和转角。示例的 Walk_Loop 向 +Z 走 1.3 个模型单位，Turn90_L 转约 +90°。角色前向取自模型，若境不会自动把 +Z 翻到 −Z。

动作配置放在 `assets/walk.motion.json`，内容为 `{"clips":[{"clip":"Walk_Loop"}]}`。下面脚本让名为 `hero` 的无父级角色按原片行走，假定单位缩放、起点在原点、初始朝向与模型一致。让[角色控制器](character3d.md)接管实际位移，地面支撑、台阶和阻挡仍生效。

```lua
return {
    afterPhysics=function(c,dt)
        if c.frozen then return end
        local s=c.state
        local a=s.actor or {feet={0,0,0},velocity={0,0,0}}
        local f=c.animation3D("hero","assets/walk.motion.json",{phase=s.step or 0})
        assert(f.hasRootMotion)
        s.step=f.phase
        -- 按本步开始时的朝向，把局部增量转到世界 XZ。
        local p=c.worldPoint("hero",{0,0,0})
        local q=c.worldPoint("hero",f.rootDelta)
        a.velocity[1]=(q[1]-p[1])/dt
        a.velocity[3]=(q[3]-p[3])/dt
        s.actor=c.character3D(a,{}, {brake=0,airBrake=0,ignore="hero"})
        s.yaw=(s.yaw or 0)+f.yawDelta
        c.set("hero",{position=s.actor.feet,rotation={0,s.yaw,0}})
    end
}
```

每步 `rootDelta` 是起始朝向下的局部三维位移。默认 Y 为 0。有参与混合的片段提取了高度时，`hasVerticalRootMotion` 为真，Y 是该步的高度变化，跨周期会累加。攀爬时可用胶囊扫掠检查这段位移，避免再叠加一次重力或吸地。`yawDelta` 是本步绕 Y 轴的角度。两者都只作为返回值交给玩法。C++ 的 `AnimationFrame3D` 有同名字段。单步跨过接缝时，先在当前步的权重下混合两条对齐的轨迹，再按完整周期的平面刚体变换与升降量累积。倒放使用其逆变换。改速和跳帧不会补算前一段的位移。

普通 GLB 没有轨迹时 `hasRootMotion` 为假，两个增量为零。与已提取的片段混合时，缺失轨迹按静止处理。请确保这种片段本身为原地表演，避免把原始移动动作与提取后的动作混用。角色被墙挡住时，示例中的步态仍会继续，玩法可以用实际速度回到待机或切换受阻动作。

轨迹写在对应动画的 [glTF extras](https://registry.khronos.org/glTF/specs/2.0/glTF-2.0.html) 内，键名为 `ifscapeRootMotion`。版本 1 包含 `version, node, keys`，每个关键帧为 `[公共映射前的片段相位, X, Z, 绕Y转角]`。`--vertical` 生成版本 2，每帧为 `[相位, X, Y, Z, 绕Y转角]`。两种格式都从零位移和零转角开始。已有的其他对象字段保留。第三方工具重新导出时可能丢失扩展数据，请再次预检。设计参考 [Unreal 根运动](https://dev.epicgames.com/documentation/en-us/unreal-engine/root-motion-in-unreal-engine)。

离线提取需要带内嵌资源的独立 GLB，使用现有 NumPy 美术工具。运动根及祖先须为正的均匀静态缩放，不支持其 STEP 轨。工具保留原始采样时刻，按每秒至少 60 个间隔做线性重采样，偏轴旋转等曲线会按中点误差细分，每段最多 16384 个采样点。若出现无法确定绕 Y 轴扭转的翻转姿态，关闭 `--yaw` 或选用保持直立的专用运动根。

## 复现实测

运行 `python -B -m tests animation3d -j 3`。测试用[同一份 CC0 人形模型](../templates/locomotion/art/SOURCE.md)在 Windows 与 WebGL 2 各跑 213 个固定步，从走路加速至冲刺，同时叠加上身挥剑。比较发出脚步事件时左右脚趾挂点到 y=0 平面的距离。本机的 8 次落脚中，直接混合同一归一化时间的最大距离为 15.35 厘米，通过 `asset gait` 自动对齐后为 1.25 厘米。这个值测量事件与姿势的同步。

另用两名角色以相同姿势和时刻慢跑，比较接近地面时脚趾挂点的水平移动。48 个支撑采样间隔累计距离从原速度 5.36 米/秒时的 41.8 厘米降到支撑速度 5.86 米/秒时的 11.4 厘米。这个结果针对该段动作和直线匀速条件，需在实际加减速和转向中另外检查。

慢跑与冲刺等权混合时，两名角色以相同速度运动。47 个支撑采样间隔中，按时间推进时累计滑动 27.3 厘米，按实际行程和拟合后的混合步幅推进时为 10.3 厘米。走路与慢跑等权混合的另一次测量中，两种方案接近。校准不能保证所有权重都减少滑步。

测试还把原版 65 个关节的权重重映射到 256 槽蒙皮的高位，左膝使用第 256 槽，核对图像与原模型一致。每个三维渲染器共享一个 16 KiB 矩阵缓冲，符合 [OpenGL ES 3.0 的统一块容量下限](https://registry.khronos.org/OpenGL/specs/es/3.0/es_spec_3.0.pdf)，实际上传量随所用关节数变化。

同一回放中，提取后的行走片段累计请求前进约 3.46 米。胶囊被墙挡在 2.098 米处，根节点挂点与实际脚下位置一致。继续播放的对照角色在墙边多发两次脚步，支撑挂点累计水平滑动约 1.07 米。受阻角色每步用控制器实际前进距离除以请求距离，限制在 0 到 1，按这个 `rate` 从步前相位重新采样，只消费第二次返回的事件。墙边的 83 个支撑采样间隔中未观测到滑动，也没有误发脚步。此方法假定单步内近似匀速直线移动。大角度转弯或长时间受阻时可切换到专用动作。`python -B -m tests cli.root_motion cli.gait` 可单独核对根运动重建、来源保护与接触分析。
