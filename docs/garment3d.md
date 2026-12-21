# 角色服饰与身体随动

在一份 [spring3D](spring3d.md) 配置中混用辅助骨、独立骨链和衣片。三者共享当前动画、碰撞体和风。先把动作、叠层、[转向惯性](animation3d.md) 和 IK 算完，最后调用一次 `spring3D`。距离以模型米、角度以度、频率以 Hz、时间以秒表示。模型需要正的均匀缩放。所有例子里的骨名都要替换成实际节点。

## 偏心支点

刚体质心、转轴和蒙皮骨原点经常不重合。局部形变既有平移也有转动时，可直接从 [PMX](pmx.md) 提取这些位置，为已有权重的骨配置 `mounts`。下例可单独工作。

```json
{
  "schema": "ifscape.spring/1",
  "substeps": 3,
  "mounts": [
    {"node": "PadL", "anchor": [0,0.03,0], "center": [0,0,0.02],
     "radius": 0.045, "travel": [0.004,0.009,0.006], "angle": [6,3,3],
     "frequency": [6,4,5], "rotationFrequency": 5, "damping": 0.64},
    {"node": "PadR", "anchor": [0,0.03,0], "center": [0,0,0.02],
     "radius": 0.045, "travel": [0.004,0.009,0.006], "angle": [6,3,3],
     "frequency": [6,4,5], "rotationFrequency": 5, "damping": 0.64}
  ],
  "couplings": [{"a":"PadL","b":"PadR","frequency":1.8,"damping":0.55}]
}
```

- `anchor` 为骨原点到支点的局部偏移，`center` 为支点到质心的局部向量。`radius` 给转动惯量提供长度尺度。`frame` 是相对骨的局部轴向，按 [X,Y,Z] 给角度，组合为 Y·X·Z。`travel` 与 `angle` 为各轴双向行程，接近边界会先增加刚度和阻尼。全零无效。
- 行程、`frequency` 和 `rotationFrequency` 均支持标量或三个轴。`inertia` 和 `angularInertia` 分别控制平动、转动的惯性激励，范围 0 到 1。默认 `velocityHalfLife` 为 0.018。`couplings` 只交换额外位移和转角的差动响应，保留共同落地冲量。
- 最多 256 个支点，必须在骨链上游或与其独立，不能嵌套。先解算支点再采样后代碰撞体。支点本身不参与刚体世界的双向碰撞。用 `stats.mounts`、`maxShift` 和 `maxAngle` 检查数量、最大平移与转角。

## 从骨链构建布片

把链按衣片的横向顺序排列。每列节点数相同，第一行是动画锚点。开口至少两列，闭环至少三列。下例构成两列两排活动段和一条碰撞胶囊。

```json
{
  "schema":"ifscape.spring/1",
  "colliders":{"leg":{"nodeA":"Thigh","nodeB":"Knee","radius":0.075,"friction":0.28}},
  "groups":[{
    "name":"Apron","chains":[["AL","BL","CL"],["AR","BR","CR"]],
    "mass":0.002, "frequency":2.6, "viscosity":4, "inertia":0.6,
    "velocityHalfLife":0.02, "gravity":0.24, "collide":["leg"],
    "fabric":{"stretch":[0.008,0.015],"shear":0.12,"pressure":0.35,
              "material":{"dihedral":[4,12],"twist":0.1,"tether":1.04}}
  }],
  "softBody":{"frame":"Hips","substeps":2,"iterations":4,"maxTravel":0.65,
              "passes":3,"radius":0.005,"friction":0.22,"damping":16}
}
```

`fabric` 与 `stitch` 二选一。所有衣片使用每点 `mass`、邻点速度扩散 `viscosity`、相对气流法向动压 `pressure`。横向拉伸 `stretch` 与斜向剪切 `shear` 用柔度表示，越大越软，支持单值或从根到末端逐排给值。制作时先在无风环境确认静止轮廓，然后看加速、骤停和不同朝向的迎风面积。

**普通衣片**　省略 `softBody` 和 `fabric.material`，在链子步内用柔顺距离约束缝合横边和对角，保留链的弯曲、角限、扫掠和阻尼。适合小片和悬挂条带。`bend` 也可逐排设置。

