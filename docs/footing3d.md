# 让脚底贴合台阶

[角色控制器](character3d.md)决定胶囊能否跨过台阶。落足求解器根据本步的混合动画、脚底尺寸和地形调整双腿，让前脚能踩到高处，后脚仍有机会够到低处。默认每条腿使用至多一条 [reach 约束](motion3d.md)，保持脚踝方向，保留原动画的踮脚和脚趾弯曲。开启坡面贴合后，每个倾斜的脚踝还会占用一条 `aim` 约束。

## 先接入一双脚

在 `afterPhysics` 里完成角色移动、转向和动画混合后调用。下面使用 [第三人称模板](../templates/thirdperson/assets/scripts/pilot.lua) 的快递员。模型没有父实体，脚底是根节点的零高度。这里由落足独占约束列表，另有瞄准、武器等约束时，先还原它们，再按约定的顺序追加落足结果。

```lua
local function boot(side)
    return {
        hip="thigh"..side, knee="shin"..side, ankle="boot"..side,
        heel={0,-.134,.073}, ball={0,-.134,-.12},
        tip={0,-.126,-.203}, halfWidth=.08
    }
end

local function placeFeet(c, actor)
    if c.frozen then return end
    local s = c.state
    local id, p = "courier", actor.feet
    c.set(id, {position=p})
    for i = s.footCount or 0, 1, -1 do
        c.constraint3D(id, i, false)
    end
    s.footCount = 0
    if not actor.grounded then
        s.drop = 0
        return
    end

    local ground = c.footing3D(id, {boot("R"), boot("L")},
                              {drop=s.drop, maxDrop=.068})
    s.drop = ground.placed and ground.drop or nil
    s.footCount = #ground.constraints
    c.set(id, {position={p[1], p[2]-ground.drop, p[3]}})
    for i, fit in ipairs(ground.constraints) do
        c.constraint3D(id, i, fit)
    end
end
```

`c.footing3D` 只返回结果。每步都从**未修正的视觉根和姿势**重新采样，避免旧约束或下沉量反复累积。给每名角色保存自己的 `drop`。碰撞、导航和镜头跟随仍读控制器的 `feet`。如果有父实体，先把下沉后的世界坐标转换到父实体局部空间。

出生、传送或换模型后，Lua 将 `drop` 和 `locks` 都设为 `nil`，C++ 令 `fit = {}`。首次探测到接近落地的鞋底时，视觉根直接下沉到支撑所需的高度，仍受 `maxDrop` 和另一条腿的 `maxLift` 约束。`dropSpeed=0` 也会关闭这次下沉。若地面尚未加载，`placed` 仍是 `false`，可继续等待。`placed` 记录是否已有可延续的姿势，不能用来判断脚下当前是否有地面。

后续每步传回上次的 `drop`，包括 0。临时失去地面、经过台阶或显式传入 `airborne=true` 都会保留初始化状态，重新接地时按 `dropSpeed` 逐步调整。若希望从第一步就限速，Lua 显式传 `drop=0`，C++ 令 `fit.placed=true`。

### 从模型读取尺寸

- `hip`、`knee`、`ankle` 是同一条腿上的髋、膝、踝节点，髋关节通常是大腿骨。可跨过扭转骨和辅助节点。`Foot3D::sample` 和 Lua 会自动把前两者填为 `reach` 的 `root` 与 `joint`。若直接构造 `FootPose3D`，在中间有辅助节点时填写 `hipNode`、`kneeNode`。两腿使用不同脚踝。
- `heel`、`ball` 是后跟和前脚掌底部相对脚踝的局部坐标。`tip` 是鞋尖底部。若提供独立脚趾节点 `toe`，则 `tip` 相对该节点。
- `halfWidth` 是鞋底半宽，沿脚踝局部 X 轴。前后方向由测量点决定。鞋尖比前脚掌窄，求解器在后跟、脚掌、鞋尖分别按半宽的 65%、100%、46% 探测两侧。
- `clearance` 按每只脚指定鞋底与地面的期望的最小竖向间隙，单位为米，默认 0。长靴摆过身体时可渐升至 0.06，再在下次着地前回到 0。已有的离地高度足够时不会叠加抬升。最终位置仍受腿部可达范围和 `maxLift` 限制。`nearPlant` 会考虑这段间隙，避免意外锁住摆动脚。
- 镜头先从侧面贴地观察静止、踮脚和急停，再检查上阶与下阶。若鞋底穿入，先检查局部坐标系、鞋尖位置、动作混合和地面碰撞体。实体上的网格约束总数最多 16 条。

