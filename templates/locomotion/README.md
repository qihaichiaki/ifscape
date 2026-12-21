# 第三人称运动

这是一个可替换角色、场景和输入方案的 Lua 工程。打开工程运行即可，角色模型、动作图、步态配置、贴图和脚步声都在 `assets/`。按 **Tab** 查看速度、动作状态、过渡权重、周期行程、上次落脚、镜头距离和当前地面。[操作说明](PLAY.md)也会进入玩家包。

## 从哪里改起

按 **M** 或手柄十字键下穿脱披风。沿台阶冲刺、跳跃、转身，再看背后的折痕和地面阴影。示例使用[单独的披风预制件](assets/mantle.prefab.json)，显示面有 3,869 个点，模拟用 187 个点。头、上背、前臂、手和小腿的碰撞外形按实际蒙皮姿势拟合，并配合身体胶囊。

穿着披风时按 **G** 试倒地。披风的 `worldMask` 选中台阶和地面所在的第 1 层。`actor.prefab.json` 里的 `mantlePadding` 在倒地开始时给背部多留空间，并关闭同层肢体间碰撞。仰倒时手脚和躯干压住衣物，局部仍会穿插。可用 [布料检查](../../docs/cloth3d.md) 定位。

换角色时，新的预制件默认不带 `properties.mantleSocket`，披风操作会自动隐藏。要复用披风，先调整挂件位置、胶囊与 `hulls` 中的骨骼组，再给角色填入合适的脊柱骨骼名。用下方 `--cloth-fit` 命令核对实测穿插帧。复制场景时请一并保留场景中的 `mantle` 预制定义，或删除 `config.mantle`。从引擎源码目录执行 `python templates/locomotion/art/mantle.py --engine . --out 新目录` 可以重新生成两份模型。

| 目标 | 文件与做法 |
| --- | --- |
| 改按键或手柄映射 | [game.json](game.json) 中的 `config.controls`。每个动作可绑定多个按钮。提示随当前输入设备更新。 |
| 改移动手感 | `config.motion` 调整最高速度、加速、制动、跳跃、坡度和台阶高度。[drive.lua](assets/scripts/drive.lua) 从步态配置读取走、跑速度。摇杆保留模拟幅度。 |
| 改相机 | [camera.lua](assets/scripts/camera.lua) 负责绕行、缩放与避障。`config.view.recovery` 是离开遮挡后，镜头剩余距离差减半所需的秒数。`sprintFov` 设为 0 可关闭冲刺扩视野。 |
| 改起停、起跳和落地 | [actor.graph.json](assets/actor.graph.json) 选择起步、收步和空中片段。过渡 `fade` 用秒表示，落地的 `entry` 设为 `resume` 会接回原有步态相位。`minEventWeight` 防止刚落地又立刻发出脚步声。 |
| 改姿势与脚步声 | [pose.lua](assets/scripts/pose.lua) 向动作图传入接地状态、速度和实际行程，在此之上处理出拳层、足部 IK 和脚步事件。`config.footLocks` 和 `config.footAlignment` 分别控制水平锁定和坡面倾斜，`config.footIK` 关闭全部落足修正，`config.volume` 控制接触声音量。 |
| 改受击和起身 | [fall.lua](assets/scripts/fall.lua) 施加冲量、寻找可站位置、选择动作和交还控制。[actor.ragdoll.json](assets/actor.ragdoll.json) 设置碰撞体、质量、关节类型与限位。 |
| 换成自己的场景 | 在 [main.json](scenes/main.json) 保留 `actor`，用 `body3d` 为地面和障碍设置碰撞。控制器已经使用胶囊，角色实体无需再挂刚体。可在 [game.json](game.json) 设置 `config.resetBelow`（跌落重置高度，默认 −4 米）与 `config.view.yaw`（相机初始水平角，默认 0°，跟在角色背后时填出生朝向减 180°）。 |
| 去掉调试信息 | [overlay.lua](assets/scripts/overlay.lua) 只负责操作提示和数据面板。可从 [main.lua](assets/scripts/main.lua) 移除其导入、输入与绘制调用。 |

控制器每步先处理实际位移。动画使用扣除移动平台传送量的水平行程，受阻时停止移动相位并过渡回待机。角色和足底锁点随平台转动，镜头仍由玩家控制。`config.motion.turnWithSupport` 默认开启，地面加减速会跟随转盘。设为 `false` 即可让角色朝向和地面速度保持世界方向。镜头跟随物理脚点，骨盆起伏和足部 IK 不会晃动镜头。上身出拳可以与跑跳同时播放，不含武器、伤害或命中逻辑。

`rest` 和 `move` 共用同一个步态文件。普通起步从第一个支撑点开始，不受待机时间影响。松键、突然受阻或即将反向时，`settle` 用 `entry:"sync"` 接续脚步，用 `blend:"inertial"` 延续关节速度。制动末段走过的实际距离仍会推进步态，最后一拍可以轻声落下。将 `rest` 直接换成待机片段会丢掉这一拍。缓推摇杆时仍按行程走路。

