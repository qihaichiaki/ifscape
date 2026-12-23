# 从一块石头做一组材质

要调整角色不同部位的受光分区、面部遮罩、描线与 MatCap，见 [D3D12 风格化渲染](illustration.md)。

`toolchain.assets` 提供可组合的 Python 几何、材质和动画接口。以下独立脚本在若境源码根目录或工作包的 Engine 目录运行。准备 Python、NumPy 和 Pillow 后执行。输出是带贴图的标准 GLB，可导入美术工具，也能直接放入游戏的 `assets/`。

```python
from pathlib import Path
from toolchain.assets import BinaryScene, SurfaceMesh, Tile
from toolchain.assets.texture import blend, smooth

t = Tile(512, span=2, seed=92)
warp = t.noise(6, 1, octaves=5)
stone = t.noise((5, 9), 2, octaves=5, offset=(warp * .12, 0))
vein = smooth(.05, .005, abs(stone + .18))
color = blend("284d50", "799388", .46 + stone * .5)
copper = blend(color, "dc9a51", vein)
surface = t.material(copper, height=.0016 * warp - .001 * vein,
                     roughness=.43 + .11 * warp - .17 * vein, metallic=vein)
m = SurfaceMesh("Lintel")
m.mat = "slate"
m.box((0, .3, 0), (4, .6, .45), "ffffff")
m.box_uv("slate", 2)
asset = BinaryScene(m, materials={"slate": surface})
with Path("lintel.glb").open("xb") as output:
    output.write(asset.bytes())
```

也可以只给材质设置自发光，例如 `BinaryScene(m, materials={"flame": {"emissive": [5, 3, .5]}})`。三通道使用非负的线性强度，超过 1 会写入 glTF 的 `KHR_materials_emissive_strength`。省略时粗糙度取 1、金属度取 0。`factor` 为 0 到 1 的 RGBA 四通道。自发光影响自身和泛光，要照亮周围还需一盏灯或一次探针烘焙。

## 在场景或 Lua 中改材质

把上面的模型放到 `assets/lintel.glb`。场景中按 glTF 材质名选择槽位，`*` 匹配其余槽。下面是一条可放进 `entities` 数组的记录。

```json
{
  "id": "arch",
  "mesh": {
    "model": "assets/lintel.glb",
    "materials": {"slate": {"roughness": 0.55, "metallic": 0.2}}
  }
}
```

在 `start` 或 `update` 里用 `c.material3D` 读取或修改槽。两个参数读取对应的覆盖值，尚未覆盖时返回 `nil`。第三个参数是局部修改表，传 `false` 删除该槽覆盖。`draw` 中只允许读。实体必须有网格，槽名不能为空。

```lua
local previous = c.material3D("arch", "slate")
local wet = c.material3D("arch", "slate", {roughness=.25, metallic=.2})
-- 暂时隐藏指定槽。恢复时保留上面设置的表面参数。
c.material3D("arch", "slate", {visible=false})
c.material3D("arch", "slate", {visible=true})
```

`visible` 默认开启。关闭后跳过该槽的几何绘制和投影，包括 D3D12 光追场景。骨架、动画、独立配置的遮挡胶囊与碰撞仍然有效。换装时可同时切换物理部件，见 [PMX](pmx.md)。

`albedo`、`normal`、`orm`、`emissionMap` 使用 `assets/` 下的 PNG 或 JPEG。`metallic` 和 `roughness` 的因子范围是 0 至 1，`-1` 恢复模型值。

## 共享材质

把下面的内容保存到 `assets/paint/copper.material.json`，一个文件描述一个槽的覆盖值。贴图从工程根目录寻址。材质文件内不再引用其他材质。

```json
{"color":"#cf8d63", "metallic":1, "roughness":0.32, "anisotropy":0.45}
```

在场景、分区或预制件的 `mesh.materials` 里共享这份文件。出厂铜与磨砂铜可以共用颜色和金属度。

```json
{
  "handle": {"source":"assets/paint/copper.material.json"},
  "frame": {"source":"assets/paint/copper.material.json","roughness":0.52}
}
```

