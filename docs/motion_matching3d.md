# 从成熟动作库建立动作匹配索引

动作匹配按希望走出的轨迹和当前姿势查找下一段动画。素材中需要有相应的动作。只收录前进循环的库不能自然地演出后退或左右换向。先检查动作覆盖，再调权重。

## 在第三人称运动工程中试烘焙

在工程根目录用工作包命令行运行。源码开发时，将 `ifscape` 换成指向引擎入口的 `python -B D:\dev\ifscape\ifscape.py`。

```powershell
ifscape asset motion-index assets/models/actor.glb --profile art/motion-index.json --out assets/locomotion.match.json --json
```

[示例配方](../templates/locomotion/art/motion-index.json) 使用工程自带的 [Quaternius CC0](../templates/locomotion/art/SOURCE.md) 原地动作。只生成新的 JSON 文件，不改游戏脚本或原始 GLB。省略 `--out` 可先看报告。每个索引对应一个独立 GLB，模型重新导出后需重新烘焙。跨骨架复用先做[重定向](retarget.md)。

- `left` 和 `right` 选左右前掌或脚趾节点，`hips` 选骨盆。三者都要能唯一定位到驱动当前模型的节点。
- `clips` 中 `clip` 为片段名。循环可自由越过接缝。非循环如 `{"clip":"Sprint_Exit","next":"Idle_Loop"}` 需指定库内一个循环作为后继，未来轨迹会穿过接缝继续预测。
- 有根位移的片段先用 [asset root-motion](animation3d.md) 分离平面运动，转身时加 `--yaw`。烘焙读取分离后的轨迹，包括跨周期旋转。已有原地循环可给 `velocity: [x,z]`，表示角色局部坐标系中每秒平移的世界距离，静止写 `[0,0]`。给直行片段设置此项会替换整个平移曲线，保留启停曲线和转弯时请省略。
- 每秒采样数 `sampleRate` 默认为 30，可取 10 到 120 的整数。每个库最多 256 段动作、65536 行采样。`horizons` 默认 `[0.2,0.4,0.6]`，规定三个按秒递增的预测时刻。
- 生成报告中的 `poseSeam` 是首尾采样的三处关节中最大的位置偏差。循环超过 0.10 米时拒绝烘焙。`travel` 为周期终点的 X、Z、偏航角，角度以度表示。`support` 是两脚估计支撑置信度超过 0.5 的采样比例。
- `weakContact` 表示移动循环的一只脚几乎没有测到支撑。`travelMismatch` 表示低位脚掌的反向速度与轨迹速度相差较大。先检查脚掌节点和单位，再用 [asset gait](animation3d.md) 测匀速步态。特殊滑步或冰面动作可以有意保留差异。

