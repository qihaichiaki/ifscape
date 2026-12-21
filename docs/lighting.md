# 给房间布光

## 调色与镜头响应

先检查未调色的画面，确认灯和材质的亮度关系，再选择响应曲线。优先对照暗处的可交互物、亮处的标志和人物皮肤。在场景 `environment` 或 Lua `c.environment` 里设置。连续数值可在镜头序列中插值。

```json
{
  "filmic": true, "exposure": 0.2,
  "warmth": 0.08, "tint": -0.03,
  "contrast": 0.96, "saturation": 0.95
}
```

- 默认 `filmic: false` 保持原有中间调和峰值压缩。可选的胶片曲线固定 18% 中灰点，使强光逐渐靠近白色，深色会更暗。该曲线为若境独立实现。制作参考可对照 [Blender 的显示变换说明](https://docs.blender.org/manual/en/5.0/render/color_management/displays_views.html)。
- `warmth` 和 `tint` 均从 −1 到 1，默认 0。正值分别偏暖、偏洋红。增益按中性灰的亮度归一化。`contrast` 在 0.25 到 2 之间，默认 1，以中灰为基准。曝光单位为档。调整基于 sRGB 原色的线性光，最后输出 SDR sRGB。

已有调色软件导出的三维查色表时，在项目外保留源文件，转换后引用 `assets/` 下的新文件。先核实调色表的输入和输出色彩空间相同。

```powershell
python ifscape.py asset look .\Dawn.cube --space srgb -o "$p\assets\color\dawn.look" --json
python ifscape.py validate $p --json
```

```json
{ "look": "assets/color/dawn.look", "lookStrength": 0.65 }
```

`--space srgb` 用于屏幕 sRGB 到 sRGB 的变换，应用在色调映射和 sRGB 编码之后、抖动之前。`--space linear` 用于场景线性 RGB 到线性 RGB 的变换，放在白平衡、饱和度与对比度之后、色调映射之前。线性表的定义域需覆盖期望保留的高光。输入逐通道裁至 `DOMAIN_MIN`、`DOMAIN_MAX`，缺省为 0 和 1。Log、ACES、其他色域及相机专用表应在原工具完成空间转换。两个阶段的区别可参考 [Unreal 的查色表使用说明](https://dev.epicgames.com/documentation/en-us/unreal-engine/using-lookup-tables-for-color-grading-in-unreal-engine)。

支持 2–65 阶纯三维 [Adobe Cube](https://kono.phpage.fr/images/a/a1/Adobe-cube-lut-specification-1.0.pdf#page=13)，红色轴变化最快，文件上限 32 MiB。输出为半精度体纹理，采用[四面体插值](https://opencolorio.readthedocs.io/en/stable/api/enums.html)。`lookStrength` 默认 1，设为 0 可对照无查色表的结果。清空 `look` 解除引用。3D 景深合成后只调色一次，画布 UI 保持自身颜色。缺少浮点渲染目标的 Web 设备无法保留同等高亮范围。

在 `/resources/gpu/stage/color` 检查表的空间、尺寸、显存估算和胶片曲线状态。运行 `python -m tests cli.look grading` 可检查文件读写、灰阶、色轴、非默认定义域和镜头切换。

## 原生地平线遮蔽

在 Studio 的「镜头与光照 → 成像」开启「原生地平线遮蔽」，或在场景的 `environment` 中加入以下字段。第三人称运动模板已开启。建议从墙脚、角色脚底、格栅中透出的光开始比较。同一材质需要在正对光源和背光两种条件下观察。

```json
{
  "horizonOcclusion": true,
  "ambientOcclusion": 0.75,
  "occlusionRadius": 0.55
}
```

Windows 4.3 路径先画深度和视空间法线。每个像素沿四条切片的八个方向估计可见范围，按法线投影和可见弧积分，再沿局部平面滤波。积分参考 [Jimenez 等人的地平线积分方法，第 2–3 节](https://www.activision.com/cdn/research/PracticalRealtimeStrategiesTRfinal.pdf#page=3)。开启时间抗锯齿后采样方向会逐帧旋转。遮蔽作用于不透明表面的间接光，保留直射光、自发光、平面镜像和界面亮度。镂空材质按阈值写入，混合透明物和水面不参与。单帧截图也能查看。

`ambientOcclusion` 为 0 时关闭计算，`occlusionRadius` 是世界距离。[D3D12](native-gpu.md#间接光遮蔽) 使用几何射线，可包含屏外投影物，关闭时无额外遮蔽。OpenGL 4.3 通过屏幕深度搜索，屏外、被遮挡的几何体无法参与，单向搜索限制在 124 像素内。过大的半径会放大薄片遮挡及屏幕边缘的误差。单层深度无法精确覆盖多重采样的半透明边缘。默认关闭。OpenGL 关闭时及 Web 使用屏幕后处理遮蔽，明亮表面可能有不同的明度。

在 `resources.gpu.stage.horizonOcclusion` 检查实际状态、表面绘制次数与额外目标内存。OpenGL 4.3 每像素 10 字节，1600 × 900 约 13.7 MiB。用 [帧分析](frame-profile.md) 比较 `surface`、`horizon` 和总耗时。用 `python -m tests horizon` 检查平面、墙根、镂空、光照和回退路径。D3D12 每像素 6 字节，独立验证使用 `tests/visual/horizon.py --renderer d3d12`，另给出工作目录和报告目录。

## 原生时间抗锯齿

在场景的 `environment` 中设置 `"temporalAA": true`，或在 Studio 的「镜头与光照 → 成像」中开启，保存后连续试玩。默认关闭。第三人称运动模板已开启。Windows 4.3 路径在不透明物体的线性 HDR 图上做时间重建，使用 16 个循环采样位置。色调映射后可以用 `temporalSharpness` 调节锐化，范围 0 到 1，默认 0.18。以原生分辨率检查细线、移动的高光和被遮挡后重新出现的背景。

| 观察方式 | 采样 |
| --- | --- |
| Windows 4.3 连续试玩、实绘基准、带 `--history` 的回放 | 每帧按 `samples` 采样，结合运动和深度重建。首帧、镜头突切、采样数或视口改变、较长间断时从中心样本重启 |
| Web、Windows 3.3、独立截图、Studio 编辑视角与反馈取证 | 使用 `samples` 与 `fxaa`，不会把编辑镜头带入游戏历史 |

运动向量跟随相机、独立实例、骨骼蒙皮和风摆。新出现的物体或形态权重变化时会放弃对应历史。玻璃、水面、粒子、后处理和 HUD 在重建后绘制，不积累它们自己的历史。低分辨率下的快速平移、动画贴图和细小高光仍可能出现闪烁或残影。高亮文字和硬边像素风建议对照回退方案。

`samples: 1` 为低开销时间重建。指定 2 或 4 后，原生连续画面可以同时使用多重采样。渲染器在不透明物体的轮廓内保留各覆盖样本的运动和深度，选最近的有效表面进行重投影，减小抖动范围并限制运动区域内孤立的高光。OpenGL 在单采样目标中合成玻璃和水面。[D3D12](native-gpu.md#运动和重放) 对玻璃模型和水面也做多重采样。需要更清楚的金属边缘时，先比较 `temporalSharpness: 0` 和默认值。时间重建生效时停用 FXAA。

混合采样会增加显存带宽和占用。以 1600×900、4 倍覆盖为例，较单采样时间重建增加约 99 MiB（OpenGL）或 110 MiB（D3D12）。OpenGL 设备可能协商到其他采样数。用 `stage.samples` 或 `stage.temporal.coverage` 确认每像素的实际覆盖样本数，`stage.temporal.samples` 则记录已经积累的历史帧。场景、显卡或显示分辨率变化后，重新对照[帧时和渲染目标估算](frame-profile.md)。重投影与历史裁剪的背景见 [A Survey of Temporal Antialiasing Techniques](https://www.leiy.cc/publications/TAA/TemporalAA.pdf)。

`resources.gpu.stage.temporal` 另报告重置原因、屏幕抖动（像素）以及跟踪与失效图元数。两份历史每像素共 16 字节，运动数据每个覆盖样本 8 字节。混合采样下运动数据计入多重采样附件，合计开销看 `stage.targetBytes`。用[画面研读](study.md)核对画面，用[帧分析](frame-profile.md)同时比较 `opaque`、`resolve` 和 `temporal`。

## 彩窗和光束

将下面的实体放在窗外或灯具里。局部 −Z 指向照射方向，+Y 指向图像上端。例中绕 X 转 −55°，再绕 Y 转 90°，光束落在左下方的地板上。投影前可用一张分成红绿蓝白四块的 PNG 验证方向。光源和接收面之间需要有光路，若用灯片代替彩窗，请将灯片网格的 `castShadow` 设为 `false`，保留窗框和人物投影。

```json
{
  "id": "rose", "position": [4.5, 7, 5], "rotation": [-55, 90, 0],
  "light": {
    "color": "#fffaf7", "intensity": 1200, "range": 15,
    "cone": 26, "softness": 0.12, "priority": 4,
    "cookie": "assets/glass/rose.png", "shadows": true, "scatter": 0.012
  }
}
```

- `intensity` 控制线性能量，随距离平方衰减，在 `range` 米内平滑衰减到零。`cone` 是半角，取值 0 到小于 90°，零代表点光。边缘从半角的 `1 - softness` 处开始渐暗。
- D3D12 可设 `sourceRadius`（米）控制投影灯面的半径。例如 `{"intensity": 6, "range": 4, "shadows": true, "sourceRadius": 0.06}` 的发光面直径为 12 厘米。遮挡物越靠近接收面，影边越清晰。设为 0 或省略时按 `environment.shadowSoftness` 和灯光范围估算。GL 与 Web 不使用灯面半径。
- 聚光灯可分别开启 `cookie` 和 `shadows`，半角至少 0.1°、范围至少 0.01 米。灯片缩放到 512×512，RGB 从 sRGB 近似还原为线性滤色，透明处完全遮光。图案可随实体的旋转与父级动画运动。关掉网格 `receiveShadow` 可以忽略遮挡，仍能接收图案。每盏开启阴影的聚光灯有独立的 1024² 深度层。
- 点光和聚光灯均可设 `scatter` 控制单次散射，建议从 0.01 开始。零表示关闭。此效果在半分辨率上采样到不透明表面，再按深度合成。它不进入探针烘焙，不模拟多重散射、玻璃折射或透明物体遮挡。小灯前过亮时同时降低强度与散射。所有灯均关闭时不执行该通道。
- 最多 8 盏聚光灯保留投影细节，另有 8 盏灯可参与体积散射。超出时按 `priority` 从高到低、再按相机处估算的亮度取舍。超出投影预算的灯仍可能以普通灯照亮表面。重要投影应保留预算。查看报告 `resources.gpu.stage` 下的 `lightOverflow`、`projectorOverflow`、`volumeOverflow`，配合 `spotShadows` 与 `volumeLights` 调整。

Lua 可用 `c.light3D("rose", {scatter=.02, intensity=860})` 试光。C++ 修改实体的 `Light3D`。运行 `python -B -m tests spotlights` 验证跨端投影方向、颜色、透明滤光、遮挡、动态开关和优先级。方案参考[投影贴图](https://docs.unity.com/en-us/engine/6000.3/manual/lighting-overview/lighting-light-sources/cookies/introduction)、[体积光照](https://bartwronski.com/publications/)和[等角采样](https://diglib.eg.org/server/api/core/bitstreams/2143dfde-e77d-4507-a9fa-c82e529b7bbb/content#page=3)。若境的积分针对点光源附近的视线区间，先裁剪到光锥，再用等角采样降低近光源的噪声。

## 原生点光投影

灯笼、吊灯、火把等向四周发光的物体可用点光源，省略 `cone` 或设成 0。为主灯开启 `shadows` 后，人物、栏杆和墙壁能遮住对应方向的直射光和体积光。发光灯罩如果不透明，会把自己内部的灯完全遮住，通常应单独关闭灯罩的 `mesh.castShadow`。

```json
{
  "id": "lantern", "position": [1.3, 2.4, -1],
  "light": {"color": "#ffca83", "range": 7, "intensity": 35,
            "shadows": true, "priority": 3, "scatter": 0.01}
}
```

Windows GL 4.3 对每盏选中点光使用六个 512² 视图，每面留出四像素滤波边界。每层可排四面，四盏约占 24 MiB 深度纹理，另计静态缓存。灯光移动时六面一起失效。让少数影响轮廓的灯投影，装饰小灯保留直射和泛光即可。点光投影需要 `range` 至少 0.01 米，灯片仅适用于聚光灯。

GL 的 `environment.pointShadowLimit` 是独立预算，整数 0 到 8，默认 4，按灯的优先级和相机处估算的亮度选择。环境中的 `shadows` 只开关太阳阴影。Web 仍绘制点光，省略其阴影。GL 灯光统计提供 `pointShadowSupported`、`pointShadowSize`、`pointShadowLimit`、`pointShadows`、`pointShadowOverflow`，最后一项包括不支持时被略过的投影请求。D3D12 使用[光追阴影](native-gpu.md#光追阴影)，投影灯数量不受此预算限制。

用 `python -B -m tests point_shadows shadow_refresh` 检查六面、棱角、动态挡板、优先级和整幅重绘对照。六面投影可参阅 [GPU Gems 第 12 章](https://developer.nvidia.com/gpugems/gpugems/part-ii-lighting-and-shadows/chapter-12-omnidirectional-shadow-mapping)，局部光阴影图集可对照 [Unity HDRP 的阴影预算](https://github.com/Unity-Technologies/Graphics/blob/master/Packages/com.unity.render-pipelines.high-definition/Documentation~/Shadows-in-HDRP.md)。若境使用透视深度比较和解析选面，复用聚光灯的深度纹理数组。

## 原生阴影缓存

Windows 的 `gl43` 路径默认启用 `environment.shadowCache`。改为 `false` 可强制完整重绘，便于核对新关卡。在 Web 上，阴影始终按整层更新。配置不改变灯光预算、投影分辨率与滤波方式。

没有变化就保留整层。物体移动、消失或改变剪裁贴图时，更新区域会同时覆盖新旧投影。蒙皮、形态键和风吹顶点会触发更新。投影矩阵变化、深度层重分配或单层超过 16384 个投影图元组会完整绘制。光源优先级决定哪些灯获得投影，选中集合不变时，各灯的深度纹理层保持稳定。

同一盏灯照到大量固定建筑和活动角色时，若固定部分连续三次更新保持稳定，且重绘区域较大，可额外保存固定部分深度。后续更新先恢复受影响区域中的建筑深度，再画剩余物体。每帧最多新增一份，聚光灯每盏约 4 MiB，点光每面约 1 MiB。分配后会复用，关闭缓存可释放这些额外纹理。太阳光级联使用原位更新。思路参考 [Unreal Engine 的阴影失效与静动分离](https://dev.epicgames.com/documentation/en-us/unreal-engine/virtual-shadow-maps-in-unreal-engine)，若境使用常规深度纹理、矩形裁剪和 [OpenGL 同格式图像复制](https://registry.khronos.org/OpenGL/extensions/ARB/ARB_copy_image.txt)。

查看 `resources.gpu.stage.shadowCache`。首张截图常常只有完整绘制，要观察连续帧或在回放里多次捕获。

| 指标 | 含义 |
| --- | --- |
| `reusedLayers`、`partialLayers`、`fullLayers` | 本帧保留、局部刷新、整层刷新的数量 |
| `baseBuilds`、`baseRestores` | 本帧生成及复用的固定投影深度份数 |
| `updatedTexels`、`totalTexels` | 本帧刷新矩形总面积与全部活动层面积，包括从固定深度恢复的区域 |
| `savedCasters`、`savedTriangles` | 相对每层完整绘制省去的投影图元组及三角形数 |
| `cpuBytes`、`gpuBytes` | 缓存中动态数组的容量估计和附加深度纹理的估计字节，后者已计入 `targetBytes` |

运行 `python -B -m tests shadow_refresh` 对照缓存和完整绘制，覆盖静止、运动、删除、翻转、风力、相机、光源排序和存储扩容。结合[帧分析](frame-profile.md)查看实际耗时。刷新面积和绘制次数不等于 GPU 时间。

## 衡量每一盏灯的代价

**D3D12** 在 `resources.gpu.stage` 报告 `lights`、`scatteringLights` 和 `probes`，分别统计局部灯、参与散射的灯和已加载的光照图。`clusters.method` 在 8 盏以内为 `direct`，更多灯时切换 `axes`。此时可查看 `columns`、`rows`、`depth` 和 `bytes`，详见[大量局部光源](native-gpu.md#大量局部光源)。

**GL 预算**

实机报告里的 `resources.gpu.stage.drawnTrianglesWithShadows` 统计主视图、倒影、海面和阴影通道提交的三角形，包含重复绘制。单独查看 `shadowTriangles` 和 `shadowDraws` 评估投影网格的成本。`frustumCulled` 统计各通道中被视锥排除的网格图元组，同一组可能计数多次。

局部光照按 32×18 个屏幕区域、48 层对数深度组织，正交视图使用其中一层。先将灯的球形或扇形范围投影到视图三轴，再按深度层裁剪。透视视图还用包围球排除光锥以外的分区。设计参考 [Clustered Deferred and Forward Shading](https://research.chalmers.se/en/publication/161725) 和 [Bart Wronski 的聚光灯裁剪分析](https://bartwronski.com/2017/04/13/cull-that-cone/)。

| 渲染路径 | 单视图局部灯 | 单区局部灯 | 单视图胶囊 | 单区胶囊 |
| --- | ---: | ---: | ---: | ---: |
| Windows OpenGL 4.3 | 2048 | 64 | 1024 | 32 |
| WebGL 2 | 512 | 16 | 512 | 16 |

Windows 默认 `auto`，按[显卡能力和内存架构](native-gpu.md)选择。可以在 `player.windowsRenderer` 指定 `d3d12` 或 `gl43`，或者用单次命令的 `--renderer` 覆盖。以实绘帧报告的 `resources.gpu.device.path` 为准。

4.3 在 CPU 端生成按优先级排列的深度层候选，再由[计算着色器](https://registry.khronos.org/OpenGL/extensions/ARB/ARB_compute_shader.txt)为每个分区生成灯光和胶囊列表，材质通过[存储缓冲区](https://registry.khronos.org/OpenGL/extensions/ARB/ARB_shader_storage_buffer_object.txt)直接读取。分区列表按需扩容，峰值约 10.34 MiB。Web 在 CPU 上计算两份索引，以纹理传递，每区两个以内的编号直接写入表头，更多编号使用附加表。

`lightUploadBytes` 是本帧所有视图向显卡更新索引和光照数据的总字节数，不含阴影深度图或彩窗纹理。分区计数以最后绘制的主视图为准。4.3 的 `gridLights` 包含通过粗筛的灯，`clusters.peakLights` 是精筛后最拥挤分区的灯数，包含因预算舍弃的灯。用 `droppedSources` 和 `droppedLightLinks` 区分总容量与单区超限，`lightOverflow` 是两者之和。同一盏灯可能在多个分区超限。胶囊对应 `peakContacts`、`droppedContacts`、`droppedContactLinks` 和 `indirectOverflow`。先检查有效范围，再为主光指定优先级。用 `python -B -m tests native_lights` 实测设备上的路径选择、分配边界与优先级。

静态几何用局部包围盒做平面测试。蒙皮模型在导入时记录每根关节影响的顶点范围，每帧用实际姿势变换、合并，主视图、镜面和每个光源复用这组范围。要保证包围盒覆盖混合后的位置，骨骼权重必须非负，总和大于零。引擎会归一化权重。

## 在狭窄空间布置第三人称镜头

先用 `CameraBoom` 从角色胸口向预期机位做球体扫掠。贴墙时，把视线方向加到实际机位上来确定 `camera.target`，避免镜头缩回后突然转向。再给可能遮挡镜头的角色或前景叶片设 `mesh.nearFade`。若值为 1.4 米，表面到机位的距离小于 0.7 米时完全消失，0.7 到 1.4 米间以屏幕网点过渡，超过 1.4 米正常显示。默认零表示关闭。

距离按片元测量，骨骼动画、长武器和大物件均按实际表面处理。阴影和镜中倒影保留。拾取和材质调试以一半覆盖率为界，避开逐像素交错的网点。大面积平面淡出会看见规则网纹，优先用正确的碰撞形状限制机位。

细柱和枝叶可以开启 [mesh.cutaway](motion3d.md#保持人物可见)，按相机到主体的视线淡出。它也适用于同批次中只有一部分挡住主体的实例。只有相机和网格同时启用时才生效。

贴墙时，按表面淡出可能先隐去角色面部，再露出眼球内部。给独立角色设置 `mesh.nearFadeHeight` 可以让所有材质按同一覆盖率淡出。例如脚底为原点的角色可用 `"nearFade": 0.88, "nearFadeHeight": 1.75`。引擎把模型局部原点到 (0, 1.75, 0) 的线段变换到世界，按机位到这段轴线的最短距离计算淡出。距轴线 0.44 米以内时整个角色消失，0.88 米以外完整显示。高度为零时仍按片元处理。`.instances` 共享网格使用片元模式。

若身体会离开控制器的位置，例如后退坐上长椅、钻进载具，可加 `"nearFadeNode": "Pelvis"`。此时线段的**中点**跟随指定动画节点，长度仍用 `nearFadeHeight`，方向沿实体的局部 Y 轴，骨盆侧倾不改变这条轴的方向。D3D12 使用当前显示子帧的骨骼位置。需要正的轴长和有效的 glTF 节点，主模型与独立 LOD 共用节点名。绑定点只影响近景淡出，镜头跟随、实体位置和碰撞仍由游戏控制。

## 角色与地面之间的柔和阴影

OpenGL 与 WebGL 可在 `mesh` 上添加 `occluders`。每个胶囊的两个端点独立跟随指定的 glTF 节点，可用唯一名称或 `"#序号"`，`a` 和 `b` 是各自局部坐标下的偏移。省略节点名时使用实体坐标。以下例子要求模型里有 `foot.R`、`toe.R` 两个挂点。

`validate` 会按主模型检查挂点。编号来自 glTF 的 `nodes` 数组，可以用 `asset model 文件.glb --nodes --json` 查看。D3D12 开启光追环境遮蔽时使用实际几何，蒙皮角色按当前姿势参与，`occluders` 不额外叠加。

```json
{
  "model": "assets/dancer.glb",
  "occluders": [
    {"nodeA": "foot.R", "nodeB": "toe.R", "b": [0, 0.03, 0], "radius": 0.09, "strength": 0.95},
    {"a": [0, 0.8, 0], "b": [0, 1.3, 0], "radius": 0.27}
  ]
}
```

原理是按接收面法线和胶囊最近点估算被遮住的环境光，能在屏幕外或暗处给地面留下一层柔和的阴影。半径按实体三轴缩放中的最大值计算。半径为正，强度在 0 到 1 之间。两端重合时是球体。随动画混合时，渲染器复用蒙皮当前姿势，无需另做一次碰撞检测。它只影响接收阴影的 PBR 表面上的间接光，不影响直射光、发光体或天空。

一般每只鞋一个，膝盖上方一至两个。靠近关节处过黑时减弱 `strength` 或减小半径。实体关闭 `castShadow` 或切换到远处简化模型时，胶囊停止参与。一个网格最多 64 个，视图及分区上限见上表。查看 `stage.indirectShadows` 与 `indirectOverflow`。此近似针对柔和的环境遮蔽，参考[胶囊阴影](https://dev.epicgames.com/documentation/en-us/unreal-engine/capsule-shadows-in-unreal-engine)。

## 地面与镜子

需要看到正在移动的人物倒影时，在参与反射的材质槽内设置 `mirror`。Windows DXR 会从实际表面追踪倒影，适用于地板、车身和曲面。GL 路径还要在 `environment` 设置共享反射面。下面的场景可用于从上方观察一块抛光地板。

```json
{
  "name": "镜厅",
  "environment": {"mirrorPoint": [0, 0, 0], "mirrorNormal": [0, 1, 0], "mirrorScale": 0.5},
  "entities": [
    {"id": "floor", "position": [0, -0.1, 0], "scale": [10, 0.2, 10],
     "mesh": {"model": "@cube", "roughness": 0.18, "metallic": 0.5, "materials": {"*": {"mirror": 0.9}}}},
    {"id": "lamp", "position": [0, 1, 0], "mesh": {"model": "@sphere", "color": "#ffa752", "emissive": 2}}
  ]
}
```

**DXR** 将材质 `mirror` 与全局 `reflections` 分别按粗糙度衰减，再取较强的一项。这里地板的倒影比例为 0.9，其他物体沿用默认全局强度 0。全局改为 0.5 时，这块抛光地板仍为 0.9。共享平面的朝向、位置和分辨率对 DXR 都没有影响。适用表面和设备要求见[真实几何反射](native-gpu.md#真实几何反射)。

**GL** 使用一个共享平面。

- 通过世界坐标中的一点和朝向相机一侧的法线确定反射面。竖直镜子可以用 `[0, 0, 1]`，让镜面朝 +Z。相机在背面时跳过这一遍渲染。多个共面网格可共用同一幅倒影。让实际反光表面和数学平面对齐，避免物体底部出现缝隙。
- `mirrorScale` 是长宽相对屏幕的比例，0 关闭，1 全分辨率。开销包括一次场景重绘、深度和颜色贴图、逐级缩小。通常从 0.5 开始测试。每帧查看 `stage.reflectionDraws` 和 `stage.targetBytes`。镜头序列平滑移动平面点和法线，在关键帧切换分辨率。
- 材质的 `mirror` 在 0 到 1 之间，决定用多少实时倒影替代环境镜面反射。金属度、观看角度、法线、粗糙度仍会影响实际表现。粗糙度对应的模糊在屏幕空间近似，斜面上的法线扰动限制在画面的 ±4.5%。镜像通道只绘制天空与不透明网格，在平面正面一厘米处裁切，避免反复绘制自身。不含屏幕空间效果、透明网格或递归镜像。海面的反射单独计算。

## 让金属映出近处的物体

调节潮湿的石砖、光滑的金属或弯曲的盔甲时，可在场景的 `environment` 中设置动态反射。Windows DXR 可以追踪相机画面以外的物体，GL 4.3 从当前画面追踪。四项都可用 `c.environment({...})` 调节或通过镜头序列插值。

```json
{
  "reflections": 0.85,
  "reflectionDistance": 35,
  "reflectionThickness": 0.15,
  "reflectionRoughness": 0.56
}
```

| 参数 | 取值及效果 |
| --- | --- |
| `reflections` | 全局强度，0 到 1。默认 0，保留材质单独启用的倒影 |
| `reflectionDistance` | 射线的最大世界长度，正数，默认 35 米。远端逐渐回到环境光 |
| `reflectionThickness` | 仅用于屏幕空间搜索。射线与相机深度表面的允许误差，正数，默认 0.15 米。细栏杆或薄物体后方拖出长倒影时调低，倒影破碎时试着调高 |
| `reflectionRoughness` | 全局反射的粗糙度上限，0.1 到 1，默认 0.56。调低可减少追踪开销。单独指定的 DXR 材质倒影采用自己的粗糙度衰减 |

查看 `resources.gpu.stage.reflections`。`method` 在关闭时也能区分 `dxr` 和 `screen`。`requested` 表示本帧请求了动态反射，`supported` 表示设备支持，`enabled` 表示实际生效，`targetBytes` 统计专用渲染目标字节数。DXR 另报 `materialMirrors`，即本帧提交的带倒影材质且接受光照的不透明绘制批次数。全局为 0 且有此类材质时仍会请求反射，排查时也要查看材质槽和模型内置的 `mirror`。

**屏幕空间反射**按距离和表面方向过滤反射光，仅替代未使用平面镜的镜面分量。天空、透明材质、水面、粒子和界面不参与追踪。背面、遮挡后和屏外没有完整信息，靠近屏幕边缘的反射会衰减。细小高光和遮挡交界仍可能抖动，可配合时间抗锯齿。严整的镜厅建议使用上面的共享平面镜。

分辨率过高导致分层深度数据超过设备单个存储块上限时，屏幕空间反射不启用。GL 帧分析中的 `reflectionGrid`、`reflectionTrace` 和 `screenReflections` 分别记录准备、追踪与过滤合成。多重采样会增加着色和显存成本。可用 `python -B -m tests reflections` 对照平面镜、球面、抛光与粗糙面、材质边界和动态物体。

实现参考 [McGuire 与 Mara 的屏幕空间射线步进](https://jcgt.org/published/0003/04/04/paper.pdf) 与 [AMD 的层次深度搜索](https://gpuopen.com/manuals/fidelityfx_sdk/techniques/stochastic-screen-space-reflections/)。若境用六层深度区间跳过空白区域，在接收面上按反射距离和粗糙度做空间过滤。

## 让薄雾沉到街道

从屋顶望向城市时，常希望保留塔尖和近景，压低街道反差。先把 `fogStart` 和 `fogEnd` 放到远处，让远景过渡到地平线。在 `environment` 中加入随海拔变化的一层雾。

```json
{
  "mistHeight": -11.7,
  "mistDensity": 0.0168,
  "mistHalfHeight": 3.81,
  "mistColor": "#726386",
  "mistSun": 0.19
}
```

`mistHeight` 是以米计的参考世界 Y 坐标。在这个高度上，水平看 60 米的透射率约为 `exp(-0.0168 × 60) = 36.5%`。每升高 3.81 米，消光系数减半。下降时加倍。调整 `mistHalfHeight` 控制雾层的厚度，下限为 0.001 米。把 `mistDensity` 设为 0 即可关闭。默认消光为 0、参考 Y 为 0、半高为 6 米、雾色为 `#a8b6cf`。

`mistSun` 从 0 到 1，控制面向主光时额外散入的光，默认 0.12。夜景过亮时先减小它。所有五项均支持镜头序列。换景时可以只改高度和雾色，例如让谷底的雾带在日出时下沉。美术参数的选择参考了 [Epic 对高度雾的说明](https://dev.epicgames.com/documentation/en-us/unreal-engine/exponential-height-fog-in-unreal-engine)，这里使用米和半高。

引擎按视线上两端的高度解析积分，近水平视线使用级数求极限。天空按相机远平面和 `fogEnd` 中较近的距离收束。正交镜头逐像素取平行射线，镜中从反射平面开始累计，避免把眼前的雾加两次。遮蔽、粒子和局部光束也随视线的透射率衰减。均匀水平层不模拟局部涡流、阴影遮挡雾内日光或多次散射。想要局部照亮空气时仍可使用灯上的 `scatter`。

## 环境光照

场景里的铜壶、釉面和抛光石材，最容易从倒影看出周围的明暗。准备一幅 2∶1 的等距柱状全景，图像上方朝天，画面中心是 −Z，右侧四分之三处是 +X。用未做色调映射的 Radiance RGBE 文件保留窗外和灯具的高亮。也可以用 PNG 或 JPEG 草拟色彩，命令会将 sRGB 转到线性空间。

```powershell
python ifscape.py asset ibl .\art\window.hdr --out .\assets\light\window.ibl --size 128 --samples 192 --json
```

工作包中用 `Ifscape.Cli.exe` 替换 `python ifscape.py`。烘焙需要 NumPy 和 Pillow，运行时与 `validate` 不依赖它们。输入最大 8192×4096，HDR 支持 `-Y +X` 行序的原始或现代分通道 RLE。源图上的曝光保留原样，`--exposure` 另加 −24 到 24 档。输出须为 `assets/` 下新的小写 `.ibl` 文件，重复执行请选择新文件名。

## 直接采集关卡光照

也可以从实际游戏的指定时刻生成一张图。在房间中央放一个空实体 `hall`，先留空它的 `probe`，以便在还没有 `.ibl` 文件时启动游戏。此处的 `player` 是要从倒影里移除的角色实体。

```powershell
python ifscape.py bake . --anchor hall --exclude player --frames 60 --out light/window.ibl --preview .\hall.png --json
```

采集运行在 Windows 测试播放器上，结果可同时用于 Windows 和 Web。用 `--scene` 选关卡，`--script` 提供回放，`--frames` 在回放结束后再推进若干步。支持 `--at 0 2.5 -4` 代替 `--anchor hall`，按世界坐标轴取景。锚点使用实体的实际世界坐标与朝向，避免镜像或剪切。返回的 `capture` 记录了采集帧、位置、场景名和采样面宽。

播放器复制该时刻的世界，移除 `--exclude` 所指定的整棵子树，可重复此选项。现有局部探针不参与采集，远景环境仍然生效。每个方向采集一张两倍面宽的线性 HDR 图，不推进游戏，不含界面、粒子、尾迹、屏幕空间遮蔽、泛光和相机调色。镜面最高精度级直接从六个面降采样，其余级别重新积分。`--preview` 仅供查看方位、亮斑和穿墙情况，使用简单色调映射，与游戏最终调色不同。

在具有 DXR 1.1 的显卡上加 `--renderer d3d12` 可直接追踪场景几何，适用于 `.ibl` 和下节的 `.irradiance`。显式配置 D3D12 的游戏也会选择这条路径。它采集最近的不透明或镂空表面、灯光、天空、远景贴图，忽略半透明、水和体积云。选 `--renderer gl43` 可用光栅化采集。两种结果均可离线使用，采样、过滤和阴影有差异。

相对的 `--out` 路径从工程 `assets/` 开始，允许写明 `assets/` 前缀。预览路径相对于当前目录。两个文件都需要新路径。若更改房间装饰后重烘焙，可指定另一个版本名，查看预览后再改场景的 `map`。完成后在引擎仓库用 `python -B -m tests probes` 可复验六个自发光面、旋转锚点、排除项和跨端材质图。

## 让角色经过不同的反射光

彩窗的直射光落在地毯上，旁边白墙和走过的人物也该染上一点颜色。可在 Windows D3D12 或 GL 4.3 上烘焙一组固定位置的漫反射采样点。它们覆盖世界空间，刚体和蒙皮角色沿路逐像素取样，无需第二套 UV。金属反射继续由全景、局部反射探针和镜面承担。

在房间的工程目录执行。先不要在场景里引用尚未生成的文件。示例房间长宽约六米，地板位于 y = 0，角色实体名为 `player`。

```powershell
python ifscape.py bake . --at -2.8 0.5 -2.4 --grid 8 3 7 --spacing 0.8 0.9 0.8 --exclude player --bounces 2 --out light/room.irradiance --preview room.png --json
```

`--at` 给出首点世界坐标，`--grid` 给出 X、Y、Z 三个方向的点数，`--spacing` 为相邻点之间的米数。末点是首点加上各轴的「点数减一」乘以间距。每轴 1 到 128 点，总数上限 8192，间隔 0.025 到 100 米。首点坐标每轴绝对值不超过十万米。建议让首层离开地板约半格，沿窄墙两侧布点，避开封闭实体内部。预览按 Y 从低到高排列水平切片，X 向右、Z 向下，色块显示球面平均入射光。强光靠近接收面或墙很薄时应缩小间距。

把以下字段加入同一场景的 `environment`，移动相机和角色核查效果。也可用 Lua 的 `c.environment` 或 C++ 的 `world.environment`。

```json
{
  "irradiance": "assets/light/room.irradiance",
  "irradianceIntensity": 1,
  "irradianceBlend": 1,
  "irradianceBias": 0.06
}
```

- `irradianceIntensity` 在 0 到 64 之间调节已经烘焙的能量。`irradianceBlend` 从 0 到 1 逐渐取代原有环境漫反射，设为 0 可对照片。光场外半格到一格之间逐渐过渡回环境光。去掉文件引用即可停用。
- `irradianceBias` 取 0 到 0.5，按最短格间距的比例沿接收面法线偏移查询点。先试 0.06。偏移太小可能让墙角变黑，过大会让几何边缘跨入另一间房。
- `--size` 每面可选 16、32、64 像素，默认 16。D3D12 在八面体方向图内分层采样，每点每轮分别发射 1536、6144、24576 条主射线，按立体角加权。在报告的 `capture.rays` 查看总数，`capture.elapsedMs` 只含引擎内采光阶段，首次有创建管线开销。小光源随视角闪烁地落入不同采样点时再提高。`--bounces` 为 1 到 4，默认 1。第一轮记录天空、自发光、无光照材质和受直射光照亮的漫反射面，每多一轮读取前一轮完成的整张光场。`--exposure` 在最后一轮之后调整，额外 1 档使能量翻倍。时间较长时加大 `--timeout`。
- 所有视角固定在同一回放帧，使用同一组阴影。采集高细节不透明和镂空表面，忽略艺术环境补光、已有局部探针与光场、反光高光、半透明、水、粒子、界面、后期。使用 `--exclude` 排除可动角色、携带灯和开关门，可多次指定。分区关卡先通过回放载入需要的区域。光场不会随门、灯或天气实时改变，场景当前可指定一个轴对齐规则网格。
- Windows 的 D3D12 与 GL 4.3（至少三个片元着色器存储块）均可读取。D3D12 的 DXR 镜面和水面会读取命中点的漫反射光照。Web 沿用原有环境照明。渲染报告的 `stage.irradiance`、研读记录的 `counts.irradiance` 标明是否支持、请求、启用以及当前网格与常驻显存。每点 1168 字节，文件另有 48 字节头。多张已加载的光场分别占用内存和显存。

若境用九项球谐保存低频光照，并用 16 × 16 八面体方向图保存距离和距离平方的平均值。每像素最多取八个相邻点，按朝向和距离方差抑制穿墙漏光。此近似仍可能在薄墙、细小遮挡物和极亮的间接光之间出错。可见性插值参考 [Majercik 等的辐照度场论文](https://jcgt.org/published/0008/02/01/)，动态物体使用预计算照明的制作思路可对照 [Unreal 体积光照贴图](https://dev.epicgames.com/documentation/unreal-engine/volumetric-lightmaps-in-unreal-engine?lang=en-US)。用 `python -B -m tests cli.irradiance irradiance` 在 D3D12 上复验白炉、红蓝双室、薄墙、移动接收体、光场切换和动态反弹。

### 排查穿墙串光

D3D12 烘焙和实时光场会尝试把落入墙内的采光点移向最近的空处。烘焙结果的 `relocated` 和 `inactive` 分别为已移动和停用的点数，`capture.rays` 只计有效点的采光射线，`capture.placementRays` 单列找出口用的射线。两种 Windows 渲染器都能按新位置读取烘焙光场。GL 4.3 自身烘焙仍按原始网格采光。

在原生开发版的 `observe` 请求中同时传 `lightingStats:true` 和 `lightingLayout:true`，可检查 `lighting.irradiance.adjustments`。每行依次记录当前网格中的索引（X 最快）、相对原格点的 X、Y、Z 位移（米）和是否停用。只列出有调整的点。只在检查布局时请求这项，它会等待画面并从 GPU 读回光场。

重定位适合闭合单面墙体。双面薄片、镂空叶片和透射材质不用于判断实体内部。墙角相交、有开口或法线反向的几何、探测范围内都找不到出口的厚实体仍可能漏光。先看采光点分布，调整原点和间距，尽量让门两侧都有可用采样点。

## 让反弹光跟着灯和门移动

为带 DXR 1.1 的 Windows D3D12 游戏配置 `environment.diffuseGI`。下例覆盖房间内地板以上的三层空间。在 Lua 中可以用 `c.environment({diffuseGI=false})` 关闭。启动或更换网格时先算两轮反弹，之后每个渲染帧更新一次，光照随遮挡和明暗变化逐渐收敛。

```json
{
  "diffuseGI": {
    "at": [-2.8, 0.5, -2.4],
    "grid": [8, 3, 7],
    "spacing": [0.8, 0.9, 0.8],
    "response": 0.18
  },
  "irradianceBlend": 1,
  "irradianceIntensity": 1,
  "irradianceBias": 0.06
}
```

- 网格单位和上限同 `bake --grid`。默认固定在世界坐标。让采样点尽量处于空地，门扇两侧都要留点。角色和道具会改变反弹光。在同一场景指定 `irradiance` 时，实时网格优先。GL 4.3 可以单独使用这张静态光场。混合强度为零时暂停更新并释放实时光场缓冲。
- `response` 为 0 到 2 秒，默认 0.18。它控制稳定时旧采样的权重降到约一成所需时间。突然熄灯、变色和新遮挡会更快响应。设为 0 会增加噪点。金属反射和发光本体依然由相应材质控制。镜面高光、混合透明、水面和粒子不参与反弹。
- 每轮每个有效点追踪 256 条主射线，再根据命中位置计算遮光和灯光。用 `benchmark --profile` 看 `diffuseGI` 的 GPU 时间，`study --history 16` 查看稳定后的画面。报告的 `stage.irradiance.rays` 表示本轮采光预算上限，含停用点预留的份额，排除位置检查和二次射线。`gpuBytes` 不含场景共用的加速结构。静态画面和独立截图只有两轮采光，亮度可能低于长期稳定的画面。
- 小而亮的灯、移过取样点的薄物体、近乎全白的高反射房间仍可能出现闪烁、漏光或滞后。先在需要改变光照的空间布点，用 `irradianceBlend` 和烘焙方案对照，再增加覆盖范围。

### 沿街道和地形移动

沿地面走动时可以让光场在水平方向跟随相机看向的点。下例在地面以上固定四层，静止时每轮更新约四分之一。

```json
{
  "diffuseGI": {
    "at": [0, 0.5, 0],
    "grid": [25, 4, 25],
    "spacing": [1.5, 1, 1.5],
    "scroll": "xz",
    "period": 4
  }
}
```

- `scroll` 默认为 `"fixed"`。`"xz"` 和 `"xyz"` 让选中的轴随 `camera3d.target` 整格移动，使网格中心靠近目标。`at` 固定世界格点的排列，未选的轴从这里起算。高差大的山路可以选 `"xyz"`。过肩相机把目标放在角色附近，避免把光场中心移到视线尽头。
- `period` 为 1 到 8 的整数，默认 1。旧点分组轮流计算，保留原地的颜色与遮挡。新进入的点立即采光，瞬移到完全不重叠的范围会重算两轮。高速移动时开销上升，远处变化剧烈的灯和门也可能晚几帧反映到墙上。格子最外圈会渐变回环境光，建议让主要可见区域落在内部。
- `stage.irradiance.origin` 为当前第一个点的世界位置。`offset` 是相对 `at` 的累计格数，`shift` 是最近移动的格数，重建时清零。`retained` 为与上次重叠的点数，`updated` 是本轮采光点数，包含需要刷新的旧点。用 `rays` 检查双轮初始化与快速位移的成本。

## 先观察单一光源

将以下对象放入场景的 `environment`。先关掉直射光和泛光，确认高光与背景中的窗户对齐，再逐渐加入太阳、灯和雾。光照图中的太阳本身不会产生阴影，若另设太阳投影，宜在全景中压低日盘能量。

```json
{
  "ibl": "assets/light/window.ibl", "iblIntensity": 1, "iblRotation": 0,
  "iblBackground": 1, "intensity": 0, "shadows": false, "bloom": 0,
  "samples": 4
}
```

- `iblIntensity` 线性缩放环境辐亮度。独立的 `exposure` 控制最终相机曝光。
- `iblRotation` 将背景与照明一起绕 Y 轴旋转，单位为度。+90° 使原来位于 −Z 的窗移向 −X。
- `iblBackground` 控制全景在天空背景中的可见比例，默认 0。体积云仍可叠加，设 `clouds=0` 可只看背景。
- `ibl` 为空时，场景使用半球环境光。接入光照图会替换该项。直射、局部灯、模型自发光、雾、遮蔽与相机效果仍然生效。
- [镜头序列](motion3d.md)可插值强度、角度和背景权重。文件名在目标关键帧处切换。用 `preload` 提前加载下一站的图。

## 局部反射和混合

把实体放在全景拍摄点，旋转使其朝向与拍摄时一致。以下探针覆盖宽 8、高 5、深 12 的体积，最后 0.8 米平滑过渡到外围光照。

```json
{
  "id": "hall", "position": [0, 2.5, -4], "rotation": [0, 30, 0],
  "probe": {
    "map": "assets/light/window.ibl", "size": [8, 5, 12],
    "intensity": 0.84, "fade": 0.8, "projected": true, "priority": 2
  }
}
```

`projected` 默认开启，按反射线与房间包围盒的交点采样，能缓解平移相机时墙面反射随视点一起滑动。开阔场地可关掉。体积继承实体变换，避免由非均匀缩放与子节点旋转造成的剪切。相同优先级的探针按权重混合，较高优先级先占用权重，余量传给下一级和远景。每个 glTF 图元最多选两个相交体积，先比较优先级，再比较中心距离。横跨多间屋的地板应按房间分开。形状细长、离开绑定姿态很远的骨骼几何体也要注意包围球筛选。

```lua
-- 在 start、update 或 afterPhysics 中运行
local hall = c.probe3D("hall")
if hall then
    c.probe3D("hall", {intensity=0.75, fade=1.2})
end
c.environment({iblRotation=25})
```

C++ 用 `world.environment.ibl` 和实体上的 `std::optional<Probe3D> probe`。Lua 查询缺省值返回 `nil`，新增时要带 `map`，传 `false` 移除。隐藏探针实体会停用其贡献。静态反射不会跟随移动人物或开关门更新，水面另有平面反射。

## 分辨率、预算和验证

边长可选 16、32、64、128、256、512。单图约占 `64 × 边长²` 字节的半浮点立方体纹理，加上全局共享的 16 KiB 积分表。128 是约 1 MiB，256 是约 4 MiB。文件也保留一份积分表。调高 `--samples`（16 到 4096）可减轻小而明亮的灯在粗糙表面的噪点，文件大小不变。实际开销还包括进程中的文件缓存。渲染报告的 `stage.probeCount`、`probeBytes`、`probeVolumes` 分别给出已上传图数、纹理字节估计及本帧有效体积数。

烘焙器为漫反射保留三阶共九项实球谐，预乘余弦核及 1/π。镜面使用 GGX 重要性采样、按粗糙度分级的预滤波和高度相关 Smith 可见性积分，加入多次散射能量补偿。大面积明暗断层仍可能出现球谐振铃。运行 `python -B -m unittest tests.cli.test_ibl` 检查白炉、三轴渐变、立方体方向、文件和场景诊断。设计参考 [Filament 光照模型](https://google.github.io/filament/Filament.html)、[盒投影](https://docs.unity3d.com/ja/current/ScriptReference/ReflectionProbe-boxProjection.html)、[OpenGL 立方体约定](https://registry.khronos.org/OpenGL/specs/gl/glspec46.core.pdf#page=275) 与 [Radiance 文件格式](https://radsite.lbl.gov/radiance/refer/Notes/picture_format.html)。
