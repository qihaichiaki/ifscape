# Windows 高性能绘制实验

[风格化渲染](illustration.md)介绍按材质着色、轮廓深度、云海分色，以及主光穿过场景形成的光束。

Windows 的 `auto` 会优先在具备 DXR 1.1 的独立显卡上使用 Direct3D 12。用同一份工程、同一条输入回放检查画面和耗时。设备需支持 D3D12 特性级别 12_0、资源绑定层级 3 和 Shader Model 6.6。构建时会[用 Windows SDK 的 DXC 编译着色器](build.md)，玩家端无需安装开发工具。

```powershell
$p = "templates/locomotion"
python ifscape.py inspect $p --renderer d3d12 --frames 1 --select /resources/gpu/device --json
python ifscape.py study $p --renderer d3d12 --script "$p/tests/course.json" --at 1,60,121,160 --out "artifacts/dx-course"
python ifscape.py benchmark $p --renderer d3d12 --profile --warmup 36 --frames 180
python ifscape.py run $p --renderer d3d12
```

固定交付路径可在 `game.json` 的 `player` 中设置 `"windowsRenderer": "d3d12"`。显式选择后设备不足会报错。也可显式选择 `gl43`。Web 独立选择 WebGL 2。

自动模式按 [DXGI 高性能顺序](https://learn.microsoft.com/en-us/windows/win32/api/dxgi1_6/nf-dxgi1_6-idxgifactory6-enumadapterbygpupreference)检查硬件适配器，优先选择满足上述要求且支持内联光追、使用独立显存架构的显卡。若没有合适的设备，使用 OpenGL 4.3。在某些核显上，光追功能齐全但每帧成本很高。显存架构是保守的初选条件，交付前还需在目标设备上实测。设备选定后的绘制错误会直接报告。

测试版和开发版可在单次进程环境中设 `IFSCAPE_D3D12_ADAPTER=1` 限制 D3D12 枚举到第二块适配器，加 `--renderer d3d12` 测试该卡。正式版忽略此变量。索引取决于驱动和系统，勿写入工程。变量不影响 OpenGL 驱动选择显卡。实绘报告中的 `device` 记录请求与实选路径，D3D12 另有 `adapterIndex`、`unifiedMemory`、`rayQuery` 和 `dedicatedMiB`。

## 看懂运行数据

用 `inspect --renderer d3d12 --render --frames 1 --select /resources/gpu/largestTexture` 查看已上传贴图中像素数最多的那一张的宽高和同尺寸贴图数量。按第 0 级 mip 的像素数比较，面积相同时优先取较宽的尺寸。多个材质复用同一张贴图只计一次。OpenGL 也提供这项统计。设备支持的最大边长另见 `device.maxTextureSize`。

Windows 的 D3D12 材质路径支持 8192 × 8192 的 PNG，包括 GLB 内嵌图。保留源文件时可直接嵌入原始字节。未启用 BC7 时，一张这样的 RGBA8 贴图首级占 256 MiB，连同完整 mip 链约占 341 MiB。可结合 `textureBytesEstimate` 和 `memory.textures` 检查资源用量。开发版反馈对照截图的 4096 像素上限仅用于该截图流程。

模型解码、动作求值、地形、实例文件、光照探针、文字排版和截图编码由引擎共用。D3D12 将几何和实例留在显存，使用[动态资源索引](https://microsoft.github.io/DirectX-Specs/d3d/HLSL_SM_6_6_DynamicResources.html)、反向深度和线性 HDR。显卡按视锥和距离筛选每个实例，再[生成并执行绘制参数](https://learn.microsoft.com/en-us/windows/win32/direct3d12/indirect-drawing)。半透明物件先按远近排序。

载入场景时，大于一页的预加载批次在 GPU 复制完成后立即归还上传缓冲。这样大纹理的回收成本计入载入时间，避免在前几帧轮换缓冲时停顿。可见的 D3D12 窗口在模拟计时开始前绘制初始场景并建立交换链。正常绘制和流式加载仍然异步提交。

不同 GLB 即使改过名称、层级或材质，也可以复用相同的顶点、索引与内嵌图片。几何按解码后的数据及分段布局匹配，图片按原始编码匹配。内容标识由 [Windows CNG](https://learn.microsoft.com/en-us/windows/win32/api/bcrypt/nf-bcrypt-bcrypthash) 生成。路径、材料、动画和编辑目标分别保留。分区回收时，最后一个使用者离开后才回收对应的几何和静态光追加速结构。

快照里的 `stage.modelCount` 统计模型名，`geometryPages` 统计独立的模型缓冲区，`geometryBytesSaved` 是省下的几何数据量。实际分配和对齐看[显存诊断](frame-profile.md)。角色使用相同几何且本帧整套骨骼矩阵逐字节相同时，可在角色局部坐标下共享一份变形加速结构。世界矩阵、颜色与各自的时间进度仍独立。世界风动、变形目标和地形过渡保留独立求值。用 `stage.dxr.sharedPoses` 查看本帧省下的构建次数，按网格分段统计。

在 `/resources/gpu/stage` 中，`drawCandidates` 是分组前的图元提交数，`placementCandidates` 是待筛选的实例数，`placements` 是实际通过的实例数，`triangles` 是提交光栅化的三角形数。`indirectPasses` 统计命令列表调用，不能直接和其他后端的逐项绘制次数相比。交互时使用最近完成的可见性计数，可能滞后几帧。帧剖析的 `visibility` 包括实例剔除和间接指令生成。

[分簇静态模型](lod.md)用 [meshoptimizer 1.3 的层次构建器](https://github.com/zeux/meshoptimizer/blob/v1.3/demo/clusterlod.h)预计算相互依赖的简化分组。GPU 在共用的分组边界上比较两级投影误差，再对入选几何簇进行视锥和遮挡测试。同一图元的近端和远端可采用不同细节。阴影射线从简化面出发时，根据当前级误差在实际表面法线上的投影修正起点。

`clusterCandidates` 统计各级候选总量，`clusterCapacity` 扣除了不可能同时入选的互斥簇对，`clusterDraws` 是[在 GPU 上合并相邻索引段](https://microsoft.github.io/DirectX-Specs/d3d/HLSL_ShaderModel6_5.html)后的间接指令数，`clusterTriangles` 已包含在 `triangles` 里。用 `tests/visual/clusters.py` 对照原网格和多种距离下的剪影、阴影与反射。特别薄的夹层和高反差的高光应单独试镜。

在装有 Windows 图形工具的机器上，可仅为调试进程设置 `IFSCAPE_D3D12_DEBUG=1`，设为 `2` 再启用 GPU 验证。若出现 `device.validationLimit`，表示调试层在间接指令修改索引缓冲或根绑定后只能部分跟踪资源状态。其他验证错误仍会中止本次运行。正式包忽略该变量。

## 建筑与山体遮挡

D3D12 默认允许在大批量场景里做遮挡剔除。用 `environment.occlusionCulling: false` 关闭，便于比较。视锥和距离筛选始终保留。适合有大块近景建筑、地形和密集物件的地图。

若境在当前镜头挑选最多 96 个有足够屏幕面积的不透明网格分段，合计至多 65,536 个三角形。使用真实网格、贴图裁切、变形、淡出覆盖和当前帧的相机抖动生成深度。参考 [GPUOpen 的分层深度测试](https://gpuopen.com/download/gdc-2019-agtd4-high-zombie-throughput-in-modern-graphics.pdf#page=60) 和 [Nanite 的可见性判断](https://advances.realtimerendering.com/s2021/Karis_Nanite_SIGGRAPH_Advances_2021_final.pdf#page=19)。从 4×4 到 256×256 像素，逐层记录最远的深度。待画物体的包围盒必须完全在有效遮挡面之后，任一像素或采样点留有缝隙都会保留绘制。实例批次内的单株植物、半透明物体不作为遮挡源。

小规模场景直接跳过。连续绘制时，如果近期节省的三角形太少，会暂歇八步再试。以前的深度不会用于剔除下一帧的几何。高速移动、新露出的物体和切镜无需等待历史积累。阴影、反射、间接光仍需视野外的几何，因此这项优化主要降低光栅开销。大网格跨越多个房间时建议按空间分段，以缩小包围盒。

帧分析看 `occluders`、`pyramid`、`visibility` 和 `opaque` 的合计变化。快照里的 `stage.occlusion` 显示遮挡源、绘制数、额外显存与暂歇状态。`stage.occluded` 与 `stage.occludedTriangles` 是最近完成的显卡统计，计算的是额外剔除的物件和三角形数。用 `tests/visual/visibility.py` 对比狭缝、移动门、瞬移、正交相机、多重采样和缩放绘制的最终像素。

## 大量局部光源

8 盏以内逐灯处理。更多光源由计算着色器按 16 像素宽的列、16 像素高的行和 64 段对数深度分别生成位图。每个受光点取三者交集，按原顺序处理可能照亮它的光源。没有每个区域只保留前几盏灯的限制。`stage.clusters` 提供分区数量、实际位图大小和分配容量。缩小光源范围可以减少着色成本。大量覆盖全屏的灯仍然昂贵。

反射射线可以命中视锥外的点。启用反射时，另按相机周围的三个世界坐标轴各划分 128 个区间。越靠近相机区间越短，最外的区间一直延伸到无穷远。用 `stage.clusters.reflectedBands` 确认这组分区。大量远处小灯聚集时，仍可能有多余的候选光源。

## 光追阴影

### 自适应光线采样

在大分辨率连续绘制时，可在 Studio「原生连续试玩」勾选「自适应光线采样」，或在场景中设置以下字段。也能用 `c.environment({adaptiveRays=true})` 运行时切换。默认关闭，仅 D3D12 使用。

```json
{
  "environment": { "temporalAA": true, "adaptiveRays": true }
}
```

有可用的时序历史时，先在整个灯面上取一次样本。同一组像素的第一批结果全亮或全暗时停止。遇到不同的遮挡结果或彩色透射，就继续按半径分层取样。渲染区域不超过 2560 × 1440 的像素量时最多 6 次，更高时最多 4 次。这个判断对极细的遮挡物可能有误，运动的细叶仍可能产生颗粒。单帧或历史失效时，柔和阴影沿用完整的 16 次取样。

超过上述像素量且有时序历史时，间接光遮蔽每像素使用 1 条射线。开启自适应后，体积光网格保持宽高比，最多约 52 万个采样点（16∶9 下为 960 × 540）。几何覆盖、材质和画布的分辨率不受影响。若关心细窄光束的轮廓，请核对不同分辨率的结果。

实绘报告中 `resources.gpu.stage.adaptiveShadowTaps` 是自适应模式下的上限，0 表示当前未使用这项阴影策略。另见 `horizonOcclusion.raysPerPixel` 与 `post.scatteringWidth / scatteringHeight`。用相同输入序列比较 `benchmark --profile` 的帧时间，花丛、逆光和水面都值得检查。

### 灯面与遮挡

`environment.shadowSoftness` 缩放日面投影半径和未指定半径的局部灯。局部灯可单独设 [`sourceRadius`](lighting.md)，只改变投影。两者均为 0 时使用单条阴影射线。柔和模式在灯面上取样，连续画面通过时序累积减小噪声，孤立截图使用更多采样。大半径、动态遮挡和极亮灯光会放大颗粒感与耗时。

开启有投射物的太阳阴影或局部灯光阴影，需 `device.rayQuery` 为真，即 [DXR 1.1 内联光线查询](https://microsoft.github.io/DirectX-Specs/d3d/Raytracing.html)。平行光按相机远平面距离追踪。点光和聚光灯按实际距离追踪，所有设了 `shadows` 的灯均可投影，无需划分阴影贴图。单灯成本随照亮的像素增加。

光栅绘制看不到的遮挡物仍可投影。静态网格共享底层加速结构，姿势、形态和地形过渡按当前顶点求值。镂空材质按命中点的顶点色、实例色和原始贴图透明度判定。半透明混合物体可接收阴影，暂不投影。成批植被按相机距离优先更新附近投影和反射。距离淡变的投影在过半时切换。

实例植被按 64 个位置划分空间块。镜像、节点变换、颜色与镂空沿用原始位置。每个动态块在一个底层加速结构内保留多份几何，利用 [DXR 的几何索引和非活动三角形](https://microsoft.github.io/DirectX-Specs/d3d/Raytracing.html)选中正确实例及远近级。当前每帧风动更新上限为 524,288 个顶点、393,216 个三角形和 8,192 个材质实例。放不下整块时选取块内更靠近相机的连续区间。预算以外的投影仍用静态轮廓，远处大幅摆动、切换边界及过于密集的模型可能出现影子偏移。多级或多材质分别计数，含块内被距离剔除的实例。可在 `stage.dxr` 中对照动态 `deformedWindInstances` 与静态 `rigidWindInstances`。

骨骼动画每帧求出精确顶点。姿势相同的角色可共用局部几何。各自运动时，按角色与网格索引保留底层加速结构，依照 [DXR 更新规则](https://microsoft.github.io/DirectX-Specs/d3d/Raytracing.html)原地更新。参考 [NVIDIA 的角色动画建议](https://developer.nvidia.com/blog/best-practices-for-using-nvidia-rtx-ray-tracing-updated/)，每 16 次绘制轮流重建一批，避免大幅形变长期降低查询效率。模型切级或离开场景时只释放对应的区间。`stage.dxr.refits` 是本帧原地更新次数，`skinBytes` 和 `skinCapacity` 分别是角色实际使用量和占用页总容量，单位为字节。

`stage.dxr` 中的 `instances` 为光追实例数，`staticBuilds` 是本帧新建静态网格数，`deformedVertices` 是本帧重新构建的变形顶点数，`tlasReused` 代表整棵实例层次结构复用，`bytes` 含构建时工作区。用 `python -m tests d3d12` 在符合要求的 Windows 设备上核对相机背后的投影。

[分区](partition.md)卸载模型时，只回收该模型的底层加速结构。相邻空闲区间合并后可供下一批几何复用，空页在 GPU 完成后释放。用 `totalBuilds`、`released` 对照累计创建与回收数，用 `staticBytes`、`staticCapacity` 对照使用量与占用页总容量。可运行 `python -B tests/regression/model_stream.py --work <临时工程目录> --reports <报告目录>` 观察穿越两个分区时常驻背景的复用与回程画面。

预取模型时，后台按当前采样数、时序和光线设置创建普通及[扩展材质](materials.md)所需的管线。每次只准备一条，发现混合材质后才准备透明管线。设计参考 [NVIDIA 的管线编译实践](https://developer.nvidia.com/blog/advanced-api-performance-pipeline-state-objects/)。`resources.gpu.stage.materialPipelines` 中 `prepared/used` 记录累计准备和首次采用数量，`waits/waitMs` 统计使用时仍未完成的等待，`built/buildMs` 包括首次开场在内的同步创建。瞬移、临时改变画质和第一次打开新特效仍可能等待驱动。

## 动态漫反射

[在房间里布置光场](lighting.md#让反弹光跟着灯和门移动)后，D3D12 从世界空间发射射线，读取真实材质和灯光，更新距离矩、九项球谐光照和前一轮的反弹贡献。单独烘焙时用更多方向和固定的归约次序。连续帧采用分层的八面体方向采样，按颜色通道估计变化速度。光照剧变时减弱时序平均，连续同向变化时加快响应。反馈采样采用更严格的遮挡判断，减少串色在相邻区域内逐轮扩散。

取样和可见性的设计参考 [Majercik 等的 DDGI](https://jcgt.org/published/0008/02/01/) 和[生产环境的更新策略](https://jcgt.org/published/0010/02/01/)。单个网格覆盖一个区域，尚无多级网格。

重定位参考 [RTXGI 的背面命中判据](https://github.com/NVIDIAGameWorks/RTXGI-DDGI/blob/main/rtxgi-sdk/shaders/ddgi/ProbeRelocationCS.hlsl)。每组从格点沿正负三轴发射六条射线，找出单面实体最近的出口，按对应轴间距归一。移动不超过 0.45 格，超过 0.42 格仍未到达已知出口的点会停用。一格以外的背面须在同一轴的正负方向均命中才判为深埋。八邻域权重沿用规则格点，距离与朝向使用修正位置。超过 0.05 格的突变会放弃原点的时序平均。重定位信息存放在第 3 至 6 个球谐向量的第四分量中（从 0 计数），不参与曝光。

[移动光场](lighting.md#沿街道和地形移动)采用[跟随目标的整格移动](https://github.com/NVIDIAGameWorks/RTXGI-DDGI/blob/main/docs/DDGIVolume.md)。每个格点的射线起点、采样序列和轮换分组都取决于整数世界坐标。当前轮投射时按上一轮的网格原点读取间接反弹，写入新位置对应的缓冲区。距离矩、照度及其变化率一起保留，未重叠的格点不使用旧值。

## 间接光遮蔽

同时设置 `horizonOcclusion: true` 和正数 `ambientOcclusion` 可以增强墙角、手指和道具接触面的立体感。`occlusionRadius` 以米为单位，建议从角色鞋长到两倍鞋长起调。D3D12 使用 DXR 1.1 的短射线，屏幕外的投影物也能遮蔽间接光。直射光、发光分量、无光照材质、半透明接收面和 UI 保持原值。

深度预绘同时输出几何法线和着色法线。第一帧每个着色点发 10 条射线，持续时序重建时发 2 条。沿表面平面与法线去噪，动态细节仍可能出现颗粒。可参考 [Microsoft 的实时遮蔽样例](https://github.com/microsoft/DirectX-Graphics-Samples/blob/master/Samples/Desktop/D3D12Raytracing/src/D3D12RaytracingRealTimeDenoisedAmbientOcclusion/readme.md)。若境复用主画面的时序历史。额外缓冲每像素 6 字节。检查 `stage.horizonOcclusion`、帧分析 `ambientRays` 和 `ambientFilter`。

## 舞台灯光

给点光或聚光灯设置正数 `light.scatter` 可照亮视线内的空气。聚光灯沿局部负 Z 轴照射，`cookie` 使用彩色灯片，`shadows` 控制光路遮挡。用 `stage.scatteringLights` 和 `stage.post.scattering` 核对状态，在帧分析中看 `scattering` 耗时。

每条视线先与光源范围和投影面求交，按入射角积分。灯片细节与阴影分开采样。沿遮挡深度边缘重建半分辨率亮度，半透明物体不截断体积光。细至一个像素的线、紧贴灯头的物体和高速掠过的光束仍可能不稳定。

## 运动和重放

使用 `environment.temporalAA` 可在连续绘制时重建 HDR 图像。每个可跟踪的物件保留上一帧变换、骨骼、形态、地形过渡和风。在 GPU 剔除后，实例用文件内的编号定位。切镜、跳帧、覆盖采样数和分辨率变化会清空历史。

`environment.samples` 支持 1、2、4，单帧和时序模式均有效。细栏杆、缆绳、镂空边缘和逐渐显形的模型可试 4 倍。按照[多重采样光栅规则](https://learn.microsoft.com/en-us/windows/win32/direct3d11/d3d10-graphics-programming-guide-rasterizer-stage-rules)，有覆盖的三角形可在内部取材质样本。每个像素平均 HDR 辐亮度，用最近覆盖面的运动和深度重投影。海面参与重建，半透明网格复用多样本深度，在历史之外合成。环境遮蔽、反射引导、焦距测试、粒子和界面保持单次采样。几层相交的玻璃仍受模型排序限制。

查看 `stage.samples` 和 `stage.sampleBytes`。每个额外多采样目标按每像素 12 字节乘采样数估计，启用时序时为 20 字节乘采样数。以 1600×900 为例，4 倍覆盖加时序比单采样时序多约 110 MiB。在帧分析中分辨 `sampleDepth`、`opaque`、`coverage`、`temporal` 和 `transparent`。设备不支持请求的覆盖率会报错。

单次捕获使用居中的采样位置。可在 `study` 加 `--history 16` 观察连续画面，查看 `stage.temporal` 的 `samples`、`invalid`、`skins` 和 `reset`。同一时刻反复截图不会继续累积。可参考 [Playdead 的运动重投影经验](https://www.gdcvault.com/play/1022970/Temporal-Reprojection-Anti-Aliasing-in)和 [Epic 的历史样本判定](https://dev.epicgames.com/documentation/en-us/unreal-engine/temporal-super-resolution-in-unreal-engine)。若境的测试分别比较静态细节、移动闪烁、遮挡移除和重复截图。

为减少玻璃后的灯丝、金属微光和细边缘在采样点之间闪烁，D3D12 还记录每个像素在时序混合前的亮度和变化方向。只有深度连续、移动缓慢且亮暗反复交替时才放宽裁剪。周围像素同步变亮或变暗时优先保留灯光变化。时序缓存合计每像素 28 字节。细于一个像素的独立闪灯可能被平滑，静止表面上的微光消失后可能多留数帧。可运行 `tests/visual/temporal.py --renderer d3d12` 检查细线、连续闪灯和移动遮挡。

## 控制运动模糊

在 `camera3d` 或镜头关键帧里写 `"shutter": 180`，也可在运行时调用 `c.camera3D({shutter=90})`。这是 60 Hz 下的快门角度，取值 0 到 360，默认 0。180° 对应 1/120 秒，若物体每步横移 32 像素，理想的模糊宽度是 16 像素。镜头跟随主角时，主角仍可清晰，近景边缘掠过会有速度感。运动宽度与亮度曝光分开控制。

在 Windows D3D12 连续绘制时生效。无需开启时序抗锯齿。可用 `study --history 8`，在 `stage.shutter` 查看是否生效、间隔步数、采样半径上限和额外缓冲开销。第一帧、切镜和超过三步的间断会停用一帧。拍摄同一时刻会复用相同运动。用 `benchmark --profile` 查看 `shutter`。

算法参考 [McGuire 等的邻域运动重建](https://casual-effects.com/research/McGuire2012Blur/McGuire12Blur.pdf)和 [Guertin 等的局部运动过滤](https://www.iro.umontreal.ca/~derek/files/Guertin2014MotionBlur.pdf)。在 HDR 重建后沿表面速度积分，并按邻近快速前景的方向、深度和覆盖率补上边缘。每侧最多 32 显示像素。只追踪可见表面、海面和天空旋转，无法还原完全被挡住的内容。不同方向高速交错、镜面倒影和移动阴影可能失真。半透明物体、粒子和界面在其后合成。可用 `tests/visual/shutter.py` 核对不同角度、细线能量、前后遮挡、摇镜和切镜。

## 控制场景分辨率

可在 `environment` 中设置 `"renderScale": 0.667`。范围 0.5 到 1，默认 1。仅 D3D12 启用。小于 1 时自动重建，三维采样宽高取显示区域乘以比例后四舍五入，二维画布、文字、输入坐标和最终截图保持输出尺寸。运行时通过 `c.environment({renderScale=.75})` 调整。比例变化时需要重新分配目标并重新积累历史，适合画质档位切换。

采样和显示使用两套坐标。每帧按投影抖动位置把低分辨率样本分配到显示像素，沿运动矢量检查深度、颜色与遮挡变化。历史图保存显示分辨率的线性 HDR、深度和样本权重。半透明网格和粒子独立合成，避免把不具备运动信息的光效留在历史图里。设计参考 [GPUOpen 的时间重建说明](https://gpuopen.com/manuals/fidelityfx_sdk/techniques/super-resolution-upscaler/) 与 [Epic 的时序超分辨率](https://dev.epicgames.com/documentation/unreal-engine/temporal-super-resolution-in-unreal-engine)。实现使用若境自己的着色器。

材质贴图按显示像素选择 mip。若细金属边缘、植被轮廓或栏杆依然闪烁，可搭配 `samples: 4`。重建时直接按[硬件样本位置](https://learn.microsoft.com/en-us/windows/win32/direct3dhlsl/sm5-object-texture2dms-getsampleposition)合并覆盖样本，避免先在低分辨率下把边缘模糊一次。在同一三角形内仍可共享一次着色，镜面高光和透明纹理不等于四次独立渲染。

用 `stage.temporal.inputSize`、`outputSize`、`upscaling` 结合 `benchmark --profile` 对照。先试 0.75，再观察快速横移、文字贴图、发丝、透明边缘和镜头切换。单次捕获只有空间重建，连续观测使用 `study --history 16`。低比例会丢失细节，尤其在新露出的背景、闪光和细栏杆上。

在 `study --surfaces` 与 `--pixel` 中仍按成片位置取样。`rasterPixel` 与 `rasterSize` 表示当前帧最近的实际采样位置和输入尺寸。世界坐标按此还原。`finalRGB` 取自最终显示像素，含历史贡献、后期和叠层，可能与当前单个样本差别很大。

## 真实几何反射

用 `environment.reflections` 控制场景中抛光表面的动态反射强度，范围 0 到 1。若只想让指定物件参与，把全局强度设为 0，在相应材质设置 `mirror`。两者取较强的一项。D3D12 使用 DXR 1.1，每个可见表面根据实际法线选择反射方向，能映出镜头后方的物件。无需设置平面位置。OpenGL 的 `mirrorScale` 和 `reflectionThickness` 对此路径无效。

反射会替换一部分环境镜面光。命中后取三角形上实际的纹理、实例颜色、骨骼与材质，评估太阳、局部灯光和环境贴图。纹理采样使用[射线锥足迹](https://link.springer.com/chapter/10.1007/978-1-4842-7185-8_7)。`reflectionDistance` 以米为单位，超出范围或射线没有命中时保留原环境光。`reflectionRoughness` 为全局反射的粗糙度上限。专门指定的镜面使用材质粗糙度过滤，接触处更清晰。

当前支持一次镜面反射和后续介质折射。半透明混合和镜中镜不在此通道内。反射内部灯光使用锐利阴影，粗糙反射的模糊是屏幕近似。统计见 `stage.reflections`，其中 `materialMirrors` 为设置了镜面的不透明材质批次数。额外目标每像素 24 字节，帧分析中看 `reflectionTrace`、`reflectionFilter` 和不透明绘制。可运行 `tests/visual/reflections.py --renderer d3d12`，另给工作目录和报告目录。

启用[材质折射](materials.md)后，主视图、反射、水面和光场可以透过有色介质。主视图按可见表面追踪并过滤透射光，另需每像素 24 字节。检查 `stage.transmissiveDraws`、`stage.refractions` 和 `refractionTrace`。玻璃占据的屏幕面积、内外界面数量以及玻璃背后的复杂度都会影响帧耗。没有透射材质的场景使用独立的着色器变体。

## 折射焦散

玻璃球、盛水的瓶子和打磨过的宝石会把太阳光集中到附近的表面。Windows D3D12 可在 `environment` 中圈定一个世界空间球体。把玻璃、折射路径和接收面都放进球内。

```json
{"shadows":true,"caustics":{"at":[0,0.52,0.55],"radius":2,"resolution":512,"blend":1}}
```

玻璃需要开启投影并设置 `refraction`，实心介质的 `thickness` 要大于 0。接收面需要开启接收阴影。用粗糙度、太阳大小和阴影柔度改变焦点的清晰程度。设 `caustics:false` 关闭，可用 Lua 的 `c.environment` 在运行时切换。

- `at` 是球心，`radius` 为 0.01 到 1000 米。半径的前 82% 保持设定强度，外沿平滑过渡。先缩小球体再加采样，可以节省显存。
- `resolution` 是沿太阳投影面每边发出的光线数，可选 64、128、256、512 或 1024，默认 256。最细落点间距为 `4 × radius / resolution` 米。256、512 和 1024 分别约用 2、8 和 32 MiB。
- `blend` 从 0 到 1 混合直线透光与折射聚光，默认 1。玻璃截获的那部分直射光会按比例扣除。在表面检视中，`sunVisibility` 表示直射路径，`direct` 包含收到的聚光。查看 `stage.caustics` 和帧分析中的 `caustics`，后者只计发射和存储，读取耗时随材质着色统计。

实现参考[光子投射与光束足迹](https://developer.nvidia.com/blog/generating-ray-traced-caustic-effects-in-unreal-engine-4-part-1/)。若境按三角面主轴和高度在世界空间积累通量。光线穿越介质时沿用折射、全反射和吸收计算，根据邻近落点和光束角宽选择不同大小的网格。镜头外的落点仍可参与反射、透射和实时漫反射光场。

目前仅模拟太阳穿过介质后的漫反射聚光。局部灯、反射聚光、海面、粒子、混合透明和离线烘焙不产生这一效果。接收面相距不到一个网格时可能串光，法线转折处可能出现接缝。很大的磨砂足迹、复杂遮挡和高度分散的落点会受到网格与固定容量限制。可用 `tests/visual/caustics.py` 检查光斑位移、球透镜能量、运动稳定性、颜色和遮挡。

## 镜头

透视相机的 `aperture` 为入瞳直径（毫米），`focus` 为轴向对焦距离（米），设为 0 时对准目标。近景和远景分层重建，半透明表面的最终不透明度达到 0.4 才参与焦面深度。正交相机始终清晰。辉光先在场景线性光中提取。白平衡和对比度校正后，线性 `.look` 用于色调映射之前，sRGB 表用于显示变换之后。两者共用四面体插值。连续时序画面可设 `temporalSharpness`，单帧可用 `fxaa`。界面不受镜头处理。用 `stage.post` 和 `stage.color` 核对启用状态。

需要让前后两个主体同时清晰时，在 D3D12 透视相机设置 `focusRadius`。它以米为单位指定焦面前后保持清晰的半宽，默认 0 沿用单一焦平面。以眼睛和手持物为例，把二者沿相机视线的深度取平均写入 `focus`，差值的一半再加少许余量写入 `focusRadius`。例如 `c.camera3D({focus=1.5, focusRadius=.25, aperture=12})` 可保持 1.25 至 1.75 米清晰。范围外从较近的边界开始虚化。该参数也接受镜头序列插值。

### 进出明暗空间

手动曝光默认生效。让眼睛逐渐适应环境时，在 `environment` 中指定 `autoExposure`。运行中用 `c.environment({autoExposure=false})` 关闭。每次传入一整组设置，省略的成员回到默认值。

```json
{
  "exposure": -0.25,
  "autoExposure": {
    "minEV": -2, "maxEV": 1,
    "low": 0.1, "high": 0.9, "center": 0.6,
    "toLight": 0.2, "toDark": 0.8
  }
}
```

- `minEV` 和 `maxEV` 限制自动增益，默认 −4 到 +4，可在 −12 到 +12 间设置。每增加 1 EV 亮度翻倍。`exposure` 始终是额外补偿。保留暗夜氛围可以降低 `maxEV`。
- `low` 到 `high` 取 0 到 1 的加权分位区间，至少相差 0.01，默认各排除最暗和最亮的 10%。`center` 取 0 到 1，从全画面均匀测光过渡到强调中心，默认 0.6。
- `toLight` 和 `toDark` 分别为进入明处和暗处时曝光差缩小一半的秒数，默认 0.2 和 0.8，范围 0 到 60。0 表示即时适应。全黑画面保持上一读数，切镜和单帧捕获直接采用目标值。重放中需要足够长的连续绘制才能观察完整过渡。

在 D3D12 上使用 256 档对数亮度直方图，目标是将保留区间的加权几何平均亮度映射到 0.18。统计三维画面的线性光，包含透明物体和粒子。界面、辉光、景深与后合成的体积光不参与测光。它只调整整个镜头，无法同时恢复高光与暗部细节。设计参考 [Epic 的直方图和测光权重](https://dev.epicgames.com/documentation/unreal-engine/auto-exposure-in-unreal-engine?lang=en-US)及 [GPUOpen 的对数亮度计算](https://gpuopen.com/manuals/fidelityfx_sdk/techniques/super-resolution-temporal/)。

用 `study --history 16 --select /resources/gpu/stage/post/meter` 查看采样数、适应间隔及重置状态。开发版在 GPU 完成后提供 `frame`、`luminance`、`targetEV` 和 `ev`。后两项未加手动补偿。实时观测时可能滞后数帧，核对帧号后再比较。用 `benchmark --profile` 查询 `meter`，用 `tests/visual/exposure.py` 核对曝光曲线和最终像素。

## 粒子与拖尾

[粒子和刀光](motion3d.md) 在线性 HDR 中合成，参与辉光、雾、调色与景深。覆盖率达到 0.4 的像素提供对焦深度。普通粒子和发光粒子可共用一次实例绘制，按中心深度从远到近排序。两类拖尾合用另一次绘制。在 `stage.effects` 查看粒子数、软粒子数、序列贴图数、拖尾段数和本帧上传字节。实体碎片计入 `stage.fragments`。

透明模型、朝向镜头的粒子和拖尾按此顺序分批绘制。软粒子借助不透明深度隐藏穿插，仍可能遮住位于前方的透明玻璃。粒子在时序重建后绘制，极细的亮点可能闪烁。

### 成组烟火和天气

在实体上添加 `particles3d`，按名字组合图层。以下是预先填满一块局部空间的雨，`box` 为米。父级变换作用于整个粒子群。D3D12 根据世界时间和种子直接计算每次出生的位置，跳到同一时刻不需要先模拟过去的图像。图层随实体整体移动，不会把先前的粒子留在原地。需要碰撞事件或独立运动时用 `c.emit`。

```json
{
  "id":"storm", "position":[0,7,0],
  "particles3d":{
    "rain":{"rate":12000,"life":1,"prewarm":true,"seed":93,
            "box":[18,2,15],"velocity":[-0.53,-8,0.2],"variation":[0.4,0.3,0.1],
            "size":0.017,"endSize":0.017,"stretch":0.014,"softDistance":0.12,
            "color":"#b3e1ff9f","endColor":"#b3e1ff9f"}
  }
}
```

- `c.particles3D("storm","rain",{rate=6000})` 修改一层。省略第三参读取，传 `false` 移除。修改种子或生成速率会重新排布。触发一组火星可设置 `{start=c.worldTime,burst=90,speed=2,life=0.6,acceleration={0,-6,0},glow=3}`。
- 时间以秒计。`start` 使用世界时钟，`burst` 在开始时生成，`rate` 是每秒连续出生数，`duration` 为持续生成的时间，0 表示无限。`lifeSpread` 为寿命最大随机缩短比例。`seed` 为 0 时按工程种子、实体和图层名派生。
- `velocity` 加上各轴正负 `variation` 内的随机速度和球形初速度 `speed`。`drag` 为每秒阻力系数。`sway` 是各轴摆幅，`frequency` 是赫兹。`sizeSpread` 是正负直径偏差比例。`fadeIn`、`fadeOut` 是淡入淡出占寿命的比例。`rotation` 用度，`spin` 用度每秒，`randomRotation` 可随机朝向。贴图序列和发光沿用普通粒子字段。
- 单实体最多 64 层。每帧最多 1,048,576 个候选，优先保留脚本粒子。看 `stage.effects` 的 `fieldCandidates`、`dropped`、`particleBytes` 和最近一次已完成的 `sortedVisible`。大量透明重叠仍会消耗填充带宽。GL43 和 Web 不绘制这些图层。

设计参考 [Niagara 无状态发射器](https://dev.epicgames.com/documentation/unreal-engine/niagara-lightweight-emitters-overview)、[GPU 随机数研究](https://jcgt.org/published/0009/03/02/)和[并行基数排序](https://gpuopen.com/manuals/fidelityfx_sdk/techniques/parallel-sort/)。图层与普通脚本广告牌按深度一起稳定排序，再间接绘制。

## 大气与日落

在 Windows D3D12 场景里给 `environment` 添加 `atmosphere`。从白色日光开始试，让空气决定清晨和傍晚的色温。调低方向的 Y 分量即可试日落。只放天空也能渲染。

```json
{
  "sun": "#ffffff", "intensity": 9, "direction": [0.48, 0.17, -1],
  "ground": "#766a65",
  "atmosphere": {"scale": 28, "skyLight": 2},
  "clouds": 0.56, "cloudScale": 0.23
}
```

上面是数百米的海港。按实景尺度制作山脉时，从 `"atmosphere": {}`、`cloudScale: 1` 开始。运行中用 `c.environment({atmosphere={mie=3}})` 增加雾霾，保留其他已设参数。`atmosphere=false` 回到手工天空。OpenGL 和 Web 使用手工天空。

| 字段 | 默认值 | 调节 |
| --- | --- | --- |
| seaLevel | 0 | 世界 Y 坐标，范围 ±1,000,000。低于此面的大气密度按地面计算 |
| scale | 1 | 每世界米对应 0.01 至 1,000 个光学米。影响高度和距离，不改变物理、镜头裁剪或云的几何尺寸 |
| rayleigh | 1 | 0 至 8，空气分子散射，影响晴空蓝色和远景色 |
| mie | 1 | 0 至 64，增大时地平线泛白，逆光对比下降 |
| anisotropy | 0.8 | 0 至 0.95，越大越集中在太阳附近 |
| ozone | 1 | 0 至 8，约 25 千米高的臭氧层，影响低角度阳光 |
| multipleScattering | 1 | 0 至 2，控制多次散射，设 0 可检查单次散射 |
| skyLight | 1 | 0 至 16，缩放天空提供的默认材质环境光，保留可见天空和太阳直射 |

日光颜色和强度取大气顶端的相对值。`sunSize` 为可见太阳角半径的倍数，1 对应约 0.266°，`shadowSoftness` 继续调节阴影和焦散的光源尺寸。`ground` 是地表反照色。天空、海面、云、反射、折射和原生光照烘焙共享散射结果。此时手工 `sky`、`horizon`、`ambient`、`haze`、`fogStart`、`fogEnd` 让位给大气。近地 `mistDensity` 仍可叠加。全局 IBL 可覆盖背景和材质环境光。入夜后请按作品需要补上星空、局部照明或环境贴图。

在 `resources.gpu.stage.atmosphere` 查看实际海拔 `altitudeKm`、太阳仰角 `sunElevation`（度）和三组更新标记。按 [Bruneton 的球形大气参数化](https://ebruneton.github.io/precomputed_atmospheric_scattering/atmosphere/functions.glsl.html) 保存日光透过率，按 [Hillaire 的高阶散射近似](https://doi.org/10.1111/cgf.14050) 查询多次散射。若境按相对太阳方位、仰角和光程保存 64 × 96 × 33 个积分值。转动相机、水平平移、修改太阳强度无需重新积分。

当前使用地球半径、100 千米大气层和三个波段。取景海拔限制在大气层内。空气透视共用相机高度，远离相机的二次反射和高差很大的烘焙区域会有偏差。云影和局部遮挡不会逐段影响天空积分。极强的前向散射、接近太空的俯视和放大的太阳均有近似。验证见 `tests/visual/atmosphere.py`。

## 云层

`environment.clouds` 控制云量，建议先试 0.55。`cloudSpeed` 决定风速，设为 0 可冻结。`cloudScale` 同时缩放云团和高度，默认 1 对应约 460 至 1,380 米。云量归零后释放云层占用的显存。

显卡根据同一组种子生成三维噪声。湿度场与细节网格错开角度。沿视线逐渐加大步长，按前后两个密度样本各自的吸收量选取光照位置，降低云边颗粒。可对照 [Guerrilla 关于云层采样的分享](https://advances.realtimerendering.com/s2023/Nubis%20Cubed%20%28Advances%202023%29.pdf)。云内沿太阳方向估计透光，再用两种较弱的消光近似多次散射。水平海面反射使用加宽的镜像视野。太阳开启阴影时，物件和水面共用随风移动的透光图。取舍参考 [Epic 的体积云光照与阴影说明](https://dev.epicgames.com/documentation/en-us/unreal-engine/volumetric-cloud-component-in-unreal-engine)。

透视相机下，云层后方的模型和水面使用完整云图，穿过云层的表面只积分相机与该点之间的云。`stage.clouds` 显示主视图和倒影分辨率、光照贴图和显存。帧分析的 `cloudShadow` 和 `clouds` 是共享贴图耗时，云层内的逐像素计算计入网格和海面。大面积穿云会增加开销。正交相机、独立粒子和镜面内的二次射线没有分段遮蔽。运行 `python -B -m tests clouds` 可复核穿云、风速、倒影和地面阴影。

## 风与植被接触

`environment.wind` 是世界 XZ 平面的平均风速，`windGust` 在 0 到 1 之间，默认为 0。开到 1 时阵风随时间和世界位置传播。用 `c.windAt(x,z)` 获取当前三维风速（米每秒），切镜、暂停和回放都沿用模拟时钟。C++ 调用 `Environment::windAt`。水平分量同时驱动 D3D12 摇摆材质和水面短波的强弱，[网格布料](cloth3d.md)在自身原点采样。骨链在调用 `c.spring3D` 时显式传入风速，可按作品需要增加遮蔽与室内衰减。

```lua
-- afterPhysics，feet 和 velocity 来自角色控制器
local breeze = c.windAt(feet[1], feet[3])
if grounded then c.brush3D(feet, velocity, .84, .42) end
```

`c.brush3D` 按世界坐标在植被中留下推力。半径范围为 (0,32] 米，最大推开距离为 0 到 1 米，默认值如上。每个模拟步更新一次，站定时合并接触，移动后保留至多 8 个最近采样点，松开后回弹，0.84 秒内消退。使用带非零 `sway` 的实例批次，每株植物以实例局部原点为根，向上的距离决定弯曲幅度。根部附近受力小，花朵与花茎一起移动。对齐近景动态射线几何、光栅和运动向量，远处的射线代理仍可能简化。碰撞网格不变。

要把手伸向风中的花朵，可在施加推力后读取 `c.plantPoint3D(root, rest, sway)`。前两个参数分别为该株实例的原点与花朵静止时的点，均为世界坐标。第三个参数为材质风摆幅度，使用 `pin` 时预先乘上该点的遮罩值。它按当前模拟时间返回受接触和风影响的新世界坐标，与 D3D12 实例顶点使用相同的公式。只查询有交互意义的锚点即可。该查询针对有风摆的批次，传 0 可以只计算接触位移。

## 海面

场景顶层添加 `ocean`。在 [Lua 的 afterPhysics](lua.md) 用 `c.waterAt(x,z)` 查询本帧水位、速度和法向。船只可传入第三个参数作为采样半径，减小短波影响。

有质量和甲板载荷的物体可用 [`c.buoyancy3D`](buoyancy3d.md) 在物理步之前算出升沉、纵倾与横摇。平台、足底和画面可以跟随同一姿态。

```json
{
  "ocean": {
    "height": 0, "waveHeight": 0.27, "waveScale": 1, "speed": 1,
    "deep": "#096083", "shallow": "#20caac", "foam": "#dff9ff",
    "clarity": 3.4, "foamWidth": 2.1, "reflection": 1
  }
}
```

参与玩法的大浪和近场网格共用波谱。按网格间距衰减远处短波，按像素覆盖范围过滤表面细纹，参考 [GPU Gems 的波长筛选](https://developer.nvidia.com/gpugems/gpugems/part-i-natural-effects/chapter-1-effective-water-simulation-physical-models)。时序重建按上一帧波高回投。水体使用深浅色、逆光浪峰和接触泡沫，可对照 [Rare 的海面技术分享](https://history.siggraph.org/wp-content/uploads/2022/09/2018-Talks-Ang_The-Technical-Art-of-Sea-of-Thieves.pdf)。

有不透明几何时需要 DXR 1.1。反射和水下折射都能命中画面外的物件。`clarity` 控制透过的光线在水中衰减的距离，`foamWidth` 控制接触泡沫范围，单位为米。`reflection` 控制反射和阳光高光，设为 0 可省去反射射线。太阳半影在宽高各四分之一的网格上估计，按水面斜率和深度还原。查看 `stage.ocean`、帧分析 `oceanSun` 和 `ocean`。

在浅水中，时序抗锯齿还会跟随折射射线命中的首个不透明三角形。使用上帧变换、蒙皮和同一重心坐标估算水下物体的额外运动。用近轴折射的表观深度判断游动物体离开后露出的水底，硬件深度仍在水面。水越深或观察越贴近水面，这项修正越弱。未追踪多层透射路径、倒影中物体的独立运动和两帧间折射角变化，斜看快速细节仍可能有残影。[时序检查](../tests/visual/temporal.py) 用静水下的移动金线检查跟随和退影，也单独复测水面外的细线与玻璃。

启用大气的透视相机在水面上方时，最外圈水面延伸到行星地平线。物件仍按相机远裁面剔除，远景水面仅作背景。泡沫只出现在水底接近水面的地方，远处按像素覆盖范围过滤噪声。

### 浅池与落水点

在 `ocean.pools` 声明最多 8 个水平椭圆水面。每个对象至少给出世界中心 `center` 和两个正半径 `radii`，沿世界 X、Z 轴，单位为米。池底、池岸和碰撞体由作品布置。水池共用海面的颜色、时间倍率与反射，可独立设置波高、波长倍率、透光距离和泡沫宽度。

```json
{"center":[6,0.11,-4], "radii":[2.7,1.8],
 "waveHeight":0.008, "waveScale":0.28, "clarity":0.34, "foamWidth":0.042}
```

`c.waterAt(x,z,radius)` 返回 `height`、`normal`、`verticalSpeed` 和 `pool`。重叠时取静水位最高的一层，海面编号为 0，池子按声明顺序从 1 编号。脚步应比较实际[脚底接触点](footing3d.md)的高度，避免踩到露出水面的石头时溅水。

```lua
local surface = c.waterAt(x,z)
if surface and y < surface.height-.01 then c.ripple3D(x,z,.018,1.4) end
```

`c.ripple3D` 的末两参为正振幅与传播速度，默认如上，上限分别为 0.1 米与 6 米每秒。没有 `ocean` 时返回 false。C++ 使用 `Ocean::ripple`。每片水面只接收自身的波，玩法和着色器共用波包、法向和时间衰减，采样半径会压低短波。总计保留最近 12 次冲击，1.6 秒消退。运行中替换 `pools` 清空波纹，调色不影响。运行时接触不会写回场景。D3D12 的 `stage.ocean.pools` 和 `ripples` 统计可见的局部水面和这些水面及外海上的有效波纹。

目前面向水上视角。波纹在池岸截止，没有反射边界、体积流体、潜水镜头和透明物体的水下成像。极薄物件、浪尖和远处强光仍可能闪烁。可用 `python -B -m tests water` 核对折射刻度、倒影、半影和玩法查询。

## 当前边界

已接入静态和蒙皮模型、形态目标、地形、水面、点光和带纹理的聚光灯、局部和全局环境贴图、烘焙漫反射光场、体积光、动态反射、特效、镜头、调色、2D 画面、界面和 Studio 拾取。正式交付前需在目标显卡、分辨率和实际窗口中复查画面与帧耗。
