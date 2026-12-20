# 形态键与表情动画

[咕噜](../examples/minnow/README.md)把眨眼、鼓腮、笑、张嘴和视线放在 `Face`，把展鳍放在 `Silk`。这两个 glTF 节点共用一套骨骼。播放 `swim` 时让眼睛追随鼠标，只需要改 `Face.Gaze`。身体和眼睑仍照常播放动画。

## 找到通道

```powershell
python ifscape.py asset preflight examples/minnow/assets/minnow.glb --json
```

看 `morphs[]` 的 `node`、`index`、`targets` 和 `weights`。每个条目对应一个带形态键的网格节点。两个节点即便引用同一个 glTF mesh，也分别拥有初值、曲线和运行时覆盖。初值依次取 `node.weights`、`mesh.weights`、全零。

节点用 `node.name`，形态键名取自常见的 `mesh.extras.targetNames`。名字缺失、重名或写成 `#数字` 时，预检会给出零基的 `#索引`。例如 `"#18", "#1"` 表示 glTF 节点数组第 19 项的第 2 个形态键。索引会随模型重导出改变，建议优先使用唯一名称。不要混用名字与索引对同一通道设置两次覆盖。播放时若名称不明确或目标不存在，会报告错误。

## 读取、接管和交还

```lua
-- 播放原片，允许实时改变表情。
c.animate("fish", "swim", {fade=.14})
c.morph3D("fish", "Face", "Gaze", -.7)
c.morph3D("fish", "Silk", "Fan", .9)
-- 读取此刻的最终值，包括覆盖、混合和动画。
local opening = c.morph3D("fish", "Face", "Call")
-- 0 将嘴形锁在基准形。false 清除此项，立即回到当前动画。
c.morph3D("fish", "Face", "Call", 0)
c.morph3D("fish", "Face", "Call", false)
```

覆盖一直保留到显式清除或替换模型组件。换片时保留，另一个实体不受影响。交还时用与设置相同的节点和目标标识。需要平滑交接时，可将自定义曲线的末值对齐片中的姿势。[咕噜的应答](../examples/minnow/assets/scripts/main.lua)在吸气峰值交还鼓腮和展鳍。

Lua 的 `draw` 只读。用 `update` 设置权重，播放器在随后一个模拟步推进。需要与当前画面同步的挂点或权重时，在 `afterPhysics` 读取。例子从 `nose` 挂点发射泡泡。挂点跟随骨骼或节点变换，顶点变化本身不会移动挂点。需要较大开合时可给下颌加独立骨骼。

```cpp
auto& mesh = c.world.get("fish").mesh.value();
mesh.morph3D("Face", "Smile", 0.9f);
float value = c.morph3D("fish", "Face", "Smile");
mesh.morph3D("Face", "Smile", std::nullopt);
```

场景可在 `mesh` 中声明初始覆盖。运行快照或 `study` 的 `morphs` 只列出显式覆盖。需要持续观测时，可把选定通道的读数写入 `c.state`。

```json
{
  "model": "assets/minnow.glb",
  "animation": "swim",
  "morphs": [
    {"node": "Face", "target": "Gaze", "weight": -0.7},
    {"node": "Silk", "target": "Fan", "weight": 0.9}
  ]
}
```

## 曲线和混合

- 形态键是相对基准网格的增量。权重可为零、负数或超过 1。各目标按权重求和，彼此独立。使用有限的浮点值，在建模时检查需要的极值组合，避免顶点翻转和穿插。
- 主片、过渡片和[动画层](motion3d.md)各按自身时间采样。过渡在两片之间逐权重线性混合，一侧缺轨时用该节点的初值。每个动画层只影响遮罩内存在权重轨的网格节点。加法层先减去参考片在指定时刻的值，省略参考片时减去初值。最后应用运行时覆盖。
- 蒙皮网格节点常与骨架根同级。要让面部层独立生效，请把层的 `root` 设为面部网格节点或它的祖先。单独选择头骨时，只有属于这段子树的网格才会改变表情。

## 文件约定

遵循 [glTF 2.0 形态键](https://registry.khronos.org/glTF/specs/2.0/glTF-2.0.html#morph-targets)与[动画采样](https://registry.khronos.org/glTF/specs/2.0/glTF-2.0.html#animations)。建议先用 [Blender 导出和 GLB 预检](blender.md)，再在游戏光照下检查接缝与法线。

- 同一 mesh 的所有图元必须使用相同数量、相同次序的目标。目标允许省略不动的属性。支持 `POSITION`、`NORMAL`、`TANGENT` 增量，各为每顶点一个浮点 `VEC3`，要求对应的基准属性。切线沿用基准 `w` 的手性。当前不支持 UV 或顶点颜色形变。
- 曲线用 `target.path = "weights"`。时间是严格递增的非负浮点秒数。输出为扁平 `SCALAR`，可用浮点或归一化的有符号、无符号 8 位及 16 位整数。每个 `STEP` 或 `LINEAR` 关键帧按顺序放全部权重。`CUBICSPLINE` 每帧依次放全部入切线、全部权重、全部出切线，导数按秒计算。预检 `clips[].seam.weights` 是各目标首尾值的最大绝对差。
- 可移植的预检与导入路径允许在形态增量和动画权重输出上使用稀疏访问器。可省略基准 `bufferView` 以零填充，也可在交错基准上替换。替换索引用无符号 8、16 或 32 位整数，严格递增且不越界。索引与替换值必须紧密排列，不带 `byteStride` 或 `target`。普通网格属性、三角形索引、逆绑定矩阵、关键帧时间和 TRS 输出请用稠密数据。预检不接受压缩网格。
- 基准法线缺失时，带形态键的网格按三角形拆开顶点，重算平面法线并忽略切线。需要连续高光时请导出法线及其增量。已有基准法线但无对应增量时，法线沿用基准值。

## 性能与边界

CPU 只合成活动属性，GPU 在合成结果上继续蒙皮。画面、深度、投影、镜面和拾取共用变形后的顶点。视锥剔除在每个关节的包围盒上加入有符号位移范围，兼顾负权重和外推。物理碰撞体、导航几何、间接阴影胶囊仍由各自的数据或骨骼决定。距离剔除仍按实体位置判断。无动画远景 LOD 使用它自己的默认形态。

`snapshot` 中的 `resources.gpu.stage` 只在加载带形态键的模型时提供下列计数。普通网格沿用原顶点与着色器，无额外顶点上传。

| 字段 | 如何解读 |
| --- | --- |
| `morphTargets` | 各节点形态键数量之和 |
| `morphGeometryBytes` | 常驻形变数据的主要数组容量。每个增量属性按每顶点 12 字节，或每个非零顶点 16 字节，取较省的存法。另含会变化的基准列 |
| `morphScratchBytes` | 单个图元合成的 CPU 工作区容量，按需增长，连续一帧不用时在下一帧回收 |
| `morphStreams` / `morphStreamBytes` | 存活的动态顶点流与有效载荷大小。每顶点位置和法线各 12 字节，切线 16 字节，只上传会变化的列 |
| `morphUploads` / `morphUploadBytes` | 本渲染帧实际上传次数和字节数，不含驱动开销 |

同一图元和相同有效权重可跨实例、跨绘制阶段共享。一帧中第一次真正绘制时才合成与上传。上一帧使用的同权重流直接复用，改变权重时优先复用未匹配的缓冲。图元整帧未绘制，或有效权重全零时，旧流在下一渲染帧开始释放。场景资源销毁时一起释放。不同权重的近景人群会按独立姿势增加 CPU 工作与上传量。可将会动的面部切成独立图元，远景换成无形态键的简模。