先合并预制件和实例的局部设置，再加载对应材质。局部字段优先，其余按文件和模型取值。保留引用后，修改源文件并重新载入即可更新多个槽。用 `asset move` 可同步移动[引用及贴图](asset-audit.md)。`study --pixel X Y` 命中直接引用的槽时，`surface.maps.source` 指向材质文件。

运行时按值使用，修改一个实例不会改变同源对象。Lua 传 `c.material3D("arch","slate",{source="assets/paint/copper.material.json"})` 整体换材质，可在同一个表中再写局部字段。省略 `source` 保留先前设置并按字段修改。C++ 用 `c.loadMaterial3D("assets/paint/copper.material.json")` 取得可赋给 `mesh.materials["slate"]` 的独立值。频繁换装时预先加载。世界快照和载入后生成的预制件使用展开值，不依赖原材质文件，贴图仍需保留。

## 固定灯光下比较材质

在 Windows 上用 `asset swatch` 导出样球、倒角平板和可离线打开的 `index.html`。输出目录必须是新目录。以下命令依次拍摄内置的 12 种参考材质、项目里的全部共享材质、同一种铜的五种粗糙度。

```powershell
python ifscape.py asset swatch --out D:\review\reference
python ifscape.py asset swatch D:\games\harbor --out D:\review\paints --size 320
python ifscape.py asset swatch D:\games\harbor assets/paint/copper.material.json --vary roughness .12 .24 .36 .48 .7 --columns 5 --out D:\review\copper --json
```

只需项目清单、选中的材质及其 PNG 或 JPEG。工具启动独立的若境预览程序，使用固定的正交镜头、柔光箱和样品网格，不会调用项目脚本。共享材质未指定的字段沿用样品网格的默认值。用 `--angle` 旋转样品（度），用 `--renderer d3d12` 固定高品质渲染路径。最多 64 格，每格边长 64 至 2048 像素，整张图最大边长 4096，最多 900 万像素。

页面支持选中两格、拖动分界线和查看差异。`palette.json` 记录实际渲染器、样品设置、贴图和出图哈希。用 `--vary` 时，JSON 还会分别给出两种形状相对**该材质第一个取值**的差异。按最终 8 位 RGB 计算各通道的平均绝对误差 `mean`、最大误差 `peak` 及任一通道相差超过 2 个色阶的像素数 `changed`。统计包含背景，过滤轻微的显示抖动只作用于 `changed`。回到游戏里可以用 [study](study.md) 检查实际光照和模型上的取值。

`refraction` 大于 0 的样品背后有独立光学标尺。用 D3D12 观察球体中的条纹弯折，用平板中细线的清晰度比较磨砂程度。中间的浅色区域便于评估吸收，左右色条帮助识别翻转。转动样品时标尺保持静止，侧壁隔开相邻格。两种形状共用相同材质参数，封闭体的实测光程不同，颜色也可能不同。

