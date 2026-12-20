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
