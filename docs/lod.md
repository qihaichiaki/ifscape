# 给静态模型和角色制作远景网格

`asset lod` 从自包含的三角形 GLB 生成单独的低面数 GLB。近景和远景保留相同的节点编号、骨骼顺序、逆绑定矩阵、形态键名称、动画、贴图、材质和原作者信息。可以继续使用同一套[装备显隐](model_nodes.md)、[动作图](animation_graph3d.md)和挂点。

## 为静态高模烘焙几何簇

雕塑、岩壁和近景机械等静态模型可以只导出一份 GLB，让 Windows D3D12 按当前镜头分别决定每个区域需要多少三角形。先检查每段的收益，再将结果写到工程的 `assets` 下。原件留在 `art`，供美术继续修改。

```powershell
python ifscape.py asset clusters art/cliff.glb --json
python ifscape.py asset clusters art/cliff.glb --out assets/cliff.glb --json
```

把 `mesh.model` 指向 `assets/cliff.glb`。不填 `--out` 时只试算。更新已有产物时给 `--replace` 传上次返回的目标 `sha256`。请始终从原件生成，勿对已烘焙的文件再减面。Windows 工作包内置离线工具，源码版首次使用时通过 Visual Studio C++ 编译并缓存。

默认处理有索引且至少 1,024 个三角形的静态图元，可用 `--min-triangles` 调整。分组保留图元的开口边界，按原有位置、法线和 UV 简化。分离的逐面顶点、密集接缝或大量小材质槽可能无法有效简化。看报告的 `primitives`、`skipped`、`levels` 和 `clusterBytes`。

在场景的 `environment` 设置 `clusterPixels`，默认 1，可选 0 到 16。0 使用完整索引，0.5 适合细密高光，2 适合远景试算。它是投影误差的选择阈值，无法保证轮廓或最终颜色的误差上限。用相同回放比对细缝、掠射光、快速推镜和材质接缝，同时查看 [GPU 统计](native-gpu.md)。

模型仍含原网格，碰撞、编辑器拾取和光线追踪保留其精度。分簇节约主视图三角形处理，增加磁盘、显存和候选筛选成本。蒙皮、形态键、布料、风动、地形、折射、半透明以及独立实例流不走这条路径。其他后端直接绘制原网格。跨平台或大量重复物件可用下文的独立远景网格。

## 从真实角色开始

在引擎目录运行，示例使用[第三人称模板中的 Quaternius CC0 角色](../templates/locomotion/art/SOURCE.md)。默认只预览。生成时，把第二条命令的输入和输出换成自己工程的模型路径。

```powershell
python ifscape.py asset lod templates/locomotion/assets/models/actor.glb --ratio 0.5 --clip Sprint --clip Sword_Attack --samples 7 --json
python ifscape.py asset lod ../MyGame/assets/models/actor.glb --ratio 0.5 --clip Sprint --clip Sword_Attack --samples 7 --max-deviation 0.02 --max-pose-deviation 0.021 --out ../MyGame/assets/models/actor_far.glb --json
```

命令先后预检原件与生成件。源文件只读。输出须为新文件，重新生成时可加 `--replace` 和上次输出的 `sha256`。超出采样限制或文件已经变动时，现有文件保持原样。建议和生产脚本一起保留 `sourceSha256`、输出摘要和原始许可。工作包使用随附的 NumPy，玩家不依赖简化工具。

在场景实体中设置 `mesh`。这里的角色按模型单位放置。

```json
{
  "id": "runner",
  "mesh": {
    "model": "assets/models/actor.glb",
    "lodModel": "assets/models/actor_far.glb",
    "lodDistance": 11,
    "fadeDistance": 1.8,
    "animation": "Jog",
    "loop": true
  }
}
```

普通实体按相机到实体原点的距离切换。示例在 9.2 到 11 的区间同时提交两份网格，使用互补的抖动过渡。超过 11 只绘制远景。角色挂点继续由主模型计算。[静态实例](instances.md)也可使用同一组距离字段。物理碰撞不会随相机远近改变。要调整碰撞复杂度，请另行设计代理形状。

