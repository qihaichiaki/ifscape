# 动态布料

先运行[第三人称模板](../templates/locomotion/README.md)，按 M 试穿，检查[角色挂件的碰撞胶囊](../templates/locomotion/assets/mantle.prefab.json)和[制作脚本](../templates/locomotion/art/mantle.py)。

在静态 glTF 网格的 `mesh` 上加 `cloth`，可做布旗、帷幕及挂在骨骼上的披风。下面是一块宽 1.5 米、高 2 米的布，模型在 XY 平面，顶部 Y 最大。布本身需要足够的三角形，只有两个三角形的矩形折不起来。

```json
{
  "id": "banner", "position": [0, 1.5, 0],
  "mesh": {
    "model": "assets/banner.glb", "doubleSided": true,
    "cloth": {
      "pin": "top", "wind": [0, 0, 1.5], "floor": 0,
      "capsules": [{"a": [0, -0.2, -0.1], "b": [0, 0.5, -0.1], "radius": 0.18}]
    }
  }
}
```

## 制作模拟面

- 支持单个静态 glTF 主模型，不要同时加实例、LOD、节点筛选、蒙皮、表情或播放动画。要跟随角色，可把布设为子实体，`parent` 指向角色，`parentNode` 指向脊柱等挂点。布面的位置和朝向相对于挂点。
- 单层网格、朝向一致，导出前清理重叠面、未使用顶点和零面积三角形。引擎在模型空间按完全相等的位置合并 UV 缝和不同材质的顶点。两片本应独立的布不要重合。用 `doubleSided` 表现反面。
- `pin` 默认 `top`。在模型空间里，`left/right` 对应 X 的最小值和最大值，`bottom/top` 对应 Y，`back/front` 对应 Z。`band` 默认 0.01，固定从该边向内 1% 的点。每片相连的布都需要固定点。
- 细节丰富时，另做一张低模并设 `proxy: "assets/cape-low.glb"`。两份模型的原点、比例和朝向要对齐。低模可以从 10×16 个四边形起步，密度优先分给肩、腋和高弯曲区。模拟限 16,384 个合并点、32,768 个三角形，显示面限 524,288 行顶点。上限用于拦截错误资源，实际预算取决于步数、角色数和碰撞。
- 代理按最近三角形绑定，保留显示面的局部偏移和法线。检查 `maxBindDistance`，它是模型空间的最大绑定距离。多层靠得太近可能绑错层。绑定在首次挂载时执行，当前由 CPU 模拟。未加代理时显示面本身参与求解，法线沿合并点平滑。

## 调整手感

