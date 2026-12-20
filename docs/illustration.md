# 让同一套灯光服务不同画风

Windows 的 D3D12 主视图可以给单个模型的材质槽指定明暗分区、描线与反光方式。相机、骨骼、实例、时序重建、雾和曝光仍走同一场景。先保留熟悉的光照，选一块材质改成 `cel`，以同一段移动和转身回放对照。设备和渲染端设置见[原生绘制](native-gpu.md)。

## 从一块材质开始

在 Studio 的 Windows 播放器中暂停画面，选择带网格的对象，在「试调材质 → 分色」切换光照模式。按住 Alt 单击画面可选中具体的材质槽，适合分别试调头发与眼睛。用面板底部的贴图入口检查遮罩的各颜色通道，用「对比」查看同一帧。临时修改会留在面板内，应用到草稿后可以整组撤销。使用「像素」从已绘制的分色表面进入试调，会直接转到这一页。

下面一段可直接放在实体里。先在明亮天空、背光、建筑阴影下转动镜头，然后从远处走近。查看明暗线的位置，最后再加描线与高光。

```json
{
  "id": "sample",
  "mesh": {
    "model": "@sphere",
    "color": "#daeaff",
    "materials": {
      "*": {
        "shading": "cel",
        "shadeColor": "#998abf",
        "shadeThreshold": -0.06,
        "shadeSoftness": 0.055,
        "inkColor": "#252047cf",
        "inkWidth": 1.35,
        "highlight": 0.16,
        "rimLight": 0.32
      }
    }
  }
}
```

精确的槽名优先于 `*`。可以用[独立材质文件](materials.md)或 Lua 调参。同一个模型的发丝、皮肤、衣料、金属可分别选择响应。切回 PBR 时保留参数，便于反复比较。

```lua
c.material3D("sample", "*", {shading="hair", highlight=.47, rimLight=.36})
c.material3D("sample", "*", {shading="pbr"})
```

| shading | 主要用途 | 建议观察 |
| --- | --- | --- |
| pbr | 默认物理材质 | 粗糙度、金属度及扩展材质层 |
| cel | 衣料、装饰、建筑 | 两级受光、粗糙度与高光边界 |
| skin | 手臂、颈部 | 交界处的暖色、较弱的环境遮蔽 |
| face | 随头转动的脸 | 基于模型局部 +Z 和主光方位的明暗分界 |
| eye | 虹膜、眼线等 | 维持眼部可读性，可画虹膜上下渐变 |
| hair | 头发或类似纤维表面 | 跟随视线和主光的冠状高光、受光边缘 |
| foliage | 叶片与花瓣 | 结合 transmission 表现透光，检查正反面 |

## 分配光与线

| 字段 | 单位或范围 | 调整方法 |
| --- | --- | --- |
| shadeColor、inkColor | sRGB 十六进制或 RGBA 数组 | 暗部乘色、笔色。A 分别调暗部染色量和落笔力度 |
| shadeThreshold | −1 到 1 | 提高阈值会缩小亮面，脸上作用于遮罩阈值与归一化偏角之差 |
| shadeSoftness | 0 到 1 | 明暗过渡半宽。过小易闪烁，着色器还会按像素足迹柔化 |
| inkWidth | 0 到 4 | 1080 像素高时的笔宽，0 关闭深度线，随画面高度缩放 |
| highlight、rimLight | 0 到 4 | 高光与边光增益。逆光时，边缘还会拾取主光的颜色 |
| shadowStart | 0 到 2 米 | 沿日光偏移阴影查询起点。小物体用毫米量级，面部应略短于头部厚度 |
| matcapMap、matcapStrength | 贴图、0 到 4 | 在视图空间按法线取样，叠加进高光，受 highlight 与遮罩 B 共同调节 |
| shadeRamp | sRGB 贴图 | 横向按受光程度从阴影读到亮面，纵向按环境 rampPhase 选择色带行，A 为覆盖权重 |

`shadeMap` 是线性数据贴图，使用主纹理 UV。建议用无损 PNG，不要把方向图作为普通颜色做伽马校正。材质反光图 `matcapMap` 按 sRGB 解读。

| 模式 | R | G | B | A |
| --- | --- | --- | --- | --- |
| cel、skin、foliage | 0.5 中性，增亮偏向受光 | 预留 | 高光权重 | 边光权重 |
| hair | 0.5 中性，增亮偏向受光 | 发束亮带偏移，0.5 中性 | 高光权重 | 边光权重 |
| face | 主光在头部 −X 侧的光照阈值 | +X 侧的光照阈值 | 鼻尖或唇峰高光 | 额前发影权重 |
| eye | 虹膜渐变亮度 | 下部反射权重 | 高光权重 | 边光权重 |

