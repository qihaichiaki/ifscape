# 重复布景与静态实例

沿路有几万株灌木时，每株都用实体会让逻辑更新、变换、视锥检查和研读快照随数量增长。给一个 `mesh` 绑定一份 `.instances`，整片布景就能共用一个实体。车流里能撞坏的车、可采集植物、需要单独点选或接受剧情指令的物件继续用独立实体。两种方式可以组合。

## 制作与检查

把位置表存为游戏工程里的 `art/grove.json`。创作原稿放在 `art/`，发布物只需要生成的资源。三个向量分别为相对根实体的位置（米）、欧拉角（度）和正缩放，与普通实体相同。缺省为原点、零旋转和单位缩放。每行可用六位 sRGB 颜色调节色差，缺省为白色。

```json
{
  "instances": [
    {"position": [-1.2, 0, 1], "rotation": [0, 35, 0], "scale": [1, 1.3, 1]},
    {"position": [0.5, 0, -1], "color": "#e5bb83"},
    {"position": [2, 0, 0], "color": "#c5dd9a"}
  ]
}
```

在引擎目录执行。把示例路径换成自己的工程。输出必须是新文件，检查命令会显示位置范围、空间组数和预计显存。

```powershell
python ifscape.py asset instances ../MyGame/art/grove.json -o ../MyGame/assets/grove.instances --cluster-size 64
python ifscape.py asset instances ../MyGame/assets/grove.instances --json
```

在场景的 `entities` 加入一个根。先用 `@cube` 代替 `assets/fir.glb` 并省略三个距离字段，即可在没有树模型时检查布局。

```json
{
  "id": "grove",
  "mesh": {
    "model": "assets/fir.glb",
    "instances": "assets/grove.instances",
    "lodModel": "assets/fir_far.glb",
    "lodDistance": 40,
    "cullDistance": 110,
    "fadeDistance": 6
  }
}
```

- 文件支持 1 到 1,048,576 个位置，单轴位置绝对值最多 10,000,000，角度绝对值最多 1,000,000，单轴缩放 0.0001 到 10,000。很远的原点可能造成浮点精度问题。尽量在分区局部坐标中制作。
- 程序化生成可直接调用 `toolchain.assets.instances.compile_instances(rows, cluster_size=64)`，返回二进制内容。文件有 16 字节头，每项占 40 字节。运行时按实体相同的变换规则展开成三个仿射矩阵行和一组线性颜色，显存每项 64 字节。颜色与根、材质和模型顶点色在线性空间相乘。
- 可复用同一份布景文件与不同的模型、父子层级、材质和光照。最终变换依次组合世界根矩阵、局部实例矩阵、glTF 节点矩阵。单个实例保持静态，整个根可以移动，支持风、局部探针、反射、阴影、遮蔽和时域重建。材质需为不透明或镂空，颜色覆盖的透明度为 1。禁止蒙皮、变形目标、动画、姿势约束和间接阴影胶囊。
- Studio 拾取返回根、模型文件、材质和节点。根上的物理组件只描述根。网格碰撞需显式填写 `body3d.model`，推荐使用低面数合并代理。在[分区场景](partition.md)中把位置表按实际装卸区域拆分。引擎按文件预读与回收，完整位置表会在首次使用时上传。
- 每组 8 到 512 项，默认 64。编译器沿局部最长轴递归划分，运行时按组裁剪主视图、反射和每层阴影，再合并相邻的可见区间。小组通常能减少多画的几何体，大组可减少 CPU 查询和提交。选择方式可参照 [Godot MultiMesh](https://docs.godotengine.org/en/stable/classes/class_multimesh.html) 的整体可见性约束和 [Unreal 的静态网格实例](https://dev.epicgames.com/documentation/unreal-engine/instanced-static-mesh-component-in-unreal-engine) 的逐实例细节选择。若境的每个组共享一次区域探针选择，跨门口的室内外物件宜拆组。共面重叠的几何体可能因空间重排改变深度相等处的颜色。

## 从现有场景提取

先试算，再用 `--out` 创建一份新场景和一份新资产。把 `--prefix pine_` 换成 `--prefab pine` 可以按场景预制件名选取。用 `--full` 输出每个二进制位置对应的原始实体 ID，数组下标从零开始。项目入口和原场景保持原样。生成的场景引用固定的模型与材质参数，后续修改原场景或预制件后需要重新提取。

```powershell
python ifscape.py asset batch ../MyGame --scene scenes/path.json --prefix pine_ --id grove --json
python ifscape.py asset batch ../MyGame --scene scenes/path.json --prefix pine_ --id grove --out scenes/park.json
python ifscape.py study ../MyGame --scene scenes/park.json --entity grove --frames 90 --at 0,45,90 -o ../park-study
```

示例会生成 `scenes/park.json` 和 `assets/instances/park.instances`，任一路径已被使用都会停止。至少选择两个同父级、设置相同的可见静态网格。可保留各自的六位颜色，浮点颜色要一致。带子节点、灯、碰撞、玩法属性或被分区跟随的实体需要独立保留。工具不会执行脚本或追踪动态拼接的名称。先查明代码、动画轨道和回放是否使用原 ID，再决定是否切换入口。

## 远近切换与实测

每个位置都用自身到相机的世界距离切换模型和淡出。D3D12 直接在计算着色器中剔除、算权重和压紧实例。GL 按组绘制，跨界组由顶点程序逐项求权重。Windows 的 2 倍、4 倍多重采样使用 [D3D12 的 SV_Coverage](https://learn.microsoft.com/en-us/windows/win32/direct3dhlsl/dx-graphics-hlsl-semantics) 或 [GL 片元覆盖掩码](https://registry.khronos.org/OpenGL/specs/gl/glspec43.core.pdf#page=448)，在像素内将采样点互补地分给两个模型。时间抗锯齿开启时，还会对剩余的过渡网点做局部深度筛选。单采样及 Web 使用像素级过渡。检查切换点附近的远景树冠、轮廓和阴影，简化模型与原模型的轮廓差异仍会影响过渡。

用 `study --entity grove` 检查源与位置表，用[帧分析](frame-profile.md)同时查看 `gather`、`opaque` 和整帧。D3D12 的 `resources.gpu.stage` 会显示实例文件数 `placementStreams`、候选数 `placementCandidates`、通过剔除的实例数 `placements` 和可见绘制数 `visibleDraws`。后三者按材质和细节级计算。风动投影和镜面映射的开销与限制见[原生渲染](native-gpu.md)。

GL 路径的 `resources.gpu.stage.placements` 给出常驻文件数、独立位置数、组数、显存、主视图调用数和提交量。`submitted` 统计提交给 GPU 的图元实例，包含跨界组、过渡中的两级细节及组内未通过裁剪的成员。一个模型有多份材质时，位置也可能提交多次。不要把它当成最终可见树木数。

```powershell
python -B -m tests cli.instances cli.batch instances -j 4
```

Windows 回归比较普通实体与实例的真实像素、镜像父级、非均匀缩放、风、时域运动、两级阴影、分区卸载和重新进入。支持在独立目录运行 `tests/regression/instances.py --work <目录> --reports <目录> --side 256` 观察 65,536 个物件，耗时取决于设备、模型复杂度、视角和后台负载。
