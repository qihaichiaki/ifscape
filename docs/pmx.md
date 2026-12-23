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

### 让辅助骨跟随接地和 IK

在生成动作前调用 `toolchain.assets.pmx_physics.animation_appends(scene, receivers)`，按 PMX 受体编号选择由动画关节驱动的普通追加关系。函数在 glTF 接收节点的 `extras.ifscapeAppend` 保存 `source` 节点名或编号、旋转系数 `turn` 和位移系数 `shift`。例如 `{"source":"#30","turn":0.6}` 让肘部辅助骨接收肘关节 60% 的局部旋转。只在来源上制作这部分动作，避免在受体本身的轨道里重复烘焙。

若境在动画层、惯性、接地和 IK 之后，读取来源相对绑定的局部变化。局部平移按比例累加，旋转取单位四元数到源增量的短弧插值后右乘，保留受体自己的独立运动。关系按依赖顺序求值。旋转和位移系数均允许负值，范围为 −10 到 10。两端使用 TRS 节点，要求正的均匀缩放。标准 GLB 查看器会忽略此附加信息。

这个入口不接收 PMX 的局部追加标志 0x80 或直接由物理驱动的源与受体。物理来源在刚体求解后写回。腿部控制骨、变形骨与已展开的 IK 可能表示同一运动，先确定写入者再决定保留哪些追加关系。实现参考 [babylon-mmd 的追加求解](https://github.com/noname0310/babylon-mmd/blob/main/src/Runtime/appendTransformSolver.ts)。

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

- 三种形状使用半径、盒半长和胶囊直段全长。碰撞需双向许可。响应沿用摩擦与恢复系数乘积，胶囊按包围盒估算惯量。将每秒阻尼 `d` 换为单步保留率 `(1-min(d,1))^h`，角速度使用等效的 Jolt 阻尼系数。动态体角速度上限随步长设成每步 π/4，避免高频解算沿用 60 Hz 的速度上限。这是对 [Bullet 单步旋转保护](https://github.com/bulletphysics/bullet3/blob/master/src/LinearMath/btTransformUtil.h)的近似，两个后端的积分方法有差别。线速度在本步外力之前衰减，避免完全阻尼抵消重力。可对照 [Bullet 的阻尼时序](https://github.com/bulletphysics/bullet3/blob/master/src/BulletDynamics/Dynamics/btDiscreteDynamicsWorld.cpp) 与[外力冲量](https://github.com/bulletphysics/bullet3/blob/master/src/BulletDynamics/ConstraintSolver/btSequentialImpulseConstraintSolver.cpp)。参见 [Bullet 刚体](https://github.com/bulletphysics/bullet3/blob/master/src/BulletDynamics/Dynamics/btRigidBody.cpp)。
- PMX 的自由轴在 Jolt 中显式留空。非零锁定平移进入锚点。活动轴的弹簧用位置马达。Jolt 的[六自由度约束](https://jrouwe.github.io/JoltPhysics/class_six_d_o_f_constraint_settings.html)用扭转和四棱锥摆角表示角限位，与 [Bullet 的 XYZ 角和弹簧马达](https://github.com/bulletphysics/bullet3/blob/master/src/BulletDynamics/ConstraintSolver/btGeneric6DofSpringConstraint.cpp)在大角度和复合约束下会产生差异。
- 模式 0 跟随动画，1 写回位置与旋转，2 保持相对父级的动画平移。多刚体同骨时保留所有质量和关节，按文件顺序取最后一个动态写入者。支持由动态骨直接驱动的位移和旋转追加。动作端负责其余追加、IK 与轴约束。避免在同一写入骨上再次叠加预制次级曲线。
- 每 1/60 秒的 `substeps` 是物理子步数，`warmup` 是复位时的预热子步数。Jolt 在约束岛内使用最大的速度迭代数 `iterations`。`rigid_profile` 对同一骨骼上多个动态体相连的岛至少使用 `coupled_iterations` 次迭代，默认 18。其运动学支点的 `priority` 为 1，在普通关节之后解算，减小冗余约束下的锚点误差。
- 六自由度关节在每个子步用上一子步冲量的 99.7% 作为迭代初值，仍按步长比换算。闭合衣片受压时，多条约束能产生互相抵消的冲量，速度误差接近零也无法消除它们。全量复用会让这部分载荷不断积累，关节轴转动时又转成额外动能。按子步衰减初值后，过期分量约 231 次求解减半，当前的承重和碰撞仍由本步迭代求出。该处理只用于 `rigidRig` 关节，风力、刚体速度、蒙皮反力与普通场景约束均沿用原有计算。
- 保留三轴完整的根速度变化，并平均分到子步。单位时间内的速度变化由真实位移求出，求解器不需要游戏的跳跃重力配置。刚体可设 `wind` 作为将场景风速换为外加速度的增益，默认 0，静风不引入额外阻尼。场景接触由 [spring3D](spring3d.md) 的 `obstacles` 提供，保留掩码为零的物体不参与接触这一约定。
- 报告的 `rigidBodies`、`constraints`、`rigidSubsteps` 给出实际刚体、有效连接和本次子步数。首尾同一刚体的连接只保留源记录。`joints` 是独立驱动骨数，`contacts` 是末子步接触流形数，`maxOffset` 和 `rmsSpeed` 以驱动骨原点计。检查摆动幅度时也应测量实际蒙皮末端。

仅支持 PMX 刚体和类型 0 六自由度弹簧关节。旋转使用 YXZ，骨骼须为刚性变换。动作与物理分工可参考 [babylon-mmd 对 PMX 的说明](https://noname0310.github.io/babylon-mmd/docs/reference/understanding-mmd-behaviour/introduction-to-pmx-and-pmd/#physics)。对照应使用相同动作、根轨迹、采样时间和蒙皮，分别测量静态偏置、动态跨度和逐帧突变。

Windows 上，动态体与关节规模都达到 Jolt 大岛拆分阈值时，运行中的角色共享至多 4 个 Jolt 工作线程，调用线程也参与计算。线程池忙时，该角色在当前线程上独立求解。并行接触回调只记录各接触对的净冲量，子步结束后按稳定顺序归并，避免回调顺序影响关节。最后一个大角色释放时回收线程池。

### 动态穿脱部件

给每个可选部件分配一个二进制位。每次物理步进传入当前缺席部件的总掩码，默认 0。材质可见性由游戏在同一帧更新。

```lua
local absent = (cape and 0 or 1) | (coat and 0 or 2)
local r = c.spring3D("actor", "assets/rig.json", {seconds=dt, disabledParts=absent})
```

`bodies` 与 `skinContacts` 的每一项都可用以下字段，取值为 32 位无符号整数。未指定或为 0 时不限制，多项条件需同时满足。

| 字段 | 启用条件 | 用途 |
| --- | --- | --- |
| `parts` | 指定位全部穿戴 | `3` 表示只在披风与外套同时穿戴时处理层间接触 |
| `anyParts` | 指定位至少一位穿戴 | `3` 表示披风和外套共用的支点 |
| `unlessParts` | 指定位全部脱下 | `2` 表示脱下外套后启用内层表面 |

带 `support` 的接触项及其 `support.outerFit` 还可在各自的 `samples` 旁设置 `sampleParts`。按原次序分段，例如 `[{"count":20,"parts":1},{"count":8}]` 表示 20 个披风探针和 8 个常驻探针。每段 `count` 为正整数，总和须覆盖全部样点。手指可以继续作用于单层衣物，另一层的探针则随该层一起停用。整项条件优先。请为服饰的刚体、接触面、样点和边约束分别标注条件，运行时不会从蒙皮权重推断归属。

移除时刚体退出 Jolt 碰撞检测和积分，关联关节停用，取消该骨骼的物理写回与追加。多刚体同骨仍按原图选择最后一名写入者，建议将同骨的动态体一起切换。重新穿戴的刚体从当前动画步的起点和动画速度进入求解，关联关节清除旧冲量。保留其余部件的速度、关节历史和接触状态。切换时保持同一份配方，不传 `reset=true`。零秒读取沿用最近完成的状态，槽位还原会恢复当时的部件组合，之后继续传入目标掩码。

### 用关节追随动作

`drives` 在已解算 IK 的姿态上叠加受力偏转。无需编辑原曲线或生成避让关键帧。仅设置带运动学碰撞体或有压力接触的关节，每条从根到驱动关节的路径须由动画控制，不能同时有物理或追加写入。允许 1 到 16 个关节。例如

```python
profile["drives"] = [
    dict(node="Elbow", inertia=I, frequency=3, damping=1, hinge=[0, 0, 1]),
    dict(node="Wrist", inertia=J, frequency=6, swing=[1, 0, 0]),
]
```

- `inertia` 用原模拟的质量单位乘长度单位平方。角色总重与布料面密度是制作侧的估计，先把二者换到同一个质量尺度。填写本肢段绕质心的横向惯量。`mass` 是本段质量，`center` 是从关节到质心的局部向量，按模拟长度单位填写。省略两项时只贡献旋转惯量。每个子步会用姿态和实际力臂重建整条链的关节空间惯量矩阵，远端质量只计一次。
- `hinge` 仅允许绕局部轴转动，`swing` 排除这一轴。两者省略时可自由转动。`frequency` 为回到目标的固有频率（Hz），`damping` 是阻尼比，默认临界阻尼。对局部角偏差做隐式比例微分控制，参考[稳定 PD 方法](https://www.jie-tan.net/project/spd.html)。无接触且余振消退时恢复动画。
- 每轴按当前惯量矩阵的对角元确定刚度和阻尼。用 Jolt 矩阵求解 `(M + h D + h² K) v' = M v − h K q + Jᵀ p`。用同一个逆矩阵预测自由运动和计算接触反力，保留关节间耦合。这里求的是相对运动目标的小角度变化，省略整个人体的科氏项和各向异性惯量。参见 [MuJoCo 对关节空间与接触空间的说明](https://mujoco.readthedocs.io/en/stable/computation/index.html) 和 [PhysX 的隐式关节驱动](https://nvidia-omniverse.github.io/PhysX/physx/5.7.0/docs/Articulations.html)。
- 蒙皮接触在子步内将双方的有效质量计入压力。在接触体两端共有的关节链上传递反向力矩，背面排序和显示余量 `fitMargin` 不产生反力。原生刚体接触从 [Jolt 的求解后回调](https://github.com/jrouwe/JoltPhysics/pull/2300)取净冲量及质心角冲量，计入下一子步的初速度。两条路径均用受力后的姿态更新下次接触。辅助骨继承最终转角。
- `trackedImpulses` 统计有非零关节力矩的蒙皮压力，`rigidReactions` 统计收到求解冲量的运动学刚体次数，`maxDeflection` 为本次调用的最大局部偏转角（度）。受力时对照动作目标应取 `PoseOutput::SpringSource`，查看实际轨迹应取最终蒙皮姿态。

### 补足蒙皮表面接触

先用原刚体图观察动态。若衣料顶点离自己的刚体很远，优先在接触带内增加无独立质量的蒙皮样点。生成时沿用 GLB 权重，运行时不再读取源网格。下例用动画驱动的手套向第 6 组衣片施力，`panel` 为作者选中的顶点索引。

```python
profile.update(
    colliders={"cuff": dict(nodeA="Elbow", nodeB="Wrist", radius=.035,
                            inside="Hip", wrap=.025, continuous=True, friction=.1)},
    skinContacts=[dict(samples=scene.skin_samples(panel, .02),
                       collide=["cuff"], radius=.004, compliance=.03)],
    surfaceFit=dict(groups=[6], pressureHz=15, passes=4, smoothing=.25,
                    maxShift=.08, response=.012, release=.035),
)
```

- `groups` 给出允许附加布面位移的原碰撞组编号。仅选中组内的模式 1 驱动骨及其无独立驱动的末端会产生这部分位移。与胶囊接触的样点需含选中组的影响骨，可附带固定点、身体等其他权重。三角支撑面允许对侧或关节受力。未指定分组时允许全部组。每个虚拟点最多 12 个影响项，普通样点与成对接触的数量上限为驱动骨数的 10 倍。
- `pressureHz` 非零时，在每个 Jolt 子步开始前采样带 `inside` 的外侧碰撞体。刚体当前位姿、线速度和角速度给出蒙皮点运动，碰撞体两端和局部偏移随动画插值。按刚体汇总压力，在 Jolt 速度求解中与原关节、接触一起迭代。法向用 `SpringPart` 计算隐式弹簧的有效质量与偏置，累计冲量只能推开表面。两条切向的合冲量限制在 `friction` 乘法向冲量的范围内。较高频率提高响应速度。`continuous` 估算相对线性轨迹的最近接，能检测端点都在半径之外的部分跨越。大角度旋转和未采样的薄褶仍会漏碰。
- `inside` 和可选的 `insideOffset` 指向衣片应处的一侧。`wrap` 影响接触方向，实际半径仍是两个半径之和。没有 `inside` 的内部胶囊仅作用于最终蒙皮。这里的半径、局部偏移与 `maxShift` 都按模型米填写。
- 物理子步结束后，再用 `passes` 轮迭代处理表面余量。先处理外部压力和内部支撑，再处理层间距和额外伸长。`smoothing` 沿原关节的邻边分摊位移，`compliance` 越大单次位移越小。`response`、`release` 分别给出表面响应与卸载的半衰期，单位秒。`maxShift` 只限制这部分平移，不改刚体运动或关节限位。位移不回写刚体速度，避免把表面修正当成下一步的弹射力。
- 成对接触 `{a, b, fraction}` 仅限制朝向外层的法向间距，`fraction` 取当前动画间隔的比例。`anchorA=true` 可以固定内侧受力端。用 `maxStretch` 代替 `fraction` 可限制单条边因接触修正产生的额外拉长，取当前模拟长度和动画长度乘倍数的较大值为上限。
- `surfaceImpulses` 统计所有子步受压的胶囊接触行，`supportImpulses` 统计受压的三角面接触行。`surfaceSweeps` 只统计胶囊两端时刻在外、途中进入的样点命中数，可包含同一刚体上的多个点。`skinContacts` 统计表面首轮的活动约束，`maxShift` 报告最终附加位移的最大值。比较离散与扫掠时固定动作、模拟时钟、碰撞半径和迭代数，再用渲染网格复核实际交线与回弹。

这一扩展借鉴了 [PhysX 虚拟粒子](https://nvidiagameworks.github.io/PhysX/3.4/PhysXGuide/Manual/Cloth.html)和 [Bridson 等人的衣料接触与摩擦处理](https://www.cs.ubc.ca/~rbridson/docs/cloth2002.pdf)。它依赖制作时选出的局部样点和层序，不保证全网格无交叉。

### 让两块蒙皮相互传力

在同一配方的 `skinContacts` 增加 `support`。对照中用实际蒙皮验证碰撞带，减少运动学代理与最终表面之间的偏差。以下例子使用上面的 `profile`、`panel` 和 `scene`，`leg_slots` 是身体表面材质编号。

```python
legs = scene.skin_surface(scene.triangles(*leg_slots))
legs.update(thickness=.04, friction=.12, continuous=True)
profile["skinContacts"].append(dict(support=legs, samples=scene.skin_samples(panel, .015),
                                    radius=.003, compliance=.02))
```

- `vertices` 为带权重点，`triangles` 为从零开始的三角形索引。所有支撑面合计不超过 65536 面，顶点和对应样点合计不超过 32768。角色共享绑定态 Jolt 包围盒树的拓扑，按子步更新各自的包围盒。Windows 在样点较多时并行查询，按固定顺序汇总。
- 普通支撑面取最近三角形。保持法线朝外，`thickness` 是背面搜索深度，`radius` 是接触距离，两者单位均为米。每个样点主承载体在同一接触带内只取最深的一处，避免密集采样放大载荷。速度求解通过实际重心坐标和蒙皮权重同时作用于双方的模式 1 刚体。即使身体软组织不属于 `surfaceFit.groups` 也可接收物理冲量。
- `pressureHz` 非零时，`samples` 和支撑面顶点都可受 `drives` 控制。接触力沿相反方向传到两侧，带动相关关节和父链。纯动画骨只提供速度。样点完全由动画控制时，改由接触三角形的主要受力骨汇总。接触双方至少一侧要能响应。
- 可在 `support` 同时给出 `stiffness` 和 `dissipation`，用 [Hunt–Crossley 接触](https://drake.mit.edu/doxygen_cxx/group__compliant__contact.html)描述柔软表面。闭合速度 `v` 为正，初始压入量 `x`，子步 `h`。每次速度迭代按 `k max(0, x + h v) max(0, 1 + d v)` 求法向力，将速度与压入量一起隐式求解。取一元二次方程较小的非负冲量根，分离时不施加拉力。`pressureHz` 仍须启用，该面不再使用频率确定刚度。若每个质量单位代表 `m` 千克，每个长度单位代表 `unit` 米，按 `k = 刚度(N/m) / m`、`d = 耗散(s/m) × unit` 换算。刚度按一个代表接触计，换网格需核对接触数量和合力。
- 嵌套衣层可给内层 `support` 加 `inside="Hip"` 和可选 `insideOffset`。沿从该点指向外层样点的方向查询内层最外表面。对反向的接触带交换两层，再设 `reverse=true`，适合检测敞开的边缘。每轮布面修正重新查找接触三角形，两侧受力骨不可共用。适用于有明确内外顺序的局部层叠。长拖尾自由翻转处不宜据此强制分层。
- 设置了 `inside` 的可动衣片可在 `support.outerFit` 提供 `samples`、`radius`、`thickness`。用最终关节姿态对应的外侧点拟合布面，例如在胶囊传力后补出手指轮廓。外侧点不可由拟合组驱动。默认只平移衣片。
- 对法线朝外且未设 `inside` 的支撑面，设置 `support.continuous=true`。对嵌套衣片的外侧样点，设置 `support.outerFit.continuous=true`。两者分别启用样点与运动三角形之间的预测接触，需要正的 `pressureHz` 和非零接触半径。每个子步按三角形三顶点和样点各自的线性运动更新包围盒和最近特征，法向允许先走完剩余间隙。外侧样点只给未被胶囊加载的主受力骨补充压力，显示拟合不再施加冲量。
- 胶囊、普通支撑面、外侧样点分别配置扫掠。两层衣料之间的有序射线仍按子步离散查询。预测接触参考 [Frostbite 的布料碰撞](https://media.contentapi.ea.com/content/dam/eacom/frostbite/files/gdc2018-chrislewin-clothselfcollisionwithpredictivecontacts.pdf)，使用 Jolt 的最近点和边缘法线修正。每对样点与面最多推进 12 次，仍可能漏掉高速旋转、边与边的交叉及样点之间的细褶。

对于动画父骨下的 `grants` 接收骨及其普通子骨，`support` 在每个子步按实际平移、旋转比例和两套支点得到接触位置。源为模式 1 时，求解器用同一速度映射的转置把冲量传回源刚体，支持同一点混合源骨与接收骨的权重。转动部分使用 [SO(3) 左雅可比](https://borglab.github.io/gtsam/so3/) 计算部分旋转的变化率。此路径不处理源为模式 2 或接收骨另有物理父骨的组合。`surfaceFit.groups` 只决定显示修正的对象。

### 把已求解的挂点烘成独立 GLB

离线参考、实时解算与普通骨骼回放可以共用同一份模型和镜头。用 `socket` 记录最终挂点的 `x`、`y`、`z`、`position` 四行，转换到统一的模型空间，保留需要比较的根运动。下面假定 `frames` 是 NumPy 数组，形状为 `(帧数, 骨数, 4, 3)`，`nodes` 是对应的 GLB 节点序号，包含所有祖先。

```python
from pathlib import Path
import numpy as np
from toolchain.assets.solved_pose import bake_solved

times = np.arange(len(frames)) / 60
bake_solved(Path("bell.glb"), Path("take.glb"), nodes, [("Drop", times, frames)])
```

输入须为刚性、单位缩放的 TRS 层级。每段时钟从零开始、严格递增，可以一次写多段。目标文件必须尚未存在。工具按父子变换还原局部平移和旋转，替换动画列表，去掉已录节点的 `ifscapeAppend`。回放这份副本时关闭实时物理和 IK。骨骼之外的表情、音频和材质变化需要另行记录。烘焙副本沿用原模型的使用限制。

### 从物理绑定提取制作数据

解析器保留 IK、追加变换、刚体和关节等创作信息。下列方法将选中的数据用于 [spring3D 衣片和身体随动](garment3d.md)。原始编号来自 `--details`。先确认材质与权重，再定响应参数。

| 调用 | 用途 |
| --- | --- |
| `scene.collider(body, node=receiver)` | 把球或胶囊换算到指定接收骨局部，省略时沿用原骨。适合把原碰撞体交给控制蒙皮的继承骨。检查轴向和半径。 |
| `scene.mount_frame(joint, body, node=receiver)` | 用相连的 6 自由度关节和刚体得到 `node`、`anchor`、`center`、`frame`。处理尺度、手性及 YXZ 旋转。省略接收骨时沿用刚体骨。需另给 `travel` 或 `angle`。 |
| `panel = model.panel(roots, ends)` | 按列给出相同数量的首尾骨编号。逆向追踪父级，尾骨只作末端参照。`longitudinal` 为各驱动骨到父骨的关节，`transverse` 为逐排横向关节。缺失、重复、列长不一或部分闭合都会报错。用 `panel.spring_chains()` 和 `panel.closed` 写入衣片。 |
| `scene.smooth_skin(vertices, bones, sigma)` | 导出前按绑定空间距离平滑一组骨的权重。给贴合的多层衣料、皮肤与滚边一起选点，离散的 UV 缝也能传递运动。其余骨权重不变，每顶点仍最多四影响。 |
| `scene.skin_point(vertex)` | 取一个顶点的归一化权重与各骨局部偏移，可直接用作 `skinContacts` 中的单点。 |
| `scene.skin_surface(triangles)` | 按原 PMX 绕序传入三角形。输出匹配 GLB 手性、可用于 `support` 的压缩索引和蒙皮权重。 |
| `scene.skin_triangle(vertices, barycentric)` | 用三顶点和重心坐标建立三角面内的蒙皮样点。同一骨骼上的贡献会合并。 |
| `skin_contacts.closest_surface(positions, triangles, points)` | 为每个查询点找到最近的三角形及重心坐标。先排除邻近的反面与无关衣层。 |
| `skin_contacts.strain_edges(positions, edges, joints, weights, spacing=…, min_gradient=…)` | 按单位长度的权重变化筛选应检查的短边。 |
| `scene.skin_samples(vertices, spacing)` | 按候选优先序保留间距至少为 `spacing` 米的点，滤掉 UV 缝的重复顶点。拟合网格和修改权重后再取样。 |

`smooth_skin` 在场景副本中操作，适用于局部修整。选区包含随动骨与相邻躯干骨，`sigma` 为模型单位下的高斯标准差，影响在三倍距离内衰减至零。先在很小的空间格内取平均，避免密集滚边压过底布。每个顶点保留这组骨的总权重。自由悬挂的衣片、手臂等需要各自独立运动的部分应分开选区。在 `add_mesh` 和碰撞取样之前完成，之后同时观察短边拉伸和整体运动行程。

这些接口保留了具体的几何关系。刚体质量、六轴限制与布料柔度的对应取决于材质、拓扑和模拟时钟，需用相同动作校验静态偏置、回弹与接触。

## 适用范围

GLB 使用最多四影响的线性蒙皮。SDEF 和 QDEF 沿用原权重，特殊的变形算法没有复现。GLB 保留骨架和选择的顶点形变，刚体及其直接追加关系可另存为上面的物理配方。其余 MMD 追加变换、IK、分组形变、额外 UV 和球面贴图需按项目需要重建或烘焙。当前不接收有软体条目的 PMX 2.1，也不读取 VMD 动作。已有骨架动作可另走 [重定向](retarget.md)。

格式参考 [PMX 2.0 说明](https://gist.github.com/DeXP/16ccdd09841bdc1961e0) 和 [PMX 2.1 字段说明](https://gist.github.com/Binsk/3bfd792e2dd4aa9cd6bb45dd05c0727e)。最小测试模型与转换断言见 [test_pmx.py](../tests/cli/test_pmx.py)。
