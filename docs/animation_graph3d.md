# 角色动画状态图

动作图负责选动作、接续姿势和报告事件。游戏负责输入、碰撞、移动、声音与伤害。可以让角色移动时持续使用[同步步态](animation3d.md)，起跳时混入空中动作，落地后从起跳前的脚步继续走。上身出拳、瞄准、脸部表情和脚底贴地可以独立叠加。

## 从现有角色开始

打开[第三人称运动模板](../templates/locomotion/README.md)，按 Tab 查看起跳和落地时的过渡权重。可直接改[角色动作图](../templates/locomotion/assets/actor.graph.json)，在[姿势脚本](../templates/locomotion/assets/scripts/pose.lua)查看输入和事件用法。

模板还演示了提前准备落地的做法。`approach` 进入时从参数 `plant` 选支撑相位，第一步用 `rate=-1` 按预计水平行程倒推，随后恢复正向推进。空中忽略预览的根位移和事件。控制器确认触地后，`move` 从同一个 `plant` 零行程进入，落地音和脚步标记不会重复。把起始相位绑定到输入时，只需在进入状态的那一步提供值。

下面的独立示例使用相同的 CC0 模型和步态，额外示范全身出拳。可在新工程中保存为 `assets/actor.graph.json`。布尔量适合表达状态和单次按钮按下，数值用于速度、行程和条件判断。每次求值都会先取 `inputs` 中的默认值，再覆盖本步提供的值。

```json
{
  "inputs": {"grounded":true, "speed":0, "travel":0, "jab":false},
  "initial": "move",
  "states": {
    "move": {"motion":"assets/gait.motion.json", "speed":"speed", "distance":"travel"},
    "air": {"clip":"Jump_Loop"},
    "strike": {
      "clip":"Punch_Jab", "loop":false,
      "events":[{"name":"impact", "tag":"hand_r", "phase":0.25}]
    }
  },
  "transitions": [
    {"name":"takeoff", "from":"*", "to":"air", "when":{"grounded":false}, "fade":0.09, "blend":"inertial"},
    {"name":"land", "from":"air", "to":"move", "when":{"grounded":true}, "entry":"resume",
     "fade":0.12, "minEventWeight":0.65},
    {"name":"jab", "from":"move", "to":"strike", "blend":"inertial", "when":{"jab":true, "speed":{"lt":0.3}}},
    {"name":"recover", "from":"strike", "to":"move", "finished":true, "entry":"resume"}
  ]
}
```

示例的全身出拳用于演示一次性动作。若希望角色在奔跑或腾空时也能出拳，改用模板的 `spine_01` 上身层。`impact` 只表示美术标记经过，是否命中还需要玩法判断。

## Lua 调用

在角色控制器结算移动后调用。可以从 `frame.events` 消费落脚或命中标记，下一步只提交本步的输入。多个角色共用同一个图文件，播放进度彼此独立。

```lua
local frame = c.animationGraph3D("actor", "assets/actor.graph.json", {
    grounded=s.actor.grounded, speed=s.speed, travel=s.distance, jab=s.jab
})
if frame.entered and frame.lastTransition then
    c.log(frame.lastTransition.rule)
end
for _, event in ipairs(frame.events) do
    if event.name=="impact" then
        local point = c.socket("actor", event.tag).position
        -- 用实际接触或碰撞检查判定命中。
    end
end
```

省略输入表时使用全部默认值。可选的第四个参数传入本步秒数。只传角色名 `c.animationGraph3D("actor")` 可在绘制或调试时读取最近一帧，没有播放记录时返回 `nil`。用 `c.animationGraph3D("actor", false)` 重置。绘制回调只允许查询。每个脚本会话按资源路径与模型缓存图，与 `animation3D` 播放器、[动作匹配](motion_matching3d.md)合计最多 256 套配置。播放器与图共享 8192 个配置项的额度，匹配索引另计采样上限。

### 大量角色

第四个参数也可以是选项表，`seconds` 默认 1/60。主角可沿用默认的 `output="full"`，需要播放脚步声的角色可以只取事件数组，远处的观众可以省略返回值。相同选项可在多个角色间重复使用。

```lua
local nearby = {output="events"}
local distant = {output="pose"}
local graph = "assets/actor.graph.json"

-- update
for _, actor in ipairs(crowd) do
    local events = c.animationGraph3D(actor.id, graph, actor.input, actor.near and nearby or distant)
    if events then
        for _, event in ipairs(events) do
            if event.name=="step" then playStep(actor, event.tag) end
        end
    end
end
```

选项只控制送回 Lua 的数据量。三种模式都保留相同的相位、混合与事件触发逻辑，仍可按需读取 `c.animationGraph3D(actor.id)` 或在观察器查看最近一帧。若控制器需要 `rootDelta`、`yawDelta`，直接使用完整结果。轻量模式不会跳过动作模拟、蒙皮或绘制。

## C++ 调用

引入 `<ifscape/animation_graph3d.hpp>`。在场景启动时为每个模型编译一次，同模型的多个角色可以共用一份只读图。每个角色每个模拟步调用一次 `step`，建议在角色控制器结算实际运动后、足部修正前调用。