## 跳跃接步

`pose.lua` 在接近落地时沿胶囊底球的短轨迹扫掠，前看 0.12 秒。可走的落点让动作图从 `air` 进入 `approach`，按预计剩余行程从支撑相位往回取一次姿势，再按实际位移前进。预制件的 `landing` 设定两种落地相位。慢走选 0.17，让左脚在髋部附近承重。跑步选 0.5，让空中较低的右脚先落地。速度在两档之间时选较近的档。慢走相位最晚落在当前混合步态支撑段的三分之二处，给抬脚留出时间。换角色后按新步态的支撑区间和跳跃姿势重选这两个数值，同时校准脚尖低于模型原点的距离。

`approach` 期间可抬脚避开台阶，锁脚、落地音和再次跳跃均以控制器为准。实际触地时停止预混，落地音占这一拍。紧接着急停再起步，0.12 秒内保留同一支撑侧。`impact` 根据下降速度短暂压低视觉根，由足部约束吸收高度变化。触地首帧可沿之前的下降速度继续下沉，帮助支撑脚贴到坡面低侧。前方被墙挡住或只剩不到四步模拟时间时沿用普通落地混合。高速转向仍可能短暂拖脚，整只脚跨过高台边缘时也可能晚一步才踩实。

按住反向移动时，胶囊会先减速，短暂经过零速。若仍在转身且没有撞墙，模板保留至多一档慢走的姿势，步态相位只消耗控制器实际走过的距离。松开输入仍走收步过渡。`drive.lua` 只在落地前后、朝向差超过 178° 时根据支撑脚选转向。接触后 0.15 秒内，角色转速上限从空中的 540°/秒恢复至地面 940°/秒。相机和移动输入不受这段过渡影响。

每只脚在自己的支撑窗内保持原始落脚高度。离开支撑和下次着地前各用周期的 6.5% 过渡，随实际速度给摆动脚留出至多 4 厘米的净空，减少脚尖拖地和脚跟提前擦地。若角色有 `swing` 长靴配置，两种净空取较大值。开启 `config.footIK` 才生效，`footLocks` 单独控制水平锁定。

沿小圈连续走时，`drive.lua` 按本步转角和水平行程估计曲率，扣除平台的移动和转动。`pose.lua` 将平滑后的曲率和行进方向传给 `footing3D` 的 `arc`，让内外脚沿不同半径迈步。换角色时沿用已有的前掌和脚踝绑定。大角度折返、接近静止或腾空时收回弧线修正。

上下台阶时，`pose.lua` 把胶囊实际位移与平面速度的短时差异滤掉一部分，步态相位仍按实际行程前进。视觉根会分几步消化高度变化，平台随动量单独扣除。`footing3D` 用 `velocity` 探测鞋尖前方的棱边，起跳后通过 `airborne` 释放旧的锁定。检查更高的台阶时同时核对 `stepHeight`、`maxLift`、胶囊和实际腿长。

## 从倒地到起身

原地按 **G** 或手柄 **B**，再试着跑上台阶或跳起时按同一键。冲量作用在上身，初速度包含控制器当前速度。倒地时镜头跟随骨盆，可以自由观察。碰撞声按身体与环境的接近速度触发。统计面板会显示拟合选择的起身片段。

模拟稳定后，对照 `Crawl_Exit` 与 `GroundSit_Exit` 的第一帧，寻找合适的朝向和坐标。先用完整的直立胶囊检查净空和地面，受阻时稍后重试。视觉过渡持续 0.6 秒，趴下时沿地面倾斜，起身过程中逐渐站直并让双脚适应台阶，最后混入待机动作。恢复后可以再次移动。

该示例按静止地面设计。手掌、脚尖和膝盖在台阶棱边仍可能有穿插。动态平台或狭小空间需要在恢复过程中重新跟踪支撑和净空。场景的 `solver3d` 每步细分 3 次，减少撞击时的关节拉伸，也会增加场景中其他动态物体的计算量。

## 换角色

[场景](scenes/main.json) 的 `prefabs.actor.source` 指向 [角色预制件](assets/actor.prefab.json)。每个角色用一份预制件，切换时只改这一路径。角色朝向 +Z，局部 Y=0 为脚底，使用米。碰撞胶囊、镜头和操作手感保留在 `game.json`，身高变化后要复核。

用 `asset actor` 可自动生成适配本工程的预制件、动作图、步态和可选受击配置。下面用已有模型试做一份。把 `courtyard` 换成你的工程名或工程路径。省略 `--out` 可先看报告。请用新目录保存结果，确认后切换 `prefabs.actor.source`。

```powershell
ifscape asset actor courtyard assets/models/actor.glb --idle Idle_Loop --clip Walk --clip Jog --clip Sprint --jump Jump_Loop --jab Punch_Jab --rise Crawl_Exit --rise GroundSit_Exit --out assets/actors/runner --json
```

