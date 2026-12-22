# 3D 刚体、接触与关节

给场景根实体加 `body3d`。以下木箱在一米见方的碰撞盒中均匀分布了 12 kg 质量，允许绕质心旋转。

```json
{
  "id": "crate", "position": [0, 1, 0],
  "mesh": {"model": "@cube"},
  "body3d": {
    "type": "dynamic", "size": [1,1,1], "density": 12,
    "lockRotation": false, "angularVelocity": [0,25,0],
    "friction": 0.5, "restitution": 0.1,
    "linearDamping": 0.08, "angularDamping": 0.2
  }
}
```

- 物理步长为 1/60 秒。尺寸与偏移以米计，密度以 kg/m³ 计，`velocity` 和 `angularVelocity` 按世界轴分别使用 m/s 与度/秒。用 `c.entity(id)` 查看，或用 `c.set(id,{angularVelocity={0,60,0}})` 直接改旋转速度。两种阻尼默认 0，单位为每秒，速度每个子步乘以 `1/(1+阻尼×子步秒数)`。场景沿用 Jolt 的默认速度上限 500 m/s 和 2700 度/秒。
- 基本体按形状和密度计算质量与转动惯量。轻小物件保留实际尺寸的惯量，例如直径 10 cm 的实心球绕质心的惯量为 0.4 × 质量 × (0.05 m)²。非静态物体的质量或惯量超出单精度正规数范围时，物理同步会报错。
- `lockRotation` 默认开启。转动需解锁，静态物体不能设置角速度。动力学载荷只用于 `dynamic`。基本体、偏移、掩码及角色平台接触见[角色与场景碰撞](character3d.md)。复杂地面可用[静态网格](mesh3d.md)。
- `c.force3D(id, F, point)` 施加一个物理步的力（N），`c.impulse3D(id, J, point)` 施加冲量（N·s）。世界坐标 `point` 省略时作用于质心，偏心时自动添加力矩，锁定旋转的刚体只接受平移分量。
- `c.torque3D(id, T)` 和 `c.angularImpulse3D(id, L)` 分别施加力矩（N·m）与角冲量（N·m·s）。扭矩单位遵循国际单位制，无需手动乘以度数换算。
- C++ 对应 `c.world.force3D`、`impulse3D`、`torque3D`、`angularImpulse3D`，向量均为 `Vec3`。载荷累加，下一次物理步才消耗。暂停物理时避免每帧重复排入。删除实体或卸载分区时丢弃未处理的载荷。

```lua
return {
  update=function(c)
    if c.frozen then return end
    if c.held("W") then c.force3D("crate",{0,0,-90}) end
    if c.held("A") then c.torque3D("crate",{0,4,0}) end
    if c.pressed("Q") then c.angularImpulse3D("crate",{0,1,0}) end
    if c.pressed("SPACE") then
      local p=c.entity("crate").position
      c.impulse3D("crate",{18,24,0},{p[1],p[2]+.4,p[3]})
    end
  end,
  afterPhysics=function(c)
    c.state.onFloor = c.touching("crate","floor")
    for _,hit in ipairs(c.contacts3D("crate")) do
      if hit.began and hit.points>0 and hit.closingSpeed>2 then
        c.state.impact={position=hit.point,speed=hit.closingSpeed}
      end
    end
  end
}
```

`c.contacts3D()` 返回最近物理步的 3D 接触，传实体名筛选。C++ 从 `c.contacts` 取 `spatial` 为真的项。使用 `afterPhysics` 读当步结果，物理冻结期间快照保持不变。检查运行时的 `contacts` 也能查看同一数据。

| 字段 | 含义 |
| --- | --- |
| `a`、`b`、`began`、`sensor`、`points` | 两个 ID 依字典序排列，本步是否开始、是否触发器以及接触点数。触发器只有重叠信息 |
| `point`、`normal`、`depth` | 有接触点时取最深的一对表面点的世界中点、从 a 指向 b 的法线和穿透深度（米） |
| `closingSpeed`、`slidingSpeed` | 约束求解前两体在接触处的法向接近速率和切向相对速率，包含旋转的贡献，单位 m/s |

