# 为第三人称模板换角色

先用 `asset actor` 检视工程里已有的 GLB。工具会测量步态、鞋底和跳跃姿势，按需要拟合受击骨段，生成一套可编辑的角色配置。运行时仍用普通的[动作图](animation_graph3d.md)、[步态](animation3d.md)、[足部修正](footing3d.md)和[骨骼刚体](ragdoll3d.md)。Lua 绑定可参考 [rig.lua](../templates/locomotion/assets/scripts/rig.lua)。

## 从模板角色开始

在工作包中创建一份[第三人称运动工程](../templates/locomotion/README.md)。下列 PowerShell 命令使用工程名 `courtyard`，也可换为已有工程路径。工作包用 `ifscape`，源码目录可用 `python ifscape.py`。

```powershell
ifscape asset actor courtyard assets/models/actor.glb --idle Idle_Loop --clip Walk --clip Jog --jump Jump_Loop --json
```

省略 `--out` 只读分析。先看 `warnings` 和 `prefab`，再指定新的输出目录。下面配齐冲刺、上半身出拳和倒地起身。

```powershell
ifscape asset actor courtyard assets/models/actor.glb --idle Idle_Loop --clip Walk --clip Jog --clip Sprint --jump Jump_Loop --jab Punch_Jab --rise Crawl_Exit --rise GroundSit_Exit --out assets/actors/runner --json
```

只改 `scenes/main.json` 的 `prefabs.actor.source` 为 `assets/actors/runner/actor.prefab.json`。保留实体 `actor` 的出生位置和朝向。保存后重启场景，按 Tab 检查速度、左右脚、落地和起身。恢复默认角色时改回 `assets/actor.prefab.json`。

输出目录必须是工程 `assets/` 下的新目录。模型、贴图、FBX 配方、场景、控制器和已有角色记录保持原样。目录内有预制件 `actor.prefab.json`、模板动作图的副本 `actor.graph.json` 和 `gait.motion.json`。提供 `--rise` 才生成 `actor.ragdoll.json`。修改过渡时直接编辑副本。更新原模型后再用新目录生成、比较差异、切换引用。

