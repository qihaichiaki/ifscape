# 第三人称运动

这是一个可替换角色、场景和输入方案的 Lua 工程。打开工程运行即可，角色模型、动作图、步态配置、贴图和脚步声都在 `assets/`。按 **Tab** 查看速度、动作状态、过渡权重、周期行程、上次落脚、镜头距离和当前地面。[操作说明](PLAY.md)也会进入玩家包。

## 从哪里改起

| 目标 | 文件与做法 |
| --- | --- |
| 改按键或手柄映射 | [game.json](game.json) 中的 `config.controls`。每个动作可绑定多个按钮。提示随当前输入设备更新。 |
| 改移动手感 | `config.motion` 调整最高速度、加速、制动、跳跃、坡度和台阶高度。[drive.lua](assets/scripts/drive.lua) 从步态配置读取走、跑速度。摇杆保留模拟幅度。 |
| 改相机 | [camera.lua](assets/scripts/camera.lua) 负责绕行、缩放与避障。`config.view.recovery` 是离开遮挡后，镜头剩余距离差减半所需的秒数。`sprintFov` 设为 0 可关闭冲刺扩视野。 |
| 改起停、起跳和落地 | [actor.graph.json](assets/actor.graph.json) 选择起步、收步和空中片段。过渡 `fade` 用秒表示，落地的 `entry` 设为 `resume` 会接回原有步态相位。`minEventWeight` 防止刚落地又立刻发出脚步声。 |
| 改姿势与脚步声 | [pose.lua](assets/scripts/pose.lua) 向动作图传入接地状态、速度和实际行程，在此之上处理出拳层、足部 IK 和脚步事件。`config.footLocks` 和 `config.footAlignment` 分别控制水平锁定和坡面倾斜，`config.footIK` 关闭全部落足修正，`config.volume` 控制接触声音量。 |
| 改受击和起身 | [fall.lua](assets/scripts/fall.lua) 施加冲量、寻找可站位置、选择动作和交还控制。[actor.ragdoll.json](assets/actor.ragdoll.json) 设置碰撞体、质量、关节类型与限位。 |
| 换成自己的场景 | 在 [main.json](scenes/main.json) 保留 `actor`，用 `body3d` 为地面和障碍设置碰撞。控制器已经使用胶囊，角色实体无需再挂刚体。修改出生点后也检查 [main.lua](assets/scripts/main.lua) 中的跌落重置高度。 |
| 去掉调试信息 | [overlay.lua](assets/scripts/overlay.lua) 只负责操作提示和数据面板。可从 [main.lua](assets/scripts/main.lua) 移除其导入、输入与绘制调用。 |

控制器每步先处理实际位移。动画使用扣除移动平台传送量的水平行程，受阻时停止移动相位并过渡回待机。角色和足底锁点随平台转动，镜头仍由玩家控制。`config.motion.turnWithSupport` 默认开启，地面加减速会跟随转盘。设为 `false` 即可让角色朝向和地面速度保持世界方向。镜头跟随物理脚点，骨盆起伏和足部 IK 不会晃动镜头。上身出拳可以与跑跳同时播放，不含武器、伤害或命中逻辑。

`rest` 和 `move` 共用同一个步态文件。普通起步从第一个支撑点开始，不受待机时间影响。松键、突然受阻或即将反向时，`settle` 用 `entry:"sync"` 接续脚步，用 `blend:"inertial"` 延续关节速度。制动末段走过的实际距离仍会推进步态，最后一拍可以轻声落下。将 `rest` 直接换成待机片段会丢掉这一拍。缓推摇杆时仍按行程走路。

## 跳跃接步

`pose.lua` 在接近落地时沿胶囊底球的短轨迹扫掠，前看 0.12 秒。可走的落点让动作图从 `air` 进入 `approach`，按预计剩余行程从支撑相位往回取一次姿势，再按实际位移前进。慢走选 0.17，让左脚在髋部附近承重。跑步选 0.5，让空中较低的右脚先落地。换角色后按新步态的支撑区间和跳跃姿势重选这两个数值，同时校准脚尖低于模型原点的距离。

`approach` 期间可抬脚避开台阶，锁脚、落地音和再次跳跃均以控制器为准。实际触地时停止预混，落地音占这一拍。紧接着急停再起步，0.12 秒内保留同一支撑侧。`impact` 根据下降速度短暂压低视觉根，由足部约束吸收高度变化。前方被墙挡住或只剩不到四步模拟时间时沿用普通落地混合。高速转向仍可能短暂拖脚，整只脚跨过高台边缘时也可能晚一步才踩实。

## 从倒地到起身

原地按 **G** 或手柄 **B**，再试着跑上台阶或跳起时按同一键。冲量作用在上身，初速度包含控制器当前速度。倒地时镜头跟随骨盆，可以自由观察。碰撞声按身体与环境的接近速度触发。统计面板会显示拟合选择的起身片段。

