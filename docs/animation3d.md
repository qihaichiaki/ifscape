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

## 从动作提取位移和转向

突进、转身和翻滚常由动画师给出运动轨迹。先用 `asset root-motion` 把水平位移和可选的转向从视觉姿势中分离出来。游戏只加载输出 GLB。已有原地动作可直接使用前面的步态配置。

以下命令使用源目录内的 [Quaternius CC0 样本](../tests/fixtures/media/models/quaternius.md)。将输出位置换为目标工程内新的资源路径。

```powershell
python ifscape.py asset root-motion tests/fixtures/media/models/quaternius.glb --root root --yaw --out assets/actor.glb
python ifscape.py asset preflight assets/actor.glb
```

- `--root` 选择唯一的运动根。它应是所有可见网格或蒙皮关节的共同祖先，能写入局部 TRS。原始文件保持只读。已有派生文件须用 `--replace` 提供上一版 SHA-256 才能覆盖。
- 默认处理全部片段。可重复指定 `--clip Walk_Loop --clip Jog_Fwd_Loop`，其他片段原样保留。若已对角色做[动作重定向](retarget.md)，在最终角色上提取。切勿在重复提取时使用已经带轨迹的片段。
- 固定提取模型坐标 XZ 位移，`--yaw` 另提取绕 +Y 的转角。保留上下运动、俯仰和倾斜。攀爬和跳跃的竖直位移仍在模型里，需要玩法另行协调重力与落点。
- 默认 `--origin first` 保持片段首帧的水平起点。若混合时角色偏离胶囊，检查报告的 `startOffsets`，它列出各片段起点相对绑定姿势的 XZ 偏移。`--origin bind` 会把每段动作水平移回绑定点，保留行进距离和竖直高度。
- 报告中 `clips[].rootMotion` 包含根节点、关键帧数、整段平移和转角。示例的 Walk_Loop 向 +Z 走 1.3 个模型单位，Turn90_L 转约 +90°。角色前向取自模型，若境不会自动把 +Z 翻到 −Z。

动作配置放在 `assets/walk.motion.json`，内容为 `{"clips":[{"clip":"Walk_Loop"}]}`。下面脚本让名为 `hero` 的无父级角色按原片行走，假定单位缩放、起点在原点、初始朝向与模型一致。让[角色控制器](character3d.md)接管实际位移，地面支撑、台阶和阻挡仍生效。

```lua
return {
    afterPhysics=function(c,dt)
        if c.frozen then return end
        local s=c.state
        local a=s.actor or {feet={0,0,0},velocity={0,0,0}}
        local f=c.animation3D("hero","assets/walk.motion.json",{phase=s.step or 0})
        assert(f.hasRootMotion)
        s.step=f.phase
        -- 按本步开始时的朝向，把局部增量转到世界 XZ。
        local p=c.worldPoint("hero",{0,0,0})
        local q=c.worldPoint("hero",f.rootDelta)
        a.velocity[1]=(q[1]-p[1])/dt
        a.velocity[3]=(q[3]-p[3])/dt
        s.actor=c.character3D(a,{}, {brake=0,airBrake=0,ignore="hero"})
        s.yaw=(s.yaw or 0)+f.yawDelta
        c.set("hero",{position=s.actor.feet,rotation={0,s.yaw,0}})
    end
}
```

每步 `rootDelta` 是起始朝向下的局部三维位移，Y 为 0。`yawDelta` 是本步绕 Y 轴的角度。两者都只作为返回值交给玩法。C++ 的 `AnimationFrame3D` 有同名字段。单步跨过接缝时，先在当前步的权重下混合两条对齐的轨迹，再按完整周期的平面刚体变换累积。倒放使用其逆变换。改速和跳帧不会补算前一段的位移。

普通 GLB 没有轨迹时 `hasRootMotion` 为假，两个增量为零。与已提取的片段混合时，缺失轨迹按静止处理。请确保这种片段本身为原地表演，避免把原始移动动作与提取后的动作混用。角色被墙挡住时，示例中的步态仍会继续，玩法可以用实际速度回到待机或切换受阻动作。

轨迹写在对应动画的 [glTF extras](https://registry.khronos.org/glTF/specs/2.0/glTF-2.0.html) 内，键名为 `ifscapeRootMotion`。版本 1 包含 `version, node, keys`，每个关键帧为 `[公共映射前的片段相位, X, Z, 绕Y转角]`。已有的其他对象字段保留。第三方工具重新导出时可能丢失扩展数据，请再次预检。设计参考 [Unreal 根运动](https://dev.epicgames.com/documentation/en-us/unreal-engine/root-motion-in-unreal-engine)。

离线提取需要带内嵌资源的独立 GLB，使用现有 NumPy 美术工具。运动根及祖先须为正的均匀静态缩放，不支持其 STEP 轨。工具保留原始采样时刻，按每秒至少 60 个间隔做线性重采样，偏轴旋转等曲线会按中点误差细分，每段最多 16384 个采样点。若出现无法确定绕 Y 轴扭转的翻转姿态，关闭 `--yaw` 或选用保持直立的专用运动根。

## 复现实测

运行 `python -B -m tests animation3d -j 3`。测试用[同一份 CC0 人形模型](../tests/fixtures/media/models/quaternius.md)在 Windows 与 WebGL 2 各跑 213 个固定步，从走路加速至冲刺，同时叠加上身挥剑。比较发出脚步事件时左右脚趾挂点到 y=0 平面的距离。本机的 8 次落脚中，直接混合同一归一化时间的最大距离为 15.34 厘米，按上面的标记对齐后为 0.98 厘米。这个值测量事件与姿势的同步，不能说明支撑期没有滑步。

测试还把原版 65 个关节的权重重映射到 256 槽蒙皮的高位，左膝使用第 256 槽，核对图像与原模型一致。每个三维渲染器共享一个 16 KiB 矩阵缓冲，符合 [OpenGL ES 3.0 的统一块容量下限](https://registry.khronos.org/OpenGL/specs/es/3.0/es_spec_3.0.pdf)，实际上传量随所用关节数变化。

同一回放中，提取后的行走片段产生 3.46125 米期望位移。两端的胶囊都被墙挡在 2.098 米处，根节点挂点与实际脚下位置一致。`python -B -m tests cli.root_motion` 可单独核对从原片分离再组合的根、骨盆、头、手和脚部轨迹。
