# 浮动平台

小艇、浮桥、木筏可以把角色的重量和落地冲量传给水面支撑的物体。游戏控制水平位置和航向，`Buoyancy3D` 用同一片[水面](native-gpu.md)处理升沉、纵倾和横摇。物理世界中仍使用能承载[角色](character3d.md)的运动学刚体。

## 每个物理步

下面的 `raft` 在模型局部原点处吃水，船头朝局部 +Z。模型若有偏移，在设置位置时补回美术原点与平衡水线之间的高度。第一次可以在 `start` 里用 `nextStep=false` 初始化。游戏应在一个位置更新姿态，避免物理步之后重复移动甲板。

```lua
local hull = {size={1.8,4.5}, mass=320, draft=.28, stability={5.2,.95}}

local function update(c)
    if c.frozen then return end
    local s = c.state
    local a = s.actor
    local loads = c.array()
    if a and a.grounded and a.floorId=="raft" then
        -- 上一次 afterPhysics 记录的向下着地速度，只在刚落地时传一次。
        local impulse = a.landed and 50 * (s.impact or 0) * .5 or 0
        loads[1] = {at={a.feet[1],a.feet[3]},mass=50,impulse=impulse}
    end
    local x,z,yaw = 10,-8,24
    s.float = c.buoyancy3D(hull, {
        center={x,z}, yaw=yaw, from=s.float, loads=loads, nextStep=true
    })
    if s.float then
        c.set("raft",{position={x,s.float.pose[2],z},rotation=s.float.rotation})
    end
end
```

物理步之前的 `update` 读取上一步时间。传 `nextStep=true` 会采样即将显示的水面，积分仍只进行一步。物理步后读取 `actor.carried` 和 `actor.carriedYaw`，用 [footing3D 的 support](footing3d.md) 把锁定的鞋底随甲板带走。估算速度和步频时也要减去随动量。

## 参数与输出

| 船体参数 | 默认值 | 物理含义 |
| --- | --- | --- |
| `size` | `{1.6,4}` | 水线宽、长，米 |
| `mass` | `260` | 参与振动的等效船体质量，千克 |
| `draft` | `.22` | 排水体积除以有效水线面积，米 |
| `stability` | `{5,1}` | 纵、横稳心高度，米。越大越难倾斜 |
| `damping` | `{.42,.48,.36}` | 纵倾、升沉、横摇的阻尼比，取 0 至 1，1 为临界阻尼 |
| `radius` | `.24` | 每个水面采样点的平滑半径，米，允许为 0 |
| `limit` | `12` | 纵倾、横摇各自允许的最大角度，大于 0 且不超过 45° |

- `center` 是世界坐标 XZ，`yaw` 以度为单位，默认 0。无海面时返回 `nil`。正常返回的 `pose` 依次为船体局部纵倾角、世界水线高度、局部横摇角，`rate` 为对应的每秒变化率。直接把 `rotation` 赋给实体即可，不能把两个局部角分量直接填进世界欧拉角。
- 把上一步的整个结果作为 `from`。不传或中心水域 `pool` 变化时，从新水面与载荷的平衡姿态开始。传送或重新生成时应舍弃旧状态。状态由游戏保存，便于存档与回放。
- `loads` 最多 16 个元素。`at` 为世界 XZ 受力点，`mass` 为本步支撑的非负质量，`impulse` 为本步额外竖直冲量，单位牛顿秒，向下为正。两项默认 0。两脚分开时按承重比例分配总质量，避免每只脚都传全身质量。

## 模型与边界

以船体中心所属水域为准，取水线内侧三对点的高度和竖直速度，拟合局部水面和变化率。落入相邻水域的探针改采中心。三个自由度分别使用线性静水恢复力与解析阻尼振子。静水中居中的质量 `m` 会额外下沉 `draft × m / mass`，偏离中心时再按力矩倾斜。升沉限制在局部水面上下一个 `draft` 内，撞限时清除继续向外的速度。

这个小角度近似适用于受约束的可站立平台。水平漂移、偏航、系泊、涟漪和声音由游戏决定。没有船体网格浸没积分、倾覆、破浪或流体体积守恒。C++ 调用 `ifscape/buoyancy3d.hpp` 中的 `Buoyancy3D::step`，直接传入要采样的世界时间。
