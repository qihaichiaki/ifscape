# 用同一段动作对准不同目标

`MotionWarp3D` 在一次动作的指定相位对准角色根部、某个挂点或挂点上的偏移点。可以把翻滚调整到落点，把突进斩击的手腕调整到机关触点，或让角色在转身结束时面向出口。它读取[根运动](animation3d.md)并返回局部增量。动作图控制姿势和事件，玩法控制实际位移、地面和障碍。

## 给现有片段加触点

以 [Quaternius 的 CC0 动作](../templates/locomotion/art/SOURCE.md)为例。从引擎根目录执行，输出位置换成工程内的新路径。游戏加载转换后的模型。

```powershell
python ifscape.py asset root-motion templates/locomotion/assets/models/actor.glb --root root --yaw --clip Sword_Attack --out assets/actor.glb
```

此动作全程前进 1.5 米，第一次挥击在归一化相位 13/46，根部只前进约 0.88 米。将下列配置保存为 `assets/strike.warp.json`。数值采用角色模型的单位。若武器挂在手上，用 `offset` 指明剑尖在手腕局部坐标系中的位置。

```json
{
  "clip": "Sword_Attack",
  "start": 0, "end": 0.2826086956521739,
  "node": "hand_r", "offset": [0,0,0],
  "maxDistance": 0.35, "maxTurn": 30,
  "support": {
    "hip": "thigh_l", "knee": "calf_l", "ankle": "foot_l", "ball": [0,0.181,0.013],
    "until": 0.46, "maxDrop": 0.02
  }
}
```

在 `assets/strike.graph.json` 中用相同的片段和接触相位。已有动作图可沿用其中一个单片段、不循环的状态。

```json
{
  "initial": "cut",
  "states": {
    "cut": {
      "clip": "Sword_Attack", "loop": false,
      "events": [{"phase": 0.2826086956521739, "name": "strike"}]
    }
  }
}
```

## 接入控制器

以下 Lua 示例假设有一个无父级、单位缩放且直立的 `actor`、一个预定触点 `target`，以及带碰撞的地面。角色在进入动作时记录目标相对自己的位置。固定这份输入到动作结束。摄像机、镜头震动和视觉根下沉不应反复改变目标。

```lua
return {
    start=function(c)
        local s = c.state
        local actor = c.entity("actor")
        s.body = {feet=actor.position, velocity={0,0,0}}
        s.goal = c.localPoint("actor", c.entity("target").position)
        s.phase, s.yaw = 0, actor.rotation[2]
    end,
    update=function(c) end,
    afterPhysics=function(c, dt)
        if c.frozen then return end
        local s = c.state
        local f = c.animationGraph3D("actor", "assets/strike.graph.json", {})
        local m = c.motionWarp3D("actor", "assets/strike.warp.json", {
            from=s.phase, to=f.phase, target=s.goal, yaw=12
        })
        s.phase = f.phase
        local p = c.worldPoint("actor", {0,0,0})
        local q = c.worldPoint("actor", m.rootDelta)
        local v = s.body.velocity
        v[1], v[3] = (q[1]-p[1])/dt, (q[3]-p[3])/dt
        s.body = c.character3D(s.body, {}, {brake=0, airBrake=0, ignore="actor"})
        s.yaw = s.yaw + m.yawDelta
        c.set("actor", {position=s.body.feet, rotation={0,s.yaw,0}})
        if m.crossed then
            s.remaining = m.residual
            s.hand = c.socket("actor", "hand_r").position
        end
    end
}
```

每步只消费一套位移，用 `m.rootDelta` 和 `m.yawDelta` 取代原始增量。碰撞后保留控制器认可的移动。若实际手腕未触及目标，玩法可改为受阻动作。攻击判定可以扫过上一帧与本帧之间的[武器轨迹](motion3d.md)。`crossed` 只表示越过接触相位。精确到子帧的采样可将相位区间在 `end` 处分开求两次增量。

在 C++ 中包含 `<ifscape/motion_warp3d.hpp>`。用 `MotionWarp3D warp(c, model, c.readJson(path))` 建立不可变配置。每个角色可调用 `warp.sample({oldPhase, frame.phase, target, yaw})`。同模型的多个角色可以共享配置。采样本身不会改动播放时钟、事件、实体或骨骼。

## 按实际高度校准攀爬

从[动作样本来源](../templates/locomotion/art/SOURCE.md)取得完整的 `UAL1_RM.glb`。模板裁剪版没有攀爬片段。选择需要玩法接管升降的片段，保留原件。

```powershell
python ifscape.py asset root-motion UAL1_RM.glb --root root --yaw --vertical --clip ClimbLedge --out assets/climb.glb
```

`ClimbLedge` 的根全程上升约 2.466 米。右手在开头支撑，建议把修正延后到松手附近。将 `assets/climb.motion.json` 写成 `{"clips":[{"clip":"ClimbLedge"}],"loop":false}`，`assets/climb.warp.json` 写成下面的配置。这里瞄准末帧的右脚趾关节，鞋底触点可以用 `offset` 进一步调整。

```json
{"clip":"ClimbLedge", "start":0.42, "node":"ball_r", "vertical":true}
```

下面的函数用于 `afterPhysics`。进入动作时将 `c.state[id]` 设为 `{phase=0, yaw=c.entity(id).rotation[2], goal=c.localPoint(id, target)}`，其中 `target` 是世界空间中的预定接触点。示例依然要求角色直立、无父级且单位缩放。动作期间由胶囊扫掠判定本步能否通过，遇到障碍则保留上一步的位置和姿势。玩法可读取 `blocked` 转入受阻或下落状态。

