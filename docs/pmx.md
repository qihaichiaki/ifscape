# 从 MMD 的 PMX 选择材质并导入角色

当原模型包含多套外观、表情和细密的绑定时，可用 `asset pmx` 先检查索引，再选择要进入游戏的部分。工具读取 PMX 2.0 和 2.1 的 UTF-16LE 或 UTF-8 文件。输出是自包含的 GLB，播放器无需 PMX、外部贴图或 Python。转换端需要 NumPy，转码 BMP、TGA 时还需 Pillow。

先查看原作者条款，确认修改、使用场景、署名和导出范围。同一模型所用的贴图与动作也可能有独立授权。限制外传的源文件及派生物请留在受许可的环境，避开公共仓库和通用发行包。选用贴图时会嵌入整张图集，隐藏材质也可能共用该图集。

## 只读检查

在工作包目录运行以下 PowerShell。使用源码时将 `.\Ifscape.Cli.exe` 换成 `python -B ifscape.py`。示例假定已准备一个名为 `bell.pmx` 的风铃模型。

```powershell
.\Ifscape.Cli.exe asset pmx "..\MyGame\art\bell.pmx" --json
.\Ifscape.Cli.exe asset pmx "..\MyGame\art\bell.pmx" --details --json
```

默认返回源文件 SHA-256、版本、网格及绑定规模、SDEF 和 QDEF 顶点数。加 `--details` 展开材质、贴图、骨骼、形变、刚体和关节清单。所有索引从 0 开始。检查阶段不加载图片，也不生成模型。

- `bones` 保留追加旋转、平移的来源 `inherit` 和系数 `factor`。追踪刚体骨到实际的蒙皮接收骨时，需检查这条继承路径。
- `rigidBodies` 可查形状、位姿、质量、阻尼、摩擦、恢复系数、模式和碰撞过滤。文件内的 `collisionMask` 为许可位，两个刚体必须互相允许对方的 `group`。Python 用 `a.collides_with(b)` 检查。
- `joints` 给出连接的刚体、位姿、平移与旋转的上下界和弹簧。清单保留 PMX 原单位与弧度。对 6 自由度关节，`freeAxes` 前三项是平移 XYZ、后三项是旋转 XYZ。下界大于上界表示自由，相等表示锁定。不要排序上下界。

材质记录中的 `sphere` 是球面贴图索引，`sphereMode` 的 0、1、2、3 依次为关闭、相乘、相加和子纹理。`toon` 在 `sharedToon=false` 时指向外部贴图，在 `true` 时表示共享色带编号。外部贴图索引 −1 表示未绑定。目录中有贴图并不意味着当前材质使用它。对照 `edge`、`edgeScale` 与模型轮廓做调色参考，不能直接把 PMX 模型单位当作屏幕像素。

### 读取外部 Toon 色带

在仓库根目录运行下面的 Python 示例，选一个有独立 Toon 绑定的材质。函数按图片垂直中线从底部阴影采到顶部亮面，返回形状为 `(256, 3)` 的 0 到 1 范围 sRGB 数据。可将多行堆叠，保存为[明暗色带](illustration.md)供昼夜插值。共享色带文件需自行准备。球面相加贴图可作为 `matcapMap` 的调色起点，球面相乘和子纹理需另行适配。

```python
from pathlib import Path
from toolchain.assets import pmx
from toolchain.assets.pmx_glb import toon_curve

path = Path("../MyGame/art/bell.pmx")
model = pmx.load(path)
for slot in model.materials:
    if not slot.shared_toon and slot.toon >= 0:
        row = toon_curve(path.parent, model, slot.toon)
        print(slot.name, row[0], row[-1])
```

## 选择和转换

在 `MyGame/art/bell.json` 保存配方。这里的材质 0 绑定到贴图 0，形变 0 是顶点形变。请按实际清单修改。