**Windows 软体衣片**　顶层设置 `softBody` 后，所有 `fabric` 组交给 [Jolt Physics 5.7](https://github.com/jrouwe/JoltPhysics/releases/tag/v5.7.0)，其余组仍走骨链。每列需显式末端骨，顶行锚点不能已有模拟链父级。`frame` 选跟随躯干的动画节点。绑定姿态须有面积。Jolt 共用一个软体，各片的组级 `collide` 集合必须相同，球与胶囊尺寸以绑定姿态为准。不同片可单独选 `fabric.collide`。链参数 `damping`、`limit`、`bend`、`flutter`、`prediction`、`edgeContact` 不适用于这些组。

| 位置 | 参数与调校 |
| --- | --- |
| `fabric.material` | `dihedral` 为二面角柔度，可逐排设置。需要抗扭的纵列可加 `twist`，启用 Cosserat 杆，至少两段。深折时使用杆截面朝向恢复骨长，避免短边突然翻转。 |
| `fabric.material` | `tether` 为到固定行的长程约束长度倍率。`maxDistance` 和 `backstop` 按绑定点到列首直线距离缩放，`backRadius` 为背挡球半径。背挡方向错误时检查列顺序和 `flip`。 |
| `fabric.material` | `contactSpread` 为蒙皮采样点受胶囊挤压时沿同列传力的距离，单位米，默认 0。按绑定弧长用 Wendland C2 核加权，固定行和其他列不分担压力。 |
| `softBody` | `radius`、`friction`、`damping` 为粒子半径、表面摩擦和线性阻尼。`margins` 是按碰撞体名给 Jolt 碰撞半径增加的厚度，静止时也生效。后续层间投影允许压缩这层余量，按未加厚表面与衣片半径支撑。`animation` 调节躯干激励，`maxImpulse` 限制单步输入速度变化。 |
| `softBody` | `tieCompliance` 在两片的非滑动 `separations` 间加柔性连接，`tieScale` 调节静长倍率。`normalWeight` 调节滑动时的表面法线权重，`layerStrength` 调节层间校正，`lengthStrength` 调节骨长恢复。 |
| `softBody` | `strain`、`biasStrain` 限定横边、斜边相对动画长度的松量，1 关闭附加约束。`passes` 为接触和骨长投影轮数。`feedback` 控制修正回写到下步速度的份额。`recovery` 是受压区域回弹的半衰期，0 关闭。 |

### 时间预算

游戏仍以固定步提供动画。最外层 `substeps` 和 `iterations` 控制链的子步与投影次数。`softBody` 内的同名参数各取 1 到 8，含义不同。在 60 Hz 下，`2 × 4` 表示刷新两次动画碰撞代理，每次由 Jolt 内部再做四个积分步。`maxTravel` 为正时，按胶囊两端位移与半径的比值，把同一预算重分为 `4 × 2` 或 `8 × 1` 等组合。默认 0 关闭。长步按时长增加外步，步数取整。阈值只影响预算分配，速度极高时仍可能漏碰。

若重置时蒙皮目标超出绑定包围盒，且配置原本只做一次外步刷新，存在碰撞体时会把积分预算拆开，让 Jolt 在同一逻辑步内用更新后的包围盒再查一次附近物体。仅 `1 × 1` 这一档需要在重置步额外做一次积分。各衣片的 `gravity` 在每次外步按各自取值进入隐式恢复计算，调换材质顺序不会改变整片的重力。

`softVertices` 含固定行，`softSubsteps` 是本步碰撞刷新次数，`softContacts` 是最后的软体接触数。每个角色独立保存 [Jolt 状态](https://jrouwe.github.io/JoltPhysicsDocs/5.7.0/class_soft_body_motion_properties.html)，同一配置的求解工作区串行复用。软体脱离场景刚体时钟，游戏自行提供风与附近障碍。无需在 draw、拍照或每个摄像机中再次模拟。

## 接触覆盖

1. **链和边**　碰撞体 `friction` 影响滑动，`continuous=true` 给快速相对运动启用扫掠。链组 `edgeContact=true` 同时考虑两端之间的长边。`prediction` 最多预估 0.05 秒，需要连续碰撞体。`sweepContacts` 统计本步扫掠接触。软体衣片依靠子步和接触投影，链的扫掠选项不会给整张衣片开启连续检测。
2. **衣面**　把易从网格间隙穿过的手腕或手指加入 `fabric.collide`。`fabric.radius` 为接触厚度，`lead` 为预判时长。碰撞体 `inside` 指定衣面内侧的参考骨，`insideOffset` 为局部偏移。`wrap` 平滑接触区边缘。`surfaceContacts` 统计末轮衣面接触。
3. **佩戴者的反应**　顶层 `reactions` 允许压力沿父空间 `axis` 让关节单向转动。将 `node` 的后代胶囊放入 `colliders`，每个胶囊需有独立的 `inside`。填名称时，压力来自对应的 `fabric.collide`。也可指定一组局部球形探点，如下例中的饰件。`share`、`impactShare` 分摊轻擦和冲击，`lead` 为预判秒数，`frequency` 与 `release` 控制进入和恢复，`limit` 限制转角。响应子树之间不能嵌套，也不能覆盖支点、所接触的衣片或探点。检查 `maxDeflection`，确认无接触时能恢复原摆臂。
4. **蒙皮**　当骨端已分离、滚边仍相交时，优先在真实权重上采样。如下两种 `skinContacts` 可共存，前一种保持内外层次序，后一种让虚拟采样点避开选定胶囊。

```json
{
  "reactions":[{"node":"Arm","axis":[0,0,1],"limit":8,"lead":0.06,
    "share":0.5,"impactShare":0.8,"colliders":[
      {"name":"elbow","against":[{"node":"Clasp","offset":[0.08,0.02,0],
                                  "radius":0.012,"resistance":0.2}]}
    ]}],
  "skinContacts":[
    {"a":[{"node":"Lining","offset":[0,-0.03,0]}],
     "b":[{"node":"Veil","offset":[0,-0.04,0]}],"fraction":0.7},
    {"samples":[[
       {"node":"BL","offset":[0.01,-0.02,0],"weight":0.75},
       {"node":"BR","offset":[-0.03,-0.02,0],"weight":0.25}
     ]],"collide":["leg"],"radius":0.003,"compliance":0.005}
  ]
}
```

`against` 每个胶囊可设 1 至 128 个探点。用模拟前的动画位置估算相对运动，避免饰件的回弹再次推开手臂。`resistance` 取 0 到 1，默认 1，只缩放轻擦时的 `share`。预判期内相对位移从半个接触区半径增至两个半径时，逐渐过渡到 `impactShare`。探点只驱动关节响应，要让饰件本身让位，还需在饰件上配置碰撞。

每个蒙皮点含 1 至 4 个局部偏移及归一化权重。用关节逆绑定矩阵把同一个模型点变到各骨局部。一次接触至少有一个受驱动的权重。虚拟点与层间样本对合计上限为驱动段数的四倍。每轮先投影胶囊对采样点的压力，再恢复两层的间距，各类内部保留声明顺序。两种可选设置均默认关闭。

- 层间对的 `anchorA=true` 只修正 `b`，要求 `b` 有受驱动的权重。可以用已解出的软体衣片支撑随后求解的普通链，例如让胸针贴在衣面上。反向依赖和跨求解器的双向冲量无效，加载时会报错。
- 胶囊样本组的 `patch=true` 让同组探点在同一姿态上测量，按压入量平方加权，逐骨段合并校正。适合多个密集采样点挤压同一片袖褶。普通逐点投影则允许前一个探点的校正影响下一个。

侧挂的羽饰可以挂在一根驱动骨的任意位置，中间也可隔着未驱动的辅助骨。采样时支点随上级骨旋转，接触反力按同一力臂传回支撑骨。挂在关节另一侧的顶点，可能让上级骨向相反方向转。已经完成求解的软体衣片仅提供移动支撑。

`skinContacts` 统计末轮激活量。稀疏接触不能保证任意两个三角形分离。验证时要对照连续渲染和未采样处的蒙皮，特别是开口、急停和层间滑动最大的位置。

如果抬腿时布片中面平顺，蒙皮避让后却出现尖折，可从相邻骨段长度的 3 至 5 倍开始试 `contactSpread`。求解器用同一个传力分布计算接触点的有效质量和实际位移，允许多个骨骼权重的力矩相互抵消。观察衣边弧线、图案拉伸和局部回弹。距离过大会带动整列，层间配对和 Jolt 本身的粒子碰撞不使用这一参数。

延伸阅读有 [Small Steps](https://matthias-research.github.io/pages/publications/smallsteps.pdf)、[XPBD](https://matthias-research.github.io/pages/publications/XPBD.pdf)、[PhysX 衣片虚拟粒子](https://nvidiagameworks.github.io/PhysX/3.4/PhysXGuide/Manual/Cloth.html) 和 [Jolt 约束](https://jrouwe.github.io/JoltPhysicsDocs/5.7.0/class_soft_body_shared_settings.html)。
