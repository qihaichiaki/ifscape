# 骨骼刚体与局部物理

轻微击退、连击和瞄准时的胸肩反馈可用 [Reaction3D](reaction3d.md)。需要身体真的与地面、墙壁或活动道具碰撞时，再启用 `Ragdoll3D`。它从角色当前姿势建立一组[三维刚体和关节](dynamics3d.md)，可以模拟全身，也可以只让一条手臂被撞开。

## 给已有角色配骨段

[第三人称模板](../templates/locomotion/assets/actor.ragdoll.json)包含一份完整的 Quaternius 配置。换模型时先核对骨名、比例和关节轴。下面是只接管左臂的例子。

```json
{
  "pinned": true,
  "frequency": 3,
  "bones": [
    {"node": "upperarm_l", "end": "lowerarm_l", "mass": 2.3, "radius": 0.059, "limit": 100},
    {"node": "lowerarm_l", "end": "hand_l", "mass": 1.7, "radius": 0.055,
     "joint": "hinge", "axis": [1, 0, 0], "limit": 150}
  ]
}
```

- `bones` 选 1 到 16 个节点。节点可以用唯一名字或 `#索引`。引擎沿层级连接最近的入选祖先，可以跳过辅助骨，列表顺序不限。所有骨段要有同一个入选根。带动画的 LOD 也要有对应层级。角色的世界矩阵应等比缩放、无镜像和剪切。
- `node` 到 `end` 决定碰撞体的轴与中心。`end` 可以是后代骨名，也可以是当前骨局部坐标系中的三维偏移，适合头顶或鞋底。偏移和 `radius` 以未缩放模型的米为单位，随角色整体缩放。质量 `mass` 用千克，独立于缩放。短段自动使用球体，较长段使用胶囊。
- 默认根自由运动，不设关节。`pinned: true` 将第一段的起点挂在动画骨骼上，由运动学锚点跟随。这适合单臂、辫子以及服装部件。局部模拟不产生视觉根位移。
- `joint` 默认 `ball`。`limit` 为相对于启用姿势的软旋转上限，默认 120°，受强冲击时可短暂超过。`frequency` 为跟踪动画的频率，范围 0 到 6 Hz，默认 0 只限制角度。可在配置顶层设置，或为单个关节覆盖。`fixed` 固定相对姿态，不接收限角和频率。
- `hinge` 适合膝和肘。`axis` 是该骨局部坐标中的正弯曲轴，`limit` 从伸直时量起，默认 155°。引擎会扣除起始姿势已有的弯曲量。省略轴时根据当前弯曲平面推断，肢体接近伸直时必须显式给出。左右臂的轴有可能相反。
- `category` 默认 `16384`，`mask` 默认排除同类。模板设为 `65535`，让非相邻部位也能相互碰撞。若起始姿势相交、角色另有碰撞体或武器，先检查过滤层。`friction`、`angularDamping`、`linearDamping` 分别默认 0.72、2.8、0.18。根据实测调节场景的 `solver3d`，可从 3 子步、12 次速度迭代和 4 次位置迭代开始。

## C++ 更新顺序

包含 `<ifscape/ragdoll3d.hpp>`，每个角色保留一个 `Ragdoll3D`。

1. 在受击时调用 `doll.start(c, id, profile, velocity)`。传入 JSON 配置和世界线速度。用 `c.world.impulse3D(doll.bodies().at("spine_02"), impulse, point)` 对命中的身体部位施加一次冲量。省略点位则作用于质心。
2. 物理步前还原上帧的视觉偏移、移除附加约束，更新基础动作后调用 `doll.drive(c)`。局部模拟可正常播放动画。全身倒地时建议暂停基础动画，保持非模拟骨段间的相对位置。移动平台和抛出速度由玩法传入。
3. `afterPhysics` 中调用 `auto f = doll.pose(c)`。把世界位移 `f.offset` 加到模型根，再按次序将 `f.constraints` 追加给 `Mesh::constraints`。有父节点时先把位移转到父节点坐标。角色所有附加约束合计不超过 16 条。`pivot` 为模拟根关节的世界位置，`velocity` 为根刚体质心速度，`speed` 为所有模拟刚体中最快的质心速度，`separation` 为最大关节锚点间距。
4. 调用 `doll.release(c.world)` 移除物理代理，保存倒地姿态。由玩法判断可站位置和上方空间，重放合适的起身动作。用 `doll.pose(c, weight)` 从 1 平滑降到 0，最后 `doll.reset(c.world)`。也可以直接重置以取消物理模拟。

角色销毁时自动移除所属的独立刚体和关节。若提前停用或复用 C++ 实例，应先 `reset`。`active()` 只在刚体仍由此实例模拟时为真，`owns(world)` 在释放后仍能识别同一角色。场景 JSON 不保存运行中的模拟器状态。参见[原生测试](../engine/tests/ragdoll_tests.hpp)。