## 在脚步事件发生时查询落点

动作图和[运动匹配](motion_matching3d.md)的 `step` 标记负责时机。要在左右脚分别播放地表音效、扬尘或留下脚印，在 `afterPhysics` 里先更新世界位置、混合姿势，应用本步的根节点下沉和所有约束，再按事件查询。无需常驻开启足部 IK。下面使用[第三人称运动模板](../templates/locomotion)的脚部配置，标签与脚趾节点同名。

```lua
local soles
local function start(c)
    local feet = c.entity("actor").properties.locomotion.feet
    soles = {[feet[1].toe]=feet[1], [feet[2].toe]=feet[2]}
end

-- 角色完成本步的姿势求解后调用
local function footsteps(c, frame)
    for _,event in ipairs(frame.events) do
        local foot = soles[event.tag]
        if event.name=="step" and foot then
            local hit = c.footContact3D("actor", foot, {mask=1})
            if hit then
                c.state.lastStep = {support=hit.id, at=hit.localPoint,
                    ground=hit.surface or hit.material or hit.id}
                -- hit.point 和 hit.normal 可直接用于世界空间的特效
            end
        end
    end
end
```

传入供 `footing3D` 使用的单只脚。这里只需要 `ankle`、可选的 `toe` 和鞋底偏移，省略 `toe` 时 `tip` 也相对脚踝。每次调用从本帧最终姿势的前掌、鞋跟和鞋尖向下各投一条短射线，忽略角色自身，在可站立的表面中取垂直间隙绝对值最小的一处。找不到时返回 `nil`。同一模拟步内有多次标记时，均使用当前步末姿势和支撑物位置，不会按 `event.fraction` 回放物理或插值骨骼。

- `mask` 选择地面碰撞类别，默认 65535。默认允许最大坡度 `slope=48` 度、最多 `above=.05` 世界单位的穿地和 `below=.035` 的离地。按比例调整鞋底探测带，避免脚悬空时落在更低一级的台阶上。
- `edges=true` 会在三处中心各补测两侧，适合侧倾的鞋底或落地第一帧。与 `footing3D` 共用 `halfWidth` 和前掌、鞋跟、鞋尖的宽度比例。默认仅测中心，选择探点的规则不变。
- `probe` 为 `ball`、`heel` 或 `tip`。`sole` 是对应探点的世界位置，`gap` 是探点高度减去地面高度，负值表示穿入。`point`、`normal` 和 `distance` 分别给出世界命中点、世界法线和从射线起点量得的距离。
- `id` 和 `localPoint` 可让脚印随支撑物运动。实体仍在时，用 `c.worldPoint(hit.id,hit.localPoint)` 取它现在的世界位置。
- 三角网格还返回 `triangle`、`material`，带地表分层数据时有主层名 `surface` 和各层权重 `layers`。普通盒体等没有三角面数据，可由游戏按 `id` 查材质。

C++ 使用 `Foot3D::contact(c, id, query)`，返回 `std::optional<FootContact3D>`。命中信息在 `hit` 中，分层数据可读 `hit.surface.dominant()`。没有脚步事件时可以跳过该查询。

## 沿弯道迈步

