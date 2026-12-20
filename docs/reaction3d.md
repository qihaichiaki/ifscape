# 角色受力反馈

[第三人称模板](../templates/locomotion/NOTICE.txt)里的 Quaternius 角色在跑动、出拳和跳跃时都可以沿来力方向偏转。每次命中只给出世界空间的接触点和冲量。引擎从当前动画姿势取得骨骼支点，计算指定链条上各关节的力矩，输出一组[附加旋转](motion3d.md)。走跑相位、角色胶囊和物理速度由原有系统控制。需要肢体实际接触地面或推动道具时，可用[骨骼刚体与局部物理](ragdoll3d.md)。

## 在 Lua 接入

把下方的 `react` 放在角色更新里，先求动画图和动作层，再给头胸受击反馈，最后叠手部瞄准、脚底贴地。示例独占约束槽位。若已有多套约束，按反序清理上一帧的所有槽位，再把本帧各组输出依次追加，合计不超过 16 条。

```lua
local torso = {
    {node="spine_01", inertia=1.45, frequency=2.6, limit=12},
    {node="spine_02", inertia=1.10, frequency=3.2, limit=10},
    {node="spine_03", inertia=0.80, frequency=3.7, limit=9},
    {node="neck_01",  inertia=0.32, frequency=4.2, limit=8}
}

local function react(c, dt, hits)
    local s = c.state
    for i=s.slots or 0,1,-1 do c.constraint3D("actor", i, false) end
    local out = c.reaction3D("actor", torso, {
        hits=hits, joints=s.recoil, seconds=dt
    })
    s.recoil = out.joints
    s.slots = #out.constraints
    for i,rule in ipairs(out.constraints) do c.constraint3D("actor", i, rule) end
end

-- 在 update 内调用，hit 只在命中发生的帧为真。
local function updateReaction(c, dt, hit)
    if hit then
        local point = c.socket("actor", "Head").position
        react(c, dt, {{point=point, impulse={0,0,-18}}})
    else
        react(c, dt)
    end
end
```

- 从祖先向后代列出 1～16 个关节，可跳过中间节点。用 glTF 默认场景内的唯一名称或 `#索引`。动画远景模型也要保留这条链。两肩分支分别维护状态。
- 每帧可给 0～64 次命中。`point` 单位为米，`impulse` 单位为 N·s，方向沿物体推向角色的方向。同一帧的冲量在限速前合并，勿把一次冲量逐帧重复提交。
- `inertia` 是有效转动惯量，单位 kg·m²，增大它会让受力处显得更重。`frequency` 是固有频率，单位 Hz，越高回正越快。`limit` 是每个关节的软角度上限，单位度。默认值依次为 1、3、12。
- `joints` 保存每个关节的 `node`、模型空间弹簧位移 `angle` 和角速度 `velocity`，单位为度和度每秒。实际旋转经软限幅后写入 `constraints`，按后代到祖先排列。回正后 `joints` 为 nil。每个角色和链独立保存，换骨架或链条时重置。
- `seconds` 默认 1/60 秒。0 只施加瞬时速度。冻结时忽略命中并保持姿势。只在命中时查询支点。回正按[临界阻尼弹簧](https://theorangeduck.com/page/spring-roll-call)的闭式解推进，无需子步。

## 在 C++ 接入

包含 `<ifscape/reaction3d.hpp>`，每条链保留一个 `Reaction3D` 实例。用 `std::array<ReactionLink3D, N>` 保存上面的配置，按帧传入 `std::span<const ReactionHit3D>`。调用 `response.step(c, id, chain, hits, dt)` 后，将 `response.constraints` 追加到角色的 `Mesh::constraints`。回正后 `response.joints.empty()` 为真。[原生测试](../engine/tests/reaction_tests.hpp)含镜像角色、动作层和序列化用例。

## 校准与边界

在模板角色 `Idle_Loop` 开始姿势和单位变换下，以 `point={0,y,0.12}` 向 −Z 推 18 N·s。命中高度 1.10、1.33、1.63 米时，头部位移峰值依次约 1.2、6.9、15.4 厘米。20、30、60、120 Hz 下每隔 0.1 秒比对同一姿势，头部偏差小于 0.02 毫米。模型尺寸、不同动画和命中角度都会改变杠杆长度，请为目标角色实测。

链条只约束选中关节的附加转角。它不会判断受伤部位、驱动刚体、避开墙壁或限制最终骨骼的生理活动范围。单关节按完整力矩响应。多关节依据接触点沿局部骨链方向的位置衰减，减轻低命中造成的颈部反折。重击倒地、带步失衡和起身适合使用专门表演的动画片段。
