# 骨链随动与服饰碰撞

给有骨骼的 glTF 角色添加发丝、耳饰、飘带或裙摆的惯性。每步先采样当前动画、叠层及 IK，得到骨链的目标形状。解算器在目标周围施加惯性、世界风速和重力，约束段长、偏转角及与身体的间距，再把旋转写回渲染和挂点共用的姿态。美术可以在跑步动作中先抬高前裙，再叠加风和停步后的余摆。

没有骨骼的布旗、窗帘和布片可用 [动态布料](cloth3d.md)。同一网格只能选一种方式。`spring3D` 要求独立 glTF 实体、正的均匀世界缩放，不能带剪切、镜像或 `instances`。

## 一条辫子和一件耳饰

将下面的配置保存到 `assets/braid.json`。骨骼要换成实际模型中的名字，也可以用 [节点编号](model_nodes.md)。`Braid`、`Lower`、`End` 按祖先到后代的顺序排列。中间可以跨过未独立驱动的辅助节点。`Charm` 没有子骨，手工提供末端相对它的局部位置。

```json
{
  "schema": "ifscape.spring/1",
  "substeps": 2,
  "iterations": 3,
  "teleport": 1.8,
  "colliders": {
    "shoulder": {"nodeA": "Neck", "nodeB": "Clavicle", "radius": 0.065}
  },
  "groups": [
    {
      "name": "Hair",
      "chains": [["Braid", "Lower", "End"]],
      "frequency": 3.2,
      "damping": 0.6,
      "inertia": 0.4,
      "velocityHalfLife": 0.025,
      "drag": 2,
      "flutter": 0.35,
      "taper": 1.1,
      "bend": 0.08,
      "limit": 18,
      "rootRadius": 0.012,
      "radius": 0.007,
      "collide": ["shoulder"]
    },
    {
      "name": "Pendant",
      "chains": [{"nodes": ["Charm"], "tip": [0, -0.045, 0]}],
      "frequency": 4.5,
      "damping": 0.4,
      "limit": 24
    }
  ]
}
```

每个固定步先放置实体、更新动作和 [落脚](footing3d.md) 约束，再调用一次。需要依赖发梢位置的挂件或特效应在其后取值。

```lua
local stats = c.spring3D("actor", "assets/braid.json", {
    wind = {0.6, 0, 0.2},
    seconds = 1/60,
    reset = false
})
local endPoint = c.socket("actor", "End").position
```

`seconds` 默认 1/60，范围 0 到 0.1 秒，0 表示保持已有结果，冻结时也按 0 处理。`wind` 是世界坐标下的空气速度，默认无风，单位米每秒，模长上限 1000。与场景共用风时由游戏脚本提供同一个向量。暂停时若同时设 `reset=true`，会从当前动画重新初始化。

`stats.joints` 是驱动段数。`stats.maxOffset` 是末端相对动画目标的最大世界偏移，单位米。`stats.rmsSpeed` 是所有末端偏移变化速度的均方根，单位米每秒，每段按 20 米每秒封顶。它能反映角色停下后衣料还有多大动静，适合给衣料声做动态增益。首次调用、更换配置、超过传送距离或显式复位时，`stats.reset` 为真，`rmsSpeed` 为零。初始化时的碰撞修正只更新位置，避免出场或传送时把重叠量转成突然的弹跳。

`stats.contacts` 和 `stats.separations` 分别表示最后一次投影迭代中发生的球或胶囊接触数，以及触发的层间分离数。两者用于定位过紧的约束。同一段可以同时触发多次，不能据此推断实际网格交叉数。

`c.spring3D("actor", false)` 清除该角色的结果，立即恢复纯动画。只停止调用会保留最后的修正。读挂点、生成阴影和切换镜头都不会推进模拟。C++ 可复用 [Spring3D](../engine/include/ifscape/spring3d.hpp) 的只读配置，调用 `step`、`inspect` 和 `reset`。每个实体保存各自的运动状态。

## 配置与调校

- `groups` 有 1 到 64 组，可给每组一个便于诊断的 `name`。全配置最多 2048 个驱动段，同一骨骼只能被驱动一次。Lua 按路径和模型缓存配置，驱动段与其他动画配置的键共享 8192 的总预算，合计最多 256 个配置。
- `chains` 的数组写法将最后一个节点当作末端参照，其余每个节点驱动一段。对象写法的 `nodes` 末尾提供 `tip` 时，最后一个节点也驱动一段。段长需大于零。驱动段之间允许跳过辅助节点，这些节点仍随最近驱动祖先运动。不能跳过本配置中独立驱动的骨骼。导入密集骨链时先检查网格权重，保留影响轮廓和重要折点的节点。
- `colliders` 最多 64 个。必填 `nodeA` 和正的 `radius`，半径上限 100。可用 `a` 指定骨骼局部偏移。仅写 A 表示球，增加 `b` 或 `nodeB` 表示胶囊，`b` 相对 B 节点，省略 B 节点时沿用 A。两端可绑定不同的骨骼。局部距离和半径随角色等比缩放。
- 单个碰撞体可加 `contactHalfLife`，范围 0 至 0.5 秒。默认 0 时每次投影尽量排除重叠。指尖轻扫发丝时可以从 0.015 秒试起，表示用该时长消除约一半重叠，减轻发丝突然弹开的现象。每次迭代分摊校正量，实际位移还受惯性、骨长和角度限制。需要紧密避让的身体部位宜保留默认值。
- `substeps` 与 `iterations` 均为 1 至 8 的整数，默认 2 个子步、每个子步 3 次投影。高速动作先提高子步数，碰撞与缝合同时工作时再增加迭代。`teleport` 默认 1.8，范围 0.001 到 1000000，单步实体原点位移超过该世界距离时重置历史。突然切换姿态或缩放建议显式复位。