同一段直走动作沿圆弧播放时，内脚走过的距离更短，外脚更长。若只转动整个模型，脚掌会横向擦过地面。可以传入可选的 `arc`，让求解器先沿弧线放置前掌，再按切线转动鞋子，从前掌反推脚踝位置。坡面、台阶和支撑锁定继续使用这次变换后的同一组鞋底探针，腿长取自动画原姿势。直线运动可省略此项。

```lua
local fit = c.footing3D("actor", feet, {
    drop=s.drop, locks=s.locks, airborne=not actor.grounded,
    arc={curvature=s.curvature, heading=s.heading, maxYaw=24, maxOffset=.18}
})
```

- 约定角色站立时朝局部 +Z，世界 +Y 轴向上。曲率 `curvature` 为行进方向的有符号转角除以水平行程，单位为弧度每米。从 +Z 向 +X 转为正，半径两米时取 0.5。`heading` 是当前行进方向相对模型的偏角，单位为度，范围为 ±180°。两者默认 0。
- `maxYaw` 限制每只鞋相对原动作的偏航，范围 0 到 90°，默认 24°。`maxOffset` 限制弯道修正产生的水平踝位移，默认 0.18 米。支撑锁定另受 `maxShift` 限制。每只需要转动的脚额外占用一条 `rotate` 约束，排在坡面倾斜和伸腿之前。
- 在固定步长内扣除平台带动量，平滑输入的曲率。停下、急转或改用特定落点时逐渐退回零。腾空时求解器自动停用弧线。不要把原地转身的角度除以极小的行程。参见[运动模板的移动采样](../templates/locomotion/assets/scripts/drive.lua)和[足部姿势](../templates/locomotion/assets/scripts/pose.lua)。

高跟鞋或长靴转弯时要留意两种滑动。

- 启用 `minStance` 后，求解器会提前给内脚留出踝关节向内扫过的空间。令 R 为转弯半径、β 为朝向滞后角、x 为脚踝向弯心一侧的偏移、h 为前掌到踝的纵向距离。足底顺着切线时，脚踝最靠近中线的距离是 `R cos(β) − hypot(R − x, h)`。用这个距离反推落脚点，减少支撑中途被迫侧移的情况。朝向滞后至多按一条腿长的行程估计。原动作的交叉步、偏航上限或腿长不足都可能使这项预测不完全成立。
- 同时开启 `nearPlant` 并传回 `locks` 时，承重脚在弯道上还能用上一帧的鞋跟与前掌保持鞋底朝向。作用随 `plant`、曲率和鞋底高度变化。抬跟后允许以前掌为轴转动，修正角度受鞋宽和 `maxYaw` 限制。若把 `arc` 或 `nearPlant` 突然切到零，仍可能出现鞋跟跳动。调试时应分别跟踪前掌和鞋跟的世界位置。

