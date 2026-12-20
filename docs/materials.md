# 从一块石头做一组材质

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
```

`albedo`、`normal`、`orm`、`emissionMap` 使用 `assets/` 下的 PNG 或 JPEG。`metallic` 和 `roughness` 的因子范围是 0 至 1，`-1` 恢复模型值。

## 空间和通道

- `Tile((宽, 高), span=(水平米数, 垂直米数))` 提供以像素中心为采样点的 `u`、`v`。左上为原点，V 向下。单值表示正方形。示例将两米映射到一次重复，物理高度采用米，换分辨率后凹凸强度基本不变。
- `noise` 是周期值噪声，范围 −1 至 1。第一个参数为初始格数，第二个为随机流编号。相同种子和流编号允许不同脚本复现同一层。每个八度将格数加倍，`gain` 控制振幅。用周期场扭曲坐标可保留接缝连续性。
- `distance, edge, tone = t.cells((8, 4), 3, jitter=.3)` 提供最近点距离、次近与最近距离之差、同一区块共享的随机色阶。用小于阈值的 `edge` 绘制石缝。距离单位为该轴的格宽，第二项只近似描述缝宽。
- `material` 返回 `texture`、`orm` 和可选的 `normal` PNG 字节，配套因子为 1。颜色为 0 至 1 的 sRGB，ORM 三个线性通道依次存放遮蔽、粗糙度和金属度。高度图的中心差分跨边界循环，切线空间法线的绿色通道沿 +V。计算阶段是浮点数，输出量化到每通道 8 位。单边上限 4096，制作阶段的多层数组占用远大于图片大小，宜先用 256 或 512 调试。
- `box_uv` 在构造完一个材质槽后调用，会覆盖该槽的旧 UV。三角形按面法线最大分量决定投影轴。投影边界拆点并保留法线、色彩和关节。适合硬表面，弧面连续的花纹宜由 `SurfaceMesh.grid` 或 `indexed` 自己铺设 UV。白色顶点保留贴图色彩，可按局部遮蔽渐暗顶点。
- 同一材质跨多个模型复用时，把字节分别输出为游戏中的 PNG，并用 `mesh.materials` 按名字绑定 `albedo`、`normal`、`orm`。使用 `mesh.materials["*"]` 可设置其余槽。材质内留出高光和暗部，参照[室内布光](lighting.md)从同一角度检查材质在不同灯光下的反射。
