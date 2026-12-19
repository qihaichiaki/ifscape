# 让脚底贴合台阶

[角色控制器](character3d.md)决定胶囊能否跨过台阶。落足求解器根据本步的混合动画、脚底尺寸和地形调整双腿，让前脚能踩到高处，后脚仍有机会够到低处。每支腿使用一条 [reach 约束](motion3d.md)，保持脚踝方向，保留原动画的踮脚和脚趾弯曲。

## 先接入一双脚

在 `afterPhysics` 里完成角色移动、转向和动画混合后调用。下面使用 [第三人称模板](../templates/thirdperson/assets/scripts/pilot.lua) 的快递员。模型没有父实体，脚底是根节点的零高度。这里由落足独占约束列表，另有瞄准、武器等约束时，先还原它们，再按约定的顺序追加落足结果。

```lua
local function boot(side)
    return {
        hip="thigh"..side, knee="shin"..side, ankle="boot"..side,
        heel={0,-.134,.073}, ball={0,-.134,-.12},
        tip={0,-.126,-.203}, halfWidth=.08
    }
end

local function placeFeet(c, actor)
    if c.frozen then return end
    local s = c.state
    local id, p = "courier", actor.feet
    c.set(id, {position=p})
    for i = s.footCount or 0, 1, -1 do
        c.constraint3D(id, i, false)
    end
    s.footCount = 0
    if not actor.grounded then
        s.drop = 0
        return
    end

    local ground = c.footing3D(id, {boot("R"), boot("L")},
                              {drop=s.drop or 0, maxDrop=.068})
    s.drop = ground.drop
    s.footCount = #ground.constraints
    c.set(id, {position={p[1], p[2]-s.drop, p[3]}})
    for i, fit in ipairs(ground.constraints) do
        c.constraint3D(id, i, fit)
    end
end
```

`c.footing3D` 只返回结果。每步都从**未修正的视觉根和姿势**重新采样，避免旧约束或下沉量反复累积。给每名角色保存自己的 `drop`。传送、换模型、离地时清零。碰撞、导航和镜头跟随仍读控制器的 `feet`。如果有父实体，先把下沉后的世界坐标转换到父实体局部空间。

### 从模型读取尺寸

- `hip`、`knee`、`ankle` 是依次直接相连的三个节点名，髋关节通常是大腿骨。两腿使用不同脚踝。
- `heel`、`ball` 是后跟和前脚掌底部相对脚踝的局部坐标。`tip` 是鞋尖底部。若提供独立脚趾节点 `toe`，则 `tip` 相对该节点。
- `halfWidth` 是鞋底半宽，沿脚踝局部 X 轴。前后方向由测量点决定。鞋尖比前脚掌窄，求解器在后跟、脚掌、鞋尖分别按半宽的 65%、100%、46% 探测两侧。
- 镜头先从侧面贴地观察静止、踮脚和急停，再检查上阶与下阶。若鞋底穿入，先检查局部坐标系、鞋尖位置、动作混合和地面碰撞体。实体上的网格约束总数最多 16 条。

## 已知步幅时提前抬脚

仅有测量点时，求解器按当前脚底高度修正。平稳行走时可再给每只脚指定 `stride`。例如 `{from={2,4.6}, to={2,3.1}, swing=.4}` 表示同一只脚前后两次落地时鞋底中心的世界 X、Z 坐标，以及它正处于离地摆动的 40%。站立支撑期间保持 `swing=0`，抬脚后从 0 递增至 1。下一次着地时把旧 `to` 作为新 `from`。两脚通常相差半周期。

让预测位置跟随动画的步幅和相位。保持匀速时，`from = 当前根的 XZ + 脚的横向偏移 + 前向 × (落地时脚心前伸量 - 周期相位 × 同脚步幅)`。再沿前向加一个同脚步幅得到 `to`。急转、滑步和混合步幅不确定时可以省略预测。求解器沿步幅方向查找相邻台面，尽量把鞋底放进同一阶，在摆腿期间平滑过渡横向修正，并探测鞋尖前和脚后跟外的障碍。无需给台阶单独编号。

## C++ 与自定义地面

```cpp
#include <ifscape/footing3d.hpp>
using namespace ifscape;

// 每个角色持有自己的 fit。调用前恢复视觉根并撤掉上次落足约束。
void fitFeet(Context& c, Entity& visual, Footing3D& fit, std::span<const Foot3D> legs) {
    fit.step(c,visual.id,legs);
    visual.position.y-=fit.drop; // 无父节点
    auto& rules=visual.mesh->constraints;
    rules.insert(rules.end(),fit.constraints.begin(),fit.constraints.end());
}
```

`Foot3D::sample(c,id)` 可单独读取当前的世界空间 `FootPose3D`。其中 `joint` 是脚踝位置，`side` 是从鞋底中心向一侧伸出的半宽向量。已知世界姿势时，可直接调用 `fit.solve(model, poses, ground, tuning)`。传入未下沉的模型到世界矩阵和脚姿数组。回调 `ground(Vec2 xz) -> std::optional<float>` 返回该处可行走表面的世界 Y，无地面时返回 `std::nullopt`。多层建筑、移动平台与坡度筛选由回调决定。返回的约束目标已转回模型空间，应用方法与 `step` 相同。

| 设置 | 默认值 | 作用 |
| --- | --- | --- |
| `floorOffset` | 0 | 根到参考地面的世界 Y 偏移。以身体中心为原点时通常为负 |
| `above` / `below` | .34 / .42 | 当前鞋底探测从参考高度向上、下覆盖的距离。步幅预测会扩展前后方的探测范围 |
| `mask` / `slope` | 65535 / 48 | 内置射线忽略自身和传感器，按碰撞掩码和最大可行走坡角筛选。单位为度 |
| `maxShift` | .22 | 沿步幅方向的最大水平修正，置零关闭位移 |
| `maxLift` | .28 | 脚踝相对视觉根可额外抬起的最大距离 |
| `maxDrop` / `dropSpeed` | .12 / 1.5 | 视觉根最大下沉量和每秒调节速度。失去全部支撑时释放，遇到另一腿的抬升上限时立即收紧 |
| `softness` | .001 | 模型空间中腿接近伸直时的缓冲距离 |

除骨骼局部测量和 `softness` 外，距离均为世界单位。默认值按人形、米制场景设置。每个固定步调用一次。腿长受限时可能悬空，高差过大时可能穿地。当前实现保留脚底俯仰，斜坡上有时只有一端接触。离散采样无法覆盖所有细缝、薄障碍和急转时的侧向碰撞，也不处理长衣和道具的布料碰撞。远处角色可以减少接地求解，但逻辑挂点若参与命中判断，需保证各运行方式使用一致的求解时机。