模拟稳定后，对照 `Crawl_Exit` 与 `GroundSit_Exit` 的第一帧，寻找合适的朝向和坐标。先用完整的直立胶囊检查净空和地面，受阻时稍后重试。视觉过渡持续 0.6 秒，趴下时沿地面倾斜，起身过程中逐渐站直并让双脚适应台阶，最后混入待机动作。恢复后可以再次移动。

该示例按静止地面设计。手掌、脚尖和膝盖在台阶棱边仍可能有穿插。动态平台或狭小空间需要在恢复过程中重新跟踪支撑和净空。场景的 `solver3d` 每步细分 3 次，减少撞击时的关节拉伸，也会增加场景中其他动态物体的计算量。

## 换角色

1. 把新模型放进 `assets/models/`。场景 `actor.mesh` 的 `model`、初始动画、材质槽和脚部遮蔽节点都与当前模型绑定，换模时一并更新或移除。这里以米为单位，脚底位于局部 Y=0，角色面向 +Z。若朝向不同，在 `drive.lua` 调整朝向偏移，并核对回正镜头的方向。
2. 准备待机和三个同向的完整单步态周期，每段移动循环都需包含左右脚各着地一次。已有位移的 GLB 先通过 `asset root-motion` 分离水平轨迹。按 [素材来源与复现步骤](art/SOURCE.md) 的 `asset gait` 命令生成新配置。使用自己的脚掌节点和片段名，将核对后的结果放到 [gait.motion.json](assets/gait.motion.json)。第一段是待机，其余按速度递增。若变更片段数量，同步修改 `drive.start` 的速度选择以及 `config.motion.speed`。
3. 在 `actor.graph.json` 替换跳跃动画，在 `pose.lua` 替换上身遮罩根、出拳动画、持续时间和 `leg` 的髋膝踝链。脚跟、前掌坐标相对脚踝，脚尖坐标相对脚趾。使用新节点名时，也更新声音左右声道和面板脚侧标签的判断。
4. 根据 `asset gait` 的接触区间调整 `pose.lua` 的 `support` 函数。当前模型的步行支撑时间约占完整周期的 40%，慢跑约为 13%。支撑时每脚的 `plant` 接近 1，开始抬脚就减至 0。混合姿势的接触时间需要单独观察。 调整水平锁定前先校准脚底测点。`nearPlant=1` 在前掌接近地面时帮助锁定，`minStance=0.10` 限制急转时锁定把脚踝拉向身体另一侧。若双脚中心偏离模型原点或横向轴不是 X，先把 `minStance` 设成 0。
5. 用原地、匀速、急停和侧面镜头逐步确认脚下接触，再检查上阶和下坡。锁定跟随前脚掌的水平位置，`align` 在落地前逐渐让脚踝随坡面倾斜。足部 IK 会抬脚和微调根高度。急转和大高差仍可能打滑或悬空。
6. 保留受击时同步更新碰撞骨段、铰链轴、冲量节点、骨盆节点、两段起身动作和待机片段。当前配置使用 13 条旋转约束，为过渡时的两个脚踝保留了空间。无需受击的工程可移除 `main.lua` 中 `fall` 的导入和两处调用，删去面板里的受击提示和 `game.json` 对应的绑定。

## 回放验证

在工作包的命令行入口运行下列命令。将 `$game` 换为自己的工程路径。使用引擎源码时，入口换成 `python -B ifscape.py`。

```powershell
.\Ifscape.Cli.exe validate $game
.\Ifscape.Cli.exe test $game --platform windows
.\Ifscape.Cli.exe inspect $game --script course.json --select /state/steps --select /state/view/length
.\Ifscape.Cli.exe inspect $game --script layers.json --until 38 --render --capture-at 38 --out captures --select /state/motion --select /state/rule
```

[course](tests/course.json) 验证走跑加速、阶梯、坡道、墙前制动和镜头缩放。[layers](tests/layers.json) 验证跑跳时的上身动作、落地前第 52 帧的抬脚、第 53 帧的支撑相位、手柄断开、制动末拍和原地落地。[orbit](tests/orbit.json) 验证拖动、回正、跨栏与重置。修改场景或手感后，按新的设计更新路线、帧数与断言。

要追查一次切换，在脚本中调用 `c.animationGraph3D("actor")` 读取最近一帧。`state` 是当前状态，`phase` 是公共相位，`fadeWeight` 是当前状态的过渡权重。`lastTransition` 保留触发规则、当时的输入和是否打断了上次过渡。用 `suppressedEvents` 查看被权重门槛过滤的标记数。

## 素材

人物和动作来自 Quaternius 的 CC0 授权资源，详见 [NOTICE.txt](NOTICE.txt) 和 [来源与重建](art/SOURCE.md)。工程中的贴图由 [surface.py](art/surface.py) 用 NumPy 和 Pillow 生成，脚步声由 [step.py](art/step.py) 用 Python 标准库合成。运行 `python art/surface.py new_surfaces` 和 `python art/step.py new_step.wav` 可写到新位置。运行游戏无需 Python 或原始美术工程。