| 分组字段 | 默认值 | 可用范围与作用 |
|---|---|---|
| `frequency` | 3 | 0.1 至 60 Hz。越高越快回到动画 |
| `damping` | 0.72 | 0 至 4 的阻尼比。降低可延长余摆 |
| `inertia` | 0.5 | 0 至 1。控制加减速时的滞后 |
| `velocityHalfLife` | 0 | 0 至 0.5 秒。对激励惯性和相对气流的目标速度做指数平滑。0 关闭。控制器在一帧内突变的起跳或落地可试 0.02 至 0.04 秒，碰撞体始终跟随当前动画 |
| `drag` | 1.5 | 0 至 50。空气对末端相对速度的影响 |
| `windScale` | 1 | 0 至 10。只缩放传入的风速 |
| `flutter` | 0 | 0 至 3。以水平相对气流为尺度，给相邻布片施加连续的侧向和升沉扰动。无相对水平风时不产生扰动。需要正的 `drag` |
| `gravity` | 0.15 | −4 至 4，乘以世界向下的 9.81 米每二次方秒 |
| `taper` | 0 | 0 至 3。沿链第 i 段的外力与惯性乘以 `(i/段数)^taper`，i 从 1 开始 |
| `limit` | 30 | 0 至 175 度，每段相对该步动画方向的最大偏角 |
| `radius` | 0 | 0 至 100。末端球半径，会与对方半径相加 |
| `rootRadius` | `radius` | 0 至 100。第一段的末端球半径，其余各段线性过渡到 `radius`。单段链直接使用 `radius` |
| `collide` | 空 | 只列出本组需要避让的碰撞体名，不能重复 |
| `bend` | 0 | 0 至 1。每子步沿同组相连的两段抑制额外折角，同时保留动画曲率。可从 0.05 到 0.2 试起 |
| `stitch` | 0 | 0 至 1。按配置顺序约束相邻链的同层末端间距 |
| `closed` | false | 是否在最后一条链和第一条链之间也缝合 |

披肩可设 `stitch=0.5`，裙环可同时打开 `closed`。缝合至少两条链，闭环至少三条，要求驱动段数一致。目标宽度取自本步动画，能跟随预制动作张开或收束。长链根部容易折时先把 `taper` 调到 1 左右。

## 双层衣料

给内衬和外纱分别建链，同一层用 `stitch` 缝合，跨层用顶层数组 `separations` 指定接近的驱动段。下面是两层各有一条骨链的最小配置。

```json
{
  "schema": "ifscape.spring/1",
  "groups": [
    {"chains": [["Lining", "LiningEnd"]], "frequency": 3.2},
    {"chains": [["Veil", "VeilEnd"]], "frequency": 2, "flutter": 0.5}
  ],
  "separations": [{"a": "Lining", "b": "Veil", "fraction": 0.8}]
}
```

`a`、`b` 指定两个不同的**驱动骨**。上例测量的是 `LiningEnd` 与 `VeilEnd` 的距离。沿动画中两端点的连线投影，间隔小于动画间距的 `fraction` 倍时，两端分摊校正。该方向会随动画变化，已翻转的衣片也会被推回原侧。比例范围 0 至 1，默认 0.5。设为 0 仅阻止翻转。相同的一对不能重复声明，交换顺序和改用编号也算重复。整份配置的配对数上限为驱动段数的 4 倍。

制作时先从绑定姿态找另一层距离近、法线方向接近的端点，检查走跑和弯腿动作中这两点是否一直在对应位置。错层、相距太远或过密的配对会妨碍侧向滑动。动画中的间距若已为零，这一对无法给出分离方向，需要先修正基础动作。

## 检查动作中的接触

先关风，观察站立、急停、反向和跳跃。让主动画给衣摆留下足够行程，再检查 [姿态轨迹](pose_trace.md) 中的末端位置和 `maxOffset`。挂件向上拉扯时，应先检查末端轴和碰撞体，再增加刚度。用相同回放对照修改前后的恢复时间和最坏姿态。

碰撞使用动画姿态上的球或胶囊，只对骨段末端采样，没有网格自碰撞或场景刚体接触。夹在多个碰撞体之间、穿过狭缝或角度限制过紧时，仍可能局部穿插。长度与偏转角优先。高风险的姿态可以用专门动作、纠正骨骼和更合适的绑定来改善。

设计参考 [VRM SpringBone 的节点链与碰撞体](https://github.com/vrm-c/vrm-specification/blob/master/specification/VRMC_springBone-1.0/README.md)、[Fast Simulation of Inextensible Hair and Fur 的逐段长度投影](https://matthias-research.github.io/pages/publications/FTLHairFur.pdf) 和 [Small Steps in Physics Simulation 的子步比较](https://matthias-research.github.io/pages/publications/smallsteps.pdf)。若境独立实现了面向动画目标的隐式阻尼、曲率校正、横向缝合和定向层间分离。需要按模型和子步数调校参数。
