# 从一张高度图到可走的地形

高度、表面分布和分区设置一起保存在工程的 `art/`。编译器生成普通场景、碰撞网格和 glTF 资源，游戏运行时只需要派生文件。推荐在[工作台](studio-3d.md#从灰度高度图生成地形)先看全图，在近景核对人物尺度，在运动中检查地平线和过渡。

## 做一片山谷

在你自己的工程放一张单通道 PNG 到 `art/valley/height.png`，宽 257、高 129。旁边新建 `terrain.json`。

```json
{
  "height": "height.png",
  "size": [128, 18, 64],
  "origin": [-64, -2, -32],
  "tile": 64,
  "atlas": 256,
  "lod": {"distance": 65, "fade": 12, "step": 8, "error": 0.12},
  "layers": [
    {"name": "草甸", "albedo": "#8c9856"},
    {"name": "岩脊", "albedo": "#877665", "slope": [40, 90, 12]},
    {"name": "薄雪", "albedo": "#f8fafe", "elevation": [10, 18, 4], "slope": [0, 25, 14]}
  ]
}
```

在引擎根目录执行，替换工程路径。第一次只查询，第二次写入尚未占用的位置。

```powershell
python ifscape.py asset terrain ../MyGame --recipe art/valley/terrain.json --at 0 0 --at -17 -3 --full --json
python ifscape.py asset terrain ../MyGame --recipe art/valley/terrain.json --out scenes/valley --json
python ifscape.py validate ../MyGame
```

- 打开 `scenes/valley/main.json`。未传 `--scene` 时自动建一个观察相机。也可加 `--scene scenes/main.json`，将地块加入已保存场景的副本，保留相机和持久实体。脚本中的硬编码场景名、出生点与目标高度仍需由工程作者调整。
- 新模型和图集位于 `assets/terrain/valley/`。生成不会变更 `game.json`、输入场景或原图。制作新版本时换一个输出名。测试完成后再切换入口、整理旧派生资源，避免同时打进发行包。
- 保留 `art/terrain/valley.origin.json`。这份生成回执记录配方位置、输入摘要和各块模型摘要，便于 Studio 从编译场景继续雕刻，原稿不会进入游戏。旧版地形可指定原配方，首次需要校对全部生成数据。
- 加 `--preview 新文件.png` 可输出俯视参考图。它用各层平均颜色和地形法线显示分布，省去渲染、运行和读档。`--at X Z` 可重复，返回所在块、世界位置、平滑法线、坡度和按配方顺序排列的控制权重。输入摘要、覆盖率、近远总面数和误差上界在摘要里，加 `--full` 可读每一块的数字。
- 将可复用的地形与特定场景分开。需要海床、雪线和山间道路时，先在配方中定材质分布，再添加[布景实例](instances.md)、水体和局部灯光。山洞、悬挑岩石、桥梁和隧道用独立网格及其[碰撞形状](mesh3d.md)处理。

## 高度和尺度

左上角为 `origin`，列向右为 +X，行向下为 +Z。黑白像素分别对应 `origin.y` 和 `origin.y + size.y`，中间线性插值。默认原点在水平中心的左上方，Y 为零。单位为米。示例相邻样点距离 0.5 米，地块边长 32 米。8 位有 256 个高度级，表现细小起伏优先用 16 位。

- 图宽与图高最大 4097。两轴各减一后都要能整除 `tile`。每边可用 8、16、32、64、128 格，默认 64。总计最多 4096 块。保留共用边界点，先求全图法线再切块。
- `size` 中 XZ 非零，最小格距 1 毫米，地表坐标限定在正负 100000 米内。程序为每个轴选一个可用单精度准确相加的共同坐标步长，记录在 `units`。远离原点时注意精度，若相邻点重合会停止生成。
- 默认 `id` 为 `terrain`，地块命名形如 `terrain_1_0`。默认启用 `collision`，`category` 默认为 1。与地面交互的碰撞、脚部追踪、扫掠和导航始终使用近景网格。远景过早简化会使远处人物看起来悬空。大地形请分区安排导航烘焙，留意[导航的面数限制](navigation3d.md)。

## 图层与美术控制

一至四层，第一层铺满，其余逐层叠放。先用纯色检查遮罩。正式素材可写入 `albedo`、`normal`、`orm`、`relief`。图片名相对配方目录，或以 `art/`、`assets/` 开头。不要使用父目录或链接。

| 字段 | 约定 |
| --- | --- |
| `name`、`repeat` | 名字唯一。贴图沿水平 XZ 平铺一遍的米数，默认 4。竖直岩壁的投影会拉长。 |
| `albedo`、`normal`、`orm` | PNG、JPEG 或 `#rrggbb`。基色按 sRGB 转换，切线空间法线和 ORM 按线性数据读取。ORM 的红绿蓝依次为遮蔽、粗糙度、金属度。常量粗糙度可用 `roughness` 替代 ORM。 |
| `relief`、`heightBlend` | 每层可选的 8 或 16 位单通道 PNG 微观起伏。全局 `heightBlend` 从 0 到 1，默认 0.25。亮部提高该层在交界处的权重，不改变碰撞或几何。 |
| `mask` | 与高度图同尺寸的单通道 8 或 16 位 PNG，白色覆盖，黑色透出下层。 |
| `slope`、`elevation` | 依次填下限、上限、向两侧羽化的宽度。坡度用度，海拔用世界米。遮罩、坡度与高度相乘。 |

`atlas` 指每层的方形纹理边长，可用 64 到 2048 的二次幂，默认 512。编译器将三组纹理分别打包到 2×2 共用图集中，每个格子四边各留 1/16 供平铺过滤。高度场的控制权重按格点写入独立 RGB，渲染按像素取样。汇报的覆盖率是微观起伏修正前的全图样点平均值。

顶层可选 `paint` 指向与高度图同尺寸、8 位四通道的 PNG。RGB 按顺序给出第 2、3、4 层的目标权重，三通道之和最多 255，未用通道必须为零，剩下补足第 1 层。A 表示手绘覆盖率。完全透明处始终由配方规则控制。手绘在自动分层后、微观起伏前生效。外部软件请保留线性数据和独立透明度，调换配方图层顺序时也要变换通道。

### 用同一组笔迹试算和另存

在已有 `scenes/valley/main.json` 的工程中，将下列参数保存为工程外的 `stroke.json`。画笔沿世界 XZ 折线平扫一次，平直笔段增加采样点不会叠加笔力。可先只传 `scene` 查看范围和图层名。

```json
{
  "scene": "scenes/valley/main.json",
  "out": "scenes/valley_02",
  "strokes": [
    {"tool": "raise", "radius": 3, "amount": 0.8, "points": [[-2,0],[2,0]]},
    {"tool": "smooth", "radius": 4, "strength": 0.35, "points": [[2,0]]}
  ],
  "samples": [[0,0]]
}
```

```sh
python ifscape.py studio project ../MyGame --op terrain.sculpt --args @stroke.json --out map.png --json
python ifscape.py studio project ../MyGame --op terrain.view --args @stroke.json --out view.png --json
```

`terrain.sculpt` 仅算地形，返回每笔实际改变的格点数 `changed`、改过源图的块数 `authored`、需重建模型的 `dirty` 块坐标以及 `samples` 指定的地表采样。`terrain.view` 启动独立 Windows 开发播放器，在场景开局用近景模型预览，接受 `camera3d`。在参数里加 `"point":[512,288]` 并去掉 `--out` 可拾取一个设计分辨率像素。命中当前地形时，`hit.position` 为可见面的世界位置，`hit.point` 为可直接用于下一笔的 XZ，`hit.sample` 为近景格点插值。远景简化时两者高度可能不同。`original:true` 可观察原场景。

给相同参数追加上次返回的 `ticket`，以 `studio project ../MyGame --op terrain.derive --args @stroke.json --json` 写出新版本。仅新建 `art/terrain/valley_02/` 中的配方、16 位高度图及所需手绘图，生成回执和配套场景、模型。其余源贴图继续引用工程内原件。未改地块直接复制，改过的块重建近远模型、碰撞来源和分区高度范围。修改笔迹、目录、场景或源图后需重新试算。

每笔必须有正值 `radius`（米）、`points`，可选 `strength`（0～1，默认 1）和 `hardness`（实心半径占比，默认 0.4）。`raise` / `lower` 按 `amount` 米增减并限制在原高度范围内。`flatten` 收向指定世界海拔 `height`，省略时取落笔点的高度。`smooth` 对高度做邻域平均。`paint` 需要填写 `layer` 名称，`erase` 擦去手绘覆盖率。同一草稿最多 512 笔、8192 个路径点，每笔外接区域最多 1024² 格点。视口按镜头补入远处的地表，未加载分区里的道具仍不可见。超过 64 个临时模型时会合并相邻块，`grouped` 是合并后绘制的块数，`stride` 是视口内每轴的格点采样步长。放大可以恢复原始精度。简化预览使用配方材质，不含单个地块的局部材质覆盖。另存始终使用原分辨率。

连接工作台时，可用 `studio op` 传 `terrain.sculpt`、`keep:true` 留一份草稿。后续传 `draft` 与完整 `strokes`，相同前缀直接复用，删去末笔即可撤销。`terrain.view` 传 `draft`、`ticket` 复用实时试载，结束时用 `terrain.view` 传 `draft` 与 `release:true` 释放。试算不改变游戏、存档和源场景。

### 保留物件与地面的高度差

默认固定物件。`terrain.sculpt` 返回 `contacts`，按“原本近地优先、位移幅度降序”列出脚下地面变化至少 1 毫米的主场景静态根。`delta` 是应移动的高度（米）。`gap` 取原点或模型包围盒底部离原地表更近的带符号距离，绝对值不超过 0.15 米标记 `near`。仅在原点 XZ 采样，宽建筑仍应检查边角。传 `"contacts":{"query":"pine","start":0,"limit":64}` 可筛选、翻页，`terrain.strokes` 也接受这个对象。

在相同 `strokes` 上加 `"follow":["tower","pine"]`，重新试算。可指定最多 128 个地形内、可见、无关节的静态根物件或带子级的根。物件仅按原点下方的近景三角面高差沿世界 Y 位移，保留水平位置、旋转、缩放、子级、已有偏移和嵌入深度。子级可在画面里点选并定位根。动态刚体、实例组和其他分区内物件不参与。保留的草稿沿用最近一次的选择，传 `"follow":[]` 可清空。独立的 `terrain.view`、`terrain.derive` 需传相同列表，另存笔迹也会记录它。

### 在分区地形上布景

在 Windows 工作台打开生成的 `scenes/山谷/main.json`，保留工程里的配方、原图和生成回执。选中一棵树，打开「散布」，选择「跨分区」即可在俯视图绘制。工作台按当前镜头补齐远处地形，不改变玩家已加载的分区，也不模拟远处的其他道具。斜视可查看这一笔的布局，「聚焦落点」可随时回到它们附近。

助手可把下列参数交给 `plan`。`marker` 是宿主里的原件，`terrain_0_0/surface` 指生成的分区及其地表，笔迹为世界 XZ 坐标。`pattern.surface.loaded` 记录本次实际用于投影的近景模型数。

```json
{"copy":{"ids":["marker"],"scatter":{"surface":"terrain","target":"terrain_0_0/surface","strokes":[[[-24,2],[24,2]]],"radius":7,"spacing":2,"count":48,"seed":812}}}
```

传给 `terrain.view` 可同时指定 `camera3d` 查看原生试算图，`replace` 为重绘时要藏起的原实例组 ID。按 `point:[x,y]` 取样或指定 `picking:true` 时会隐去这批新对象，方便定位地表。能烘焙成静态实例的原件可整批显示。含子级、碰撞等复杂原件的预览会抽样，最多显示 32 个节点，实际显示数见 `placed`。

确认后用 `compose` 加入宿主草稿，或按[散布工作流](studio-3d.md)烘焙实例。新增物体常驻，不随地块装卸。子场景和地形资源保持原样。可以整批撤销。「点选表面」需要生成的分区仍处于原位置。

### 在新地形上重排散布

从 `terrain.sculpt` 或 `terrain.strokes` 读取 `groves.items`。有些工作台实例组的配方仍完好，但当前地形并非原投影对象。只选 `canReplant:true` 的组，将 `"replant":["grove_marker"]` 与本轮 `strokes` 一起试算。可同时传 `follow`。原有落点数量为 `count`，重排后为 `placed`。`sha256` 对应本轮预览的新实例文件。

重排会再次应用种子、笔触、坡度、避让、间距和图层权重条件。道路漆上岩壁后，要求草坡权重的树会让出通道。原来的随机候选顺序保留，筛选结果变化后，其他树的位置和外观也可能变化。支持主场景直接摆放的地块和生成的分区地形，一次可重排 16 组。勾选期间每次修改都会重新计算，建议完成大部分笔迹后再启用。传 `"replant":[]` 恢复原来的散布。若没有合格落点或数量达不到严格要求，试算失败，上一版草稿不变。

把相同的 `replant` 传给 `terrain.view` 和 `terrain.derive`。另存时，有效的工作台实例组各自获得新的 `assets/instances/` 实例文件与 `art/scatter/` 配方，未重排的组保留原字节。新场景仍可用 `instances.read` 读取和重绘。缺失、未绑定或冲突的配方不会据此生成新文件，场景沿用原实例引用。旧场景、源模型和原散布文件都保留。

### 与正在绘制的人协作

在 Windows 工作台开启本机协作并打开「雕刻地形」，让助手读取 `studio op --session ID --op terrain.strokes --json`。`plan` 含当前场景、原配方和本轮全部笔迹，`camera3d` 是最近一次预览镜头。用 `samples` 指定若干世界 XZ 坐标可查询当前草稿的高度、坡度和材质权重。助手可在独立的 `terrain.view` 请求中传入计划和镜头先看效果，无需接管画笔。

把返回的 `basis` 填入 `offer.json`。例如在原笔迹上追加两笔改善通道，坐标需位于实际地形内。

```json
{
  "basis": "替换为本次读取的 basis",
  "label": "缓坡通道",
  "append": [
    {"tool": "flatten", "radius": 2, "points": [[-2,0],[2,0]]},
    {"tool": "smooth", "radius": 3, "strength": 0.4, "points": [[-2,0],[2,0]]}
  ]
}
```

用 `studio op --session ID --base N --op terrain.propose --args @offer.json --json` 提交，N 是读取到的 `revision`。用 `strokes` 代替 `append` 可提议整组替换。草稿变化后必须重新读取。一次只留一份待审提案，覆盖前需明确传 `supersede` 为 `terrainOffer.id`。将该编号作为 `proposal` 传给 `terrain.strokes` 可查看完整的 `suggested` 方案。提案不写入工程。

画笔工具栏出现「待审笔迹」后点开，切换查看同镜头的当前画面和提案。采用后按 Ctrl + Z 可一次还原。没有实时连接时，可点「笔迹…」复制和粘贴。粘贴只采用 `strokes`，配方、场景和输出目录由本地创作者决定。另存的 `art/terrain/<名称>/strokes.json` 保留此轮的起始场景、配方路径和全部笔迹，可直接作为 `studio project` 的 `terrain.sculpt` 或 `terrain.view` 的 `--args @文件` 重新试算。重放依赖起始场景及其素材，原件后来被改动会影响结果。

### 让脚下的材质参与玩法

地形编译器把名称和分布写进每块 GLB。碰撞查询能在无窗口的玩法回放中直接读取。射线、扫掠、重叠和轨迹命中保留原有的 `material`，另给出主导地表名 `surface` 和以图层名索引的权重表 `layers`。`character3D` 也会在找到支撑面时返回 `floorMaterial`、`floorSurface`、`floorLayers`。悬空或接触普通几何体时可能没有这些字段。

```lua
local hit = c.raycast({x, 32, z}, {0, -1, 0}, 64, "hero", 1)
local snow = hit and hit.layers and hit.layers["薄雪"] or 0
if actor.landed then
    local sound = actor.floorSurface == "岩脊" and "assets/stone.wav" or "assets/step.wav"
    c.play(sound)
end
```

把示例中的声音替换为工程内的脚步素材。C++ 查询可用 `hit.surface.dominant()`、`hit.surface.weight("薄雪")` 和 `actor.floorSurface`。每个共享碰撞模型保存一份 RGB 控制图，按接触点双线性取样。着色器的微观起伏修正、镜头距离和纹理压缩不会令雪地脚印在两帧间改变材质。

## 远近过渡与场景分区

不填 `lod` 时只生成原密度网格。指定后，对每块从两棵直角三角形二叉树选择切分。所有周边点和必要的共边切分都会留下。每个父三角形的偏差估计取斜边中点残差加子树最大偏差，单位为米。`error` 限制格网上的竖直偏差，`step` 控制最大跨度，越小越细。它们与像素偏差、简化比例各有区别。崎岖区域在小误差要求下可能无法减面。

当相机到地块中心的距离从 `distance - fade` 增加到 `distance`，原网格的顶点逐渐移向对应的远景表面。最终切换到较少的索引。阴影、反射、时间抗锯齿和工作台拾取使用同一形变。生成资产的 `extras.ifscapeGround` 与自定义 `_IFSCAPE_LOD` 属性应一起保留。通用 glTF 查看器仅能看到几何和图集。三角形细分可参考 [Mapbox Martini](https://github.com/mapbox/martini)，距离相关过渡可参阅 [Filip Strugar 的地形细节论文](https://www.tandfonline.com/doi/abs/10.1080/2151237X.2009.10129287)。

格子很多时在配方顶层添加 `"partition": {"loadDistance": 96, "keepDistance": 112, "prepareDistance": 144, "prefetchMiB": 64}`。这会建立[分区场景](partition.md)，一块一个单元，实体路径如 `terrain_1_0/surface`。默认跟随相机，也可指定持久实体 `follow`。视距、雾和相机偏移应与加载半径一起设计。继承场景已有分区时不再创建第二套索引。分区控制活跃内容，发行包仍包含全部输入资产。

独立生成分区场景时，编译器根据屏幕比例、局部坡面和加载半径在山谷与山顶之间选择能看见地面的初始视角。选用继承场景时尊重已有相机。加载半径为零或比相机近裁面还小时请提供自己的跟随锚点。

在仓库中可运行 `python -B -m tests cli.terrain terrain`。用例检查边缘位置和法线、独立光栅化后的最高误差、源文件并发变动、真实 Windows 播放器的材质分布、跨块行走和射线命中。