## 怎样选择精度

- `--ratio` 是每个图元希望保留的三角形比例，默认 0.5。读 `goalReached`、`ratio` 和 `primitives` 看实际结果。首层 `triangles` 按网格图元各计一次，`sceneTriangles` 按默认场景中实际挂载的次数计算。
- `--error` 默认 0.008，控制单次收缩的面积加权平面距离均方根，按源图元局部包围盒最长边归一化。越低越保守。想检查实际表面差异，还要看下面两组数据。
- `samplePeak`、`sampleRms` 和 `--max-deviation` 使用原网格的局部单位，未应用节点缩放、蒙皮和形态键。每个使用中的原始顶点、每个原始三角形中心各采样一次。
- 每个 `--clip` 另行检查默认场景中可见的网格节点，先应用形态键，再按关节和逆绑定矩阵蒙皮。无蒙皮节点使用节点矩阵。结果 `clips` 与 `--max-pose-deviation` 使用模型空间单位，记录峰值所在的节点、网格、图元和秒数。默认均匀取 5 个姿势，含首尾。对快速攻击可用 `--samples 17` 增密。检查参数不参与减面，同一套几何可以分批验证不同动作。
- 采样只从原网格指向简化表面，在同一图元的全部输出三角形中查找最近点。包围盒层级只排除不可能更近的区域。离散采样可能漏掉其他位置或帧上的峰值。这个数不能保证轮廓、法线高光、UV 变形、动作混合、运行时 IK 或极端表情的最终观感。

透视视图中心附近，可用 `高度像素 × 偏差 × 实体缩放 / (2 × 相机空间深度 × tan(垂直视场角 / 2))` 粗估偏差对应的像素数。以垂直 43°、432 像素高、深度 11、单位缩放为例，0.0184 约为 0.92 像素。提高分辨率或缩小视角时应重新选择切换距离。检查过渡开始处的轮廓、膝肘、手指、武器与阴影。

## 保护规则和实测

简化器采用[二次误差度量](https://www.mgarland.org/research/quadrics.html)，只允许折叠到现有端点。按[拓扑连接和法线约束](https://doc.cgal.org/latest/Surface_mesh_simplification/index.html)筛选，保留索引边界、材质分隔、拆点硬边与 UV 接缝。折叠代价考虑法线、切线、颜色、UV、形态位移和按关节编号对应的权重。每个保留顶点的属性字节直接取自原件。遵循 [glTF 2.0 存储规则](https://registry.khronos.org/glTF/specs/2.0/glTF-2.0.html)重新排列访问器，共享流按需拆分，稀疏形态键可以转为稠密存储。请先解压 Draco 或 meshopt 几何。

在示例角色上，默认配置将 13,744 个三角形减至 6,872 个，8,546 个顶点减至 5,110 个。7 姿势检查的冲刺与挥剑峰值分别约为 0.01665、0.01838。保留全部动作与贴图后，GLB 由 3,204,728 字节减至 2,957,044 字节。两份 GLB 都会占用项目空间。同时加载近远景时，解码后的相同动作可[共享一套关键帧](animation3d.md#检查动作数据是否复用)。

在源码树上运行 `python -m tests cli.lod skinning`，可复现 Windows 32 角色、同机位的两种网格对照。开发机典型帧含阴影的绘制量由 1,731,780 降至 1,154,532 个三角形，近景、远景以及穿越切换区的手部挂点逐帧相同。帧耗时还会受着色、分辨率和过渡范围影响。

硬边多、三角形彼此未共享顶点或被拆成许多小图元的模型，可能几乎无法减面。例如[另一份 CC0 骑士](model_nodes.md)实际只从 6,952 减到 6,014 个三角形。遇到 `goalReached: false`，先看 `boundaryEdges` 和 `lockedVertices`。大多数顶点都受保护时，优先在制作工具中整理拓扑或手工制作远景模型。