样品台把 `mirror` 的反射距离限制在 0.1 米，远处取柔光箱环境，避免映出相邻样品。跨格比较可能出现少量轮廓误差，尤其在折射后的高反差边缘。要核对实际场景的倒影或细微差异，可用 [Studio 同帧比较](studio-3d.md#在同一帧比较两个材质) 固定同一像素位置。

## 清漆、拉丝和折射率

Windows D3D12 可直接读 glTF 的 [清漆](https://github.com/KhronosGroup/glTF/blob/main/extensions/2.0/Khronos/KHR_materials_clearcoat/README.md)、[各向异性](https://github.com/KhronosGroup/glTF/blob/main/extensions/2.0/Khronos/KHR_materials_anisotropy/README.md) 和 [折射率](https://github.com/KhronosGroup/glTF/blob/main/extensions/2.0/Khronos/KHR_materials_ior/README.md)。GL 和 Web 显示基础材质。以下两种槽覆盖分别适合有透明外漆的红色车身、沿切线打磨的金属。

```json
{
  "paint": {"color":"#a62b36", "metallic":0.3, "roughness":0.53, "clearcoat":1, "clearcoatRoughness":0.16},
  "rim": {"metallic":1, "roughness":0.28, "anisotropy":0.7, "anisotropyRotation":1.5708}
}
```

- `clearcoat` 和 `clearcoatRoughness` 取 0 至 1。可分别乘 `clearcoatMap` 的 R、`clearcoatRoughnessMap` 的 G。外漆拥有独立的切线空间法线 `clearcoatNormal` 和强度 `clearcoatNormalScale`。省略法线贴图时外漆平顺，底层纹理仍可起伏。
- `anisotropy` 取 0 至 1。`anisotropyMap` 的 RG 从 0 至 1 解码为 −1 至 1 的切平面方向，B 乘强度。`anisotropyRotation` 以弧度叠加到模型的角度。以上贴图都按线性数据读取，共用第一套 UV。随模型导出切线，分开镜像接缝。缺少切线时按 UV 估算，退化的方向会失去拉丝效果。
- `ior` 控制非金属底层的反射，默认 1.5，槽内可设为 1 或更高。清漆层保持 1.5。设定折射率不会令物体透明。
- Python 的 `BinaryScene` 接受同名字段，贴图传图片字节。使用拉丝或清漆法线时会从已拆缝的网格生成切线。场景和 Lua 里的贴图字段传工程资源路径。

直接光使用各向异性 GGX，预滤环境的拉丝方向参考 [Khronos 的环境光实现](https://github.com/KhronosGroup/glTF-Sample-Renderer/blob/main/source/Renderer/shaders/ibl.glsl)。环境贴图分别计算两层，实时倒影每像素选取一条主反射方向，另一层保留环境结果。`study --pixel X Y` 的 `surface.finish` 给出贴图调制前的系数，`surface.maps` 指向实际贴图。`resources.gpu.stage.layeredDraws` 统计本帧带扩展参数的绘制段。

## 绒面与织物

Windows D3D12 读取 [KHR_materials_sheen](https://github.com/KhronosGroup/glTF/tree/main/extensions/2.0/Khronos/KHR_materials_sheen)。绒面位于基材之上、清漆之下。选中模型后打开「材质 → 涂层 → 绒面」，用取色器调色，或直接填线性 RGB。黑色关闭绒面。点击颜色标签可恢复共享值或模型原色。

将下面的文件保存为 `assets/garnet.material.json`，指定给一个材质槽。也可以把这些字段交给 Lua 的 `c.material3D`，或用 `BinaryScene` 直接写入 GLB。

```json
{"color":"#580c23","roughness":0.81,"metallic":0,"sheenColor":[0.68,0.084,0.134],"sheenRoughness":0.54}
```

`sheenColor` 为 0 到 1 的线性 RGB 系数。`sheenColorMap` 的 RGB 按 sRGB 解码后与它相乘。`sheenRoughnessMap` 读取线性 A 通道，与 `sheenRoughness` 相乘，两张图可使用同一个文件。模型没带该扩展时，绒色和粗糙度都默认为 0。材质覆盖中省略的参数沿用模型值。

```powershell
python ifscape.py asset swatch . assets/garnet.material.json --renderer d3d12 --vary sheenRoughness 0.16 0.35 0.56 0.85 --out velvet
```

低粗糙度让光集中在掠射边缘，较高值会让更多朝向相机的表面受到绒色影响。渲染时将粗糙度限制在 0.075 到 1。第三人称模板的披风只在红色织物上应用绒面，金线区保留金属光泽。用 `study --pixel X Y` 查看系数与贴图来源。

光栅和光追反射使用相同的 [Charlie 分布](https://fpsunflower.github.io/ckulla/data/s2017_pbs_imageworks_sheen.pdf)与 [Smith 遮蔽](https://jcgt.org/published/0003/02/03/paper.pdf)。每个方向按反射能量衰减底层。光照探针按九项球谐积分近似绒面反射，能保留大范围的色彩和方向变化，无法重现极小的亮点。漫反射体积使用该处的漫射照度。绒面不产生真实毛丝轮廓，也不改变布料模拟。其他后端显示基础材质。

在源码树运行 `python -m toolchain.assets.sheen_table` 可检查离线表，`--out 新文件.bin` 生成新表。用 `tests/visual/material_layers.py` 核对掠射高光、打包通道、均匀白光能量和方向分布。

## 薄片和实心玻璃

Windows D3D12 读取 glTF 的 [镜面透射](https://github.com/KhronosGroup/glTF/blob/main/extensions/2.0/Khronos/KHR_materials_transmission/README.md) 和 [体积吸收](https://github.com/KhronosGroup/glTF/blob/main/extensions/2.0/Khronos/KHR_materials_volume/README.md)。例如，把下面的材质用在白色、外法线一致的封闭玻璃块上。

```json
{
  "metallic":0, "roughness":0.08, "refraction":1, "ior":1.5,
  "thickness":0.04, "attenuationColor":[0.25,0.5,0.81], "attenuationDistance":0.5
}
```

- `refraction` 取 0 到 1，对应 glTF 的 `transmissionFactor`，可乘线性贴图 `refractionMap` 的 R。表面本色会染色。纯金属不透光。已有的 `transmission` 是植被与布料的背光强度。
- 单面窗纸、薄膜用 `thickness:0`。光线透过后方向不变。封闭体用正的模型厚度和一致的三角形绕序。DXR 追踪实际入口、出口与全内反射，按世界空间距离计算吸收。Python 构建 GLB 时还可写 `thicknessMap` 供其他阅读器使用，若境的光追不会读取这张近似厚度图。
- `attenuationColor` 是光在介质中走过 `attenuationDistance` 后剩余的线性 RGB 比例。按上例走过 0.5 米，红光剩下 25%，走过 1 米剩下 6.25%。引擎中距离 0 关闭吸收。导出 glTF 时省略该距离。磨砂用 `roughness`，方向模糊随折射率和光程变化。
- 选 `OPAQUE` 或 `MASK`，保持网格和槽的色调 alpha 为 1。折射单独计算，保留深度、拾取、运动矢量和[表面检视](study.md)。`BLEND` 与淡出中的网格继续走透明混合。GL43 与 Web 保留基础材质。

实时近似最多继续追踪 10 次命中，嵌套介质最多保留 4 层。默认阴影沿直线计算彩色透过率。有强烈聚光的场景可以为太阳开启[局部折射焦散](native-gpu.md#折射焦散)。细薄或相交的边界、摄像机穿入介质、远离原点的微小物体可能有误差。透射中看不到混合透明物体、粒子或单独绘制的海面。入射方向模糊使用主视图的近似滤波，镜中及间接光路径按中心光线取样。

### 制作中空器皿

`SurfaceMesh.revolve` 旋转一条截面曲线，长度方向的 UV 按截面弧长分配。下面是外径 10 厘米、内径 9 厘米的直筒杯。沿外壁向上、内壁向下依次写出（轴向距离，半径），从轴心出发并回到轴心，便能同时封住杯底和杯口边缘。环形物体可以重复首点闭合。

```python
from toolchain.assets import SurfaceMesh, BinaryScene

cup = SurfaceMesh("Cup")
cup.mat = "wall"
profile = [(0, 0), (0, .05), (.12, .05), (.12, .045), (.01, .045), (.01, 0)]
cup.revolve((0, 0, 0), profile, "ffffff", sides=96)
asset = BinaryScene(cup, materials={"wall": dict(
    ior=1.5, roughness=.09, refraction=1, thickness=.005,
    attenuationColor=[.55, .87, 1], attenuationDistance=.04)})
```

`direction` 指定旋转轴，默认朝上。`phase` 以弧度定位接缝，`stretch` 沿横截面两轴缩放。相邻轮廓线的转角超过 `crease`（默认 60 度）时法线分开。表面使用独立的接缝 UV，轴心处每个扇区有单独的顶点，避免出现零面积三角形。复杂轮廓由作者保证不自交。

## 投影贴花

Windows D3D12 在光照前把 `entity.decal` 投到网格表面。可在同一片铺装上画路标、压花、湿痕。地形、实例、动画模型和网格粒子均可接收。光追反射、折射和漫反射探针看到相同的投影。GL43 和 Web 忽略贴花。贴花不会改变轮廓、阴影遮挡形状或碰撞，也不投射到海面、天空和 HUD。

```json
{
  "id":"wet-seal",
  "position":[0,0.02,1], "rotation":[-90,0,0], "scale":[1.2,1.2,0.16],
  "decal":{"texture":"assets/seal.png","paint":0.12,"roughness":0.12,"priority":4}
}
```

盒心由实体定位。局部 X、Y、Z 的缩放分别是宽、高、厚度，正 Z 朝外，负 Z 投影。图片顶端对应正 Y。盒子应包住接收面，尽量贴合目标，避免穿透到邻近物体。跟随刚体或关节时设置父级。投影盒内的蒙皮仍会相对图案移动，随皮肤变形的纹身适合用模型 UV。

- `mask` 和 `mesh.decalMask` 默认均为 1，两者按位与非零才生效。取值 0 到 65535。按 `priority` 从小到大叠加，同值按实体 ID 升序，后画者在上。
- `angle` 是表面法线与正 Z 的最大夹角，默认 80°，最后 10° 逐渐减弱，180° 接受任何朝向。`fade` 是沿 Z 两端各自的淡出比例，默认 0.1，范围 0 到 0.5。
- `texture` 的 sRGB 颜色和 `color` 在线性空间相乘。使用直通透明度，纹理 A 与颜色 A 共同控制所有通道。`paint` 在 0 到 1 间调节底色覆盖和原有自发光的衰减，默认 1。设为 0 可以只改表面性质。`emissive` 按着色后颜色增加自发光，范围 0 到 128。
- `normalMap` 是切线空间 RGB，正 X 朝右、正 Y 朝上。`normalScale` 默认 1，范围 0 到 8。`orm` 线性 R 乘到原遮蔽，G、B 分别替换粗糙度和金属度。`roughness`、`metallic` 为 0 到 1 的乘数，无图时直接指定值，省略或 −1 表示使用贴图或保留接收面。

Lua 用 `c.decal3D("wet-seal",{paint=0.6})` 局部修改，省略第二参读取，传 `false` 移除。若源图变化，已烘焙的探针须重新烘焙。调试快照 `resources.gpu.stage.decals` 给出活跃数、最大候选列表、表大小和是否复用。大量完全重合的贴花仍会逐个求值。

渲染采用[显式纹理梯度](https://turanszkij.wordpress.com/2017/10/12/forward-decal-rendering/)，在进入盒子前计算像素足迹，光追命中用射线锥。为解决[画外投影查询](https://i3dsymposium.org/2021/posters/hansen2021_rendering_decals_and_many_lights_paper.pdf)，若境将排序后的编号分配到世界空间的二叉分区，同一位置只读一张有序表。

## 空间和通道

- `Tile((宽, 高), span=(水平米数, 垂直米数))` 提供以像素中心为采样点的 `u`、`v`。左上为原点，V 向下。单值表示正方形。示例将两米映射到一次重复，物理高度采用米，换分辨率后凹凸强度基本不变。
- `noise` 是周期值噪声，范围 −1 至 1。第一个参数为初始格数，第二个为随机流编号。相同种子和流编号允许不同脚本复现同一层。每个八度将格数加倍，`gain` 控制振幅。用周期场扭曲坐标可保留接缝连续性。
- `distance, edge, tone = t.cells((8, 4), 3, jitter=.3)` 提供最近点距离、次近与最近距离之差、同一区块共享的随机色阶。用小于阈值的 `edge` 绘制石缝。距离单位为该轴的格宽，第二项只近似描述缝宽。
- `material` 返回 `texture`、`orm` 和可选的 `normal` PNG 字节，配套因子为 1。颜色为 0 至 1 的 sRGB，ORM 三个线性通道依次存放遮蔽、粗糙度和金属度。高度图的中心差分跨边界循环，切线空间法线的绿色通道沿 +V。计算阶段是浮点数，输出量化到每通道 8 位。单边上限 4096，制作阶段的多层数组占用远大于图片大小，宜先用 256 或 512 调试。
- `box_uv` 在构造完一个材质槽后调用，会覆盖该槽的旧 UV。三角形按面法线最大分量决定投影轴。投影边界拆点并保留法线、色彩和关节。适合硬表面，弧面连续的花纹宜由 `SurfaceMesh.grid` 或 `indexed` 自己铺设 UV。白色顶点保留贴图色彩，可按局部遮蔽渐暗顶点。
- 同一材质跨多个模型复用时，把字节分别输出为游戏中的 PNG，并用 `mesh.materials` 按名字绑定 `albedo`、`normal`、`orm`。使用 `mesh.materials["*"]` 可设置其余槽。材质内留出高光和暗部，参照[室内布光](lighting.md)从同一角度检查材质在不同灯光下的反射。