```cpp
std::optional<ifscape::AnimationGraph3D> actorGraph;

// start
auto& actor = *c.world.get("actor").mesh;
actorGraph.emplace(c, actor.model, c.readJson("assets/actor.graph.json"));

// update
auto& mesh = *c.world.get("actor").mesh;
auto frame = actorGraph->step(c, mesh, {
    {"grounded", grounded}, {"speed", speed}, {"travel", travel}, {"jab", justPressed}
});
if (frame.entered && frame.lastTransition)
    c.log(frame.lastTransition->rule);
```

`speed` 用米每秒，`travel` 是本步实际走过的水平米数，需要扣除平台携带和传送。受阻时可以平滑降低用于混合的速度，同时把行程设为零。`step` 的第四个参数是秒数，默认 1/60 秒。零秒或 `c.frozen` 会暂停推进，清空本次返回的事件和增量。对新角色零秒求值可初始化姿势。`AnimationGraph3D::inspect(mesh)` 返回最近一次有效采样，读它不会推进时间。`reset(mesh)` 释放播放记录，保留当前双片段的采样时间。下次调用从初始状态开始。

## 编辑规则

- 每个状态恰好选一个 `clip` 或 `motion`。单片段默认循环，支持 `loop` 和 `events`。`motion` 可写完整的[播放器配置](animation3d.md)或项目内的 `assets/*.json` 路径，循环和标记也写在配置里。
- `speed`、`distance`、`rate` 可填数字或数值输入名。速度决定步态权重，行程决定推进多少，播放倍率默认 1。没指定 `distance` 时按时间推进。
- 初始 `phase` 可填 0 到 1 的数字或数值输入名。倒放的一次性动作默认从末尾开始。例如给左右脚标记位于 0 和 0.5 的步态写 `"phase":"plant"`，在 `inputs` 中声明 `"plant":0`，进入时传 `plant=0.5` 就从右脚开始。只有初次求值、`start` 或还没有书签的 `resume` 读取它。后续改值不会拖动播放进度，`sync` 和已有书签优先。进入时先定起点，再按本步的行程或秒数推进，跳过的部分不产生事件或根位移。`lastTransition.startPhase` 可以核对本次进入选择的起点。
- 转移规则按数组顺序检查，最先满足的一条立即生效，每步至多切换一次。`from:"*"` 适用于目标以外的状态。`when` 各项同时成立才触发，可用布尔值、数值相等或 `gt`、`gte`、`lt`、`lte` 上下界。单帧输入用按下沿，持续为真的条件在回到来源状态后会再次生效。
- `after` 是来源状态至少要停留的秒数。`finished:true` 等一次性动作播完。`on:"impact"` 等上一步穿过名为 `impact` 的标记。各门槛可以同时使用。先交付事件，下一步才据此切换，末帧标记也能完整送达。锁定期间经过的标记不会排队。
- `entry` 默认为 `start`，从目标起始相位进入。`sync` 沿用来源的公共相位。`resume` 使用上一次离开目标时的相位，首次进入按 `start`。停留时间在进入时归零。
- `fade` 默认为 0.12 秒，0 表示立即切换。`interruptible:false` 会在这段过渡结束前锁住切换。`blend` 可填 `crossfade`（默认）或 `inertial`（要求正的 `fade`）。短动作建议从 0.08 到 0.15 秒开始试。
- `minEventWeight` 默认为 0，允许所有当前状态标记。落地时可以提高到 0.65，让脚步声等到步态占据主要姿势后再发出。按每个标记在本步中穿过的时刻计算过渡权重，等于门槛时保留。被过滤的标记不参与 `on`，也不会推迟补发。本步的过滤数量见 `suppressedEvents`。门槛对这次转入的所有标记生效，根位移照常推进。

## 给连续打断保留一点惯性

先在起跳、出拳等容易连续打断的边上加 `"blend":"inertial"`。落地、回到步态的边先保留默认值 `"crossfade"`。普通混合会继续推进离开的动作，遇到打断则从当前姿势静止淡出。惯性混合让关节从打断前的速度逐渐停住，可减少手腕和小腿突然停顿。动作内走跑变速仍由 `speed` 和 `distance` 控制。全身过渡无法补偿角色突然加速造成的脚滑。

只有用到惯性的图才保留上一帧的播放位置。切换时重采样相邻两次局部姿势，分开计算近景和动画 LOD，之后只推进新动作。新建角色还没有历史时从当前姿势静止淡出。位移和旋转按 10 毫秒时间常数衰减，每个关节沿用的位移最多 0.09 局部单位，旋转最多 0.28 弧度。缩放保持常规混合，形态权重在两次样本都属于 0 到 1 时限制在该范围。最后再叠加上身层、表情和 IK。两种过渡使用同一条 `fadeWeight` 曲线，事件、相位、根位移都由目标动作决定。