```json
{
  "schema": "ifscape.pmx/1",
  "scale": 0.08,
  "origin": [0, 0, 0],
  "names": {"0": "Top", "1": "Edge"},
  "meshes": {
    "Flag": {
      "surfaces": {
        "Fabric": {"source": [0], "texture": 0, "doubleSided": true}
      },
      "expressions": {"Blown": 0}
    }
  }
}
```

```powershell
.\Ifscape.Cli.exe asset pmx "..\MyGame\art\bell.pmx" --profile "..\MyGame\art\bell.json" --out "..\MyGame\assets\bell.glb" --json
```

`--profile` 和 `--out` 需成对给出。核对返回的 `output`，保留 `output.sha256`。重导到同一路径时追加 `--replace 旧GLB的SHA256`，只有文件仍匹配时才替换。把配方和素材来源一起保存，改动贴图后也须重新导出。

- `scale` 必填，每个 PMX 单位换算成多少米。模型比例没有统一值。先估算尺度，再在引擎里量门框、鞋底和手持物。`origin` 用 PMX 的原始单位，默认全零。转换先减去原点，再按 `[scale,scale,-scale]` 变换位置，同时翻转法线 Z 和三角形绕序。常见面向 −Z 的 PMX 转换后面向 +Z。
- `names` 可把骨骼编号映射为挂点名。全部骨骼保留原编号，可直接用 `#0` 一类 [节点引用](model_nodes.md)。只改名字不会重做绑定。
- 每个 `meshes` 条目生成同名节点和一套蒙皮。每套最多 256 根实际有正权重的骨骼。大型角色可把脸、头发、外套和躯干分开，各用一套紧凑的关节表，共享骨架。
- 每个 `surfaces` 条目生成一个材质。必填的 `source` 可合并多个 PMX 材质编号，整个配方中同一个编号只能出现一次。仅选中的面进入 GLB。`factor` 默认取第一项的漫反射 RGBA，`doubleSided` 默认取第一项的双面开关。
- `texture` 显式填写 PMX 贴图编号。省略时使用纯色。贴图路径以 PMX 所在目录为根，拒绝绝对路径、上级引用与逃逸的链接。PNG、JPEG 原样嵌入，BMP、TGA 转成 PNG。
- 表面另可设置 `roughness`、`metallic`、`alpha`（`OPAQUE`、`MASK` 或 `BLEND`）、遮罩 `cutoff` 和 [若境材质](materials.md) 的 `ifscape` 字段。默认不透明，原贴图中的镂空需要显式选用遮罩或混合。
- `expressions` 把名字映射到 `kind=1` 的顶点形变。只为实际需要表情的网格开通，避免为其他部件重复分配缓冲。运行时按 [形变目标](morph3d.md) 的方法驱动。

```lua
c.morph3D("bell", "Flag", "Blown", 0.35)
```

## 在工程脚本中定制

可从引擎源码调用 `toolchain.assets.pmx.load` 和 `toolchain.assets.pmx_glb.PmxScene`，给指定部件补权重、改顶点色、烘焙动作。下例对上面的风铃做一次小幅摆动。由调用者决定保存路径。

```python
from toolchain.assets import pmx
from toolchain.assets.pmx_glb import PmxScene

model = pmx.load("art/bell.pmx")
scene = PmxScene(model, scale=0.08)
scene.add_mesh("Flag", {"Fabric": (scene.triangles(0), {"doubleSided": True})})
scene.clip("Gust", [0, 0.5, 1], {0: [[0, 0, 0, 1], [0.1, 0, 0, 0.995], [0, 0, 0, 1]]})
blob = scene.bytes()
```

局部旋转轨道按 XYZW 四元数给出。可选的 `translations` 是相对绑定位置的米制偏移。`duplicate_vertices` 可复制一组点的绑定和材质属性用于衣边，复制点不继承原始形变的位移。在 `add_mesh` 之前改顶点数组，直接传入纹理时使用 PNG 或 JPEG 的字节串。

### 用 Jolt 驱动原始刚体图