制作面部图时，对多组方位角分别画希望受光的区域。把每个像素最后仍受光的角度除以 180°，左右分别存到 R 与 G。无贴图时使用固定转折角。头部方向随蒙皮矩阵变化，导入时检查静止面朝 +Z，向上为 +Y。额前投影要有不透明面部、非零描线宽度、`shadeMap` 和大于 0.009 米的 `shadowStart`。过大的偏移会漏掉外界近处遮挡，侧面与极近镜头也可能看不到屏幕外的发丝。

深度线只读取主视图的不透明深度，比较四个方向的邻域。能从花纹和同深度的材质接缝中分离轮廓。极细发丝、几乎重合的表面仍可能断线。透明混合只参与着色。图层顺序、硬件深度、镜面射线的二次命中与间接光均沿用现有管线，镜中没有主视图描线。PBR 透射和镜面物件建议保留默认模式。GL 和 Web 不提供这套分区着色。

## 多套明暗色带

可以用 256×1 的 PNG 制作单条渐变，或按行排列多种时段。图片左端对应背光，右端对应全亮。着色器按明暗分区和外界遮挡的合成值读色，亮部也可以带色。RGB 是对模型基色的乘色，仍受光源、环境色和曝光影响。A 为 1 时替换默认明暗配色，为 0 时使用原有 `shadeColor` 配色。遮罩图与色带图的采样坐标各自独立。

```lua
c.material3D("sample", "*", {shading="hair", shadeRamp="assets/palette.png"})
c.environment({rampPhase=.5})
```

`rampPhase` 范围 0 到 1，默认 0。0 选最上面一行，1 选最下面一行。三行时 0.5 正好选中间一行。会在相邻行的中心之间连续插值，始终读取原始尺寸，避免 MIP 串色。可在 Studio「调色 → 色带行」或环境轨道中统一驱动。外部 PMX 的纵向 Toon 图可用 [toon_curve](pmx.md) 变换方向。头发的缎带状高光跟随蒙皮的局部 +Y 与曲面法线，垂直发旋附近自动减弱。用遮罩 G 轻微打破规则形状，再用 B 局部降低强度。

## 让天空和海水呼应角色

```lua
c.environment({clouds=.49, cloudBands=.82, cloudShade="#9dbafa", shafts=.22})
c.ocean({height=-2.5, waveBands=.86, reflection=.68, waveScale=1.35})
```

- `cloudBands` 与 `waveBands` 都在 0 到 1，默认 0。云依照朝阳方向的光学厚度和高度分区，`cloudShade` 控制背光面的底色。海面按波峰和受光角增加断续的反光与泡沫线，物理采样 `waterAt` 保持相同。
- `shafts` 是非负散射强度，默认 0。启用太阳阴影并具备 DXR 1.1 时，D3D12 对近处相机射线做 12 次可见性积分，复用局部灯的半分辨率体积光缓冲。低太阳角度下先试 0.1 到 0.3，同时留意 `mistSun` 与曝光。半透明物体和细叶附近可能有残余噪声。
- 镜头序列与 Lua 都可改这组值。按帧调光时保持风向和云速连续，可以减少切换时的跳变。明暗分区先于雾和最终色调曲线，调曝光会同时影响场景和角色。

## 检验

运行 `python -B -m tests illustration`，使用程序球体检查材质切换、朝向、单采样和多采样、粒子与光线追踪资源切换、云海参数。开发版的 `resources.gpu.stage` 提供 `illustratedDraws` 和 `ink`。像素检查里的 `finish` 显示实际模式及参数，诊断 RGB 为线性值。先核对遮罩与灯光方向，再调整角色色彩。

设计参考包括 [Guilty Gear Xrd 的造型与动画分享](https://media.gdcvault.com/gdc2015/presentations/Motomura_Junya_GuiltyGearXrd.pdf)、[按光照方向制作面部遮罩](https://erichu33.github.io/ASPDocs/en/articles/face-shadow-map-creation-and-baking-workflow.html)和 [Guerrilla 的体积云制作分享](https://www.guerrilla-games.com/read/nubis-authoring-real-time-volumetric-cloudscapes-with-the-decima-engine)。本页演示用的场景、色板、数据纹理和测试均可在本仓库内生成。