索引中每行包括三处关节的局部位置和速度，当前平移与转向速度，三个未来位置与朝向，以及左右脚的估计支撑置信度。各通道按整组向量的离散程度归一化，避免把几乎静止的单个坐标放大。算法设计参考 [Epic 的姿势搜索通道](https://dev.epicgames.com/documentation/en-us/unreal-engine/motion-matching-in-unreal-engine) 和 [Holden 等人的动作匹配特征设计](https://www.theorangeduck.com/media/uploads/other_stuff/Learned_Motion_Matching.pdf)。

## 接入角色

每个角色每步只选择一个基础动作驱动。模板保留动画图，用来编排跳跃、落地、武器命中等确定性事件。要比较连续地面运动，可在副本里用下面的调用替换地面上的图更新。两个接口会接管彼此的基础姿势，切换接口时重新初始化，不会自动跨接口淡入。上身动作层、形态键和足部约束可单独保留。

```lua
-- 所有速度和目标都换算到角色当前局部 XZ 基，+Z 朝前。
local frame = c.motionMatch3D("actor", "assets/locomotion.match.json", {
    velocity = {vx, vz},
    turnRate = yawStep / dt,
    goal = {
        velocity = {wishX, wishZ}, yaw = yawRemaining,
        acceleration = braking and 44 or 32, turnSpeed = 240
    }
}, {seconds=dt, output="motion"})
```

用控制器在碰撞处理后实际走过的距离除以秒数得到 `velocity`，先扣除平台携带的位移。角度用度，正偏航从 +Z 转向 +X。朝向目标通常用最短的剩余转角。若被墙挡住，目标速度也应按可通行方向修正。选一种预测方式。

- `goal` 适合由控制器负责位移和朝向的角色。目标速度仍以当前角色朝向为基准。按 `acceleration` 和 `turnSpeed` 的上限逐步接近目标，默认 30 单位/秒² 和 240 度/秒。引擎在发起查询时预测，按每段预计朝向累积局部位移，避免把控制器接管的旋转重复算进横移。
- `trajectory={{x1,z1,yaw1},{x2,z2,yaw2},{x3,z3,yaw3}}` 直接提供三个预测时刻的累计目标，适合已有导航路径或避障预测的角色。预测时刻与烘焙的 `horizons` 一致。与 `goal` 互斥。
- 都省略时按当前平移速度和转速做匀速外推。

默认沿当前片段插值读取姿势。受到 IK 或其他动画驱动的明显干预后，可传 `pose={left,right,hips}`，每项形如 `{position={x,y,z},velocity={dx,dy,dz}}`，顺序与索引相同。用去除整体平移、偏航后的模型空间位置和速度，避免把世界移动重复加入姿势代价。显式姿势允许同一循环内重新找相位，普通连续播放只向前走。

```cpp
#include <ifscape/motion_matching3d.hpp>
// 初始化时读取一次。相同模型的多个角色共享 matcher。
ifscape::MotionMatching3D matcher(c, mesh.model, c.readJson("assets/locomotion.match.json"));
ifscape::MotionQuery3D query;
query.velocity = {0.f, 3.2f};
query.goal = ifscape::MotionGoal3D{{0.f, 5.86f}, 0.f, 32.f, 240.f};
auto frame = matcher.step(c, mesh, query, 1. / 60);
```

C++ 的 `matcher.horizons()` 和 `matcher.size()` 分别给出三个预测时刻、含末尾插值行的采样总数。每步 `seconds` 在 0 到 0.25 秒，默认 1/60 秒。零步长和冻结不会重复消费根位移。每个角色的播放历史保存在 Mesh，世界快照分叉时独立更新。

## 查看为什么选中这段动作

Lua 第四个参数可直接写秒数，或传 `{seconds=dt,output="full"}`。输出模式只影响返回的数据量。

- `"motion"` 返回 `clip`、`time`、`phase`、`changed`、`searched`、`fadeWeight`、`support={left,right}`、`rootDelta={x,0,z}` 和 `yawDelta`。支撑值是混合后的置信度，可驱动[脚底锁定](footing3d.md)。位移和转角仅为建议，控制器已移动角色时不要叠加一次。过渡时只有新动作贡献位移，跨非循环末端的剩余时间继续交给后继。
- `"full"` 为默认，另含 `from`、`duration`、`elapsed`、`rate` 和 `decision`。其中 `reason` 为 `initial`、`continue`、`match` 或 `next`。检查 `selected`、`continuing` 的姿势、当前速度、未来位移和朝向代价，比较 `desired` 和 `matched` 三个点，可判断缺片段、预测不准或转速不符。`matched` 记录原始采样，实际播放还会按速度调整速率。未发起搜索的步骤保留上次的 `decision`，看 `searched` 区分。
- `"pose"` 只更新姿势。用 `c.motionMatch3D("actor")`、`MotionMatching3D::inspect(mesh)` 或开发观察器的 `matching` 读取最近一帧。绘制中只可读取。用 `c.motionMatch3D("actor",false)` 或 `MotionMatching3D::reset(mesh)` 释放历史。

每次查询沿特征库寻找最低的加权平方差。按 16 个候选构建轨迹包围盒，只有整组不可能更优才跳过。相同代价按配方顺序、帧顺序保留较早候选。`decision.row` 为全库从零计的采样行，继续播放时取当前插值区间起点。`evaluated` 和 `pruned` 分别统计实际精算与跳过的候选，含策略排除，不计各片段的末尾插值行。

| 配方选项 | 默认 | 作用 |
|---|---:|---|
| `weights.pose`、`poseVelocity` | 0.55、0.20 | 脚掌和骨盆的位置与速度连续性 |
| `weights.velocity`、`turn` | 1.5、0.25 | 当前移动和转向速度 |
| `weights.path`、`facing` | 3、0.5 | 三个预测时刻的位移和朝向 |
| `settings.interval` | 0.083333 | 查询间隔秒数，0 表示每步查询 |
| `settings.bias` | 0.18 | 继续播放的代价优惠，减少频繁重选 |
| `settings.fade` | 0.12 | 平滑过渡秒数，允许打断并捕获当时的混合姿势 |
| `settings.minRate`、`maxRate` | 0.6、1.5 | 运动循环与转身的播放速率范围 |

速度越高，朝向和转速的权重越低，减少跑动时误选原地转身。移动循环受阻且目标停止时播放速率降至零，后续查询会解除姿势与继续播放的偏好以免卡住。若项目只提供前进循环，仍应在库中保留待机片段。Lua 每个脚本会话最多缓存 131072 个动作匹配采样，与普通播放器和图合计最多 256 套配置。

## 从原始动作库重复实验

自带角色保留了单侧转身和三段前进循环。要用完整八向跑步和左右转身，按[素材记录](../templates/locomotion/art/SOURCE.md)取得对应的 CC0 原件。在新建的第三人称运动工程中按下列命令处理该原件。`ual1` 文件名应为尚未占用的新路径。

```powershell
$recipe = Get-Content -LiteralPath art/ual1.motion-index.json -Raw | ConvertFrom-Json
$clips = @($recipe.clips | ForEach-Object { "--clip"; $_.clip })
ifscape asset root-motion UAL1_RM.glb --root root --origin bind --yaw @clips --out assets/models/ual1.glb
ifscape asset motion-index assets/models/ual1.glb --profile art/ual1.motion-index.json --out assets/ual1.match.json --json
```

配方保留 13 段动作共 492 个采样，包括左右转身、八向慢跑、走路、冲刺、待机。使用这个索引时模型也必须切到 `assets/models/ual1.glb`。原始根位移有些片段与脚底速度不符，因此配方给出了实测匀速段的 `velocity`。左右横移两脚的反向速度并不对称，报告保留了 `travelMismatch`，选择 2.25 米/秒只是折中。冲刺起步和俯身急停的身体动作很有辨识度，速度轨迹却可能与从慢跑切到横移相似。把它们留给有明确触发条件的状态，可以避免横移时误选蹲伏。

在引擎源码目录运行以下命令，`$work` 和 `$reports` 分别指向实验专用的构建目录与报告目录。默认从自带样本导出 5 个片段，无需联网。加 `--source D:\path\UAL1_RM.glb` 复现 13 个片段的对照。加 `--benchmark` 测同帧更新 128 名角色的原生 Lua CPU 时间。

```powershell
python -B tests/regression/motion_matching.py --work $work --reports $reports --jobs 2
```

[对照脚本](../tests/fixtures/motion/matching.lua) 在左右两名角色上使用同样的碰撞后速度与朝向，不反馈根位移建议或 IK。左边用模板动画图，以实际行程驱动相位。右边按目标速度和剩余转角匹配。观察 `render` 内的姿势截图和 `comparison.json` 内的每项结果。每条路线以 60 Hz 运行 480 步。前掌连续两帧低于 26 毫米视作可能支撑，脚滑按两帧间水平距离统计，静止样本也计入。该估计受接触时长影响，报告同时保留样本量、峰值、根位移和小腿角度变化。下表为 Windows 下 13 段配方的一次实测，斜杠左侧为动画图，右侧为匹配。

| 路线 | 支撑样本 | 平均脚滑 mm | 峰值 mm | 根平移速度误差 m/s |
|---|---:|---:|---:|---:|
| 步行 | 455 / 455 | 1.56 / 1.47 | 37.5 / 13.8 | 0.007 / 0.000 |
| 慢跑 | 122 / 120 | 4.05 / 2.39 | 40.5 / 5.6 | 0.502 / 0.021 |
| 反复起跑与减速 | 401 / 378 | 7.63 / 6.44 | 276.8 / 70.3 | 0.346 / 0.124 |
| 突然受阻 | 381 / 384 | 11.45 / 7.75 | 354.6 / 204.1 | 0.314 / 0.035 |
| 原地转身 | 958 / 840 | 7.33 / 5.98 | 11.0 / 31.1 | 0 / 0 |
| 连续直角转向 | 145 / 122 | 14.92 / 11.55 | 50.6 / 59.1 | 0.864 / 0.480 |
| 保持朝向切换移动方向 | 184 / 223 | 61.82 / 23.38 | 171.4 / 150.9 | 3.868 / 0.243 |

原地转身的根角速度误差从 78.75 降到 34.44 度/秒。连续转向时库里没有对应的弧线跑，仍由控制器转向，两者误差都是 78.75 度/秒。转向的脚滑峰值有所上升，突然受阻时仍可能滑过约 20 厘米。该对照只证明这套配方与路线上的取舍。脚步声、跳跃和武器事件仍适合使用动画图，第三人称运动模板继续采用它。

`comparison.json` 中的 `changes` 列出每次切换的时间步、动作、起始行、当前相位和代价，时间步从该路线的 0 开始。

`--benchmark` 另写 `timing.json`。该测试同时更新 128 个角色，预热 60 帧、测量 480 帧，全部角色同帧搜索以暴露峰值。使用 `output="pose"`，不绘制，也不回传整份诊断。下列范围来自本机两次 Windows 运行，包含游戏循环、Lua 参数转换和控制输入，未测阴影或 GPU 蒙皮。

| 每帧更新耗时 | 动画图中位数 | 匹配中位数 | 动画图 95 分位 | 匹配 95 分位 |
|---|---:|---:|---:|---:|
| Lua 动作更新 | 0.28–0.39 ms | 0.51–0.66 ms | 0.50–1.12 ms | 0.79–1.40 ms |
| 再读取每人一个脚掌挂点，触发 CPU 骨骼求值 | 0.86–0.98 ms | 1.14–1.24 ms | 1.19–1.63 ms | 2.06–2.29 ms |

系统负载会影响计时。项目应按实际片段量、目标硬件和同屏人数复测，避免直接用这些数字估算帧率。