接近速率可以调节撞击声，滑动速率可以驱动摩擦声。两者都不能直接代表碰撞冲量。常规碰撞读数包含本子步的力和重力。Jolt 有时会在两物体仍有小间隙时提前制动。若按当前接近速率会在子步内闭合，记录制动前的速度、推算的首次接触位置和零深度。平行掠过时保留间隙不会触发接触。传感器只报告实际触碰或重叠。

场景刚体、关节、射线、普通球体与胶囊查询共用 [Jolt Physics 5.7](https://github.com/jrouwe/JoltPhysics/blob/v5.7.0/Docs/Architecture.md) 的形状与空间索引。`dynamic` 非传感器使用 [LinearCast](https://github.com/jrouwe/JoltPhysics/blob/v5.7.0/Docs/Architecture.md#continuous-collision-detection) 防止高速平移穿过薄墙。命中后可能在接触处停到下一个子步。高速旋转的长杆仍可能漏碰。传感器按子步采样，高速弹丸穿过薄触发区可用 [sweepAll3D](character3d.md) 记录沿途事件。

## 装一扇能被推开的门

下面的独立场景将门板左边缘固定在门柱上。旋转轴朝世界正 Y，允许从初始姿势向两侧各摆动 85 度。

```json
{
  "name": "gate",
  "entities": [
    {"id":"post","position":[-0.1,1,0],"scale":[0.2,2.2,0.2],
     "mesh":{"model":"@cube"},"body3d":{"size":[0.2,2.2,0.2]}},
    {"id":"door","position":[0.6,1,0],"scale":[1.2,2,0.08],
     "mesh":{"model":"@cube","color":"#c7894e"},
     "body3d":{"type":"dynamic","size":[1.2,2,0.08],"density":50,
               "lockRotation":false,"angularDamping":0.9}}
  ],
  "joints3d": [
    {"id":"pivot","type":"hinge","a":"post","b":"door",
     "anchor":[0,1,0],"axis":[0,1,0],"limits":[-85,85]}
  ]
}
```

在 Lua 的 `update` 里可给门板外缘一个冲量，也可以接上电机。正方向按照右手定则，速度与行程均描述 b 相对于 a 的运动。

```lua
if c.pressed("SPACE") then
  local tip=c.worldPoint("door",{.5,0,0})
  c.impulse3D("door",{0,0,-4},tip)
end
if c.pressed("E") then c.joint3D("pivot",{motor={speed=60,maxForce=20}}) end
if c.pressed("Q") then c.joint3D("pivot",{motor={speed=-60,maxForce=20}}) end
if c.pressed("R") then c.joint3D("pivot",{motor=false}) end
local hinge=c.joint3D("pivot")
c.state.open=hinge.active and math.abs(hinge.angle)>70
```

| `type` | 可用的自由度 | `limits`、`motor.speed`、`motor.maxForce` |
| --- | --- | --- |
| `hinge` | 绕轴转动，读 `angle` | 度、度/秒、N·m |
| `slider` | 沿轴平移，读 `translation` | 米、米/秒、N |
| `ball` | 两体在锚点相连，自由旋转 | 无 |
| `fixed` | 保持初始相对姿态和位置 | 无 |

- 关节定义需唯一 `id`、`type`、`a`、`b` 和 `anchor`。同一对实体只有一个关节。两端应为各自拥有 `body3d` 的独立根节点，不能设为传感器。至少一个为动态刚体，所有动态端都要允许转动。两端默认不互撞，设置 `collide:true` 恢复两端之间的常规碰撞过滤。
- `anchor` 在建立连接时取世界坐标，`axis` 默认 `[0,1,0]`，非零即可。求解器按两体当前姿态建立连接，改动电机、限位或断开阈值会保留此时确定的零位。改连接对象、类型、轴、锚点、互撞开关、重建碰撞体或重新启用关节时，以当时的姿态重新连接。序列化场景只保存定义，不能恢复求解器的历史约束冲量。
- 限位可省略。上下界必须包含零且下界小于上界，铰链限位不超过 ±180°。速度可为负，最大驱动力为正。速度为零时电机会制动，撤掉电机才可自由运动。
- `c.joint3D(id)` 读取定义和最近一次物理步的状态，缺少时返回 nil。传表创建或部分修改，`motor` 的部分字段也可改。把 `limits` 或 `motor` 设为 false 清除，`c.joint3D(id,false)` 删除连接。`enabled=false` 暂停连接，不删除定义。C++ 用 `c.world.setJoint3D(id,joint)` 替换整个定义，传 `std::nullopt` 删除，`c.world.joints3D().at(id).state` 查看结果。
- 在 `afterPhysics` 或运行时检查结果的 `joints3d[id]` 读取 `active`、`broken` 以及作用在 b 的世界反力 `force` 和反力矩 `torque`。`breakForce`、`breakTorque` 默认为 0，表示不检查。设为正值后超过任一阈值会断开，保留触发时的样本，`broken` 保持为真，直到显式重建或重新启用。若误触发，先检查重叠、质量差异、每步的位移和直接写入速度的代码。
- [分区](partition.md)文件内的连接只引用该文件内的实体。加载时关节和对象 ID 一起加分区前缀，锚点加分区原点。删除任一端或卸载它所在的分区都会清除连接。自动拆分场景时，已有连接的两端都保留在常驻场景。

运行时的 `anchor` 和 `axis` 表示建立连接时的定义。完成物理步后，`worldAnchor` 与 `worldAnchorB` 分别给出 a、b 两端此刻的世界坐标。铰链与滑轨还有随 a 转动的单位方向 `worldAxis`。滑轨的两个实时锚点应沿轴分开，其他类型的两个点应接近重合。断开后保留最后的样本。

## 机械精度

可以在主场景中设置 `"solver3d":{"velocityIterations":18,"positionIterations":3,"substeps":2}`。两个迭代次数都是 1 到 64 的整数，默认分别为 6 和 3。与重力一样，分区内的物体共享主场景的求解参数。改变精度会影响同一物理世界中的其他物体和回放结果。

`substeps` 控制每个 60 Hz 游戏步中 3D 刚体求解的次数，取 1 到 8 的整数，默认 1。碰撞物体相对很小、高速旋转或关节较多时可以先试 2 到 4。逻辑、二维物理和动画不会跟着加速。运动学刚体按速度在各子步移动，直接改位置仍是瞬移。力与力矩持续整个游戏步，冲量在第一个子步施加。

同一对三维物体每个游戏步最多上报一次接触，短暂擦碰也保留。任一子步开始接触就有 `began=true`。接触点、法线、速度和深度取接近速度最大的同一个样本，同速取较深者。每个子步都检查断裂阈值，断开后立即停止约束。完好的关节读取最后一个子步，断裂的保留断裂时的读数。更短的子步可能产生更大的瞬时反力，应据此检查断裂阈值。

先按真实尺寸、质量和转矩设置机械，再对照样本调整精度。长杆由末端铰链驱动时，转动与平移约束相互影响。若电机起动和制动慢于预期，可增加速度迭代次数。若锚点有可见的分离，检查质量比并尝试增加位置迭代次数。复杂场景要实测 CPU 开销。

每个 3D 场景当前使用同步单线程求解。为持续报告静止物体之间的接触，场景关闭刚体休眠。每个世界预留 65536 个刚体槽、32768 对候选和 16384 个接触约束。达到刚体上限或求解器报告容量不足时会报错。角色的独立物理世界有自己的容量和精度配置。

源码版运行 `python -B -m tests core cli.joints3d joints3d` 可验证 Windows 的固定步进、Lua 操作和同一机关的多分区回放。
