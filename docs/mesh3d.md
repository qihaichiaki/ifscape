# 让导入的斜坡、山地和楼梯可以行走

在 Blender 里按米建模。导出静态三角面到工程的 `assets/` 下，再给场景根实体添加 `body3d`。下面这段场景可以直接用于[角色控制器](character3d.md)、射线、连续扫掠和[导航烘焙](navigation3d.md)。

```json
{
  "name": "pass",
  "entities": [
    {
      "id": "ridge",
      "mesh": {"model":"assets/ridge.glb"},
      "body3d": {"shape":"mesh","category":2}
    }
  ]
}
```

模型细节很密时，另导出一份简化的 `assets/ridge-walk.glb`。两个文件用相同的原点、朝向和单位。在 `body3d` 内加 `"model":"assets/ridge-walk.glb"` 即可。石阶可以用连续斜坡做碰撞，小装饰、栏杆缝隙和屋檐雕花通常不需要逐面模拟。只有碰撞的实体可以省去 `mesh`。

同一个场景文件里可以有多个独立网格分支。[按节点选择子树](model_nodes.md)时，未指定碰撞模型与规则的静态网格继承 `mesh.nodes`。如果碰撞面单独放在 `Walkable` 分支，则给 `body3d` 配置 `"nodes":{"*":false,"Walkable":true}`，并在 `mesh.nodes` 隐藏该分支。射线、扫掠、角色控制器和导航烘焙都读取这份碰撞几何。

- 网格限静态根实体。它使用实体的 `position`、`rotation` 和 `scale`，忽略基本体的 `size`。支持镜像和非均匀缩放。各轴缩放绝对值须在 0.000001 到 100000 之间。`offset` 按世界轴平移，`localOffset` 随实体旋转，两者以米计。
- `visible`、可见模型的 LOD、材质动画和相机剔除不改变物理形状。需要行驶的物体、门或升降台请用简单刚体。网格表面没有实体内部。动态刚体要从正面接触三角形，制作薄墙时注意两侧的绕序。两个凹网格之间不做刚体碰撞。参见 [Jolt MeshShape](https://github.com/jrouwe/JoltPhysics/blob/v5.7.0/Jolt/Physics/Collision/Shape/MeshShape.h)。
- 文件读取 glTF 默认场景的静态节点变换，包含嵌套节点与同一模型的多次实例化。未指定默认场景时选第一个。旋转和负缩放遵循 [glTF 节点实例规则](https://registry.khronos.org/glTF/specs/2.0/glTF-2.0.html#instantiation)。查询检测两面，导航按朝上的绕序和允许坡度判定可走面。检查 Blender 的面朝向可以快速定位烘焙缺口。
- 接受未压缩三角形的 `.glb` 或 `.gltf`，碰撞源须去掉蒙皮、形态目标、GPU 实例扩展和稀疏索引。播放动画不会改变碰撞。一个来源上限 262144 面、786432 顶点，坐标各分量绝对值不超过 100000。导航烘焙另有整张地图的总面数上限。大场景宜分区制作小型代理。

## 按脚下材质选择声音

```lua
local function ground(c,feet)
    local ray=c.raycast({feet[1],feet[2]+.18,feet[3]}, {0,-1,0}, .45, "", 2)
    if not ray then return nil end
    return ray.material=="Oak" and "wood" or "stone"
end
```

脚落地时在 `afterPhysics` 调用。网格命中包含 `triangle` 和 `material`，分别是剔除退化面后从 0 开始的面号和碰撞源材质名。无名材质返回空字符串。面号用于排查导入，资源重导后可能变化。相邻面共边时，两种查询的接触点可能位于缝的不同侧。脚步声应依据真实落点或脚底探针，避免依赖固定面号。`sweepAll3D`、`traceAll3D` 和 `overlap3D` 对每个刚体只给一次结果，初始重叠取最深接触。

## C++ 生成地形

```cpp
#include <ifscape/collision3d.hpp>
void makeRamp(ifscape::World& world) {
    ifscape::CollisionMesh3D slope;
    slope.vertices={{-4,0,-3},{-4,0,3},{4,2,3},{4,2,-3}};
    slope.faces={{0,1,2},{2,3,0}};
    slope.materials={"Oak"};
    world.defineCollisionMesh("@ramp",std::move(slope));
    auto& body=world.create("bridge").body3d.emplace();
    body.shape="mesh";
    body.model="@ramp";
}
```

`Face` 的可选第四项为从 0 起的材质下标。生成的几何只属于本次场景，进入场景时要重新注册。替换同名定义后，下次物理同步会重建用到它的形状，已经导出的导航地图需要重烘焙。

## 检查导入

先执行 `python ifscape.py validate ./MyGame`，再执行 `python ifscape.py inspect ./MyGame --select /resources/collision --json`。资源统计列出网格来源、去重顶点数、面数、退化面数、材质名与实例数。相同碰撞几何共用一个 Jolt 空间索引，包含镜像实例。各轴缩放值也相同时还共用形状。材质名最多展示 64 个。

源码验证可运行 `python -B -m tests core mesh3d`。用例含跨材质斜坡、嵌套镜像、外部缓冲、低模代理、共边接触、动态落球、胶囊高速扫掠、导航与两端逐步落点比较。
