# 3D 角色、碰撞与镜头

敌人追逐、绕过临时落下的门，或搭乘移动平台前往另一层，都可以用[地面导航](navigation3d.md)给同一个角色控制器输入移动方向。

要让角色走得上楼梯、下坡不弹跳、靠墙时镜头不穿过去，先给地面、斜坡和墙添加 `body3d`。角色用一个名为 `hero` 的根实体展示，原点放在脚底，可以把模型作为子实体。控制器本身按胶囊移动，无需给 `hero` 再加刚体。

角色、镜头和刚体使用同一个 Jolt 场景。控制器与 [Jolt CharacterVirtual](https://github.com/jrouwe/JoltPhysics/blob/v5.7.0/Docs/Architecture.md#character-controllers) 一样，基于场景查询决定移动。若境直接调用 Jolt 的射线、扫掠与重叠查询，保留跳跃缓冲、台阶边缘承重、旋转平台跟随和沿实际路径收集触发区的规则。

## 写一个可跑跳的角色

这段 Lua 支持方向键、空格、左摇杆和 A 键。场景至少要有 `hero` 和一个顶面在 Y=0 的平面碰撞盒。例如地面位于 `[0,-0.5,0]`，碰撞体为 `{"size":[24,1,24]}`。每个模拟步是 1/60 秒。用 `afterPhysics` 读到移动平台当前的姿态，让模型和镜头一起更新。

```lua
local function update(c)
    if c.pressed("R") then c.reset() end
end

local function afterPhysics(c)
    if c.frozen then return end
    local s = c.state
    local p = c.gamepad().left
    local function key(k) return c.held(k) and 1 or 0 end
    local a = c.actions({jump={"SPACE","PAD:A"}})
    s.hero = c.character3D(s.hero or {feet={0,0,0}}, {
        move={p[1]+key("RIGHT")-key("LEFT"), p[2]+key("DOWN")-key("UP")},
        jump=a.jump.pressed, jumpHeld=a.jump.held, cancelled=a.cancelled
    }, {speed=6, jump=8, stepHeight=.32, ignore="hero"})
    local f = s.hero.feet
    c.set("hero", {position=f})
    local pivot = {f[1],f[2]+1.1,f[3]}
    local camera = c.cameraBoom(pivot, {f[1],f[2]+3,f[3]+5}, {
        length=s.boomLength, radius=.2, recovery=.1, ignore="hero"
    })
    s.boomLength = camera.length
    c.camera3D({eye=camera.eye, target=pivot})
end

return {update=update, afterPhysics=afterPhysics}
```

保留 `c.character3D` 返回的整个表。下一步要用到跳跃计时、平台编号和相对位置。传送或重生时重新传入 `{feet={x,y,z}}`，并清空 `s.boomLength`。若从相机方向控制角色，先把摇杆向量转成世界 X、Z 分量再传给 `move`。输入长度限制为 1。

同时控制许多角色时，多个角色可以共用同一张调参表。每次调用从 Lua 直接读取当前姿态、输入和参数，返回独立的新表，改动 `feet`、`velocity` 等字段会在下一步生效。把背包、行为树和回放历史等数据放在控制器表外。自定义字段仍会占用脚本数据预算，且须可表示为 JSON。

| 想调整的手感 | 选项与初值 |
| --- | --- |
| 身高、宽度与表面间隔 | `height=1.8` 含两个半球，`radius=.35`，`skin=.002`。单位与场景一致 |
| 速度和响应 | `speed=6`，地面加速 `accel=45`、制动 `brake=56`，空中 `airAccel=15`、`airBrake=3`。速度按每秒，改变速度的快慢按每秒平方 |
| 跳跃 | `jump=8` 是起跳速度，`gravity=25` 向下，`fall=40` 限制下落速度。提前松开时剩余上升速度乘一次 `cut=.45` |
| 容错 | `coyote=5` 保留离地后的跳跃机会，`buffer=6` 保留落地前的跳跃请求，都按固定步数计算。失焦时传入 `cancelled=true` 取消待执行的操作 |
| 斜坡、台阶和平台 | `slope=48` 为最大可走坡角，单位为度。`stepHeight=.32` 为抬脚高度，`snap=.18` 控制向下贴地距离。起跳时继承平台水平和向上速度的比例由 `inherit=1` 控制 |
| 碰撞筛选 | `mask=65535`，可传 `ignore="hero"` 忽略自身物理体 |

每步关注 `feet`、`velocity`、`grounded`、`floorId`、`floorNormal`、`wallId`、`wallNormal` 和 `ceilingId`。空 ID 表示没有对应接触。`jumped`、`landed`、`stepped` 分别标记本步的起跳、着地和跨阶动作。`stuck` 表示有限次数的分离仍未找到容身空间，可让角色回到检查点。

`sensors` 是这一步沿实际移动路径遇到的传感器 ID，按名称排序去重，能发现跨过的薄触发器。停留在里面会持续报告。一次性金币可用 `c.state` 记下已收集 ID，瞬时区域是否仍在内部可用 `overlap3D` 查询。

## 选择正确的查询

在 `update` 中读取上一次同步的碰撞世界，在 `afterPhysics` 中读取本次模拟结束时的碰撞世界。`start` 时物理世界尚未首次同步。改动实体姿态、增删物体或切换掩码后，要等下一次物理同步。

```lua
local shape = {center={0,1,0}, radius=.25}
local hit = c.sweep3D(shape, {0,0,-5}, {ignore="hero", mask=3})
local beam = {a={0,1,0}, b={1,1,0}, radius=.1}
local hits = c.sweepAll3D(beam, {0,0,-5}, {mode="all"})
local body = {feet={0,0,0}, height=1.8, radius=.35}
local zones = c.overlap3D(body, {mode="sensors"})
```

- `c.raycast(origin, direction, length, ignoreId, mask)` 适合视线、点选。命中时得到 `id, point, normal, distance`。射线略过传感器。
- `sweep3D` 沿指定位移扫掠球或胶囊。位移长度就是行程，形状沿途不旋转。`a`、`b` 是两端球心。命中最近物体时额外返回 `sensor` 与 `depth`。初始穿透时 `distance=0`，沿 `normal` 推开 `depth` 可与该物体分离。贴着表面平移或远离时不会被阻挡。未命中返回 `nil`。
- `sweepAll3D` 按距离、ID 返回沿途所有命中。它会包含墙后的结果，弹丸应在第一个实体命中处停止。`overlap3D` 检查当前位置，包含恰好接触表面的物体。两者未命中时都返回空表。过滤项 `mode` 可取 `"solids"`（默认）、`"sensors"` 或 `"all"`。
- `c.cameraBoom` 用球体扫掠保护近裁面，半径默认 0.18，设为零时使用射线。遇阻时立即缩短，恢复时剩余距离差每 `recovery` 秒减半。支点要留在几何体外，`radius` 要足以容纳近裁面的半对角线。

## 扫过一帧的刀刃

在 `afterPhysics` 里保存前后两次挂点坐标。下面的例子把刃根和刃尖作为胶囊两端，敌人也可以在这一步移动。用 `fraction` 比较同一步中先碰到的墙和敌人。

```lua
local blade = {
  a=c.socket("hero","weapon").position,
  b=c.socket("hero","tip").position, radius=.06
}
local guard = {feet=c.entity("guard").position, height=2.2, radius=.4}
if previousBlade and active and not dealt then
  local touch=c.contact3D(previousBlade,blade,previousGuard,guard)
  local wall=c.trace3D(previousBlade,blade,{ignore="hero",mask=1})
  if touch and (not wall or touch.fraction<wall.fraction) then
    dealt=true
    c.emit({in3D=true,position=touch.point,size=.22,life=.12,glow=3})
  end
end
previousBlade,previousGuard=blade,guard
```

- `contact3D(a0,a1,b0,b1)` 比较两条随时间变化的胶囊，不需要物理实体。Lua 省略最后一项时第二个胶囊静止。C++ 使用同名函数，返回 `std::optional<Impact3D>`，静止目标传两次相同的形状。
- `trace3D(from,to,filter)` 和 `traceAll3D` 在当前碰撞世界里检测胶囊变化，场景中的目标固定在上一次物理同步时的位置。C++ 对应 `Collision3D::trace` 和 `traceAll`。支持与普通扫掠相同的过滤器，包含起点接触，按首次接触时间、ID 排序。这里的 `distance` 指胶囊中心移动距离。纯旋转时它可能一直为零。
- 两端同速平移且半径不变时，`trace3D` 使用 Jolt 刚性扫掠。两端各自动作或半径改变时，先从同一空间索引取候选刚体和网格面，再由若境连续求交。这一扩展也适用于挥动的武器，避免仅检测首尾两个姿态漏掉中间的接触。
- `fraction` 从 0 到 1，`point` 在目标表面，`normal` 从目标指向探测形状，初始重叠时 `depth` 给出穿透量。每次出招重置 `dealt`，多人命中可按目标记录。传送或切换场景后清掉旧挂点。
- 两端和半径按时间线性插值。收敛较慢的擦边接触会检查端点和边的距离方程。两次采样间的真实旋转弧线仍可能偏离弦线。快速大角度转动时可在动作的中间时刻增加采样，依次检查每小段。

## 离开平台边沿

`flatBase` 默认关闭。开启后，站立的角色经过平台凸边时会探测内侧承重面。只要向下扫掠仍能触到该边缘，就沿平台表面继续走，减少胶囊圆底在悬崖边滚下去的突兀下沉。脱离后正常进入自由落体并保留 `coyote` 宽限。角色升空、首次着地和墙面碰撞仍使用圆底。该选项不改变胶囊尺寸、攀阶高度或下探距离 `snap`。宽胶囊在离开之前仍可能有部分脚掌探出平台，足底姿态由游戏结合[接触探测](footing3d.md)安排。

## 关卡制作与限制

3D 刚体挂在根实体上，支持 `box`、`sphere`、`capsule` 和[静态三角网格](mesh3d.md)。碰撞中心为实体位置加世界偏移 `offset`，再加随实体旋转的 `localOffset`。这两个偏移和基本体的物理尺寸 `size` 都用米，独立于模型缩放。球的直径取 X，胶囊直径取 X、总高取 Y，沿局部 Y 轴，刚体胶囊总高须大于直径。网格使用实体的 `scale`。

例如把吊桥的原点放在铰链，桥板朝局部 +Z 延伸 8 米。设置 `body3d` 为 `{"type":"kinematic","size":[3,0.5,8],"localOffset":[0,-0.25,4]}`。旋转实体后，网格和碰撞盒都绕铰链运动。角色步进结果的 `carried` 是本步被支撑物带走的世界位移。用 `feet - 上帧脚底 - carried` 估计脚相对于桥板的移动，避免原地搭乘时播放奔跑。起跳当步已经随平台移动一次。`inherit` 控制离地后保留的水平和向上速度比例，下一步开始用这部分速度移动。平台下降不会削弱起跳，同步松开跳跃键则按 `cut` 缩短向上的速度。自由落体的动态刚体绕自身质心转动，偏移不产生关节约束。

站在转盘上时，`carriedYaw` 给出本步支撑物绕世界 +Y 的转角，单位为度。即使角色恰好站在旋转轴心，位移为零时也能得到转角。控制器保留世界方向的移动输入。要随平台转动身体，在转向控制前应用 `s.yaw = (s.yaw + s.actor.carriedYaw) % 360`。自由镜头或瞄准方向可独立控制。若使用[足底锁定](footing3d.md)，请一并传递支撑物的位移和转角。

`turnWithSupport` 默认关闭，水平速度保持世界方向。打开后，控制器在有支撑时先按 `carriedYaw` 旋转上一帧的水平速度，再沿本帧的世界输入加速或松键制动。这样冲刺起步和刹车可以跟随转盘。角色模型、镜头和按键方向仍由玩法控制。`carriedYaw` 在两种模式下都可读取。

起跳顺序是先调整地面速度和输入，处理跳跃速度与提前松键，再按 `inherit` 叠加来自实际 `carried / dt` 的水平和向上速度。离地后，平台继续转向不会牵引空中轨迹。跨到静止地面时，旧平台的转角只应用在迈离的那一步。

保留整个控制器状态，包括上一步保存的 `supportRotation`。初次落地、支撑物被替换或角色传送后，下一步不会应用旧支撑物的转角。离地当步仍返回最后一次随动，空中为零。纯抬桥动作不必改变朝向。步进角通过相邻两帧的相对旋转计算，绕水平轴瞬间翻转 180° 时保持原朝向。

`body3d.category` 默认 1，`body3d.mask` 默认 65535，都是 0 至 65535 的整数。两个刚体的 `category` 分别与对方的 `mask` 按位与，都非零时才参与碰撞。查询只看目标的 `category` 与查询的 `mask`。例如取 1 为地面、2 为镜头阻挡、4 为道具并设 `sensor=true`，角色用 5，镜头用 3。设为 0 的分类不会被查询命中。

角色沿世界 Y 轴直立，能随平台平移和旋转。它只读同步快照，不会通过冲量推开动态物体。非常快的障碍在两次同步间穿过角色仍可能漏检。渲染网格默认没有碰撞。给地形加 `"body3d":{"shape":"mesh"}`，室内规则墙体可直接用盒子。

## C++ 与验证

包含 `<ifscape/character3d.hpp>` 和 `<ifscape/motion3d.hpp>`。把角色与镜头存为游戏成员。下例的 `hero` 是脚底原点的模型。

```cpp
ifscape::Character3D runner;
ifscape::CameraBoom boom;
void afterPhysics(ifscape::Context& c, float) override {
    if (c.frozen) return;
    const auto a = c.input.action({"SPACE","PAD:A"});
    runner.step(c.collision3D(), {c.input.gamepad().left, a.pressed, a.held, a.cancelled}, {}, "hero");
    c.world.get("hero").position = runner.feet;
    auto& camera = c.world.camera3d;
    camera.target = runner.feet + ifscape::Vec3(0,1.1f,0);
    camera.eye = boom.resolve(c, camera.target, runner.feet + ifscape::Vec3(0,3,5), "hero");
}
```

`c.collision3D()` 提供 `sweep`、`sweepAll`、`overlap`，可传 `Capsule3D::sphere`、`Capsule3D::standing` 或 `Capsule3D{a,b,radius}`。视图只在本次场景会话内有效。`Filter3D` 包含 `ignore`、`mask` 和 `QueryMode::solids/sensors/all`。

源码回归测试 `python -m tests.regression.character3d --work 新临时目录 --reports 报告目录` 会生成可玩的阶梯、斜坡、缺口与移动平台，逐步对照 Windows 和 Web 的角色、镜头与拾取状态。用 WASD 或左摇杆移动，空格或 A 键跳跃，R 重来。
