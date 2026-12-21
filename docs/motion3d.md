# 道路、镜头和骨骼挂点

模型包含多种武器或配件时，可用[节点选择与实时换装](model_nodes.md)管理每个实例的可见网格。隐藏的挂点仍会随动作更新。

引擎用右手坐标，Y 向上，模型局部 −Z 向前，角度用度。每个模拟步长为 1/60 秒。`c.time` 计游戏帧，`c.worldTime` 随 `c.frozen` 暂停。冻结时仍会调用玩法，适合菜单和暂停。要停下自己写的运动，也要在回调里检查暂停状态。

从已有动作库制作新角色时，可以用 [asset retarget-plan](retarget.md) 检查骨架和动作覆盖，生成可编辑配对表。用 `asset retarget` 离线校正身材比例、脚底接触和握持点。烘焙后的 GLB 沿用下文的播放、混合和挂点接口。眨眼、口型、翅膀和道具形变可以用 [形态键动画与实时覆盖](morph3d.md) 与骨骼叠加。

需要在走跑、起跳和攻击之间自动切换时，可以把[同步步态与标记](animation3d.md)接入[角色动画状态图](animation_graph3d.md)。[第三人称模板](../templates/locomotion/README.md)展示了控制器行程、落地过渡、上身出拳和脚底修正的组合。

## 沿路飞行

下面是一个完整的 Lua 脚本，场景需有名为 `kite` 的三维实体。每秒前进 9 个世界单位。用 `c.path3D` 缓存静态曲线，把会变化的进度保存在 `c.state`，便于回放或研读。

```lua
return {
  start = function(c)
    c.state.length = c.path3D("coast", {
      {0, 3, 0}, {0, 3, -20}, {12, 6, -38}, {10, 15, -55}
    })
    c.state.distance = 0
  end,
  update = function(c)
    if c.frozen then return end
    local s = c.state
    s.distance = math.min(s.length, s.distance + 9 / 60)
    local pose = c.along3D("coast", s.distance)
    local back = c.along3D("coast", s.distance - 7, true).position
    local ahead = c.along3D("coast", s.distance + 3, true).position
    c.set("kite", {position = pose.position, rotation = pose.rotation})
    c.camera3D({eye = {back[1], back[2] + 2, back[3]}, target = ahead})
  end
}
```

在 `coast` 已建好后，将世界坐标投到最近的线路位置，再用路径的前向量和世界上方向得到水平取景的姿态。

```lua
local distance = c.nearest3D("coast", {4, 3, -12})
local pose = c.along3D("coast", distance)
local level = c.look3D(pose.position, pose.forward, {0, 1, 0})
```

| 调用 | 返回值或作用 |
| --- | --- |
| `c.path3D(name, points)` | 按名创建或替换路径，返回总长。也可传 `{points=points,closed=true,up={0,1,0}}`。闭合曲线省略重复终点。每个 Lua 会话共 8192 个控制点。 |
| `c.along3D(name, distance, extend, bank)` | 返回 `position, forward, right, up, rotation`。闭环自动绕回。开放路径默认夹在两端，`extend=true` 沿端点切线继续。可用 `bank` 给模型添加绕局部 Z 的侧倾角。 |
| `c.nearest3D(name, point, from, to)` | 求离给定点最近位置的弧长。可把搜索限定在路程区间内，避免交叉路跳段。结果为数值近似。 |
| `c.look3D(position, direction, up, bank)` | 返回与路径相同的姿态。第二个参数是朝向向量。 |
| `c.cameraRay(x,y)` | 从逻辑屏幕像素向世界发出射线，返回 `origin, direction`。支持透视与正交相机。 |
| `c.raycast(origin,direction,length,ignoreId,mask)` | 查询最近的 3D 实体碰撞，略过传感器，得到 `id, point, normal, distance` 或 `nil`。可省略忽略对象和分类掩码。物理体在本步生效后，用 `afterPhysics` 查询。纯渲染网格没有物理碰撞。 |

