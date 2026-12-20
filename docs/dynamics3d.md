# 3D 刚体、冲量与接触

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

- 物理步长为 1/60 秒。尺寸与偏移以米计，密度以 kg/m³ 计，`velocity` 和 `angularVelocity` 按世界轴分别使用 m/s 与度/秒。用 `c.entity(id)` 查看，或用 `c.set(id,{angularVelocity={0,60,0}})` 直接改旋转速度。两种阻尼默认 0，单位为每秒，速度每步乘以 `1/(1+阻尼/60)`。
- `lockRotation` 默认开启。转动需解锁，静态物体不能设置角速度。动力学载荷只用于 `dynamic`。基本体、偏移、掩码及角色平台接触见[角色与场景碰撞](character3d.md)。复杂地面可用[静态网格](mesh3d.md)。
- `c.force3D(id, F, point)` 施加一个物理步的力（N），`c.impulse3D(id, J, point)` 施加冲量（N·s）。世界坐标 `point` 省略时作用于质心，偏心时自动添加力矩，锁定旋转的刚体只接受平移分量。
- `c.torque3D(id, T)` 和 `c.angularImpulse3D(id, L)` 分别施加力矩（N·m）与角冲量（N·m·s）。扭矩单位遵循国际单位制，无需手动乘以度数换算。
- C++ 对应 `c.world.force3D`、`impulse3D`、`torque3D`、`angularImpulse3D`，向量均为 `Vec3`。载荷累加，下一次物理步才消耗。暂停物理时避免每帧重复排入。删除实体或卸载分区时丢弃未处理的载荷。

```lua
return {
  update=function(c)
    if c.pressed("SPACE") then
      local p=c.entity("crate").position
      c.impulse3D("crate",{18,24,0},{p[1],p[2]+.4,p[3]})
    end
  end,
  afterPhysics=function(c)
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

接近速率可以调节撞击声，滑动速率可以驱动摩擦声。两者都不能直接代表碰撞冲量。刚体碰撞按离散时间求解，高速投射物请配合[连续扫掠](character3d.md)。求解器基于 [ReactPhysics3D](https://www.reactphysics3d.com/documentation/)。
