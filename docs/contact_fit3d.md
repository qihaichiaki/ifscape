# 双手抓握和多点支撑

攀爬时，两条手臂伸直以后，肩膀再下沉 10 厘米，光转动上臂和肘部就够不到原来的抓点。`ContactFit3D` 会计算一次有限的视觉位移，并返回匹配该位移的[两段逆运动学约束](motion3d.md)。碰撞体和动作时钟仍由玩法管理。

## 选择工具

| 需要解决的问题 | 用法 |
| --- | --- |
| 让挥击或攀爬在指定相位触及目标 | [MotionWarp3D](motion_warp3d.md) 先给出动作增量。交给控制器或扫掠，保留实际通过的位移。 |
| 支撑期双手扣住已知的攀爬点，同时右脚踩住踏点 | 用本文的 `ContactFit3D`，传世界目标，每步恢复身体位置、求解视觉修正并追加约束。 |
| 落地后顺着未知地形走跑 | [Footing3D](footing3d.md) 负责查找坡面、台阶和脚底支撑。切换时释放上一步的接触约束。 |
| 先确定站在哪里可以触及目标 | [ContactApproach3D](#行动前选站位) 预览按键、拉杆或双人交互的站位。 |
| 单手摸到身边的按钮，身体不动 | 单独用 `reach` 即可。 |
| 两个角色隔着高低差交接道具 | [ContactPair3D](#双人同时抓握) 找到双方都能触及的中心，各给一条手臂约束。 |

不要让两个求解器同时指挥同一条腿。已知的手脚接触可在一次调用里一起处理。若必须保留已有脚底约束，将本次手部的 `maxShift` 设为 0，让身体留在脚底求解后的位置。

## 用攀爬片段试验

沿用[攀爬校准示例](motion_warp3d.md)和无父级角色。目标是世界坐标，`s.right` 和 `s.left` 针对中指根部，`s.toeHold` 是起始右脚踏点。可用关卡中的挂点作为目标，例如 `c.worldPoint("ladder", {0.26,1.89,0.07})`。移动平台上要每步更新这些点。

测量原作时，先在起始位置采样三个参考点。下面的 `ClimbLedge` 在 0.18 相位之前根部没有行程。对于开场已经移步的动作，测量时还要应用到该相位为止的根位移和转角。

```lua
local function measure(c,id,s)
    local motion="assets/climb.motion.json"
    c.animation3D(id,motion,{phase=.18,seconds=0})
    s.left=c.socket(id,"middle_01_l").position
    c.animation3D(id,motion,{phase=0,seconds=0})
    s.right=c.socket(id,"middle_01_r").position
    s.toeHold=c.socket(id,"ball_r").position
end
```

这个例子独占角色的约束槽位。每次 `afterPhysics` 在推进动作前调用 `restore`，移除上步姿势改动。然后调用攀爬示例的 `climb(c,id)`，最后在未受阻时调用 `hold(c,id,s,dt)`。冻结期间跳过全部三步。角色受阻或切换动作时，按需要释放接触和历史，避免重复累加视觉位移。

```lua
local function restore(c, id, s)
    for i=s.count or 0,1,-1 do c.constraint3D(id, i, false) end
    s.count = 0
    if s.body then c.set(id, {position=s.body}) end
end

local function hold(c, id, s, dt)
    local function ease(u)
        u=math.max(0,math.min(1,u))
        return u*u*(3-2*u)
    end
    local p=s.phase
    local right=ease((.46-p)/.09)
    local left=right*ease((p-.15)/.03)
    local foot=ease((.18-p)/.04)
    local goals={}
    if right>0 then
        goals[1]={node="hand_r",point="middle_01_r",target=s.right,weight=right}
        goals[2]={node="hand_l",point="middle_01_l",target=s.left,weight=left}
        goals[3]={node="foot_r",point="ball_r",target=s.toeHold,weight=foot,drive=0}
    end
    s.body=c.entity(id).position
    local fit=c.contactFit3D(id, goals, {maxShift=.12, maxStep=4*dt, shift=s.shift})
    local a,d=s.body,fit.shift
    c.set(id, {position={a[1]+d[1], a[2]+d[2], a[3]+d[3]}})
    for i,rule in ipairs(fit.constraints) do c.constraint3D(id,i,rule) end
    s.count,s.shift=#fit.constraints,d
    return fit
end
```

在 C++ 中包含 `<ifscape/contact_fit3d.hpp>`。每个角色保存一个 `ContactFit3D fit`，用 `fit.step(c, id, contacts, tuning)` 输入一组 `ContactTarget3D`。将 `fit.shift` 加到视觉根的世界位置，再把 `fit.constraints` 按顺序追加到 `mesh.constraints`。有父级时要把修正后的世界位置变回父级局部坐标。

## 从导入报告选手部节点

[动作配对报告](retarget.md)的 `hands[].contactFit` 给出 `node` 和可选的 `point`。例如 KayKit 骑士的右臂层级为上臂、前臂、腕骨、手、握持槽。烘焙把动作配到 `hand.r`。运行时使用下列输入，肩和肘参与求解，手与握持槽会跟随腕骨。若运行时要从 `hand.r` 求解，请同时指定 `root="upperarm.r", joint="lowerarm.r"`，避免误把腕骨当成肘关节。此例展示一次求解，逐帧使用时先移除上一步的约束。

```lua
local grip={node="wrist.r",point="handslot.r",target=worldTarget}
local fit=c.contactFit3D("knight",{grip},{maxShift=0})
c.constraint3D("knight",1,fit.constraints[1])
```

## 参数和边界

- 最多四个目标。`node` 默认用父节点和祖父节点求解。关节之间有扭转骨或辅助节点时，按[两段逆运动学](motion3d.md)同时指定 `root` 和 `joint`，两段骨长都需非零。不同目标的求解根节点子树不能重叠。可用节点名或 `#索引`。站位预检、双人接触和实际约束要使用相同的关节选择，双方可各用一套。
- `target` 和可选的 `pole` 是世界坐标，后者给出肘或膝的弯曲提示。默认对齐 `node`，可指定后代 `point`。可选 `offset` 是 `point` 的局部偏移，省略 `point` 时相对 `node`。求解器保留手腕或脚踝的原朝向。
- `weight` 取 0 到 1，控制接触的淡入淡出。`drive` 取 0 到 1，单独调节这个目标推动身体的能力。二者默认 1。例中的脚只参与腿部约束。零权重也保留对应槽位，动作结束可以传空表。
- `maxShift` 是相对身体的最大视觉位移，默认 0.12 个世界单位。可选 `maxStep` 限制相对上一帧 `shift` 的变化量。Lua 需要传回上次的 `shift`，C++ 会复用同一个结果对象。若缩小总预算，先把历史移回新范围。瞬移或更换角色时重置历史。
- `limited` 表示触发了位移、步长或骨长限制。`gaps` 按输入顺序返回每个目标在当前视觉位移下因骨长仍差的世界距离。这个估计假设给足约束权重，实际结果请读取 `c.socket`。算法从加权位移出发，最多做 16 次共同修正。接触互相冲突时可能有余差。它不处理关节生理限位、手指弯曲、障碍或衣物碰撞。

在 Windows 的 Quaternius `ClimbLedge` 60 Hz 回放中，右手全权重阶段的中指根部偏移峰值约为 110 毫米，左手约 73 毫米。只加 `reach` 时约为 105 和 71 毫米。按示例调整身体后，两只手和右脚各自在全权重支撑期内都低于 0.1 毫米。视觉根最高偏移约 11 厘米。这个结果取决于原片段、给定参考点和权重时序，换骨架、壁面或动画后需要重新观察。

## 行动前选站位

让角色走到按钮前伸手时，先用 `c.contactApproach3D` 预览接触姿势。它只读取角色及其模型。输入可以是当前姿势、原片段的某一秒，或[指定动作事件](animation3d.md)对应的姿势。预览不会推进时间、触发事件或移动手里的道具。

下例采用第三人称模板人偶的左手食指，目标是按钮表面的一个世界点。返回的两种方案共用同一朝向。玩法可以优先少走几步，再看需要改动原动作多少。这里允许的 8 厘米由玩法决定。

```lua
local function whereToStand(c, button)
    local hand={actor="buyer",node="hand_l",point="index_04_leaf_l",
                animation="Interact",time=22/30}
    local plan=c.contactApproach3D(hand,button,{reserve=.018})
    if plan.limited then return nil,plan.shortfall end
    local root=plan.nearestCorrection<.08 and plan.nearest or plan.position
    return root,plan.yaw
end
```

- `position` 是尽量保持原手势的根节点世界位置，`nearest` 尽量缩短水平移动。对应的 `correction` 和 `nearestCorrection` 表示站好后、做手部 IK 前，两处标记还差多少世界距离。两人交互时，这段距离可以由双方分担。
- 默认按原手势相对角色根部的水平向量转向目标。可传 `yaw` 固定世界朝向，例如始终面朝门板。返回 `yaw` 是绕世界 +Y 的最终角度，`turn` 是本次所需的带符号转角。默认沿用当前根节点高度，`height` 可指定目标地面的根节点世界 Y。可用 `span` 指定从主动方到目标的世界向量。
- `initialGap` 是保持当前站位和朝向时，按骨长仍差的距离。`reserve` 可预留一段距离防止完全伸直，默认 0。水平移动仍不足以满足高度和余量要求时，`limited=true`，`shortfall` 表示竖直方向还差多少。
- 先把站位交给[移动器](character3d.md)或导航。到达后按实际地面、朝向和目标重新检查 `initialGap`，再决定是否伸手。不要直接把碰撞体设到预测位置。两个点都是几何建议，计算未考虑路障、躯干穿插、肘关节限位或转身需要的时间。上坡时可先按候选点探测实际地面，再更新 `height` 重算。
- 采用带根运动的动作时，返回的是**接触时刻**的根位置。根据根轨迹推算起步位置，或用 [MotionWarp3D](motion_warp3d.md) 对齐接触。父节点下的角色应把世界位置与朝向转回父级坐标。

第二个参数也可以是另一个角色的抓点。下面使用本页后面的交接配置，`pass` 是两份动作文件里的同名事件。每个角色独立选姿势。省略 `animation` 和 `motion` 时使用实时姿势及其已有约束。指定未来姿势时可附加 `layers` 和 `constraints`，采用场景中的数组格式，实时姿势上的附加层与约束不会自动带入。

```lua
local a={actor="seller",node="hand_r",offset={-.078,.116,0},
         motion="assets/give.motion.json",event="pass",
         constraints={{type="rotate",node="hand_r",target={-6,-34,34}}}}
local b={actor="buyer",node="hand_l",offset={.078,.116,0},
         motion="assets/take.motion.json",event="pass",
         constraints={{type="rotate",node="hand_l",target={-35,-6,51}}}}
local plan=c.contactApproach3D(a,b,{yaw=0})
```

`motion` 需要一个唯一的 `event` 名。可用 `speed` 选取速度混合和生效的事件，默认 0。发生多次的同名事件会报错。持续区间请分别命名起止，例如 `grip.begin` 与 `grip.end`，分别检查两端，必要时加测中间帧。C++ 使用 `ContactApproach3D::step`，`ContactSample3D` 可指定独立的 `Mesh` 预览，也可直接取实时姿势。

[按钮实测脚本](../tests/fixtures/motion/approach.lua)让同一个人偶斜向走到按钮前，三种方案都在按下时对齐。固定朝向时，自然站位走了 1.47 米，需修正 5 毫米。最短站位走了 1.35 米，却要把原动作中的指尖移 30 厘米。允许角色自动转向后，自然站位走了 1.37 米，修正约 6 毫米。另测了目标过高和路径受阻，两次都没有触发按钮。

## 双人同时抓握

递交道具时，把道具的中心分别标在两只手的局部坐标里。先采样两人各自的动作，修正地面支撑和手腕朝向，再调用 `c.contactPair3D`。它从两个肩关节的位置、骨长和手腕方向推算双方能够碰到的区域，选择一个共同的抓点。人物身体和脚保持在玩法指定的位置。

```lua
local function hold(c, nextA, nextB, w)
    local a={actor="seller",node="hand_r",offset={-.078,.116,0}}
    local b={actor="buyer",node="hand_l",offset={.078,.116,0}}
    local pair=c.contactPair3D(a,b,{weight=w,softness=.048})
    c.constraint3D(a.actor,nextA,pair.first)
    c.constraint3D(b.actor,nextB,pair.second)
    return pair
end
```

示例的 `nextA` 和 `nextB` 分别为两人下一个空的约束槽位，Lua 从 1 开始计数。每步开始前清掉上一步追加的两条约束。C++ 在同一个头文件中提供 `ContactPair3D pair` 和 `pair.step(c, first, second, tuning)`。把 `pair.first` 与 `pair.second` 分别追加到两人的 `mesh.constraints`。

- 两个 `ContactEnd3D` 分别指定不同的 `actor` 和末端 `node`。末端必须有两级非零长度的父骨。可选后代 `point`、局部 `offset`、世界肘部提示 `pole` 的含义同上。两人可用不同模型、不同尺寸，每人的世界变换需等比缩放且无剪切。
- `ContactPairTuning3D.weight` 同时混合两侧的约束，默认 1。`span` 是从第一只手的标记到第二只手标记的世界向量。两手都标在道具中心时用默认零向量。合抬横杆时可用两个把手之间的向量。
- `bias` 决定优先保留谁的动作，0 偏向第一人，1 偏向第二人，默认 0.5。可直接给出偏好的世界中点 `center` 取代偏重。求解器会选择最近的共同可达中点。`softness` 默认为 0，设为正值后，当两臂即将完全伸直时在指定的世界距离内逐渐改用两肩连线方向的中点，以减轻接触瞬间的横跳。
- 结果的 `center` 是实际求得的世界中点。`initialGap`、`gap` 分别是校正前和满权重后的间距向量与 `span` 之差的长度。无法同时触及时，各手到达最近的可行位置，残差超过 0.01 毫米则 `limited=true`。减小 `weight` 不影响这一预估。检查可见位置时应在应用约束后读挂点。
- 骨长允许接触并不保证动作合理。是否朝向正确、伸手会不会穿过墙壁、能否移交物品，均由玩法检查。手掌朝向和手指张合需要动作层或其他姿势约束。

## 让两个片段在同一刻交接道具

[第三人称模板](../templates/locomotion/README.md)附带可选的 [handoff.lua](../templates/locomotion/assets/scripts/handoff.lua)。它复用[动作事件](animation3d.md)和上面的双人抓点。把同名事件放在两个角色各自最接近交接的位置，脚本会让较短的准备动作稍后开始。两段动作保持各自的速度。

以模板的 Quaternius 人偶为例，给出者使用 `Counter_Give`，在第 69 个采样间隔结束时递出。接收者使用 `Interact`，在第 22 个间隔结束时接住。原件按每秒 30 个间隔采样。分别把下面两段保存为 `assets/give.motion.json` 和 `assets/take.motion.json`。

```json
{"loop":false,"clips":[{"clip":"Counter_Give"}],"events":[{"name":"pass","phase":0.5267175572519084}]}
```

```json
{"loop":false,"clips":[{"clip":"Interact"}],"events":[{"name":"pass","phase":0.36666666666666664}]}
```

在新场景中放置同模型的两个角色，`seller` 在原点朝 +Z，`buyer` 放在 `[-0.16,0,1.34]`，绕 Y 转 180 度。给场景的实体列表加一个球作为交接道具。

```json
{"id":"cargo","parent":"seller","parentNode":"hand_r","position":[-0.078,0.116,0],
 "scale":[0.125,0.125,0.125],"mesh":{"model":"@sphere","color":"#f6cc46"}}
```

下面这个独立脚本给两个人各留一层稳定手腕，接收者再借用给出动作张开手指。它在平地独占两人的动作层和约束。已有的玩法应在进入交互时确认朝向、距离、障碍和物品归属，结束或打断时清理新增的层与约束并切回原动作。

```lua
local handoff = require("handoff")
local pair, fitted
local function start(c)
    pair=handoff.begin(c,
        {motion="assets/give.motion.json",
         grip={actor="seller",node="hand_r",offset={-.078,.116,0}}},
        {motion="assets/take.motion.json",
         grip={actor="buyer",node="hand_l",offset={.078,.116,0}}}, "pass")
    fitted=false
end

local function afterPhysics(c,dt)
    if c.frozen then return end
    if fitted then
        c.constraint3D("seller",2,false)
        c.constraint3D("buyer",2,false)
    end
    c.state.done=handoff.advance(c,pair,dt)
    handoff.steady(c,pair,1,1)
    local u=math.max(0,math.min(1,(pair.time+.55)/.28))
    local w=u*u*(3-2*u)
    for i,name in ipairs({"index","middle","ring","pinky","thumb"}) do
        c.layer3D("buyer",i+1,{root=name.."_01_l",animation="Counter_Give",
            time=2.3,speed=0,loop=false,weight=w})
    end
    c.constraint3D("seller",1,{type="rotate",node="hand_r",target={-6,-34,34}})
    c.constraint3D("buyer",1,{type="rotate",node="hand_l",target={-35,-6,51},weight=w})
    local fit=handoff.fit(c,pair,2,2)
    fitted=fit~=nil
    if handoff.transfer(c,pair,"cargo",fit) then c.state.delivered=true end
end

return {start=start,update=function() end,afterPhysics=afterPhysics}
```

- `begin` 需要两个不同的角色，每人一个非循环的原地片段，且同名事件在片段内部只出现一次。若使用片段的 `sync` 映射，填公共相位。脚本从实际采样结果读取手腕的片段时间。
- `advance` 每个固定步调用一次。交接前 `pair.time` 为负，过零的那步 `pair.crossed` 为真。它显式定位两个片段，不补发其他动作事件。末尾保持终姿，返回双方是否都已结束。
- `steady` 可选。手腕在交接附近短暂保持模型空间朝向，避免换手时物品旋转速度突变。坡面和台阶按 [Footing3D](footing3d.md) 先应用支撑修正，再把后续空槽给 `fit`。它在交接前后各 0.31 秒内渐入渐出，中间前后各 0.06 秒保持满权重。若更新率低于 20 Hz，建议用固定小步推进，避免错过握持窗口。
- 玩法允许时才调用 `transfer`。它只在过零那步、双方够得到且满权重、道具仍挂在预期骨骼且原点对准交接中心时，使用[保留世界变换的重新挂接](motion3d.md)转移物品。返回 `false` 时原归属保持不变。换人物后要重新选手腕、掌心偏移和手势，检查护甲、手指与道具边缘的穿插。

[Windows 实测](../tests/regression/contact_pair3d.py)使用[完整脚本](../tests/fixtures/motion/handoff.lua)核对双脚和手部挂点。源码仓库下运行 `python tests/regression/contact_pair3d.py --work <临时目录> --reports <报告目录> --render` 可保留平地和坡面截图。两角色体型比例 0.90 到 1.11，高度差 −20 到 +18 厘米，接收者横坡最大 13 度。可达组在交接时的两手中心误差从 14 至 40 厘米降至 0.1 毫米以内。这里比较的是挂点，不代表指尖、衣服或碰撞体也通过了检测。另有超距、玩法拒绝和道具错位三种不转移用例。