路径至少有两个点，闭合时至少三个。相邻点不能重合，转弯要给出空间。实现采用[向心 Catmull–Rom 参数化](https://www.cemyuksel.com/research/catmullrom_param/)，预积分弧长后做局部求逆。用[双反射法](https://www.microsoft.com/en-us/research/wp-content/uploads/2016/12/Computation-of-rotation-minimizing-frames.pdf)沿曲线传递朝向，闭环分摊接缝扭转。若希望地平线一直水平，用当前方向和世界上方向再做一次 `look3D`。三维姿态可能有多组等价的欧拉角，尤其穿过垂直段时。平滑方向向量可避免插值跨越 180° 的跳变。

## 锁定鼠标环视

开启 [Windows 显示插值](build.md#高刷新率下的-3d-运动) 后，鼠标可能在两个逻辑步之间移动。Y 向上的透视镜头可在每次写入时给出环视参数，让 D3D12 在绘制前使用已收到的位移。脚本仍需在逻辑步内读取 `c.mouseDelta()` 并完整更新方向。两边要使用相同灵敏度和俯仰范围。

```lua
-- pivot 是已解算的世界坐标支点，eye 和 target 来自本步的镜头控制器。
local orbit = {
    pivot=pivot, sensitivity={-.10,.08}, pitch={-55,80},
    radius=.16, mask=27, ignore="actor"
}
c.camera3D({eye=eye, target=target},orbit)
```

两个灵敏度分别表示每像素绕 Y 轴的角度（从 +Z 向 +X 为正）和镜头眼位向上的角度。俯仰两端须在 −90° 和 90° 之间，默认 −89° 到 89°。显示时在各自的相机坐标系插值肩部偏移和臂长，并从支点向候选眼位做球扫。半径默认 0.18 米，设为零时改用射线。碰到遮挡时沿用原镜头。获得锁定的第一步、释放鼠标和取消输入时不抢先转动。狭窄空间、自动运镜或使用自定义加速度曲线时，写入相机时省略第二个参数即可关闭。

环视参数只在运行时有效，不进入场景文件。读相机、射线、瞄准和回放状态都遵循逻辑步。需要核对实际眼位时，查看 `resources.gpu.stage.displayCamera`。可在两次带 `subframe` 的[采样](study.md)之间插入 `mouse` 操作，再前进一步，检查图像是否在交接时回摆。

### 保持人物可见

第三人称镜头靠近一个细柱时，若把它当成整面墙，镜头会突然被挤到人物身上。可让这类物件仍然挡住角色，把其碰撞分类从镜头的 `mask` 排除，在对应的**可见网格**上设 `"cutaway": true`。每次写入透视镜头时，在第三个参数指定需要看清的竖直线段。第二个参数可独立传跟随鼠标的 `orbit` 或 `nil`。

```lua
local hip = c.socket("actor", "Pelvis").position
c.camera3D({eye=eye, target=target}, nil, {
    center=hip, height=1.1, radius=.4, feather=.24
})
```

坐标为世界空间，长度用米。`center` 必填。`height` 是轴长，默认 0，可用 0 到 10000。`radius` 和 `feather` 是主体处的净空半径与过渡宽度，默认分别为 0.4 和 0.24，范围 0.001 到 10000。每条观察射线寻找轴上最近的点，只让该点前面的景物逐渐淡出。净空在眼位处收窄至 76%，沿深度有 12 厘米的过渡。可与 [nearFade](lighting.md) 叠用，二者取更低的覆盖率。竖直方向的视角跨度大时，缩短轴线有助于保留脚边细节。

这个设置与指针参数一样只在运行时有效。普通相机写入会清除它，查询不会。正交相机不使用它。它影响主视图和景深的片元覆盖，物理、阴影和反射中的挡物仍然存在。地面、屋顶和承重墙通常仍由相机球扫处理。用 `tests/visual/cutaway.py --player <原生测试播放器> --reports <报告目录>` 可检查单采样和多采样的前后景、未标记物件和切镜。

## 在运行中调节

使用多个走跑片段、脚步声或武器命中窗口时，参见[同步步态与动作事件](animation3d.md)。播放器可以直接驱动基础两轨，下文的动画层、约束与挂点仍可使用。

`c.camera3D()`、`c.environment()`、`c.ocean()` 和 `c.light3D(id)` 返回当前快照，缺省组件返回 `nil`。末尾附上字段表即可合并修改，字段与场景 JSON 相同。海面或灯光会按需创建，传 `false` 移除。每次写入按整个组件校验。绘制回调只能查询。

```lua
c.environment({sun="#ffc887", direction={0.4,0.2,-1}, bloom=0.16, clouds=0.58})
c.ocean({waveHeight=0.28, reflection=0.85})
c.light3D("lamp", {color="#ffab54", intensity=24, range=7})
c.freeze(true) -- 当前回调中的 c.frozen 是进入时的值
```

`c.animate(id,"run",{fade=0.18,loop=true,speed=1})` 在局部骨骼空间过渡。重复指定同一片段可调速。用 `time` 显式跳到某秒。用 `weight` 替代 `fade` 可持续手控第二段的权重，例如用移动速度控制走跑混合。主片段和第二段都有独立时钟。可在 `c.entity(id)` 读取 `animation, time, speed, loop, blendAnimation, blendTime, blendWeight`。

### 让角色边走边举剑

先让基础两轨按同一步相混合前进与侧移，再叠一层上身格挡。示例取自《第十三声》的守钟人，节点名请换成自己的模型所用的名字。

```lua
-- 进入防御时。保留两条围巾和背后沙漏的步行动作。
c.layer3D("keeper", 1, {
    animation="guard", loop=false, root="spine", modelSpaceRotation=true,
    exclude={"glass","ribbon.0.L","ribbon.0.R"}, weight=0
})
-- 每个固定步，amount 由玩法从 0 过渡到 1，松开时逐渐还原。
c.layer3D("keeper", 1, {weight=amount})
-- 退出防御、权重已归零时移除。
c.layer3D("keeper", 1, false)
```

在场景 `mesh.layers` 用同名字段的数组，C++ 使用 `Mesh::layers` 中的 `AnimationLayer3D`。最多 12 层，从前往后处理。可用 [syncLayers3D](animation3d.md#让肩臂和脚步共用节拍) 在两个相邻层上按同一个步相采样。Lua 下标从 1 开始，连续追加，删除后后面的层前移。省略第三参读取，缺失时返回 `nil`。传表只改所列字段，切换片段会从 0 秒开始，也可传 `time`。基础轨切换不会清除这些层。研读页选择实体即可看到层名、遮罩根、时间与权重。

| 字段 | 行为 |
|---|---|
| `animation`、`time`、`speed`、`loop` | 片段名必填。初始时间为 0 秒，默认以 1 倍速循环。非循环片段播放到末帧保持。权重为 0 仍走时，冻结世界会同时停止所有层。 |
| `root`、`exclude` | 根节点及其后代。省略根时包含整副骨架。最多排除 32 棵子树。使用默认场景中的唯一节点名或 `#索引`，例如 `"#52"`。重名时必须指定索引。基础轨之上的每一层只处理该片段实际写入的通道。 |
| `weight` | 默认 1。0 到 1 之间，用局部位置和缩放的线性插值、局部旋转的球面插值。 |
| `modelSpaceRotation` | 有根的覆盖层可选。对遮罩根的旋转通道补偿父级旋转，避免侧身步态带偏瞄准。子节点和其他通道仍保留局部空间语义。父链应使用正的均匀缩放、正交坐标轴。 |
| `additive`、`reference`、`referenceTime` | 开启叠加后把这一层相对参考姿势的局部变化施加在已有姿态上。位置和缩放取差，旋转右乘相对旋转。默认以绑定姿势为参考。也可以给出参考片段名和秒数，按非循环采样。不能与 `modelSpaceRotation` 同开。 |

例如给前臂加后坐力，用 `{animation="kick", root="forearm.R", additive=true, reference="kick", referenceTime=0, loop=false}`。若 `kick` 的首尾一致，播到末尾时覆盖量自然归零。保留动画的远景模型需要相同片段和遮罩节点。没有片段的静态远景模型会显示绑定姿势。

### 让手够到机关，让头转向来客

动画层之后可以按顺序施加最多 16 条 `mesh.constraints`，C++ 类型是 `PoseConstraint3D`。这些目标保存在模型坐标系里。移动平台、敌人或门把手的位置要在当前步换算，建议在 `afterPhysics` 内读取场景和计算目标，然后再取挂点做碰撞或特效。世界冻结时仍可显式修改姿势。约束只转动节点及其后代，不会向物理体施加力。

```lua
-- gate 是门把手所在的实体。shoulder 和 elbow 是实际转动的关节。
local knob = c.worldPoint("gate", {0, 1.12, 0.23})
local p = c.localPoint("actor", knob)
c.constraint3D("actor", 1, {
    type="aim", node="head", axis={0,0,1}, target=p, limit=36, weight=0.6
})
c.constraint3D("actor", 2, {
    type="reach", root="shoulder", joint="elbow", node="wrist", target=p, pole={0.57,0.85,0.18},
    offset={0,-0.12,0}, weight=grip
})
```

同 `layer3D` 一样，省略第三参读取，按下标连续添加、用表更新、传 `false` 删除。C++ 用 `World::localPoint`、`World::worldPoint`，两者都会考虑实体的父级与缩放。缩放为零时没有可靠的反变换。`weight` 从 0 到 1，控制旋转的插值比例。要逐渐接近目标，在游戏中平滑调整这个值。需要重新测量未约束的姿势时，先清空约束或暂把权重设为 0。

- **朝向**。默认 `type="aim"`。从 `node` 的原点，把它自身的 `axis` 轴转向 `target`。局部前方默认 +Z。`limit` 限制最大修正角度，范围 0 到 180 度。目标与原点重合时不转动。
- **附加旋转**。`type="rotate"` 让 `node` 及其后代围绕节点原点旋转。`target` 是模型空间的旋转向量，方向给出旋转轴，长度给出角度。`target={0,-18,0}` 表示绕模型 Y 轴转 −18 度。组合轴的向量仍表示一次旋转，请勿按欧拉角填写。先按 `limit` 限幅，再乘 `weight`。零向量保留当前姿势。适合后坐力、躲闪、受击或点头。 用[角色受力反馈](reaction3d.md)可根据接触点和冲量驱动上身，自动回正。
- **两段逆运动学**。`type="reach"` 以 `root` 和 `joint` 为转轴，将末端 `node` 移向目标。省略两项时使用 `node` 的祖父和父节点。两段都需要非零长度。目标太远或太近时限制到两段长度的和或差。`pole` 是希望肘或膝朝向的点，省略或与目标共线时优先保持原有弯曲方向。完全伸直时指定膝盖朝向更可靠。
- 肘、膝、手腕前有扭转骨或辅助节点时，成对填写 `root` 和 `joint`。两者必须在 `node` 的祖先链上且 `root` 更靠近骨架根部。允许使用 `#索引`，解析后需是三个不同节点。中间节点保持本步动画的局部姿势，随所属骨段转动。分段长度取当前姿势下实际转轴间的直线距离。
- `softness` 是靠近完全伸展时的缓冲距离，默认 0。操作开关等要求准确接触的动作保持为 0。用 `preserveRotation=true` 保留末端朝向，这是默认值。此时可以用末端节点局部的 `offset` 指定指尖或鞋底的接触点。若手指本身也在动，需要每步重新计算偏移。两只手都要抓牢或脚也要踩稳时，可以用[多点接触](contact_fit3d.md)计算视觉根位移和整组约束。

《第十三声》手腕的目标取自机关中心，手指用动画原始姿势量得偏移。用 C++ 时先计算 `Vec3(glm::inverse(c.socket(id,"hand.L")) * c.socket(id,"touch")[3])`，再写入手腕约束的 `offset`。可在 [画面研读](study.md) 选取角色，逐帧检查目标。当前求解器没有关节生理限位、自动避碰或骨架重定向。手肘、护甲和衣摆仍需逐帧检查。使用动画远景时需要保留相应节点与直系父链。

这套控制方式参考了 [ozz 的两段 IK 示例](https://guillaumeblanc.github.io/ozz-animation/samples/two_bone_ik/)和 [Unreal 的关节方向控制](https://dev.epicgames.com/documentation/en-us/unreal-engine/animation-blueprint-two-bone-ik-in-unreal-engine)。若境在模型空间用三角形求解，默认保留骨长，渲染、投影、命中判定与挂点使用同一套姿势。

### 把道具交到角色手中

给道具设置 `parent` 和 `parentNode`，它就能跟随手部或武器骨骼。在场景里可直接放置下面这组对象。

```json
[
  {"id":"watch","mesh":{"model":"assets/actor.glb","animation":"Walk_Loop"}},
  {"id":"lamp","parent":"watch","parentNode":"hand_r","scale":[0.36,0.36,0.36],
   "mesh":{"model":"assets/lamp.glb"}},
  {"id":"flame","parent":"lamp","position":[0,0.65,0],
   "light":{"color":"#ffc067","intensity":2}}
]
```

道具位置、旋转和缩放相对于挂点。只给 `parent` 时仍然继承普通的对象变换。预制件里的子节点也可写 `parentNode`，由合成器填写父对象。分区里的挂点会随分区平移。挂点始终取主模型经过动画、分层和约束后的姿势，与模型是否显示、远景 LOD、渲染帧率无关。光源、声音与普通子对象跟随同一变换。

```lua
-- 靠近后接住，保持道具当前的世界姿态
c.attach3D("lamp", "watch", "hand_r")
-- 需要精确握持时，可直接给局部姿态。空表将对齐到挂点并使用单位缩放。
c.attach3D("lamp", "watch", "hand_r", {position={0,0.04,0},rotation={0,0,90},scale={0.36,0.36,0.36}})
-- 脱手时保留世界姿态，道具变成场景根对象
c.detach3D("lamp")
```

在更新逻辑中使用。若同一步还会调整角色动画或物理，可在 `afterPhysics` 的最后处理交接。C++ 对应 `c.world.attach3D(id, parent, node[, local])` 与 `c.world.detach3D(id)`，其中 `local` 为 `Transform`。删除父对象会一并删除仍挂在它下面的对象。若需要保留道具，请先摘下。分区内创建的对象摘下后仍属于原分区。

- 使用唯一的节点名。重名、无名或名称为 `*` 时用 `#46` 这样的 glTF 原始下标。节点须位于默认场景，父对象须有独立 glTF 模型。静态实例群没有单独可选的骨骼。物理体必须留在根层级，不能用挂点驱动。
- 接住或摘下时需要能用平移、旋转、缩放表示结果。奇异变换和无法保留的剪切会被拒绝，原挂接不变。父链有非等比缩放时，请校对握姿，或明确指定新的局部变换。
- `inspect` 中 `parentNodeFrame` 的四列是父模型空间的 X、Y、Z 基向量和原点。开发版观察请求 `{"onlyMotion":true,"motion":{"id":"watch","nodeFrames":["hand_r","#22"]}}` 返回同格式的世界空间列向量，每次最多 64 个节点。只有在载入工程媒体的世界中才能求实际骨骼姿势。

### 跟踪骨骼与尾迹

在 `afterPhysics` 可以读到本帧画面使用的姿态。以下片段假设有一个名为 `tip.L` 的 glTF 节点。模型局部基向量变换到世界后保留缩放，位于返回值的 `x, y, z`。请为挂点取唯一的名字，重名时使用第一项。逻辑采样始终采用完整模型，即使处于远景或没有窗口。

```lua
local p = c.socket("kite","tip.L").position
c.trail("left", p, "#6efaff", 0.08, 0.4, 1.6)
if c.frame % 4 == 0 then
  c.emit({in3D=true, position=p, velocity={0,2,0},
          color="#ffdb88", endColor="#ff990000", size=0.15,
          endSize=0, life=0.6, glow=2.2, stretch=0.03})
end
```

尾迹参数依次为名称、世界位置、颜色、全宽、寿命秒数和亮度。同帧重写一次会替换末点。每条最长 30 秒，最多 512 条。中断采样三帧以上会断开。每场景最多 16384 个粒子。没有模型时，仅 `in3D` 且 `glow>0` 的粒子用 HDR 加法混合并测试场景深度，`stretch` 乘以视平面内速度产生拖影。普通粒子保留画布绘制语义。

当两侧都由动作决定时用 `ribbon`。下面的写法把柄到尖的线段逐帧连接起来，显出剑刃扫过的面。根部和尖端分别指定颜色，含透明度。最后两项为寿命和亮度，默认 0.15 秒和 1。和 `trail` 共用名称与容量，切换类型会清空该名称的旧采样。用 `study --select /trails/steel` 可读末帧的 `base`、`tip` 和宽度。判定命中时将同样两点传给 [contact3D](character3d.md)，它还会考虑目标在这一步内的运动。

```lua
-- afterPhysics 内挥击期间
local a = c.socket("actor", "weapon").position
local b = c.socket("actor", "tip").position
c.ribbon("steel", a, b, "#0068ff00", "#86faff", 0.17, 2.4)
```

C++ 的 `Context::ribbon` 用同样的参数顺序，颜色传 `Color`。两类尾迹都在场景深度测试后加光，不投影。`ribbon` 的最近 24 个区间会沿两侧做三次曲线插值，缓和快速旋转时的折角。插值经过每个采样点，限制在各自的连续段内。碰撞仍按固定步长采样的两端做线性扫掠。

在 [Windows D3D12](native-gpu.md) 中，设置 `softDistance` 让朝向镜头的粒子靠近不透明物体时逐渐消隐，单位为米。烟雾可从直径的三分之一开始试。给同一张贴图指定 `columns`、`rows`（各 1 至 256），从左上角逐行播放。`frames` 为实际帧数，省略或设为 0 时用满整张图。默认在一生中播完一次。指定正数 `frameRate` 后按每秒帧数循环播放。建议每格使用边长为二的幂的正方形，并留透明边。OpenGL 路径仅显示整张贴图。

```lua
c.emit({in3D=true, position={0,0.15,1}, velocity={0,0.35,0}, softDistance=0.18,
        texture="assets/smoke.png", columns=4, rows=4, frames=14,
        size=0.5, endSize=1.2, color="#d8e6f690", endColor="#ced4ee00", life=1.1})
```

给粒子指定静态 `model` 可生成受光的实体碎片。尺寸乘以三轴比例 `aspect`，`angles` 是初始角度，`angularVelocity` 是每秒转过的角度，`drag` 控制速度的指数衰减。碎片使用场景材质和深度，透明度以覆盖抖动淡出，不投影也不参与物理。要在第一次爆破前备好模型，可把文件加入 `game.json` 的 `preload`。

```lua
c.emit({in3D=true, model="@cube", position={0,1,0}, velocity={-1,3,2},
        aspect={0.5,1.7,0.4}, angles={20,45,0}, angularVelocity={60,120,300},
        color="#ffd19d", endColor="#d78a6c00", acceleration={0,-9.8,0},
        life=0.8, size=0.2, endSize=0.08, drag=0.4, glow=0.2})
```

复现跨端运动时，C++ 中先把每次 `c.random()` 的结果按固定顺序分别存到局部变量，再构造向量或传参。不同编译器可能按不同顺序计算同一函数的几个实参。

## 对焦与景深

透视相机的 `aperture` 表示入瞳直径，单位为毫米，范围为 0 到 256。默认 0 保持全景清晰。数值越大，离开焦平面的部分越模糊。`focus` 是沿视轴测量的距离，单位为米，范围为 0 到 1,000,000。默认 0 跟随 `target` 所在的平面，最近在近裁剪面上对焦。正交相机保持清晰。

```lua
-- 机位在胸前，眼睛在画面右侧，焦点距机位沿视轴 1.8 米。
c.camera3D({eye={0,1.4,1.8},target={0,1.4,0},fov=46,aperture=32})
-- 保持构图，把焦点移向身后的灯笼。
c.camera3D({focus=5.2})
```

C++ 可在更新完角色和镜头后调用 `camera.planeDepth(point)`。它对世界点求视轴投影，适合配合 `c.socket` 跟焦。仅用正深度更新 `camera.focus`，目标在镜头背面时保留上一次距离。`camera.focusDistance()` 返回当前设定值或眼睛到 `target` 的距离。相机序列两端都设为 0 时，采样后仍会跟随目标。只有一端为 0 时先解析该端的目标距离，再插值。使用 `hold` 的切镜不会借用另一侧的焦距。

渲染器把离焦半径表示成有正负号的量。参考 [FidelityFX 的远近分离](https://gpuopen.com/manuals/fidelityfx_sdk/techniques/depth-of-field/)和 [GPU Gems 的前景边界处理](https://developer.nvidia.com/gpugems/gpugems3/part-iv-image-effects/chapter-28-practical-post-process-depth-field)，在合成散射与光晕后分开采样前后两层线性颜色。近层轮廓可越过原边界，远层受自身散焦范围限制。焦平面附近保留原分辨率，UI 在此后绘制。

- 对于沿视轴距离 `z`、设定焦平面 `F`、入瞳直径 `D` 米、画高 `H` 像素，半径按 `H × D × abs(1/F - 1/z) / (4 × tan(fov/2))` 估算。上限取画高的 2.6%，限制在 2 到 28 像素。此效果不改变曝光。
- 启用时增加 4 次全屏或降采样绘制。HDR 下约增加每个输出像素 16 字节和少量分块记录。低端设备可把 `aperture` 设为 0 释放这些缓冲。首次使用会创建着色器。
- 开启景深后，透明网格会在调色与散焦之间按原混合顺序额外绘制一次，仅更新散焦半径。纹理、顶点和材质相乘后不透明度达到 0.4 的可见片段参与对焦。薄纱等更淡的片段保留后景焦距。雾、环境遮蔽和世界粒子继续使用原场景深度。
- 每个像素只有一个散焦半径。多层透明面、细小前景、镜中景物和被遮住的背景只能近似表现。快速移动时先检查遮挡和边缘，再决定开多大光圈。用 `tests/visual/lens.py` 可以对比窗口与浏览器中的三个焦平面、透明面遮挡、前景轮廓和正交相机。

## 镜头和光照序列

在 `start` 定义关键帧。下面的序列从场景当前光照渐变到日落，十秒后保持最后一帧。放进 `assets/*.json` 后可以用 `c.readJson` 读取。

```lua
c.sequence3D("sunset", {
  {at=0,environment={},ocean={}},
  {at=10,environment={sky="#543c84",horizon="#ee9571",stars=0.5,
          direction={0.48,0.13,-1},intensity=3.4},
         ocean={deep="#273164",shallow="#42afb1"}}
})
-- update 或 afterPhysics
c.sample3D("sunset",c.worldTime)
```

- `at` 必须严格递增，单位可以是秒、米或自定义参数。每个 Lua 会话最多 8192 个序列关键帧。定义返回最后一个时刻，同名重新定义会替换原序列。
- `environment`、`ocean`、`camera3d` 分别采样。一个通道不出现在某帧时，会在它自己的前后关键帧之间直接插值。序列没有定义的通道不会被修改。只要出现海面通道，采样就会开启海面。
- 指定通道内省略的字段从上一个同通道关键帧继承，首帧从定义时的场景继承。超出范围保持首尾值。采样独立于历史，重放时可直接跳到某一秒。相机取景方向与上方向作为整体旋转，镜头路径需要按距离移动时可结合 `along3D`。
- 每个起始关键帧的 `ease` 作用到该通道的下一帧，可取 `smooth`（默认）、`linear`、`spline` 或 `hold`。开关与级联数在目标关键帧处切换。云和海浪的相位基于世界时间乘速度，调速度会同时移动相位。连续过渡优先调覆盖率、波高和颜色。
- 两端都启用[大气](native-gpu.md#大气与日落)时，`environment.atmosphere` 内的属性分别继承并插值。可以只改 `mie` 表现薄雾渐浓。设为 `false` 的关键帧会关闭大气，下次开启时从默认值开始。
- 要从屋檐绕到塔顶，用三个以上相机键。把前两个键的出段都设为 `spline`，相机经过中间键时保持运动。位移、视距、视角采用考虑时间间隔的三次曲线，朝向采用球面三次贝塞尔曲线。经过静止点、原路折返或曲线端点时速度归零。相邻镜头用 `hold` 切开，下一镜的键不会影响上一镜。光照与海面上的 `spline` 按 `smooth` 采样。
- 每个相机键的 `target` 定义该时刻的朝向和视距。若要求演员在整个镜头中都居中，可在采样后再将目标设为演员的世界挂点。插值器不会执行避障，实景中请沿镜头路径多取几个时刻，检查近裁剪面、遮挡和穿墙。
- 对应原生接口为 `<ifscape/sequence3d.hpp>` 的 `Sequence3D(initialWorld, keys)` 与 `sample(world, at)`。在切点调用 `cutFrom(at)` 可以读取前镜终态，其他时刻返回空值。

**运动中切到另一机位。** 下例在第 2 秒硬切，前镜先从 8 米外推至 4 米，再从侧面拍摄。日光强度在四秒里持续变化。

```json
[
  {"at":0,"ease":"linear","camera3d":{"eye":[0,2,8],"target":[0,1,0]},"environment":{"intensity":2}},
  {"at":2,"cutFrom":{"eye":[0,2,4]},"camera3d":{"eye":[5,1,0]}},
  {"at":4,"camera3d":{"eye":[6,2,0]},"environment":{"intensity":6}}
]
```

`cutFrom` 与同刻的 `camera3d` 成对出现，前面至少有一个镜头键。它先继承上一镜头键的字段，新镜头再继承 `cutFrom`。因此上例的三个机位始终朝向同一目标。切换时刻本身播放后镜，前后两段曲线的切线相互独立，其他轨道按各自的键正常采样。即使新旧机位极接近，也会重置时序累积和运动模糊。若需要上一段完全静止，可在上一键使用 `hold`，它会保持该组合键包含的所有轨道。

## C++ 入口

包含 `<ifscape/motion3d.hpp>`。`Path3D::fromJson`、`at`、`length`、`knot`、`closest`、`Frame3D::look` 与上述 Lua 接口共用实现。`Frame3D::point` 把局部偏移映射到世界。`response(halfLife, seconds)` 为指数平滑因子。`Spring<Vec3>::step(target, settle, seconds)` 用[临界阻尼](https://www.ryanjuckett.com/damped-springs/)平滑目标，从静止接近固定目标到 99% 用时 `settle` 秒。切镜时用 `snap` 重置速度。

`CameraBoom::resolve(c, pivot, desiredEye, ignoreId)` 从支点向期望机位扫掠一个球，遇阻立刻收缩，离开障碍后逐渐恢复。支点应位于实体碰撞体之外。Lua 用 `c.cameraBoom`，跨步保留返回的 `length`。详见[角色、碰撞与镜头](character3d.md)。

`Context::socket` 返回世界矩阵，`Context::trail` 和 `Context::emit` 接受世界位置。用 `study --entity kite --select /trails/left` 对照骨骼、尾迹和镜头。详见[画面研读](study.md)。