以下各项也可手工配置。若启用 `swing`，`clearance` 是摆动段鞋底净空，`ankle`、`toe` 是踝和趾向上弯曲的角度。抬升过度时先减小净空，再核对足底测点和支撑区间。

1. 把模型放进 `assets/models/`，复制角色预制件、动作图和步态配置到独立目录。预制件的 `mesh` 管理模型、初始动画、材质和脚底遮蔽。关节名与片段名集中在 `properties.locomotion`。
2. `graph` 指向动作图。替换 `air.clip`，并把 `rest`、`move`、`approach` 的 `motion` 都改成新步态。先用 `asset root-motion` 分离带位移的片段，再按 [复现步骤](art/SOURCE.md) 运行 `asset gait`。需要待机和至少两段朝前的完整循环，每段双脚各触地一次。步态按速度升序，最低档行走，第二档跑步，有更多档时按冲刺切到最高档。控制器仍受 `config.motion.speed` 限制。
3. 按左右顺序填写 `feet` 的髋、膝、踝、趾关节。脚跟与前掌坐标相对脚踝，脚尖相对脚趾。`support` 每个移动档一对值，表示两脚各自从着地到抬脚占同步后完整周期的比例。`landing` 是慢走和跑动落地的目标相位。先确认匀速接触，再侧看急停、跳跃、台阶和坡道。暂不修足时可以省去 `feet` 和 `support`。
4. `jab` 设出拳片段、遮罩根和时长。受击需要 `ragdoll`、受力骨段 `impact`、骨盆 `pelvis`、待机骨盆高度 `hipHeight` 和起身片段列表 `rise`。可用 `asset ragdoll` 为新角色测量骨段。当前手调配置使用 13 条旋转约束，留下两个脚踝的过渡空间。省去 `jab` 或 `ragdoll` 即可禁用对应动作和按键提示。

## 让两个人物交接物品

可选的 [handoff.lua](assets/scripts/handoff.lua) 用两个非循环原地片段里的同名事件对齐手势。模板的 `Counter_Give` 在相位 `69/131` 递出，`Interact` 在相位 `22/60` 接住。用 `handoff.begin` 配对，固定步中依次调用 `advance`、`steady`，等脚底和手腕姿势确定后再调用 `fit`。玩法允许时用 `transfer` 在握持窗口交接道具，保留物品的世界位置和方向。默认运动场景不加载这个模块。

## 回放验证

在工作包的命令行入口运行下列命令。将 `$game` 换为自己的工程路径。使用引擎源码时，入口换成 `python -B ifscape.py`。

```powershell
.\Ifscape.Cli.exe validate $game
.\Ifscape.Cli.exe test $game --platform windows
.\Ifscape.Cli.exe inspect $game --script course.json --select /state/steps --select /state/view/length
.\Ifscape.Cli.exe inspect $game --script course.json --pose actor --report gait.json
.\Ifscape.Cli.exe inspect $game --script art/fitting.json --cloth-fit mantle --report fit.json --json
.\Ifscape.Cli.exe inspect $game --script layers.json --until 38 --render --capture-at 38 --out captures --select /state/motion --select /state/rule
```

[course](tests/course.json) 验证走跑加速、阶梯、坡道、墙前制动和镜头缩放。[layers](tests/layers.json) 验证跑跳时的上身动作、落地前第 52 帧的抬脚、第 53 帧的支撑相位、手柄断开、制动末拍和原地落地。[orbit](tests/orbit.json) 验证拖动、回正、跨栏与重置。`layers` 中的 `eqPath` 会按当前角色预制件核对出拳遮罩根和右脚步标记。替换为没有出拳或脚尖骨骼的角色时，需要改用新角色实际支持的断言。修改场景或手感后，按新的设计更新路线、帧数与断言。

`--pose actor` 在回放结束时报告脚步标记、脚底间距和关节位移。`pose.markerNear` 统计标记发出时鞋底与地面间隙不超过 3.5 厘米的次数，`pose.peakChange` 指向位移变化最大的关节与回放步。`gait.json` 的 `trace.rows[].pose` 保留原始采样，能与相同 `tick` 的截图对照。

要追查一次切换，在脚本中调用 `c.animationGraph3D("actor")` 读取最近一帧。`state` 是当前状态，`phase` 是公共相位，`fadeWeight` 是当前状态的过渡权重。`lastTransition` 保留触发规则、当时的输入和是否打断了上次过渡。用 `suppressedEvents` 查看被权重门槛过滤的标记数。

## 素材

人物和动作来自 Quaternius 的 CC0 授权资源，详见 [NOTICE.txt](NOTICE.txt) 和 [来源与重建](art/SOURCE.md)。工程中的贴图由 [surface.py](art/surface.py) 用 NumPy 和 Pillow 生成，脚步声由 [step.py](art/step.py) 用 Python 标准库合成。运行 `python art/surface.py new_surfaces` 和 `python art/step.py new_step.wav` 可写到新位置。运行游戏无需 Python 或原始美术工程。
