# 只显示一部分模型，运行时切换装备

当一个 GLB 包含多个武器、盾牌、帽子或建筑楼层时，先列出可选节点。下面用[重定向示例](retarget.md#跨角色复现)中的 Kay Lousberg 作品 Knight 验证。角色和装备来自作者的 [KayKit Adventurers 1.0](https://github.com/KayKit-Game-Assets/KayKit-Character-Pack-Adventures-1.0) 及[该包的 CC0 授权](https://github.com/KayKit-Game-Assets/KayKit-Character-Pack-Adventures-1.0/blob/main/LICENSE.txt)。

```powershell
python ifscape.py asset model assets/Knight.glb --nodes --json
```

`nodes` 只列出 glTF 默认场景的节点。`index`、`parent` 是文件中的原始编号，`selector` 可直接粘到场景或脚本。用 `subtreeMeshes` 找到包含一组物件的分支。此模型左手槽有 5 个可选网格，右手槽有 2 个。以下实例只装备圆盾和单手剑。

```json
{
  "id": "knight",
  "mesh": {
    "model": "assets/Knight.glb",
    "nodes": {
      "handslot.l": false,
      "handslot.r": false,
      "Round_Shield": true,
      "1H_Sword": true
    }
  }
}
```

**最近的祖先规则生效。** 默认可见，用 `"*": false` 可以从全部隐藏开始。每条规则作用于这个节点及其全部子节点，更具体的规则可以再次开启。书写顺序不影响结果。省略 `nodes` 或填空对象可显示整个默认场景。

- 名称区分大小写。没有名字或名字重复时用零起始的 `"#12"`。引用默认场景之外的节点、无法解析的名称，或同时用名字和编号指定同一节点，都会报错。重导模型可能改变编号。
- 不同文件的 `lodModel` 要提供所有用到的同名节点，两份文件分别按各自的层级求值。跨文件禁止使用 `#` 开头的键。任一模型缺少规则中的名字时，验证和加载会报告该文件。
- 选择作用于挂在节点上的网格。隐藏骨骼下的装备时，角色本身的蒙皮和全部骨骼变换仍参与动画。只想隐藏一条手臂时，需先将手臂制作为独立网格节点。整份模型的纹理和几何仍会加载并由实例共享。

## 在动作中换装

```lua
local function equip(c, id, weapon)
    local rules = {["handslot.l"]=false, ["handslot.r"]=false}
    if weapon then rules[weapon] = true end
    if weapon == "1H_Sword" then rules.Round_Shield = true end
    c.nodes3D(id, rules)
end

-- 在 start 或 update 中按需要调用
equip(c, "knight", "2H_Sword")
local armed = c.nodeVisible3D("knight", "2H_Sword")
local hand = c.socket("knight", "handslot.r")
```

`c.nodes3D(id)` 读取当前规则，传入表时整份替换。传 `{}` 恢复全部默认节点，调用 `equip(c, id, nil)` 则隐藏两手的装备。替换前检查主模型、LOD 和继承规则的静态网格碰撞。失败时保留原来的选择。绘制阶段只读。

`c.nodeVisible3D` 返回节点经过规则选择后的开关。实体自身隐藏、视锥剔除、相机遮挡等不会改变这个值。`c.socket` 可在隐藏的分支上继续按节点名或 `#编号` 查询实时姿势。挂点只读取主模型。

同一角色的多个挂点建议连续读取。引擎保留最近一次姿势，按需计算目标关节及其祖先的模型矩阵，手指与武器挂点可共享肩、臂和手部结果。挂点查询不会构建用于 GPU 绘制的蒙皮矩阵。下一次读取不同姿势、切换模型或回收分区时会更新或释放这份暂存。

纯线性骨骼动作与双轨混合可以只采样这条骨链的局部曲线。索引只覆盖较密集的轨道，允许多条时间轴、非均匀关键帧和倒放。上个姿势查询了超过一半的节点时，下个姿势改用连续的全骨采样。带有分层、过渡、约束、形态键或复杂插值的姿势保持完整采样。瞄准、双骨约束和动作匹配足端调整会先完成整副骨架的约束求解。所有路径使用相同的关键帧精度。

```cpp
void arm(ifscape::Context& c) {
    c.nodes3D("knight", {{"handslot.l", false}, {"handslot.r", false},
                         {"1H_Sword", true}, {"Round_Shield", true}});
    if (c.nodeVisible3D("knight", "1H_Sword")) {
        const auto hand = c.socket("knight", "handslot.r");
        // 用 hand 更新剑柄上的特效或命中探针
    }
}
```

C++ 创建实体时也可直接设置 `mesh.nodes`，用 `mesh.nodes.values()` 读取规则。运行中使用 `Context::nodes3D` 可在替换前校验所有引用。规则属于各个实例，共享同一 GLB 的其他角色不受影响。

### 给迁移来的步态配持械动作

不同头身比例的角色在徒手慢跑时会有不同的摆臂空间。实测骑士使用迁移的 `UAL_Jog_Fwd_Loop` 持剑时，剑身会穿过头盔。保留迁移来的下身步态，给左右手臂单独叠加骑士原有的 `Running_A` 可以改善这个问题。在角色开始持械跑时执行下列设置，离开该状态时平滑降低权重，再从后向前移除两层。

```lua
for slot, side in ipairs({"r", "l"}) do
    c.layer3D("knight", slot, {
        animation="Running_A", root="upperarm." .. side,
        weight=1, modelSpaceRotation=true
    })
end
```

示例假设前两个[动画层](motion3d.md)可用。手型、武器长度或转身角度变化后仍需观察实际画面。武器碰撞应由玩法根据装备状态和挂点控制。

## 哪些系统会一起变化

- 隐藏的网格跳过绘制、镜面反射、深度、阴影和拾取，也不会参与这些通道的包围盒。带节点名的间接阴影胶囊在任一端被隐藏时停用。只要还有网格显示，未绑定节点的胶囊仍代表整个实例。
- 开发版观察接口命中网格时，`pick.surface` 提供实际使用的 `usedModel`、`material`、`node` 和 `nodeIndex`。节点名指向命中的几何节点。单次拾取中，同一实体最多标识 254 种模型、材质和节点组合。超出时 `surface.truncated` 为真，仍返回实体、深度、空间位置和拾取包围盒，省去无法确定的组合字段。
- [静态三角网格碰撞](mesh3d.md)未另设模型时默认继承 `mesh.nodes`，下一次物理同步应用变化。显式填写 `body3d.model` 时使用独立资产规则。也可设置非空的 `body3d.nodes` 覆盖继承，例如 `{"*":false,"Walkable":true}`。同一来源和同一规则复用几何，资源报告的 `collision.models[文件名].variants` 可查看各组选择。静态形状须至少保留一张有效三角面。已烘焙的导航数据需重烘。
- 盒体、胶囊、球体等独立碰撞形状继续由刚体配置决定。只改变实体的 `visible` 也不会切换碰撞。给频繁换装的可移动角色使用简化的独立碰撞形状。
