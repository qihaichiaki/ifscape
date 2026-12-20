# 同步步态与动作事件

让角色从走路过渡到跑步时，先在每段动画标出左、右脚接触地面的时刻。播放器让两段动画分别在自己的落脚点采样，声音和命中逻辑只收到一组事件。这个做法借鉴了 [Unreal 的同步标记](https://dev.epicgames.com/documentation/unreal-engine/animation-sync-groups-in-unreal-engine)。若境由玩法保存一条公共相位，换动作、回放和逐帧研读都能指定从哪里开始。

## 把落脚点对齐

在 `assets/gait.motion.json` 中写入下面的配置。示例使用 [Quaternius Universal Animation Library](https://quaternius.com/packs/universalanimationlibrary.html) 的原地片段。角色根节点由[移动控制器](character3d.md)驱动。相位表示已走过的周期比例，譬如长度为 1.2 秒的动作在 0.3 秒落脚，标记值就是 0.25。

```json
{
  "sync": [0, 0.5],
  "clips": [
    {"clip": "Idle_Loop", "speed": 0},
    {"clip": "Walk_Loop", "speed": 0.975, "sync": [0.10, 0.60]},
    {"clip": "Jog_Fwd_Loop", "speed": 5.357, "sync": [0.05, 0.55]},
    {"clip": "Sprint_Loop", "speed": 8.25, "sync": [0.05, 0.60]}
  ],
  "events": [
    {"name": "step", "tag": "ball_l", "phase": 0, "minSpeed": 0.25},
    {"name": "step", "tag": "ball_r", "phase": 0.5, "minSpeed": 0.25}
  ]
}
```

顶层 `sync` 给出公共相位，必须从 0 开始、严格递增、小于 1。各片段按相同顺序填写自己的接触相位。循环片段允许首个接触点晚于第二个，例如 `[0.8, 0.3]` 表示第二次接触跨过了片段开头。两点之间线性映射。片段省略 `sync` 时沿用公共值。仅需偏移整个周期时，顶层可省略，片段写 `"sync":[0.3]` 即可。

在 Lua 的 `update` 中每个固定步调用一次。假设 `c.state.actor` 是 `c.character3D` 的结果。

```lua
local s = c.state
local v = s.actor.velocity
local speed = math.sqrt(v[1]*v[1] + v[3]*v[3])
local f = c.animation3D("hero", "assets/gait.motion.json", {
    phase=s.gait or 0, speed=speed
})
s.gait = f.phase
for _, e in ipairs(f.events) do
    if e.name == "step" and s.actor.grounded then
        c.post("step", {foot=e.tag, floor=s.actor.floorId, fraction=e.fraction})
    end
end
```

可将 `c.post` 换成[声音事件](soundbank.md)的 `c.cue("step", {floor=s.actor.floorId, emitter="hero"})`。实际速度建议从扣除移动平台位移的地面运动求得，撞墙停下时不应继续踩出脚步。急停、加速和转向的平滑由玩法控制。同步只控制采样时刻，复杂地形仍需[足部 IK](footing3d.md)。

## 一次性动作

```json
{
  "loop": false,
  "clips": [{"clip": "Sword_Attack_Standing"}],
  "events": [
    {"name": "hit.begin", "phase": 0.33},
    {"name": "hit.end", "phase": 0.49},
    {"name": "recover", "phase": 1}
  ]
}
```

上面的命中区间是示意值，按角色的武器长度和挥动姿势校准。发起攻击时将相位设为 0，随后逐步保存返回的 `phase`。非循环片段在端点停住，`finished` 表示沿当前方向到达终点。若指定 `sync`，非循环片段的第一个标记也必须是 0。

## 播放契约

- `speed` 默认 0，按速度阈值选择相邻两段，超出范围时使用端点片段。混合权重和每秒周期数均线性插值。实际片长由 glTF 读取。可以用这个参数控制其他一维动作混合。
- `phase` 默认 0。保存每次结果并在下次传回，独立角色各保存一个数。循环时 1 等同 0。`seconds` 默认 1/60 秒，必须非负，传 0 可跳到某相位且不触发事件。`rate` 默认 1，负值倒放，0 暂停。Lua 在 `c.frozen` 时自动按 0 秒采样。
- 返回 `phase, cycles, duration, weight, finished, events`。`cycles` 是这一步有符号的绕圈次数，`duration` 为 1 倍速时当前混合的一周期秒数，`weight` 是第二段的权重。
- 每个事件返回 `name, tag, phase, fraction`。只包含离开起点后直至本步终点的交点，按实际先后排序，同一时刻保留声明顺序。`fraction` 为交点占本步的时间比例。循环接缝用相位 0，首次从 0 出发时不会补发。非循环允许相位 1。`tag` 为可选字符串，`minSpeed` 是可选的触发下限。
- 一个文件含 1 至 64 段按阈值递增排列的动作，最多 32 个同步点、128 条事件。单步至多跨 64 圈、产生 256 个事件。Lua 按模型和配置路径缓存，每个会话最多 256 组、合计 8192 个采样点与事件。修改文件后重载。
- 播放器接管基础两轨的时间和权重。`c.entity(id)` 可查看实际片段与采样时间。[动画层、挂点](motion3d.md)、[形态键](morph3d.md)和 IK 仍独立工作。同一步对同一实体再调用 `c.animate` 会覆盖基础轨设置。

C++ 引入 `<ifscape/animation3d.hpp>`，按模型共享一个只读播放器。通常在 `start` 加载，`update` 里只调用 `step`。C++ 调用者自行检查 `c.frozen`。

```cpp
AnimationPlayer3D gait(c, mesh.model, c.readJson("assets/gait.motion.json"));
auto frame = gait.step(mesh, {.phase = phase, .speed = speed});
phase = frame.phase;
for (const auto& e : frame.events) c.post(e.name, {{"tag", e.tag}});
```

## 复现实测

运行 `python -B -m tests animation3d -j 3`。测试用[同一份 CC0 人形模型](../tests/fixtures/media/models/quaternius.md)在 Windows 与 WebGL 2 各跑 213 个固定步，从走路加速至冲刺，同时叠加上身挥剑。比较发出脚步事件时左右脚趾挂点到 y=0 平面的距离。本机的 8 次落脚中，直接混合同一归一化时间的最大距离为 15.34 厘米，按上面的标记对齐后为 0.98 厘米。这个值测量事件与姿势的同步，不能说明支撑期没有滑步。

测试还把原版 65 个关节的权重重映射到 256 槽蒙皮的高位，左膝使用第 256 槽，核对图像与原模型一致。每个三维渲染器共享一个 16 KiB 矩阵缓冲，符合 [OpenGL ES 3.0 的统一块容量下限](https://registry.khronos.org/OpenGL/specs/es/3.0/es_spec_3.0.pdf)，实际上传量随所用关节数变化。