| 参数 | 默认值 | 含义 |
| --- | --- | --- |
| density | 0.18 | 千克每平方米。按变换后的静止面积分配质量 |
| stretch / bend | 0.0001 / 800 | 边长与二面角的柔度，越大越容易拉长或折弯。两项单位分别为米每牛、弧度每牛米 |
| substeps / iterations | 4 / 3 | 每个 60 Hz 游戏步拆分的子步数，每子步的拉伸投影次数。各 1 至 16，乘积最多 64。先用子步改善高速动作 |
| gravity / damping | 1 / 0.45 | 重力倍数与每秒速度衰减率 |
| wind / windScale | [0,0,0] / 1 | 附加世界风速，米每秒。每步在布料原点采样[场景风场](native-gpu.md#风与植被接触)，乘 windScale 后叠加。布料替代材质 sway |
| drag / gust | 1.2 / 0.35 | 布面法向空气阻力与阵风幅度 |
| follow | 0 | 挂点运动由参考系携带的比例。0 保留世界惯性，1 更紧密地随动。快速转身的短披风可从 0.8 试起 |
| teleport | 2.5 | 单步位移达到该距离时重新铺布，单位米。改变缩放或翻转手性也会重置 |
| thickness / friction | 0.008 / 0.35 | 碰撞净距（米）和滑动摩擦。可选 floor 是世界 Y 高度 |
| worldMask | 0 | 要碰撞的场景刚体类别，0 关闭，1 选默认层，65535 选全部层 |
| strainLimit | 0 | 碰撞后额外限制边的相对伸长。0 关闭，0.075 以原长的 107.5% 为目标 |

`capsules` 最多 32 个。指定 `a`、`radius` 是球，加 `b` 就是胶囊。半径使用世界米。默认端点在布的局部坐标内。端点设置 `nodeA` 或 `nodeB` 后，位置改为父实体对应骨骼上的局部偏移。省略 `nodeB` 会沿用 `nodeA`。例如躯干可用 `{"nodeA":"spine_03","nodeB":"spine_01","a":[0,0.04,0],"b":[0,0,0],"radius":0.148}`。平移球可扫掠检测，旋转胶囊用局部近似。

## 台阶、墙面与活动平台

在 `mesh.cloth` 中设 `"worldMask": 1` 即可碰撞默认层的实体，包含静态三角网格。使用 `body3d.category` 与此掩码按位相交的实体，排除传感器、布自身和直接父实体。布点按厚度扫过每个子步。碰撞只作用于布，固定点不会被挤开。场景刚体取这一帧物理结束时的姿态，摩擦会考虑平台平移与旋转。快速运动的障碍物可能越过布面。只需无限水平面时用 `floor` 开销更低。

压在身体与墙之间的布优先贴合墙面。需要控制极端拉长时可再加 `"strainLimit": 0.075`，每子步至多六轮松弛，约束相互冲突时仍可能超过目标或有残余穿插。固定边、布点间空隙、布与自身或相邻衣物的接触需要作者留出余量。当前没有布面自碰撞。

`worldContacts` 统计该步场景接触投影次数。最后一次松弛结束后重新检查固定点和自由点。最深残留来自场景时，`pinOverlap.body` 或 `overlap.body` 给出实体名。

## 用角色外形补足碰撞

宽肩、盔甲及弯曲的手臂常常超出圆形胶囊。需要贴合这些细节时，给 `mesh.cloth` 增加 `"hulls":[["spine_03","spine_02"],["lowerarm_l","hand_l"]]`。每个数组是一块实心凸体，最多 16 块，每块 1 至 16 个父角色关节。第一根骨骼提供方向。将两条腿分开，避免用一块凸体填满腿间空间。

按父角色主模型的可见节点取样。主导权重的关节属于该组（含并列），或该组合计权重至少为一半时，取该顶点。刚性部件可指定其网格节点。每组都需要有效顶点。只保留选中的顶点、绑定和位置变形增量，每件最多 262,144 个顶点。先应用变形目标和当前蒙皮姿势，再沿局部 49 个轴取双向极值，用 98 个平面围住外形。各子步在跟随关节旋转的坐标系中插值边界，按进出区间做扫掠。外扩距离取 `thickness`。快速关节旋转仍是分段近似，布料边和内部三角形不会逐个检测。

在 `/cloth3d/挂件ID/hullSamples` 查看各组取样数。`overlap.hull` 和 `pinOverlap.hull` 指向零基凸体编号。先看固定点，再用下方的交线实测。贴身服装应控制选取规模，远景和简单形状可只用胶囊。碰撞体组合的取舍可参考 [Epic 的布料性能分析](https://dev.epicgames.com/community/learning/tutorials/KWeX/unreal-engine-a-tech-artist-s-playbook-for-chaos-performance)。

## 回放与脚本

```powershell
python ifscape.py inspect $p --script tests/run.json --trace /cloth3d/banner --trace-all --headless --json
python ifscape.py study $p --renderer d3d12 --dev --script tests/run.json --at 60,120 --select /cloth3d/banner/stretch
python ifscape.py inspect templates/locomotion --script art/fitting.json --headless --cloth-fit mantle --report fit.json --json
```

`c.cloth3D("banner")` 返回上次完成的模拟。实体刚创建而尚未求解时为 nil。传零基点号，如 `c.cloth3D("banner", 7)`，可读 `rest` 模型坐标、`position` 世界坐标、`velocity`、`normal` 和 `fixed`。该步在 `afterPhysics` 之后执行，使用角色最终姿势。冻结时停止积分。

快照 `cloth3d` 按实体名给出 `points`、`pins`、`mass`、`peakSpeed`、`resets`、`contacts`（投影次数）、最大相对伸长 `stretch` 和对应的 `edge`、`edgeCenter`、`edgePoints`（世界坐标下两端位置）。伸长为零时请忽略边标记。[Studio 的布料检查](studio-3d.md#核对披风旗帜和挂件)可直接定位到这条边。有残留穿插时，`pinOverlap` 与 `overlap` 分别报告固定点和自由点的最深穿入距离、点号、位置和零基胶囊编号，地面为 -1。先纠正固定点穿插，再调子步和柔度。

### 检查穿模

`--cloth-fit 挂件ID`（脚本 `trace.clothFit`）按采样步重建父角色主模型，应用节点选择、变形目标和最终蒙皮姿势。它分别测量显示网格 `display` 与可选模拟网格 `proxy` 穿过角色三角面的交线。两个网格都穿时先检查碰撞体和固定点。只有显示面穿时检查代理绑定、褶皱和布料厚度。

在 `clothFit` 摘要里先看 `measured`、`missing` 和 `truncated`，再看 `crossingFrames` 和 `peak.tick`。用相同脚本在 `study --at` 查看峰值帧。报告 `trace.rows[].clothFit` 含交线总长 `length`（米）、线段数、交线较长的前六个关节及各自最长线段的中点 `at`（世界坐标）与布面三角形序号 `face`（从零开始，跨图元累加）。关节按交线中点插值权重归属。可联用 `--pose actor` 和 `--trace-start` 等采样选项。

交线长可衡量相交范围，无法代替穿入深度。完全包在内部、相切、共面和采样间的穿越可能没有交线。检查不处理透明裁剪、远景 LOD、着色器摆动或其他挂件。父实体需为单个 glTF 模型，最多各 200 万个顶点和三角形。此分析只在指定的开发回放执行。

D3D12 的可见表面、光追几何、选取和上一帧顶点共用变形流。GL 路径使用同一求解结果，对变化的布面放弃时域历史。验证用 `tests/visual/cloth.py` 将模拟点投到相机和墙面，与实拍轮廓和 DXR 阴影独立比较，并用已知周长的长方体截面核对两个网格的交线。

算法依据包括 [XPBD](https://matthias-research.github.io/pages/publications/XPBD.pdf)、[Small Steps](https://matthias-research.github.io/pages/publications/smallsteps.pdf) 和[长距离附着约束](https://matthias-research.github.io/pages/publications/sca2012cloth.pdf)。代理与显示面分离的思路可参阅[游戏布料代理研究](https://kuiwuchn.github.io/proxycloth.html)。若境目前使用作者提供的代理与几何绑定。