这套计算采用 [Dead Blending](https://dev.epicgames.com/documentation/en-us/unreal-engine/animation-blueprint-blend-nodes-in-unreal-engine) 的来源姿势外推思路。[GDC 的惯性化过渡](https://cdn.gearsofwar.com/thecoalition/publications/GDC%202018%20-%20Inertialization%20-%20High%20Performance%20Animation%20Transitions%20in%20Gears%20of%20War.pdf#page=29) 可帮助理解速度连续性的取舍。若步态进入空中状态时还沿用大幅落脚动作，优先缩短 `fade`。落地时试着在同一段输入下同时比较脚掌高度和滑动，较长的淡入会让空中姿势残留更久。

### 复测转移动作

在源码树运行 `python -B -m tests landing3d --keep`，用 Windows 原生宿主检查模板的短跳、长跳、走跑混合、左右斜转和正负 25° 斜坡。慢走长跳会在第 69 帧落地，反向输入覆盖第 64 至 70 帧的不同制动时机。`contacts.json` 记录触地高度、落地前后最低点和水平滑动峰值，单位为米。测试在触地后的六个模拟步中，逐脚比较相邻两帧都离地不足 35 毫米的同一鞋底点，避免把脚跟换到脚尖的距离算成脚滑。

`highest` 是这段时间两只鞋最低点到地面距离的最大值。慢走掉头时检查持续支撑，冲刺允许进入下一次腾空。`forwardSpeed` 是落地六步后沿输入方向的速度。掉头用例还检查移动状态没有中断、落地声没有重复，以及触地 18 步后朝向误差 `yawError` 小于 6°。靠近地面的摆动鞋尖也会计入 `peak`，需要结合高度和承重脚判断。

在引擎源码运行 `python -B -m tests core`。[角色回归](../engine/tests/inertial_tests.hpp) 将数据写入 CMake 构建目录的 `test-output/graph/inertia.json`。Quaternius 角色在平地上执行六组跳跃、攻击和步态打断，分别从 12 种起始时刻以 20、30、60、120 Hz 模拟，每种配置 864 次打断。空中动作淡入 0.11 秒，其他边为 0.18 秒。下表取自 Windows 原生端。

| 配置 | 打断时速度变化中位数 / P95 | 支撑窗口脚滑 P95 | 贴地脚滑 P95 | 贴地样本 | 支撑窗口前掌高度 P95 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 默认 | 3.72 / 8.90 | 4.34 | 1.97 | 2058 | 77 mm |
| 起跳、出招用惯性 | 3.32 / 8.75 | 3.80 | 1.85 | 2066 | 73 mm |
| 全部用惯性 | 2.82 / 8.05 | 4.09 | 1.99 | 2055 | 90 mm |

速度单位为米每秒。打断时统计双手、前臂、双脚、前掌、小腿、头和骨盆相对行程的速度变化均方根。支撑窗口取步态中前掌预计承重的区段，三种配置均为 2458 个双帧样本。贴地再要求两帧前掌都低于 26 毫米。脚滑取世界水平速度。平地约束后的足底最深穿入小于 0.07 毫米。压力测试仍有冲刺中切攻击产生的尖峰，逐边配置下贴地脚滑峰值达 7.06 米每秒。实际制作时建议让移动中的攻击只覆盖上身。

## 诊断和边界

- 返回值包括 `state`、`elapsed`、`phase`、`duration`、`finished`、`entered`、`events`、`stride` 和根位移等播放器字段。只有当前状态能发出事件和根位移。`fadeWeight` 是当前状态在过渡中的贡献，按平滑三次曲线从 0 到 1，和步态内部混合权重独立。
- `lastTransition` 保存最近一次触发的 `rule`、`from`、`to`、命中的 `inputs`、`fromPhase`、`fromSeconds`、`startPhase`、`duration`、`blend`（C++ 为布尔量 `inertial`）、`interrupted`、`finished`，按标记切换时还会附上 `event`。只有 `entered` 为真时是新进入，初始进入可能没有触发记录。
- Lua 和开发时的 `motion` 观察请求共用同一份运行记录。观察未覆盖动作的角色时，在 `motion.graph` 中读取上述字段和当前的 `clip`、`time`、`blendClip`、`blendTime`、`weight`。预览手动指定的片段只会脱离预览副本上的动作图。观察器无法推断未来的控制输入，检查状态切换请按帧回放游戏输入。
- 资源在编译时检查未知字段、输入类型、动作片段、规则目标、未定义的标记和空数值区间。上限为 64 个输入、128 个状态和 512 条规则。图是单层状态机。同一网格同时只用一份基础动作图，普通播放、手动混合或直接使用 `AnimationPlayer3D` 会释放图状态。
- 运行状态随网格复制，分别推进时彼此独立。场景 JSON 不会保存瞬时播放历史，跨会话复现应回放固定步输入。

规则顺序和同步进入参考了 [Godot 的动画状态切换](https://docs.godotengine.org/en/stable/classes/class_animationnodestatemachinetransition.html)与 [Unreal 的过渡条件](https://dev.epicgames.com/documentation/en-us/unreal-engine/transition-rules-in-unreal-engine)。若境用显式输入和可回放的命中记录，便于直接从一帧查明角色为什么切换动作。