使用上面的 Python 制作流程时，可以把同一份 `PmxScene` 的物理绑定输出到独立文件。编号、原点和缩放来自导出 GLB 的场景。重排骨骼后需重新生成。模型和物理描述遵守同一套授权限制。

```python
import json
from pathlib import Path
from toolchain.assets.pmx_physics import rigid_profile

profile = rigid_profile(scene, substeps=2, iterations=10, warmup=30)
Path("assets/bell.physics.json").write_text(json.dumps(profile), encoding="utf8")
```

在每次固定更新的动作、层和 IK 之后调用一次。相机、插槽与渲染读取同一姿态。角色复位时传 `reset=true`，暂停后用 0 秒采样不会推进时间。

```lua
local r = c.spring3D("bell", "assets/bell.physics.json", {seconds=dt, reset=teleported})
```

`ifscape.rigidRig/1` 使用 Jolt 的独立角色空间。轴向与 GLB 一致，`unit` 是一个模型单位对应的米数。模拟使用原长度单位和每秒平方 98 单位的向下重力，保留小物体的惯量、弹簧力矩与约束尺度。运动学锚点在子步之间插值。平移随角色移动，世界轴不旋转，角色加速和转向保留惯性。每次更新把速度、接触及约束历史随姿态保存，可以从同一个检查点分叉或让多名角色共享配方。