```lua
local function climb(c, id)
    local s = c.state[id]
    if s.blocked or s.atMarker or c.frozen then return end
    local motion = "assets/climb.motion.json"
    local f = c.animation3D(id, motion, {phase=s.phase})
    assert(f.hasVerticalRootMotion)
    local m = c.motionWarp3D(id, "assets/climb.warp.json", {
        from=s.phase, to=f.phase, target=s.goal
    })
    local p = c.entity(id).position
    local q = c.worldPoint(id, m.rootDelta)
    local d = {q[1]-p[1], q[2]-p[2], q[3]-p[3]}
    local body = {feet=p, radius=.35, height=1.8}
    if d[1]~=0 or d[2]~=0 or d[3]~=0 then
        local hit = c.sweep3D(body, d, {ignore=id})
        if hit then
            c.animation3D(id, motion, {phase=s.phase, seconds=0})
            s.blocked = hit.id
            return
        end
    end
    s.phase, s.yaw = f.phase, s.yaw + m.yawDelta
    c.set(id, {position=q, rotation={0,s.yaw,0}})
    if m.crossed then
        s.atMarker = true
        s.remaining = m.residual
        s.toe = c.socket(id, "ball_r").position
    end
end
```

`--vertical` 把原作高度从骨架移到轨迹中。播放或校准时，原作高度照常随位移返回。配置中的 `vertical` 进一步允许对目标 Y 做修正，此时 XYZ 共用 `maxDistance` 的长度预算。`progress="distance"` 使用三维弧长。平地支撑腿限制 `support` 仅用于没提取高度的片段。

此例只检查直立胶囊，手臂伸出、挂点与障碍之间的实际接触要另行验证。到达标记后仍需核对 `toe`、周围支撑面与目标，原作末帧为腾空姿势，后续站稳或落地由玩法衔接。如果施力时双手要持续留在攀爬点，参考[多点接触](contact_fit3d.md)在每步扫掠之后修正视觉姿势。

## 参数与结果

- `start` 和 `end` 默认 0 和 1，要求 `0 ≤ start < end ≤ 1`。输入 `from` 与 `to` 使用原片段的归一化相位。可以跳过整个窗口或反向采样，相同相位返回零增量。若动作图切换、循环或提前打断，玩法应重新取得对应片段的起点和时钟。
- `node` 省略时以运动根轨迹为目标。填写节点名或 `#索引` 时，在编译配置时采样该节点的姿势。可选 `offset` 是节点局部偏移。原片段必须经过根运动提取，避免重复位移。
- `progress` 默认 `distance`，按窗口内的累计根轨迹长度平滑分配修正。角色原地蓄力或收招时，修正也停下。转身可用 `turn` 按累计转角分配。没有对应行程时会报错。原地表演可选择 `time`，需要额外检查滑步。
- `target` 是相位 0 时角色坐标系里的目标。可选 `yaw` 是相对于起始朝向的目标角度，省略时保留原作转向。绕 +Y 的正角把 +Z 转向 +X。先以最短转向计算角度修正，再让触点对齐。之后的原作轨迹继续沿新朝向前进。
- `maxDistance` 默认 0.35，限制根节点的平移修正长度。`maxTurn` 默认 30°，取 0 至 180°。`limited` 表示触发了位移、转向或支撑限制。默认只对准 XZ，Y 误差仍保留在 `residual`。
- `position`、`yaw` 是计划轨迹在 `to` 的根变换，`weight` 是窗口进度。`source` 和 `contact` 分别是原作与校准后的预定触点，`residual` 为目标减去 `contact`，`yawResidual` 为剩余角差。这些量都在动作开始时的角色坐标系中计算。阻挡、后来叠加的姿势层和 IK 会让实际位置偏离计划值。用最终的 `c.socket` 检查接触。

## 保留支撑脚的活动余量

斩击时往前多伸一段距离，手能到达，后脚可能被抬离地面。可选的 `support` 会从 `start` 开始，按 `hip`、`knee` 和 `ankle` 的真实转轴测量腿长，允许经过辅助节点。若这三者直接相连，可省略前两项。用 `ball` 给出脚踝局部的支撑点，省略时用脚踝本身。假设这只脚踩在平地上，支撑到 `until`（默认 `end`）。`maxDrop` 指允许额外下沉多少模型单位，默认 0。

加载时按每秒约 60 次、最多 120 个区间取样，并检查支撑期内的接触相位。运行时若腿长不足，就缩减平移和转角修正。返回的 `supportScale` 是可采用的修正比例。这个估算不会主动修改双脚或骨盆，实际锁定可搭配[足底求解](footing3d.md)。贴地配置、运动方向、角色比例变化后需要重新校准。当前支持一条支撑腿，无法保证连续时间的避碰、双腿同时可达或对抗动作层的额外偏移。

在上述角色的 Windows 原生回放中，把目标相对原作移到 X +0.12、Z −0.13 米并指定 12° 时，手腕误差从 17.7 厘米降至 0.1 毫米以内。把目标向前移 20 厘米并同时锁定后脚时，支撑限制把后脚趾最高位置从约 12.4 厘米降到 2.1 厘米，并报告水平方向还差约 6.6 厘米。这类动作可以提前迈步或换片段。可查看[角色回放测试](../tests/regression/animation3d.py)中的同一套配置。

设计参考了 [Epic 的运动校准窗口和骨骼目标](https://dev.epicgames.com/documentation/unreal-engine/motion-warping-in-unreal-engine)与 [Unity 的归一化接触时间](https://docs.unity3d.com/kr/6000.0/ScriptReference/Animator.MatchTarget.html)。