要用同一角色试验连续换向，可以在工程根目录运行 `ifscape asset motion-index . --actor assets/actors/runner/actor.prefab.json --json`。它直接复用步态速度和脚部绑定，另加 `--loop` 可测量其他方向。详见[动作匹配配方](motion_matching3d.md#从现有角色开始)。

## 自己的角色

- 使用内嵌图像和动作的单个 GLB。骨盆、躯干、头、双臂和双腿需构成人形层级。长度单位为米，脚底接近 Y=0，面向 +Z。模型和动作分开时先[重定向](retarget.md)。原始文件和授权记录应保留在创作目录，工程内模型路径从 `assets/` 起写。
- `--idle` 用静止待机。`--clip` 给出 2 到 63 个前进周期，每段左右脚各触地一次。需要先[分离根位移](animation3d.md#从动作提取位移和转向)的动作会提示片段名。按实测速度排序后，第一档步行，第二档跑动，第三档起可按冲刺到最高档。`--jump` 取腾空姿势或循环，跳起和着地由控制器决定。
- `--jab` 为可选上身动作。默认在骨盆上方，选可见蒙皮中带旋转通道、能带动双臂和头部且避开双腿的第一节脊椎。可用 `--jab-root spine_01` 单独校准，重名时用 `--jab-root "#52"` 指定当前模型的节点索引。这个选择不改变受击时的躯干骨段。重新导入后请复核索引。
- `--rise` 可重复指定最多 16 个从地面起身的片段。运行时按当前倒地姿势选取接近的一段。省略对应参数时脚本隐藏操作提示。
- 骨名存在歧义时用 `--map left.calf=LeftShin` 或 `--map pelvis=#12`，关节索引来自 `asset model 模型路径 --nodes`。足部 IK 按选定的大腿、膝和脚踝求解，允许经过中间辅助骨。检查每侧 `feet` 里的 `hip`、`knee`、`ankle` 是否指向真正的关节转轴。需要受击时可补 `--axis left.lowerArm=0,0,-1` 指明局部正弯曲轴。若动作中出现与指定轴相反的弯曲，先按诊断给出的片段与时刻复核。
- 装备重复时可多次给出 `--hide NODE`，生成的 `mesh.nodes` 作为[选择规则](model_nodes.md)。`bounds` 包括待机首帧可见配件，`controller` 摘出当前胶囊尺寸和速度上限。对大头、长靴、披风、头盔等尤其要复核。刚性配件只影响外形测量，物理骨段仍按蒙皮拟合。

## 校准接触

在预制件的 `properties.locomotion` 内调整。每次只改一类数据，使用侧面镜头看慢走、跑跳、换向和坡道。

| 位置 | 判断依据和改法 |
| --- | --- |
| `feet` | 左、右鞋的脚跟与前掌点在踝关节局部空间，鞋尖在脚趾局部空间。鞋底半宽沿踝部局部 X。先确认鞋底没有悬空，再调锁定。 |
| `support` | 每档一对同步后的左、右支撑时长，单位为完整周期的比例。检查 `gait.clips[].contacts` 的起止、滑移和脚底抬高。接触误判时可调整 `--clearance` 重新分析，默认 0.011 米。 |
| `landing` | 慢走用支撑脚中部靠近髋部的相位。模板按更接近的速度档选择落地相位，慢走相位最多到当前混合步态支撑段的三分之二处。跑步优先匹配腾空时较低的脚，0 为左、0.5 为右。`landing.seam` 是空中片段首尾已选关节的最大位置变化，单位为米。若 `landing.leadShare` 很低，按实际跳跃时长选先导脚。 |
| `swing` | 可选摆动脚净空，`clearance` 用米，`ankle` 和 `toe` 为抬起脚尖的角度。旋转在着地前卸掉。短腿角色应分担到脚踝和脚趾，避免只抬脚引发过度屈膝。删去该项可对比原效果。 |
| `jab`、`impact`、`rise` | 核对上身遮罩根和出拳结束时间，查看 `physics.recovery[].headY` 中的首帧、末帧和待机头部高度，避免把倒下选成起身。检查受力骨段是否属于物理配置。用 `physics.segments` 复核尺寸和关节弯曲情况。 |

工具在摆动段采样。若超过约 5% 的鞋尖样点低于 3.5 厘米，就对平地和正负 25 度坡面试算额外净空。报告的 `swing.trials` 中，`kneeMargin` 是踝髋距离超出腿完全折叠极限的最小余量，`legTurn` 是修正前后整条腿方向的最大夹角。选取余量至少 1 厘米、夹角至多 25 度的第一组参数。没有合适组合会留下诊断。此试算使用单段动作和项目的胶囊半径，默认 0.35 米。急转、混合姿势、台阶和刚性配件仍要实机检查。

## 复现风格化角色

使用 Kay Lousberg 的 KayKit Adventurers 1.0 骑士。[原件、CC0 许可与摘要](retarget.md#跨角色复现)随重定向示例记录。将已获得的原件作为 `assets/models/Knight.glb` 引入，保留素材来源和输入摘要。以下示范隐藏武器槽和硬披风。

```powershell
ifscape asset actor courtyard assets/models/Knight.glb --idle Idle --clip Walking_A --clip Running_B --clip Running_A --jump Jump_Idle --jab Unarmed_Melee_Attack_Punch_A --rise Lie_StandUp --rise Sit_Floor_StandUp --hide handslot.l --hide handslot.r --hide Knight_Cape --out assets/actors/knight --json
```

切换到结果的 `entry`。这个版本戴头盔时待机高度约 2.45 米，模板胶囊只有 1.8 米。检查低顶和贴墙镜头后再调整 `game.json` 的 `config.motion`、`config.view`。`layers.json` 通过 [eqPath](scenes.md#直接重放高塔) 按当前角色配置校验出拳遮罩根和右脚尖标记。若换角时调整了片段、步速或触地时刻，仍须重新检查相应的断言。

用 `ifscape inspect courtyard --frames 120 --pose actor` 检查新角色的站姿，再换成自己的输入回放，查看足底间隙、动作标记和最突兀的关节。详见[追踪关节、落脚与动画切换](pose_trace.md)。
