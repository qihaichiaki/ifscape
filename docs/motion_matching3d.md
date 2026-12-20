# 从成熟动作库建立动作匹配索引

动作匹配按希望走出的轨迹和当前姿势查找下一段动画。素材中需要有相应的动作。只收录前进循环的库不能自然地演出后退或左右换向。先检查动作覆盖，再调权重。

## 在第三人称运动工程中试烘焙

在工程根目录用工作包命令行运行。源码开发时，将 `ifscape` 换成指向引擎入口的 `python -B D:\dev\ifscape\ifscape.py`。

```powershell
ifscape asset motion-index assets/models/actor.glb --profile art/motion-index.json --out assets/locomotion.match.json --json
```

[示例配方](../templates/locomotion/art/motion-index.json) 使用工程自带的 [Quaternius CC0](../templates/locomotion/art/SOURCE.md) 原地动作。只生成新的 JSON 文件，不改游戏脚本或原始 GLB。省略 `--out` 可先看报告。每个索引对应一个独立 GLB，模型重新导出后需重新烘焙。跨骨架复用先做[重定向](retarget.md)。

- `left` 和 `right` 选左右前掌或脚趾节点，`hips` 选骨盆。三者都要能唯一定位到驱动当前模型的节点。
- `clips` 中 `clip` 为片段名。循环可自由越过接缝。非循环如 `{"clip":"Sprint_Exit","next":"Idle_Loop"}` 需指定库内一个循环作为后继，未来轨迹会穿过接缝继续预测。
- 有根位移的片段先用 [asset root-motion](animation3d.md) 分离平面运动，转身时加 `--yaw`。烘焙读取分离后的轨迹，包括跨周期旋转。已有原地循环可给 `velocity: [x,z]`，表示角色局部坐标系中每秒平移的世界距离，静止写 `[0,0]`。给直行片段设置此项会替换整个平移曲线，保留启停曲线和转弯时请省略。
- 每秒采样数 `sampleRate` 默认为 30，可取 10 到 120 的整数。每个库最多 256 段动作、65536 行采样。`horizons` 默认 `[0.2,0.4,0.6]`，规定三个按秒递增的预测时刻。
- 生成报告中的 `poseSeam` 是首尾采样的三处关节中最大的位置偏差。循环超过 0.10 米时拒绝烘焙。`travel` 为周期终点的 X、Z、偏航角，角度以度表示。`support` 是两脚估计支撑置信度超过 0.5 的采样比例。
- `weakContact` 表示移动循环的一只脚几乎没有测到支撑。`travelMismatch` 表示低位脚掌的反向速度与轨迹速度相差较大。先检查脚掌节点和单位，再用 [asset gait](animation3d.md) 测匀速步态。特殊滑步或冰面动作可以有意保留差异。

索引中每行包括三处关节的局部位置和速度，当前平移与转向速度，三个未来位置与朝向，以及左右脚的估计支撑置信度。各通道按整组向量的离散程度归一化，避免把几乎静止的单个坐标放大。算法设计参考 [Epic 的姿势搜索通道](https://dev.epicgames.com/documentation/en-us/unreal-engine/motion-matching-in-unreal-engine) 和 [Holden 等人的动作匹配特征设计](https://www.theorangeduck.com/media/uploads/other_stuff/Learned_Motion_Matching.pdf)。
