# 骨骼刚体与局部物理

轻微击退、连击和瞄准时的胸肩反馈可用 [Reaction3D](reaction3d.md)。需要身体真的与地面、墙壁或活动道具碰撞时，再启用 `Ragdoll3D`。它从角色当前姿势建立一组[三维刚体和关节](dynamics3d.md)，可以模拟全身，也可以只让一条手臂被撞开。

可在[第三人称运动模板](../templates/locomotion/README.md#从倒地到起身)按 **G** 或手柄 **B**，试试原地、上台阶或跳起时受击。按 **Tab** 检查状态和起身片段。[fall.lua](../templates/locomotion/assets/scripts/fall.lua) 包含从受击到恢复移动的完整代码，示范了空间受阻时保留物理模拟和在台阶上对齐姿势。

若要一次绑定新模型、动作和碰撞骨段，可用 [asset actor](actor.md) 生成一份独立的角色预制件。已有运动控制器时，也可以只生成下文的骨段配置。

## 从现有角色生成碰撞配置

在引擎源码目录打开 PowerShell。下面的命令只读分析模板角色，查看实际骨名和右臂弯曲范围。把 `$model` 换成已[重定向动作](retarget.md)的角色 GLB，工作包中将 `python -B ifscape.py` 换成 `.\Ifscape.Cli.exe`。

```powershell
$model = "templates/locomotion/assets/models/actor.glb"
$check = python -B ifscape.py asset ragdoll $model --json | ConvertFrom-Json
$check.joints
$check.segments.'right.lowerArm'
$check.warnings
```

接受结果后用 `--out` 创建新的 JSON。文件只包含可直接传给 `c.ragdoll3D` 的配置，已有文件和原始模型不会被改写。下面的例子使用两段动作校准角色。实际使用时建议先检查所有可能进入物理模拟的动作。

```powershell
python -B ifscape.py asset ragdoll $model --clip Jog --clip Punch_Jab --mass 70 --out ../MyGame/assets/hero.ragdoll.json --json
```

- **骨骼对应**。识别一个双足人形，支持辅助关节。遇到缺失、重名或角色不同的骨架，用 `--map left.calf=LeftShin` 或 `--map "pelvis=#12"` 逐一指定。身体中轴为 `pelvis`、`spine`、可选 `neck`、`head`。左右以 `left.` 和 `right.` 为前缀，分别包含 `upperArm → lowerArm → hand` 与 `thigh → calf → foot`，可选 `toe`。脊柱关节选取同时承载头和双臂的中间一节。其他体型、局部物理或断肢效果请直接编辑配置。
- **动作证据**。默认检查所有片段，优先用名字以 Idle 开头的片段展示起始姿势。使用 `--clip` 后只测所列片段并展示第一段。无动作时使用模型默认姿势。报告的 `reference` 指明片段和时间，`segments` 中的 `start`、`end`、`direction` 是该时刻的模型空间数据，单位为米。每段先均匀采样 13 至 49 个时刻，再补入骨骼关键帧并检查默认姿势。单条时间轨超过 512 键或合计超过 1024 个时刻时会抽样并报告。无法覆盖所有插值时刻和动作组合。
- **关节轴**。对肘膝逐姿势计算两骨段的叉积，转回小臂或小腿局部坐标。接近伸直或完全折叠时不用于推断正方向。`bend` 给出有效样本数、轴向一致度、观测角度范围和最大弯曲片段。若姿势变化过小、弯曲方向相互抵消或出现明显反向弯曲，就保留球关节并给出原因。可加入更完整的运动片段，也可用 `--axis left.lowerArm=0,0,-1` 显式指定正弯曲轴。请按实际局部坐标填写。若已与采样姿势冲突，会报告片段和时间并中止写入。
- **外形与质量**。参考 [Unreal Engine 物理资产工具的主权重选项](https://dev.epicgames.com/documentation/unreal-engine/physics-asset-editor-in-unreal-engine-tools-and-profiles?lang=en-US)，用最大权重关节将默认姿势的蒙皮顶点归到相应骨段。沿中间八成长度取径向距离的第 75 百分位，结合骨长限幅。头、手、鞋还会估测外缘。半径与质量需要结合模型复核，`--mass` 是全身总质量，默认 70 kg，按部位和代理体积共同分配。手掌与鞋底使用固定关节，手指弯曲、脚背和鞋尖的贴合无法完全保证。独立挂接的头盔、护手、盾牌等刚性配件不参与拟合。宽松服装或参与蒙皮的盔甲可能放大半径。
- **人工复核**。`status=review` 表示有回退、估算或无法自动确认的关节。核对 `warnings` 与 `segments` 的顶点数、原始半径、最终半径、关节朝向。优先用待机、奔跑和动作最大弯曲处分别测试。输出的 15 个骨段包含双掌，默认排除同类刚体间的碰撞。模板的手调配置使用 13 个骨段，另有空间在过渡时执行两条足部约束。换用 15 个骨段时脚本跳过这一小段附加校正，站起后的足底贴地不受影响。

## 给已有角色配骨段

[第三人称模板](../templates/locomotion/assets/actor.ragdoll.json)包含一份完整的 Quaternius 配置。换模型时先核对骨名、比例和关节轴。下面是只接管左臂的例子。

```json
{
  "pinned": true,
  "frequency": 3,
  "bones": [
    {"node": "upperarm_l", "tip": "lowerarm_l", "mass": 2.3, "radius": 0.059, "limit": 100},
    {"node": "lowerarm_l", "tip": "hand_l", "mass": 1.7, "radius": 0.055,
     "joint": "hinge", "axis": [1, 0, 0], "limit": 150}
  ]
}
```

- `bones` 选 1 到 16 个节点。节点可以用唯一名字或 `#索引`。引擎沿层级连接最近的入选祖先，可以跳过辅助骨，列表顺序不限。所有骨段要有同一个入选根。带动画的 LOD 也要有对应层级。角色的世界矩阵应等比缩放、无镜像和剪切。
- `node` 到 `tip` 决定碰撞体的轴与中心。`tip` 可以是后代骨名，也可以是当前骨局部坐标系中的三维偏移，适合头顶或鞋底。可选 `offset` 在同一局部坐标系内平移碰撞体和质心，保留关节枢轴与起始骨骼姿势。例如给有厚背甲的胸椎加 `"offset":[0,0,-0.06]`。偏移和 `radius` 以未缩放模型的米为单位，随角色整体缩放。质量 `mass` 用千克，独立于缩放。短段自动使用球体，较长段使用胶囊。
- 默认根自由运动，不设关节。`pinned: true` 将第一段的起点挂在动画骨骼上，由运动学锚点跟随。这适合单臂、辫子以及服装部件。局部模拟不产生视觉根位移。
- `joint` 默认 `ball`。`limit` 为相对于启用姿势的软旋转上限，默认 120°，受强冲击时可短暂超过。`frequency` 为跟踪动画的频率，范围 0 到 6 Hz，默认 0 只限制角度。可在配置顶层设置，或为单个关节覆盖。`fixed` 固定相对姿态，不接收限角和频率。
- `hinge` 适合膝和肘。`axis` 是该骨局部坐标中的正弯曲轴，`limit` 从伸直时量起，默认 155°。引擎会扣除起始姿势已有的弯曲量。省略轴时根据当前弯曲平面推断，肢体接近伸直时必须显式给出。左右臂的轴有可能相反。
- `category` 默认 `16384`，`mask` 默认排除同类。模板普通状态设为 `65535`，让非相邻部位也能相互碰撞。穿披风时背部碰撞体加厚，采用 `49151` 排除同类。若起始姿势相交、角色另有碰撞体或武器，先检查过滤层。`friction`、`angularDamping`、`linearDamping` 分别默认 0.72、2.8、0.18。根据实测调节场景的 `solver3d`，可从 3 子步、12 次速度迭代和 4 次位置迭代开始。

## 在 Lua 接入

`c.ragdoll3D` 接受 JSON 配置路径或上面同结构的 Lua 表。一次启用返回从骨名到刚体 ID 的映射。下面的示例独占姿态约束槽和模型根位置，角色是场景根节点。`base` 是保持固定的基础动画位置。

```lua
local function fall(c, velocity, impulse)
    local s = c.state
    s.base = c.entity("actor").position
    local ids = c.ragdoll3D("actor", "assets/actor.ragdoll.json", {velocity=velocity})
    c.impulse3D(ids.spine_02, impulse)
end

local function update(c, dt)
    if c.frozen then return end
    local s = c.state
    if not s.base then return end
    c.set("actor", {position=s.base})
    for i=s.count or 0,1,-1 do c.constraint3D("actor", i, false) end
    c.ragdoll3D("actor", {drive=true})
end

local function afterPhysics(c, dt)
    if c.frozen or not c.state.base then return end
    local f = c.ragdoll3D("actor")
    local p, d = c.state.base, f.offset
    c.set("actor", {position={p[1]+d[1],p[2]+d[2],p[3]+d[3]}})
    for i,rule in ipairs(f.constraints) do c.constraint3D("actor", i, rule) end
    c.state.count = #f.constraints
end
```

在当前游戏步的物理模拟前调用一次 `fall`，之后每个游戏步按上述顺序采样。`c.ragdoll3D("actor",{release=true})` 移除物理代理并冻结最后的姿势，之后停止调用 `drive`。用 `c.ragdoll3D("actor",{weight=0.5})` 读取半权重姿势。完成后清空约束并调用 `c.ragdoll3D("actor",false)` 重置。

## 选择恢复位置

在全身模拟中，或保留释放姿势时，调用 `c.ragdoll3D("actor",{align={"Lie_StandUp","Sit_Floor_StandUp"}})`，传入当前模型实际拥有的 1 到 16 个动作名。C++ 使用 `doll.align(c, clips)`。引擎采样每个候选的首帧，固定根骨支点，比较各骨段的位置与朝向，按质量加权并求解绕世界 Y 轴的最佳朝向。输出包括推荐的 `clip`、动作时长 `duration`、模型根世界位置 `position`、世界偏航角 `yaw` 和拟合残差 `error`。残差同时考虑位置和旋转，适合比较同一个角色的不同候选。

结果只提供建议。先沿地面法线检查支撑，把模型根落在可行走表面，再用[角色胶囊](character3d.md)检查空间。斜坡、平台和近墙时，玩法可以选择另一个起身动作或延迟恢复。

从倒地回到站立时，建议先释放刚体，在推荐位置播放 `c.animate("actor",fit.clip,{fade=0.6,loop=false,speed=0})`。这段过渡让没有物理代理的手指、颈椎等辅助骨逐渐回到动作首帧。每个物理步之后读取 `c.ragdoll3D("actor",{weight=1-t*t*(3-2*t),recovery=fit.clip})`，其中 `t` 在同一个 0.6 秒内从 0 增至 1。照常写入视觉偏移与姿态约束。过渡后移除全部物理约束，重置模拟器，并将动作速度切回 1。

`recovery` 使用固定的动作首帧作为目标，单独插值骨段末端高度和轴向扭转，直接相连的铰链采用双骨路径维持弯曲方向。传入的权重已经计入输出，请勿再给约束乘一次。它只适用于已释放的全身骨架。此过程不检测新的碰撞，不保证衣物、手指或斜坡上的脚底完全无穿插。普通局部模拟继续只用 `weight`。

## C++ 更新顺序

包含 `<ifscape/ragdoll3d.hpp>`，每个角色保留一个 `Ragdoll3D`。

1. 在受击时调用 `doll.start(c, id, profile, velocity)`。传入 JSON 配置和世界线速度。用 `c.world.impulse3D(doll.bodies().at("spine_02"), impulse, point)` 对命中的身体部位施加一次冲量。省略点位则作用于质心。
2. 物理步前还原上帧的视觉偏移、移除附加约束，更新基础动作后调用 `doll.drive(c)`。局部模拟可正常播放动画。全身倒地时建议暂停基础动画，保持非模拟骨段间的相对位置。移动平台和抛出速度由玩法传入。
3. `afterPhysics` 中调用 `auto f = doll.pose(c)`。把世界位移 `f.offset` 加到模型根，再按次序将 `f.constraints` 追加给 `Mesh::constraints`。有父节点时先把位移转到父节点坐标。角色所有附加约束合计不超过 16 条。`pivot` 为模拟根关节的世界位置，`velocity` 为根刚体质心速度，`speed` 为所有模拟刚体中最快的质心速度，`separation` 为最大关节锚点间距。
4. 调用 `doll.release(c.world)` 移除物理代理，保存倒地姿态。由玩法判断可站位置和上方空间，重放合适的起身动作。用 `doll.pose(c, weight)` 从 1 平滑降到 0，最后 `doll.reset(c.world)`。也可以直接重置以取消物理模拟。

角色销毁时自动移除所属的独立刚体和关节。若提前停用或复用 C++ 实例，应先 `reset`。`active()` 只在刚体仍由此实例模拟时为真，`owns(world)` 在释放后仍能识别同一角色。场景 JSON 不保存运行中的模拟器状态。参见[原生测试](../engine/tests/ragdoll_tests.hpp)。
