# 角色动画状态图

动作图负责选动作、接续姿势和报告事件。游戏负责输入、碰撞、移动、声音与伤害。可以让角色移动时持续使用[同步步态](animation3d.md)，起跳时混入空中动作，落地后从起跳前的脚步继续走。上身出拳、瞄准、脸部表情和脚底贴地可以独立叠加。

## 从现有角色开始

打开[第三人称运动模板](../templates/locomotion/README.md)，按 Tab 查看起跳和落地时的过渡权重。可直接改[角色动作图](../templates/locomotion/assets/actor.graph.json)，在[姿势脚本](../templates/locomotion/assets/scripts/pose.lua)查看输入和事件用法。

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
    {"name":"takeoff", "from":"*", "to":"air", "when":{"grounded":false}, "fade":0.09},
    {"name":"land", "from":"air", "to":"move", "when":{"grounded":true}, "entry":"resume",
     "fade":0.12, "minEventWeight":0.65},
    {"name":"jab", "from":"move", "to":"strike", "when":{"jab":true, "speed":{"lt":0.3}}},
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
- `speed`、`distance`、`rate` 可填数字或数值输入名。速度决定步态权重，行程决定推进多少，播放倍率默认 1。没指定 `distance` 时按时间推进。初始 `phase` 取 0 到 1，倒放的一次性动作默认从末尾开始。
- 转移规则按数组顺序检查，最先满足的一条立即生效，每步至多切换一次。`from:"*"` 适用于目标以外的状态。`when` 各项同时成立才触发，可用布尔值、数值相等或 `gt`、`gte`、`lt`、`lte` 上下界。单帧输入用按下沿，持续为真的条件在回到来源状态后会再次生效。
- `after` 是来源状态至少要停留的秒数。`finished:true` 等一次性动作播完。`on:"impact"` 等上一步穿过名为 `impact` 的标记。各门槛可以同时使用。先交付事件，下一步才据此切换，末帧标记也能完整送达。锁定期间经过的标记不会排队。
- `entry` 默认为 `start`，从目标起始相位进入。`sync` 沿用来源的公共相位。`resume` 使用上一次离开目标时的相位，首次进入按 `start`。停留时间在进入时归零。
- `fade` 默认为 0.12 秒，0 表示立即切换。`interruptible:false` 会在这段过渡结束前锁住切换。普通过渡让两侧播放器都继续采样，来源按离开前的实际速度推进。发生打断时，以当前可见的局部骨骼姿势、形态权重作为新过渡的静态起点，动画 LOD 也单独采样。此时较长的过渡容易让脚部停滞，短动作建议从 0.08 到 0.15 秒开始试。之后统一应用动作层、表情覆盖和 IK。
- `minEventWeight` 默认为 0，允许所有当前状态标记。落地时可以提高到 0.65，让脚步声等到步态占据主要姿势后再发出。按每个标记在本步中穿过的时刻计算过渡权重，等于门槛时保留。被过滤的标记不参与 `on`，也不会推迟补发。本步的过滤数量见 `suppressedEvents`。门槛对这次转入的所有标记生效，根位移照常推进。

## 诊断和边界

- 返回值包括 `state`、`elapsed`、`phase`、`duration`、`finished`、`entered`、`events`、`stride` 和根位移等播放器字段。只有当前状态能发出事件和根位移。`fadeWeight` 是当前状态在过渡中的贡献，按平滑三次曲线从 0 到 1，和步态内部混合权重独立。
- `lastTransition` 保存最近一次触发的 `rule`、`from`、`to`、命中的 `inputs`、`fromPhase`、`fromSeconds`、`startPhase`、`duration`、`interrupted`、`finished`，按标记切换时还会附上 `event`。只有 `entered` 为真时是新进入，初始进入可能没有触发记录。
- Lua 和开发时的 `motion` 观察请求共用同一份运行记录。观察未覆盖动作的角色时，在 `motion.graph` 中读取上述字段和当前的 `clip`、`time`、`blendClip`、`blendTime`、`weight`。预览手动指定的片段只会脱离预览副本上的动作图。观察器无法推断未来的控制输入，检查状态切换请按帧回放游戏输入。
- 资源在编译时检查未知字段、输入类型、动作片段、规则目标、未定义的标记和空数值区间。上限为 64 个输入、128 个状态和 512 条规则。图是单层状态机。同一网格同时只用一份基础动作图，普通播放、手动混合或直接使用 `AnimationPlayer3D` 会释放图状态。
- 运行状态随网格复制，分别推进时彼此独立。场景 JSON 不会保存瞬时播放历史，跨会话复现应回放固定步输入。过渡保持姿势连续，暂未拟合打断前的关节速度。

规则顺序和同步进入参考了 [Godot 的动画状态切换](https://docs.godotengine.org/en/stable/classes/class_animationnodestatemachinetransition.html)与 [Unreal 的过渡条件](https://dev.epicgames.com/documentation/en-us/unreal-engine/transition-rules-in-unreal-engine)。若境用显式输入和可回放的命中记录，便于直接从一帧查明角色为什么切换动作。