关于足部支撑与轨迹可参阅 Johansen 的 [Automated Semi-Procedural Animation for Character Locomotion](https://runevision.com/thesis/rune_skovbo_johansen_thesis.pdf)、Kovar 等的 [Footskate Cleanup](https://research.cs.wisc.edu/graphics/Gallery/kovar.vol/Cleanup/) 和 Unreal 的[锁脚设置](https://dev.epicgames.com/documentation/unreal-engine/API/Plugins/AnimationWarpingRuntime/FFootPlacementPlantSettings)。

## 锁住支撑脚的落点

走跑混合、变速和转身时，脚掌可能贴着地面滑动。每只脚的 `plant` 默认为 0。在支撑期设为 1，脚掌会尝试保持首次接触时的世界 XZ 位置。接近离地时逐渐减至 0。该权重只影响水平方向，抬脚和根高度仍按地形计算。正常可达的锁定直接使用脚底探测结果。

使用[动作匹配](motion_matching3d.md)的 `support` 时，快速切换可能让已触地脚掌的支撑置信度提前衰减。可以在 `FootingTuning3D` 或 Lua 选项中开启 `nearPlant`。按姿势前掌相对角色参考地板的高度设定最低锁定权重。高度不超过 4 毫米时取 `nearPlant`。新落脚须进入 8 毫米以内才开始接手，已经接地的鞋允许滚动到 32 毫米，范围内平滑过渡。取该权重与脚本的 `plant` 中较大者。只有探测到有效地面时才生效，判断权重无需额外射线。该选项适合以米为单位且校准足底测点的角色。跳跃、攀爬或主动滑步时停用。

后撤时常先抬脚尖，鞋跟还压着地。开启 `nearPlant` 后，如果上一帧已锁住、鞋跟探测命中过地面且贴合后离地不足 32 毫米，锁定可从前掌逐渐转到鞋跟。鞋跟也按距参考地板 4 到 32 毫米的范围计算权重。前掌的权重优先，鞋跟只接手前掌已释放的部分，明确指定 `plant=1` 时仍以脚掌为准。脚后跟刚进入探测范围不会自动锁住，避免正向落地时提前拉膝。`clearance` 同时限制前掌和鞋跟的推断权重。鞋底测点失准、一步跨过窄棱或 `lockSpeed` 不足仍可能滑动。

向前蹬地时可同时开启 `nearPlant` 和 `toeRoll`。上一帧鞋尖贴近地面且本帧仍在承重时，前掌相对鞋尖抬高，水平支点逐渐从前掌移向鞋尖。转移量由前掌到鞋尖的倾角、鞋尖高度和 `toeRoll` 一起决定。这样转身时仍可抬跟，受力鞋尖也不会随前掌绕圈。原动作刻意以前掌为轴旋转时可关闭。鞋尖悬在台阶外、纠正后离地达到 32 毫米或进入摆动期，均不再记录该支点。

加速、换步和抬脚时，可设 `releaseTime=0.14`。锁点在承重时记录水平修正速度 `shiftVelocity`，离地时用临界阻尼逐渐消除修正，保留原始摆腿轨迹。`releaseTime` 为从静止开始、消除 90% 修正所用的秒数，取值 0 到 1。默认 0 只用 `lockSpeed` 限速。启用后仍遵守 `lockSpeed` 和 `maxShift` 限制，旋转平台也会带动修正速度。支撑期过短或速度很快时，检查较大余量是否拖到下一次落脚。

急转时，世界空间的旧落点可能跑到身体另一侧。双足角色可设 `minStance=0.10`。求解器把模型原点当作中线，沿模型 X 轴的水平投影判断髋关节在哪一侧。若原姿势足够宽，就限制锁定造成的向内偏移，让各侧脚踝至少留出一半设定值。原动作本来就要交叉时，保留动作本身的窄步，只禁止锁定进一步收窄。这个限制只调整水平方向的锁定修正，保留模型前后方向的锁定量。它不做脚之间的碰撞检测，坡面倾斜和腿长限制仍会改变最终位置。原点偏离双足中心、模型 X 轴朝前的角色建议关闭。

短腿或长靴角色转身后，旧落点可能超过腿长。求解器先让骨盆在本帧允许的范围内下沉。若脚掌仍将被拉高超过腿长的 1.5%，就在模型空间用髋、膝、踝求出可达范围，沿锁定偏移退回到最远可达位置，保留原有的台阶修正。回退受 `lockSpeed` 约束，`minStance` 仍可优先阻止脚踝内收。每只受影响的脚最多重测一次地面。如果整段都够不到、新落点下方没有支撑或回退没有改善，保留原解。腿长、下沉或速度受限时仍可能短暂离地。

```lua
-- 每个角色保存自己的 drop 和 locks。两只脚的定义沿用上例。
local left, right = boot("L"), boot("R")
left.plant, right.plant = leftWeight, rightWeight
local fit = c.footing3D(id, {left, right}, {
    drop = s.drop, locks = s.locks, lockSpeed = 1.2, maxShift = 0.11
})
s.drop, s.locks = fit.placed and fit.drop or nil, fit.locks
-- 和上例一样，先下沉视觉根，再应用 fit.constraints。
```

[第三人称运动模板](../templates/locomotion/assets/scripts/pose.lua) 使用[同步步态](animation3d.md)的公共相位。左脚从 0 开始支撑，右脚从 0.5 开始。用 `asset gait` 检查模型的实际接触时长并转换为公共周期的比例。模板角色走路约为 0.40，慢跑约为 0.13。脚掌一旦开始抬起就应松开。混合时检查姿势，直接平均两段的时长可能把摆动中的脚也锁住。

Lua 的 `locks` 以脚踝名为键，保存 `position`（修正后的前掌世界 XZ）和 `shift`（本步水平修正）。开启 `nearPlant` 时还可包含 `heel`（上一帧修正后的鞋跟世界 XZ），开启 `toeRoll` 时也可包含 `tip`（鞋尖世界 XZ）。请原样传回整个 `locks`，以便升降台和转台带动所有支点。没有锁定或待释放的脚时省略该字段。C++ 直接复用 `Footing3D` 实例，输入 `Foot3D::plant` 或 `FootPose3D::plant`，状态保存在 `Footing3D::locks`。默认情况下，锁定只在地面探测命中时保留。起跳时设 `airborne=true`，继续传入上一帧的 `locks`。求解器停止贴地和锁脚，在没有地面的空中也会按 `lockSpeed` 释放已有水平修正。它还能让低垂的鞋尖避开台阶。`locks` 消失后可暂停求解，接近落地时恢复。

平移或旋转平台可用 `support` 传递上一帧脚底位置与本步随动量。锁点跟随平台绕旧脚点转动后平移，水平修正向量只旋转。角色主动迈出的位移不应加到锁点上。C++ 在 `step` 或 `solve` 前调用 `fit.carry(previousFeet, actor.carried, actor.carriedYaw)` 即可。支撑面倾斜和竖向运动仍由落地探测处理。

```lua
local before = s.actor.feet
s.actor = c.character3D(s.actor, input, tuning)
-- 更新身体位置、朝向和当前的动画姿势，先移除上一帧的约束。
if s.actor.grounded or s.locks then
    local fit = c.footing3D(id, {left, right}, {
        drop=s.drop, locks=s.locks,
        velocity=s.actor.velocity, airborne=not s.actor.grounded,
        support={from=before, travel=s.actor.carried, yaw=s.actor.carriedYaw}
    })
    s.drop, s.locks = fit.placed and fit.drop or nil, fit.locks
    -- 按上例应用 fit.drop 和 fit.constraints。
else
    s.drop, s.locks = 0, nil
end
```

每个固定步调用一次，即使画面只显示部分步。水平修正受 `maxShift` 限制，超出范围时落点会跟着脚移动。快速转身时允许少量滑动，避免腿被拉到旧的落点。如果镜头靠近脚部，应同时检查台阶边缘和下坡时脚底的垂直间隙。

## 让鞋底随坡面倾斜

每只脚的 `align` 为 0 到 1，默认 0。开启后，求解器利用原有六个足底采样点估计连续坡面的倾斜方向，绕脚掌调整脚踝俯仰和横滚，保留原动画的脚趾动作。六个点同时命中且近似共面时才会启用。探测点跨过台阶棱边、坡度超限或横向宽度为零时，沿用原来的高度修正。可独立控制 `plant` 和 `align`。

在脚落地前几帧开始渐入 `align`，支撑期保持 1，离地时渐出。若在碰地瞬间才设为 1，脚踝可能突然旋转。原地站立时双脚均可设为 1。坡度较大或平台很窄时，检查接触点是否落在同一平面内。模板的 `pose.lua` 以完整周期的 8% 到 16% 作为渐入渐出时间。

下台阶时，鞋跟可能仍压在上一级，前掌已经越过棱边。明确给出 `plant` 后，如果六个探测点都落在两个平坦踏面，求解器会沿鞋底两侧各二分探测最多五次，按脚跟到前掌之间实际承重的位置修正高度，避免脚尖悬空时鞋跟也被抬起。没有明确支撑、探测缺失或踏面不规则时沿用保守修正。整只脚都已越过棱边时，能否踩到下一级仍取决于腿长、`maxDrop` 和 `dropSpeed`。

C++ 使用 `Foot3D::sample` 时会自动取得脚踝局部空间中的世界上方向。直接构造 `FootPose3D` 且启用贴合时，设置 `upInAnkle = glm::inverse(glm::mat3(ankleWorld)) * Vec3(0,1,0)`。请保持返回约束的顺序。求解器为每只脚预留一条位置约束，另为每只参与旋转的脚预留一条方向约束，总计最多 16 条。若还有其他姿势约束，须为它们留出空间。

## 短腿长靴越过台阶

前脚掌已经越过台阶、脚跟还低于台阶时，直接抬起整只鞋可能让脚踝穿过髋部，膝盖突然反折。求解器用两段骨骼的实际长度估算抬升余量。先在约 150° 弯膝处削减预判抬升，只在接近地面时再动用到约 162° 的余量。0° 表示伸直。模型原有的深屈膝可以保留，实际支撑面仍优先于这两个参考角度。

摆动脚设置了正 `clearance`，并且没有承重、锁定或贴坡旋转时，解算器可在 `reach` 前插入一条 `rotate`，把鞋尖向上转最多 25°。它会重测旋转后鞋底两侧共 18 个点，缺少支撑数据或净空不足时放弃旋转。`footing3D` 的 16 个约束槽优先留给贴坡和腿部伸展，额外旋转只使用剩余槽位。调用方依返回顺序应用整组约束。

用 [inspect --pose](pose_trace.md) 观察膝、踝和鞋尖，再在侧面检查台阶边缘。探点之间的突出物、远高于腿长的落差、刚性护甲等仍可能造成穿插。求解器不会推开碰撞体，也不会更改控制器可攀爬的 `stepHeight`。

## 已知步幅时提前抬脚

仅有测量点时，求解器按当前脚底高度修正。下坡奔跑时，摆动腿后方的地面比角色脚下高，脚趾容易擦过地面。求解器会根据原动作抬脚高度和局部高差，在 `maxLift` 允许的范围内保留最多 5.6 厘米间隙。回到支撑期或接近平地时逐渐取消这段间隙。

变速行走、跑跳时，给 `FootingTuning3D` 或 Lua 选项传入 `velocity`。它取相对支撑物的实际世界速度 XZ 分量，估算未来 70 毫秒的移动并加上半个鞋长，最远探测 54 厘米。判断台阶时比较棱边两侧的地面高度。倒退上坡时若整段探测都高于前掌，会补测鞋跟处的起点，区分连续斜坡和极近的台阶。遇到离散高差时，摆动腿提前上抬。下楼时会沿脚跟两侧寻找仍受支撑的棱边，减少鞋尖突然下坠。探测会增加射线查询，远处角色可省略该参数。高速变向、过窄台阶或鞋底尺寸未校准都可能让预测失准。可用[关节追踪](pose_trace.md)复查 `peakChange` 和 `markerNear`。

下阶时，若鞋跟中心与其余五个探点均已离开旧台阶，只有鞋跟一角仍挂在边沿，求解器会尝试顺着速度方向前移 2 毫米。要求 `clearance` 为正，`plant` 已降到 0.5 以下，且重测后六个探点同在下一级。这次微调受 `lockSpeed` 和 `maxShift` 限制，探点缺失时保留原有支撑。

已有确定的落脚计划时，可给每只脚指定 `stride`，这条腿会优先使用它。例如 `{from={2,4.6}, to={2,3.1}, swing=.4}` 表示同一只脚前后两次落地时鞋底中心的世界 X、Z 坐标，以及它正处于离地摆动的 40%。站立支撑期间保持 `swing=0`，抬脚后从 0 递增至 1。下一次着地时把旧 `to` 作为新 `from`。两脚通常相差半周期。

让预测位置跟随动画的步幅和相位。保持匀速时，`from = 当前根的 XZ + 脚的横向偏移 + 前向 × (落地时脚心前伸量 - 周期相位 × 同脚步幅)`。再沿前向加一个同脚步幅得到 `to`。急转、滑步和混合步幅不确定时可以省略预测。求解器沿步幅方向查找相邻台面，尽量把鞋底放进同一阶，在摆腿期间平滑过渡横向修正，并探测鞋尖前和脚后跟外的障碍。无需给台阶单独编号。

高跟鞋从鞋跟过渡到前掌时，鞋尖可能比中立姿态更靠近棱边。给步幅加上 `margin`（非负世界距离，默认 0），例如 `stride={from={2,4.6},to={2,3.7},swing=.45,margin=.06}`，可在台阶边缘多留 6 厘米。求解器按鞋长和余量探测前后台面，水平位移仍受 `maxShift` 约束。预留距离过大时鞋会同时探到两条棱边，无法判断应靠近哪一侧，此时保留原落点。实际踏面应能容纳鞋长和余量。

`swing` 控制前后探测到的高度何时生效。脚尖尚未离地时逐渐引入前方的高差，接近落地时排除计划落点以外的高差。请持续回传完整的 `locks`。其中 `swing=true` 的记录只保存摆动中的修正，避免变速、换向导致预测落点换阶时突然横移。修正速度受 `lockSpeed` 限制，首次承重仍以当帧前掌为准。判断触地请用 `footContact3D` 的实际间隙或支撑权重。

## 台阶上急停和转身

如果控制器沿不可见斜坡移动，鞋底单独探测真实踏面，可在斜坡上提供 `treadAxis={floorNormal[1],floorNormal[3]}`。这条世界 XZ 轴横跨相邻踏面，正负均可。只在确认走到这类楼梯时传入，斜坡本身应从足底射线的掩码中排除。平地省略参数，默认关闭。

有 `stride` 时继续按前后落脚点规划。制动、转身或站立时可以省略步幅。求解器把当前鞋底的宽度和长度投影到这条轴上，二分寻找两级踏面之间的边界。它优先选择位置改动小、能放下整只鞋且膝腿够得着的那一级。进入和离开锁定仍受水平修正范围与速率限制。鞋跟离开高一级的支撑后，`locks` 中的 `lift` 记录帮助脚踝逐渐回落。不要在离地和转身瞬间自行清空记录。

接近着陆时也可以从预计落点取得横跨踏面的轴，和 `airborne=true` 一起传入。离鞋底很远的台阶不影响空中姿势。接近棱边的鞋可提前水平避让，保留真实的避障抬升量，双脚仍然不锁定、不下拉。垂直探测的 `below` 需要覆盖离参考原点最近的鞋尖。

这项功能适合边沿近似直线的平整阶梯。过窄踏面、边缘缺口、螺旋梯和快速横切仍可能出现短暂悬空、滑动或突升。相邻两级都放不下整只鞋时保留原支撑。楼梯、起停和急转应分别从侧面复查。测试时同时看单帧脚底间隙、脚跟承重时的前掌间隙、水平滑移和连续帧的关节位移变化。

## C++ 与自定义地面

```cpp
#include <ifscape/footing3d.hpp>
using namespace ifscape;

// 每个角色持有自己的 fit。调用前恢复视觉根并撤掉上次落足约束。
void fitFeet(Context& c, Entity& visual, Footing3D& fit, std::span<const Foot3D> legs) {
    fit.step(c,visual.id,legs);
    visual.position.y-=fit.drop; // 无父节点
    auto& rules=visual.mesh->constraints;
    rules.insert(rules.end(),fit.constraints.begin(),fit.constraints.end());
}
```

`Foot3D::sample(c,id)` 可单独读取当前的世界空间 `FootPose3D`。其中 `joint` 是脚踝位置，`side` 是从鞋底中心向一侧伸出的半宽向量。已知世界姿势时，可直接调用 `fit.solve(model, poses, ground, tuning)`。传入未下沉的模型到世界矩阵和脚姿数组。回调 `ground(Vec2 xz) -> std::optional<float>` 返回该处可行走表面的世界 Y，无地面时返回 `std::nullopt`。多层建筑、移动平台与坡度筛选由回调决定。返回的约束目标已转回模型空间，应用方法与 `step` 相同。

| 设置 | 默认值 | 作用 |
| --- | --- | --- |
| `floorOffset` | 0 | 根到参考地面的世界 Y 偏移。以身体中心为原点时通常为负 |
| `above` / `below` | .34 / .42 | 当前鞋底探测从参考高度向上、下覆盖的距离。步幅预测会扩展前后方的探测范围 |
| `mask` / `slope` | 65535 / 48 | 内置射线忽略自身和传感器，按碰撞掩码和最大可行走坡角筛选。单位为度 |
| `maxShift` | .22 | 步幅预测与支撑脚锁定的最大水平修正，置零关闭位移 |
| `lockSpeed` | 1.2 | 支撑脚和摆动步幅修正每秒允许变化的世界距离，置零关闭跨帧锁定 |
| `nearPlant` | 0 | 前掌靠近参考地板时的最低锁定权重，鞋跟承重时延续已有锁定，范围 0 到 1 |
| `toeRoll` | 0 | 配合 `nearPlant` 在前掌抬起时把水平支点移向鞋尖，范围 0 到 1 |
| `minStance` | 0 | 限制落脚锁定向内收紧的目标踝间横距，单位为世界距离，0 关闭 |
| `treadAxis` | `[0,0]` | 无步幅预测时跨台阶边沿的世界 XZ 轴。需要真实踏面几何 |
| `velocity` | `[0,0,0]` | 相对当前支撑物的世界速度，按秒计。未指定 `stride` 的脚按水平速度预估临近棱边 |
| `airborne` | `false` | 停止锁脚、贴坡和下拉，保留向上避障，并逐步释放已锁定的水平修正 |
| `maxLift` | .28 | 脚踝相对视觉根可额外抬起的最大距离 |
| `maxDrop` / `dropSpeed` | .12 / 1.5 | 视觉根最大下沉量和每秒调节速度。失去全部支撑时释放，遇到另一腿的抬升上限时立即收紧 |
| `softness` | .001 | 模型空间中腿接近伸直时的缓冲距离 |

除骨骼局部测量和 `softness` 外，距离均为世界单位。默认值按人形、米制场景设置。每个固定步调用一次。腿长受限时可能悬空，高差过大时可能穿地。离散采样无法覆盖所有细缝、薄障碍和急转时的侧向碰撞，也不处理长衣和道具的布料碰撞。远处角色可以减少接地求解，但逻辑挂点若参与命中判断，需保证各运行方式使用一致的求解时机。

源码仓库中运行 `python -B -m tests stairs3d`，用模板角色走、跑、冲刺上下 12、22、27 厘米台阶，并在正负 15 度、正负 25 度坡面连续跑动。`stairs.json` 汇总逐条路线的膝盖与脚尖位移变化、脚底间隙和标记。报告中 `near` 表示标记出现时脚离地不超过 35 毫米。急降时有些标记在鞋底够到下一级之前就出现了，不能把标记直接当作负重或伤害判定。