- 三种形状使用半径、盒半长和胶囊直段全长。碰撞需双向许可。响应沿用摩擦与恢复系数乘积，胶囊按包围盒估算惯量。将每秒阻尼 `d` 换为单步保留率 `(1-min(d,1))^h`，角速度使用等效的 Jolt 阻尼系数。线速度在本步外力之前衰减，避免完全阻尼抵消重力。可对照 [Bullet 的阻尼时序](https://github.com/bulletphysics/bullet3/blob/master/src/BulletDynamics/Dynamics/btDiscreteDynamicsWorld.cpp) 与[外力冲量](https://github.com/bulletphysics/bullet3/blob/master/src/BulletDynamics/ConstraintSolver/btSequentialImpulseConstraintSolver.cpp)。参见 [Bullet 刚体](https://github.com/bulletphysics/bullet3/blob/master/src/BulletDynamics/Dynamics/btRigidBody.cpp)。
- PMX 的自由轴在 Jolt 中显式留空。非零锁定平移进入锚点。活动轴的弹簧用位置马达。Jolt 的[六自由度约束](https://jrouwe.github.io/JoltPhysics/class_six_d_o_f_constraint_settings.html)用扭转和四棱锥摆角表示角限位，与 [Bullet 的 XYZ 角和弹簧马达](https://github.com/bulletphysics/bullet3/blob/master/src/BulletDynamics/ConstraintSolver/btGeneric6DofSpringConstraint.cpp)在大角度和复合约束下会产生差异。
- 模式 0 跟随动画，1 写回位置与旋转，2 保持相对父级的动画平移。多刚体同骨时保留所有质量和关节，按文件顺序取最后一个动态写入者。支持由动态骨直接驱动的位移和旋转追加。动作端负责其余追加、IK 与轴约束。避免在同一写入骨上再次叠加预制次级曲线。
- `substeps` 为每 1/60 秒的子步数，`iterations` 为速度迭代数，`warmup` 为复位预热子步数。关节还可指定局部 `iterations`，由 Jolt 在同一约束岛内取最大值。连接同骨骼的多个动态体时，`coupled_iterations` 默认将该岛提升至至少 24 次，避免冗余约束在快速换向时产生持续偏转。可选的 `inertia` 默认各轴为 1。若游戏弹道重力与模型不同，可单独换算竖向根加速度。每个刚体可指定 `wind` 作为相对气流的速度响应系数，默认 0。环境接触由 [spring3D](spring3d.md) 的 `obstacles` 提供。
- 报告的 `rigidBodies`、`constraints`、`rigidSubsteps` 给出实际刚体、有效连接和本次子步数。首尾同一刚体的连接只保留源记录。`joints` 是独立驱动骨数，`contacts` 是末子步接触流形数，`maxOffset` 和 `rmsSpeed` 以驱动骨原点计。检查摆动幅度时也应测量实际蒙皮末端。

仅支持 PMX 刚体和类型 0 六自由度弹簧关节。旋转使用 YXZ，骨骼须为刚性变换。动作与物理分工可参考 [babylon-mmd 对 PMX 的说明](https://noname0310.github.io/babylon-mmd/docs/reference/understanding-mmd-behaviour/introduction-to-pmx-and-pmd/#physics)。对照应使用相同动作、根轨迹、采样时间和蒙皮，分别测量静态偏置、动态跨度和逐帧突变。

### 从物理绑定提取制作数据

解析器保留 IK、追加变换、刚体和关节等创作信息。下列方法将选中的数据用于 [spring3D 衣片和身体随动](garment3d.md)。原始编号来自 `--details`。先确认材质与权重，再定响应参数。

| 调用 | 用途 |
| --- | --- |
| `scene.collider(body, node=receiver)` | 把球或胶囊换算到指定接收骨局部，省略时沿用原骨。适合把原碰撞体交给控制蒙皮的继承骨。检查轴向和半径。 |
| `scene.mount_frame(joint, body, node=receiver)` | 用相连的 6 自由度关节和刚体得到 `node`、`anchor`、`center`、`frame`。处理尺度、手性及 YXZ 旋转。省略接收骨时沿用刚体骨。需另给 `travel` 或 `angle`。 |
| `panel = model.panel(roots, ends)` | 按列给出相同数量的首尾骨编号。逆向追踪父级，尾骨只作末端参照。`longitudinal` 为各驱动骨到父骨的关节，`transverse` 为逐排横向关节。缺失、重复、列长不一或部分闭合都会报错。用 `panel.spring_chains()` 和 `panel.closed` 写入衣片。 |
| `scene.smooth_skin(vertices, bones, sigma)` | 导出前按绑定空间距离平滑一组骨的权重。给贴合的多层衣料、皮肤与滚边一起选点，离散的 UV 缝也能传递运动。其余骨权重不变，每顶点仍最多四影响。 |
| `scene.skin_point(vertex)` | 取一个顶点的归一化权重与各骨局部偏移，可直接用作 `skinContacts` 中的单点。 |
| `scene.skin_samples(vertices, spacing)` | 按候选优先序保留间距至少为 `spacing` 米的点，滤掉 UV 缝的重复顶点。拟合网格和修改权重后再取样。 |

`smooth_skin` 在场景副本中操作，适用于局部修整。选区包含随动骨与相邻躯干骨，`sigma` 为模型单位下的高斯标准差，影响在三倍距离内衰减至零。先在很小的空间格内取平均，避免密集滚边压过底布。每个顶点保留这组骨的总权重。自由悬挂的衣片、手臂等需要各自独立运动的部分应分开选区。在 `add_mesh` 和碰撞取样之前完成，之后同时观察短边拉伸和整体运动行程。

这些接口保留了具体的几何关系。刚体质量、六轴限制与布料柔度的对应取决于材质、拓扑和模拟时钟，需用相同动作校验静态偏置、回弹与接触。

## 适用范围

GLB 使用最多四影响的线性蒙皮。SDEF 和 QDEF 沿用原权重，特殊的变形算法没有复现。导出保留骨架和选择的顶点形变，MMD 的 IK、追加变换、分组形变、额外 UV、球面贴图和物理解算需按项目需要重建或烘焙。当前不接收有软体条目的 PMX 2.1，也不读取 VMD 动作。已有骨架动作可另走 [重定向](retarget.md)。

格式参考 [PMX 2.0 说明](https://gist.github.com/DeXP/16ccdd09841bdc1961e0) 和 [PMX 2.1 字段说明](https://gist.github.com/Binsk/3bfd792e2dd4aa9cd6bb45dd05c0727e)。最小测试模型与转换断言见 [test_pmx.py](../tests/cli/test_pmx.py)。
