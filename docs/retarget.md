# 把动作烘焙到另一副骨架

`asset retarget` 把一套 GLB 里的选定动作移植到另一套角色 GLB，生成可直接播放的新模型。游戏端只加载这个文件。源文件可以只有骨架和动画，适合让多个角色共用一个动作库。目标已有的网格、蒙皮、材质、贴图及动画保留，新增动作可照常[混合、挂接物件或分层播放](motion3d.md)。

若要由动画驱动角色移动，请先重定向带根位移的原始片段，再对最终角色使用 [asset root-motion](animation3d.md#从动作提取位移和转向)。重定向采样骨骼与形态键，源动画的附加轨迹元数据不会自动转移。

需要角色受击倒地时，可在烘焙后的角色 GLB 上运行 [asset ragdoll](ragdoll3d.md#从现有角色生成碰撞配置)。它使用目标骨架与实际动作估算碰撞体和膝肘弯曲轴。

## 先检查整套动作能否迁移

`asset retarget-plan` 读取两份 GLB，检查骨架层级、姿势差异、动作重名和有效运动。省略 `--out` 只读分析，指定时只创建新的 JSON 文件。下面先用引擎附带的 [Quaternius 角色](../templates/locomotion/art/SOURCE.md)验证，第二个 `$actor` 可换成自己的目标角色。

```powershell
$case = Join-Path $env:TEMP ("ifscape-transfer-" + [guid]::NewGuid())
$actor = "templates/locomotion/assets/models/actor.glb"
python ifscape.py asset retarget-plan $actor $actor --prefix demo_ --out "$case/profile.json" --json
python ifscape.py asset retarget $actor $actor --profile "$case/profile.json" --out "$case/actor.glb" --json
```

默认选择全部片段，用 `--clip Jog_Fwd_Loop --clip Turn90_L` 可先试两段。`--prefix` 给新增片段加前缀。源和目标都存在独立运动根时，配对表会单独保留骨盆位移。缺少独立运动根时优先配对骨盆。非人形模型或有多个骨架时用 `--root hinge --map hinge=pivot` 指明源、目标根节点。`--map 源名=目标名` 可重复，适合手动确定有歧义的关节。

当两套模型都有同名的辅助骨，先检查它是否需要独立的旋转轨道。希望它保持目标局部姿势时，用 `--omit 前臂辅助骨` 排除对应的源节点，可重复指定，也可写 `--omit "#17"`。生成的 `map` 会把该项记为 `null`。源骨对子关节整体朝向的贡献仍然保留。根关节和人形移动所需的骨盆、双腿需要完整配对。

遇到重名或无名关节，用 `asset model 文件.glb --nodes --json` 查看[节点清单](model_nodes.md)中的 `selector`。例如源文件的 `#17` 是左脚踝，目标节点名是 `foot_l`，可写 `--map "#17=foot_l"`。若源骨架缺少这个角色标签，显式配对可借用目标骨架中唯一的对应关节，供 `--plant` 和腕部检查使用。两边的编号分别从各自的 `nodes[0]` 算起。无名根节点需同时指定 `--root "#4" --map "#4=#9"`，两边编号恰好相同也要明确配对。重新导出后需核对编号。

- `status` 为 `ready` 表示未发现预检问题。`review` 会生成可编辑配对表，先读 `warnings` 再决定如何烘焙。不能确定唯一映射、双足链缺失、祖先冲突、选中动作完全丢失或目标已有同名片段时，会报错并保留输出路径。
- `pairs` 列出实际配对依据。工具识别同名骨骼、左右侧命名、常用关节别名和不同节数的脊柱。省去的辅助骨仍可能通过已配对的后代传递旋转。每段 `clips[].moving` 统计有明显变化的变换节点数，`contributing` 统计其中能传递某种运动的节点数。两项相等也要检查姿势、比例和接触点。
- `hands` 按左右列出识别出的手臂。`chain` 是可供下文 `grips` 使用的源节点，`target` 是对应目标骨骼。`helpers` 表示中间辅助骨，`sourcePoints`、`targetPoints` 各取最多八个直接子挂点，重名或无名节点用编号表示。这里只列建议，不会自动添加握持约束。
- `hands[].contactFit` 是[运行时多点接触](contact_fit3d.md)的节点建议。`node` 使用配对的手骨。如果中间有辅助骨，会补全 `root` 和 `joint`，明确由肩和肘参与求解。如果手下只有一个直接承载装备网格的槽，建议用该槽作为 `point`。使用前按实际道具确认接触位置。出现 `gripIssue` 或 `contactIssue` 时检查中间配对、父链和骨长。
- 双腿完整时，工具用两侧大腿根的水平连线估算朝向，并按双腿总长度之比设置平移比例。`segments` 记录中立姿势中骨段长度、扣除统一缩放后的比例和方向角。方向差超过 12 度或相对比例偏差超过 8% 会提示复核。检查转向、鞋底和握持点后，可手动增加下文的参考帧、腿链和握持约束。
- 自写配对表直接运行 `asset retarget` 也会检查常见双足骨架。当腿部动画漏配或骨盆平移被忽略时，查看 `transfer.warnings` 中的 `retarget_legs`、`retarget_pelvis`。明确用 `null` 跳过的节点不提示。

### 跨角色复现

源文件为 Quaternius 的 [Universal Animation Library](https://quaternius.com/packs/universalanimationlibrary.html) 中的 `UAL1_RM.glb`。原始下载地址、CC0 授权和摘要见[素材记录](../templates/locomotion/art/SOURCE.md)。目标为 Kay Lousberg 的 [KayKit Adventurers 1.0](https://kaylousberg.itch.io/kaykit-adventurers)，按作者的 [CC0 许可](https://github.com/KayKit-Game-Assets/KayKit-Character-Pack-Adventures-1.0/blob/main/LICENSE.txt)使用。实测取自作者仓库 [Knight.glb](https://github.com/KayKit-Game-Assets/KayKit-Character-Pack-Adventures-1.0/blob/main/addons/kaykit_character_pack_adventures/Characters/gltf/Knight.glb)，[Git blob](https://api.github.com/repos/KayKit-Game-Assets/KayKit-Character-Pack-Adventures-1.0/git/blobs/717b56ca2b5ff5392679774725201ba03a3eefab) 对应 SHA-256 为 `60428e3abc09ba83e595d256e3af8c5c976b46cdae599f0802fc82b4a3445168`。两份完整原件均需另备。建议将作者、许可、原件链接和报告中的输入摘要一起留在项目素材记录中，GLB 里的 `copyright` 可能为空。

```powershell
python ifscape.py asset retarget-plan UAL1_RM.glb Knight.glb --prefix UAL_ --out knight.json --json
python ifscape.py asset retarget UAL1_RM.glb Knight.glb --profile knight.json --out knight-animated.glb --json
```

实测配对 19 个节点，腿长比约 0.454，保留 76 段骑士原动作并新增 120 段。原地比较 `UAL_Walk_Loop` 的 121 个时刻，左踝相对根节点的前后行程约 26 厘米，骨盆起伏约 2.4 厘米。只配同名根节点时这两项都为零。骑士的头身、手臂比例和装备与源角色差异显著，需复核武器握持和落脚。工具保留全部原有装备节点。

## 让不同身材的角色落脚

给 `retarget-plan` 增加 `--plant 源动作名`，在原骨架上定位左右脚的承重时间，再按新角色的脚掌和腿长调整姿势。重复指定可处理多种速度。下面迁移整套动作，仅对走、慢跑和冲刺做脚部校正。最后两步生成原地角色和[动作图可用的步态配置](animation_graph3d.md)。

```powershell
python ifscape.py asset retarget-plan UAL1_RM.glb Knight.glb --prefix UAL_ --plant Walk_Loop --plant Jog_Fwd_Loop --plant Sprint_Loop --out feet.json --json
python ifscape.py asset retarget UAL1_RM.glb Knight.glb --profile feet.json --out moving.glb --json
python ifscape.py asset root-motion moving.glb --root root --yaw --clip UAL_Walk_Loop --clip UAL_Jog_Fwd_Loop --clip UAL_Sprint_Loop --out actor.glb --json
python ifscape.py asset gait actor.glb --left toes.l --right toes.r --idle UAL_Idle_Loop --clip UAL_Walk_Loop --clip UAL_Jog_Fwd_Loop --clip UAL_Sprint_Loop --out gait.motion.json --json
```

若使用原地版 `UAL1.glb`，第二步直接输出 `actor.glb`，跳过第三步。此时配对表的 `travel` 记录源角色需要控制器补足的行程。默认沿用原片已有位移和此前校准的行程差。读取 `plant.sourceFeet`、`targetFeet` 和 `clips` 检查配对和接触估计。

- 每个片段应为水平直线移动的一个完整步态循环，左右脚各落地一次。使用 `--clip` 缩小迁移范围时，`--plant` 指定的动作也要在范围内。最多选 64 段做脚部校正。起跳、受击、转身和多步片段不适用。遇到 `retarget_plant` 时检查 `clip`、`missing` 或 `reason`。可用 `--clearance` 调整源脚接触高度容差，默认 0.011 米。若动作已经提取了根运动，请改用原片。
- 要求两侧都有大腿、膝、脚踝及前脚掌关节。承重点取各自中立姿势下的前脚掌。默认 `--soles joints` 从脚踝向后估算鞋跟探针，长度取脚踝到前脚掌水平距离的一半，高度与前脚掌相同。异形鞋跟可手动调整 `targetSole`、`probes`、`floor`。
- `legClips` 限定腿链生效的源动作，省略时腿链用于全部片段。片段的 `contactCycle: true` 让支撑窗可以跨越首尾，按模型已有位移对齐相邻周期，摆动期逐渐回到目标角色的自然姿势。它只指定脚部约束的周期性。另设 `loop: true` 才会要求整段动作首尾闭合。角色有独立运动根和骨盆时，腿部伸展所需的下沉只写到骨盆。
- 每脚一个周期支撑窗时，落点取源角色缩放步幅和目标角色自然步幅的中间位置。进入支撑前先保留原来的抬脚弧线，求骨盆下沉量时给膝关节预留约 12° 的弯曲。若 `maxDrop` 太小或脚过远，膝关节仍可伸直。遇到膝盖突然绷直又弯曲，先在 `minimumBendPhase` 附近检查可达距离和鞋尖高度，再决定是否缩短步幅。
- 双脚各有一个支撑窗的 `contactCycle` 会在新增动画的 `extras.ifscapeFootContacts` 中保存承重点、窗口和控制器行程。`asset root-motion` 会保留这些数据。`asset gait` 仍会重采样骨架测量实际滑移。若在其他工具中修改了动作，重新校准或删除过期的接触数据。

上述带位移的骑士实测中，六个支撑窗的水平包围盒对角线从约 42–102 毫米降至 0.02–0.99 毫米。独立导出后再用 `asset gait` 测量，各窗的累计水平路程约 0.37–3.22 毫米。前一项反映滑动范围，后一项会累加来回移动。数据来自平地、单个片段和指定挂点，未测量整只鞋的接触面。实机还需检查混合过渡、转向和地形。

### 根轨迹与脚下速度不一致

若动作由控制器驱动，而脚在支撑期明显向后滑，或 `--plant` 提示没有持续支撑，先检查两脚节点和片段方向。确认无误后可用 `--pace support` 校准所选 `--plant` 片段。以[上面的完整动作库和骑士](#跨角色复现)为例。

```powershell
python ifscape.py asset retarget-plan UAL1_RM.glb Knight.glb --clip Jog_Bwd_Loop --plant Jog_Bwd_Loop --pace support --prefix UAL_ --out back.json --json
python ifscape.py asset retarget UAL1_RM.glb Knight.glb --profile back.json --out back-moving.glb --json
python ifscape.py asset root-motion back-moving.glb --root root --yaw --clip UAL_Jog_Bwd_Loop --out back.glb --json
python ifscape.py asset gait back.glb --left toes.l --right toes.r --clip UAL_Jog_Bwd_Loop --json
```

源片每周期后撤 3 米，`plant.clips[0]` 报告的原速 `authoredSpeed` 约 3.21 米/秒，按两脚承重速度等权拟合的 `speed` 约 4.96 米/秒。配对表只把差值 `compensation` 写到 `travel`，本例为 [0, −1.628] 米，加上骨架已有的 `embeddedTravel` [0, −3] 米才是完整行程。目标腿短，最后一步测得控制器速度约 2.25 米/秒，两个支撑窗中脚掌累计水平滑动约 1.6 和 2.1 毫米。

拟合保留原方向，任一脚的低位运动推算出的前进方向偏离原轨迹超过 30° 时拒绝推断。已有接触轨时沿用可验证的窗口。报告中的 `contactSlide` 和 `motionInPose` 提醒检查原片，校正后另看目标脚的 `controlledSlide`。提取的根轨迹仍只含骨架原有位移，不能单用 `rootDelta` 替代控制器的完整位移。按实际移动速度驱动[步态](animation3d.md)或使用[动作匹配的额外循环](motion_matching3d.md)即可，避免再次累加根位移。

### 脚掌关节在地面上，靴尖却陷进地面

目标角色有可弯折的鞋底时，在 `--plant` 上加 `--soles mesh`。工具从目标角色的蒙皮中采集鞋底，分别检查前掌、弯折处和鞋跟。先少量回转脚趾，剩下的高度交给腿部 IK。结果写进普通动画，不增加运行时开销。

```powershell
python ifscape.py asset retarget-plan UAL1_RM.glb Knight.glb --clip Jog_Bwd_Loop --clip Jog_Left_Loop --plant Jog_Bwd_Loop --plant Jog_Left_Loop --pace support --soles mesh --prefix UAL_ --out boots.json --json
python ifscape.py asset retarget UAL1_RM.glb Knight.glb --profile boots.json --out boots.glb --json
python ifscape.py asset root-motion boots.glb --root root --yaw --clip UAL_Jog_Bwd_Loop --clip UAL_Jog_Left_Loop --out boots-in-place.glb --json
```

- 检查 `legs[].shoe.toe` 是否为目标脚踝下的关节。中间可有未配对的辅助骨，各帧的脚趾转轴都必须落在脚踝局部 `targetSole` 上。每个 `points` 样本为 `[x, y, z, w]`，前三项是中立姿势下的脚踝局部坐标，最后一项是脚趾占脚踝和脚趾合计权重的比例。自动生成至多 51 点，手工可保留 2 至 64 点。应同时包含前掌和后跟。
- `maxBend` 默认 55 度。原动作相对中立姿势已用掉的弯曲角会从额度中扣除，原角度超限时保留原动作。设为 0 只用腿部补高度。删掉 `shoe` 后若仍要检查鞋跟，请手动加上刚性 `probes`。
- 两关节至少共同驱动采样顶点权重的 65%。脚趾没有独立权重、前掌不和鞋跟共面或鞋子是独立刚性附件时，优先采用 `--soles joints` 和手工探针。采样采用默认场景和默认形变权重，多双鞋、裙摆或其他配件共用足部权重时请核对采样。重新导出或更换鞋子后重新采集。

在上述骑士上，每段均匀取 96 帧，按实际蒙皮权重检查鞋底。后撤最深穿插由约 127 毫米降至约 3 毫米，左移由约 83 毫米降至约 2 毫米。实机还要检查前掌离地时机、转动速度和落脚过渡。可用 [inspect --pose](pose_trace.md) 比较各探针的近地移动，用 [Footing3D](footing3d.md) 适配地形。

同一骑士套用 `Sprint_Loop` 并启用蒙皮鞋底后，配对表的 `fps` 从 60 提至 120，烘焙关键时刻由 45 增至 85。两个支撑窗中较大的 `slideAfter` 从 1.08 毫米降至 0.40 毫米。只需做近景高精度校准时，可把这类片段分开烘焙。

## 宽胸甲、大头盔与手臂摆动

角色身材差异很大时，肩肘角度看起来正确，拳头却可能穿进头盔。对需要调整的片段重复指定 `--arm-clearance`。例如从[第三人称模板](../templates/locomotion)的动作库中挑出走路和刺拳，一起烘焙到[上述骑士](#跨角色复现)。

```powershell
$source = "templates/locomotion/assets/models/actor.glb"
python ifscape.py asset retarget-plan $source Knight.glb --prefix QA_ --clip Walk_Loop --clip Punch_Jab --plant Walk_Loop --soles mesh --arm-clearance Walk_Loop --arm-clearance Punch_Jab --out armour.json --json
python ifscape.py asset retarget $source Knight.glb --profile armour.json --out armour.glb --json
```

工具从目标蒙皮估算头部、躯干、前臂和掌心的球形范围。烘焙时只调整肩关节摆动与肘部伸展，沿原来的屈伸平面打开肘关节，保留辅助骨、手腕与手指的局部姿势。结果直接写入动画轨道。源骨架、目标骨架和其他动作不变。

查看配对表的 `armClearance`，在原件更新或换装后重新提取。

- `clips` 列出**源**片段名。抱胸、抚脸、触碰服装等有意接触不宜自动校正。已有 `grips` 的手臂以及承载该握持支点的手臂在整段中保持原约束。
- `body` 保存头和躯干上的球。每个球用目标 `node`、该节点的局部 `offset` 和以米计的 `radius` 表示。躯干按骨盆到头部的连续关节合计蒙皮权重，头部按子树合计。各组要求至少六个权重达到 55% 的采样点。
- `arms` 中每项的 `chain` 是[握持](#双手握持)所用的三个源关节。每侧 `probes` 使用肘关节或其后代上的球，格式与 `body` 相同。可以只保留单侧手臂。每组允许 1 至 12 个球。
- 手穿过胸甲时，可稍增相应球的 `radius` 或以米计的 `padding`。若摆臂过大，先核对头饰和配件是否混入采样，再缩小球或限制 `maxSwing`（肩）和 `maxExtension`（肘）。两项以度计，默认 42，范围 0 到 90。
- 刚性剑盾、衣摆物理、手指细节与两臂之间的互碰不在求解范围内。独立刚性附件不参与蒙皮采样。必要时为头盔或袖口手工添加球。使用[节点选择](model_nodes.md)隐藏不需要的武器，再确认动作本身。

设计时参考了 [Contact-Aware Retargeting of Skinned Motion](https://openaccess.thecvf.com/content/ICCV2021/papers/Villegas_Contact-Aware_Retargeting_of_Skinned_Motion_ICCV_2021_paper.pdf) 对有意接触和穿插的区分。若境用关节局部球估计深度，按转轴求受限修正。报告中的球重叠不等于实际网格穿插深度。

源码版可执行 `python -B tests/regression/arm_clearance.py --knight Knight.glb` 独立检查烘焙后的蒙皮三角形。该脚本对 12 段动作各采样 97 帧。上述版本的骑士双掌边穿过躯干或头部三角形的姿态从 793 帧降为 0 帧。计入前臂和袖口后，穿过三角形的边累计从 130,173 减至 61,328，袖口与身体仍常有交叠。此检查不统计完全包在内部且没有穿越表面的网格，也不能代替连续播放。

## 跑通一个样例

在若境源码根目录运行下列 PowerShell 命令。需要若境美术工具所用的 NumPy。示例在新目录生成两份微型 GLB 和一份配对表，不需要 Blender。

```powershell
$case = Join-Path $env:TEMP ("ifscape-rig-" + [guid]::NewGuid())
python tests/fixtures/dcc/make_automaton.py $case
python ifscape.py asset retarget "$case/courier.glb" "$case/automaton.glb" `
    --profile "$case/profile.json" --out "$case/playable.glb" --json
```

打开 `playable.glb`，播放循环的 `patrol`。机械人的腿比信使长约 32.6%，行走时胸灯沿用机械人自己的 `pulse` 动画。按角色局部 +Z 每秒约 1.459 米移动，脚掌应稳稳停在地上。再从头播放一次 `raise`，观察宽肩机械人右手横起指挥杖，左手追上杖的另一端。源动作只写入了脊柱转身，持杖的双手关系由配对表定义。

两个输入和配对表都是只读文件。输出使用独立的 `.glb` 路径。再次生成时传入上次成功报告中的 `--replace <sha256>`，若内容已经改变，工具会保留现有文件并报告 `changed`。输入输出不可同名或通过链接互指。新文件先经过[模型预检](blender.md)，输入摘要与替换条件复核通过后再发布到目标路径。

## 从一段动作做起

以下配对表可直接替换上例的 JSON，先验证动作方向和四肢比例。

```json
{
  "root": "pelvis",
  "map": {"pelvis": "hips", "foot.R": "boot.R", "foot.L": "boot.L"},
  "clips": {"step": {"as": "patrol", "loop": true, "base": "pulse"}}
}
```

- `root` 用源骨架的名称或 `#序号`，通常选骨盆。其子树内的同名节点可自动配对。`map` 的键为源节点，值为目标节点，填 `null` 可跳过。`map`、`legs`、`contacts` 和 `grips` 都支持唯一名称和编号。一个节点只能占用一个配对槽位，不能再用别名重复绑定。工具允许跳过辅助骨，要求最近的已配对祖先一致。
- `clips` 以源动作名为键。`as` 改输出名，默认沿用源名。输出不可与目标现有动作或其他新动作重名。`base` 指定目标已有动作，按归一化时间采样，可保留胸灯、尾巴等未配对节点的表演以及目标的[形态键](morph3d.md)动画。`loop` 默认关闭，开启后检查首尾位置、旋转、缩放和形态权重接缝。运行时仍需由播放器指定循环。
- 默认以两边各自的 glTF 节点静态姿态校准。若一边是 A 姿、另一边是 T 姿，先各自做一个相同的中立姿势，再用 `"sourcePose": {"clip": "lineup", "time": 0}` 与 `"targetPose": {"clip": "ready", "time": 0.4}` 指定参考帧。`time` 是秒，可省略。两边都使用 Y 轴向上，水平朝向不同时用 `yaw` 给出从源角色转向目标角色的角度，单位为度。
- 工具在模型空间比较源动作和参考帧，将旋转差应用于目标参考帧，再换回目标父子空间。根节点以上的转动、位移也会计入。`scale` 控制平移与步幅的比例，默认用目标、源双腿总长度的比值，未配置腿链时默认 1。
- 如果两边都把水平运动和重心起伏分开制作，设置 `"root": "root", "pelvis": "pelvis"`。第二项用源骨名，可通过 `map` 配到目标的 `hips`。工具随根节点转动目标角色自己的髋部偏移，再叠加源骨盆相对运动，保留迈步时的起伏和侧摆。四肢仍沿用目标尺寸。省略 `pelvis` 时只有根节点接收平移。若直接选骨盆作为根节点，即可省略此项。
- `fps` 可取 1 至 240 的整数，默认 60。输入支持 STEP、LINEAR、CUBICSPLINE。输出为 LINEAR 轨道，额外保留接触边界与 STEP 切换时刻。若一条 LINEAR 轨道的键数不超过采样点数，也会保留该轨的原始关键时刻。快速奔跑、双手近景可尝试 120，再比较文件体积和脚底误差。


## 脚底稳定与实际走速

给配对表增加下列顶层字段，替换原来的 `clips`。坐标按米给出。每条腿用**源骨名**依次列出大腿、膝和脚踝。源链与目标链中间可以有辅助骨。目标辅助骨保留自己的局部姿势，若它也有独立配对，请把它纳入链条，或在 `map` 中用 `null` 明确跳过对应的源骨。

```json
{
  "legs": [
    {"chain": ["hip.R", "knee.R", "foot.R"], "pole": [0, 0, 1],
     "sourceSole": [0, -0.09, 0.08], "targetSole": [0, -0.105, 0.09],
     "probes": [[0, -0.105, -0.104], [0, -0.105, 0.238]]},
    {"chain": ["hip.L", "knee.L", "foot.L"], "pole": [0, 0, 1],
     "sourceSole": [0, -0.09, 0.08], "targetSole": [0, -0.105, 0.09],
     "probes": [[0, -0.105, -0.104], [0, -0.105, 0.238]]}
  ],
  "clips": {
    "step": {
      "as": "patrol", "base": "pulse", "loop": true, "travel": [0, 1.1],
      "contacts": {"foot.R": [[0.02, 0.41]], "foot.L": [[0.52, 0.91]]}
    }
  }
}
```

1. 用源、目标各自脚踝坐标系下的 `sourceSole`、`targetSole` 标出同一个承重点，默认是关节原点。长靴应加上 `probes`，以目标脚踝局部坐标给出鞋跟、鞋尖或鞋底四角。此时会防止滚动的刚性鞋底穿地。地面默认取目标参考帧最低的承重点或探针，也可在腿定义里用 `floor` 指定模型空间高度。单独指定 `floor` 时也会检查承重点是否穿地。
2. 用 `contacts` 标记脚掌承重的区间，键为源脚踝名，时间按动作全长归一化。每只脚可以有多段互不重叠的区间。循环动作可用 `[[0.89, 0.14]]` 跨过首尾。保留迈步的摆动期，也可省去 `contacts`，仅按比例跟随源脚轨迹。
3. `travel` 是**源角色控制器**在一次完整动作中额外走过的局部 `[X, Z]` 距离。已在源骨盆上烘焙的位移不重复计入。工具在求解承重脚时加入走速，随后扣回，角色移动仍由玩法控制。目标角色以 1 倍速播放时，可直接采用报告里的 `transfer.clips[].velocity`。改变播放速率或实体缩放后同步调整走速。
4. `pole` 给出目标模型空间中膝或肘的弯曲方向，省略时沿用当前弯曲面。双腿接近伸直时可适当降低骨盆，顶层 `maxDrop` 为下沉上限，默认取目标平均腿长的 12%。骨段不会拉长。复杂地形的高差留给运行时[地面采样与足部 IK](footing3d.md)。

## 双手握持

把以下片段加入 `clips`。目标模型的 `baton` 是右手的子节点。先在胸口前方安放右手，再用已经更新的杖身作为左手目标。

```json
{
  "raise": {
    "grips": [
      {"chain": ["arm.R", "elbow.R", "hand.R"], "anchor": "chest",
       "point": [-0.22, -0.1, 0.44], "rotation": [0, 0.70710678, 0, 0.70710678],
       "pole": [-1, -0.4, -0.8], "engage": [0.1, 0.58]},
      {"chain": ["arm.L", "elbow.L", "hand.L"], "anchor": "baton",
       "point": [0, 0, 0.44], "pole": [1, -0.4, -0.8], "engage": [0.31, 0.8]}
    ]
  }
}
```

`chain` 使用源骨名。`anchor` 必须是目标模型的节点名。`point` 为锚点局部坐标，`offset` 为目标手腕到掌心的手腕局部偏移，二者默认都为零。两点重合时握稳。若要控制手腕方向，给出相对锚点的单位四元数 `rotation`，顺序为 XYZW。`engage`、`release` 可选，各用归一化时间的开始、结束值控制接近和松开。省略时从首帧握到末帧。各条链依次求解，锚点不能依赖当前或后面的手。要保留目标武器自己的局部姿态，可在 `map` 中跳过源武器及其挂点。

### 保留手相对身体的运动

固定抓点适合握杖。饮水时手和杯子需要跟着头动，也要保留原片里手在嘴边微调的轨迹。用[跨角色示例](#跨角色复现)的两个 CC0 原件生成单片段配对表。

```powershell
python ifscape.py asset retarget-plan UAL1_RM.glb Knight.glb --clip Drink --prefix UAL_ --out drink.json --json
```

将 `drink.json` 里的 `clips.Drink` 换成下列对象。这里的偏移按骑士摘下头盔后的脸型选取，其他角色应重新量点。目标的肩宽和手长由目标骨架决定。

```json
{
  "as": "UAL_Drink",
  "grips": [{
    "chain": ["upperarm_r", "lowerarm_r", "hand_r"],
    "anchor": "head",
    "follow": "middle_01_r",
    "socket": "handslot.r",
    "point": [-0.16, -0.145, 0.295],
    "engage": [0.12, 0.2],
    "release": [0.675, 0.74]
  }]
}
```

```powershell
python ifscape.py asset retarget UAL1_RM.glb Knight.glb --profile drink.json --out drink.glb --json
```

- `socket` 可选，指定目标手腕或其后代，`offset` 此时相对该节点。工具逐帧测量实际点位，能跟随活动手指和装备。没有 `socket` 时仍以链末端为准。
- `follow` 指向源手或其后代，不要求这根手指本身已配对。`anchor` 必须有对应的源骨骼。工具逐帧取源点相对源锚点的位置，按两套中立姿势和 `yaw` 对齐，再加上目标锚点局部的 `point`。可用 `followScale` 缩放这段相对运动，默认 1，采用原来的物理长度。腿长决定的行走比例不会改变手里的道具。省略 `follow` 时沿用固定抓点。
- 握持链可以跨过未配对的辅助骨，例如骑士肘部与手之间的 `wrist.r`。这些节点保留目标局部姿势，随整段转动。如果中间骨也有独立配对，请把它纳入三段节点列表，或在 `map` 中明确放弃相应的源骨。
- 这段动作中骑士的握持槽在全权重时间内，目标轨迹与烘焙姿势的采样偏差低于 0.1 毫米。戴盔时护颏仍会挡住手，可以通过[节点开关](model_nodes.md)临时隐藏 `Knight_Helmet`。挂点对齐不保证道具与脸部网格完全无穿插。模型里没有附带水杯。

## 用报告决定是否重烘

`--json` 报告附带源、目标、配对表及输出的 SHA256。`transfer.map` 与 `transfer.unmapped` 用于核对配对情况。每段动作都会列出以下量，距离单位为米。

| 字段 | 使用方式 |
| --- | --- |
| `legs[].helpers` | 实际跨过的目标辅助骨。使用蒙皮鞋底时也包含脚踝与脚趾之间的辅助骨。 |
| `legs[].slideBefore`、`slideAfter` | 比较支撑窗内加入控制器移动后的水平包围盒对角线。没有标承重时为 0。 |
| `legs[].stanceError`、`reachError` | 分别检查承重点与目标的最大距离、全片脚踝在烘焙键上的最大未达距离。 |
| `legs[].minimumBend`、`minimumBendPhase` | 整段最小弯膝角与出现相位。检查关键时刻及相邻键的中点，单位为度，0 表示完全伸直。 |
| `legs[].penetration` | 设置 `floor`、`probes` 或 `shoe` 时检查最低采样点下探深度。 |
| `legs[].shoe` | `penetrationBefore` 记录原鞋底相对初始脚掌目标的下探深度，`lift` 是所需最大补高。以度为单位比较原弯曲 `bendBefore`、修正后弯曲 `bendAfter` 和最大修正角 `tiltCorrection`。 |
| `grips[].before`、`after` | 当前握持强度对应的目标点距手掌的最大距离。 |
| `grips[].heldError`、`peakPhase`、`helpers` | 全权重阶段的最大偏差、整段最大偏差所在相位、跨过的辅助骨。若全权重时准确但过渡误差大，检查接近和松开的时刻。 |
| `armClearance[].before`、`after`、`peakPhase` | 身体球与前臂或掌心球的峰值重叠量，含留白及相邻键中点检查，以及校正后峰值相位。未保留握持时超过一厘米会提示。它不参与 `maxError` 的硬性判断。 |
| `armClearance[].handShift`、`swing`、`extension` | 采样键上手部关节位移峰值（米）、肩摆角和肘伸展角峰值（度）。`"preserved": "grip"` 表示保留原握持。 |
| `drop`、`travel`、`velocity` | 最大骨盆下沉、目标每周期平移和每秒速度。 |

校正后的滑移、承重误差、穿地和完全握稳后的偏差还会抽查相邻键的中点。超过 1 厘米会产生 `warnings`。顶层加入 `"maxError": 0.003` 可令超过 3 毫米的结果以 `retarget_reach` 失败。应结合实际控制器和相机检查连续播放，尤其是鞋尖、肘部、道具与衣摆。抽样不会检测所有时刻，也不处理关节限位、手指包覆或场景避碰。

## 输入范围

只接受独立 GLB、内嵌资源和非稀疏的浮点 TRS 动画。可同时含有形态键与权重轨，源模型的表情不会映射到目标角色。需要目标角色的表情时，可指定含表情的 `base` 动作或在运行时覆盖权重。参与求解的节点需要正的均匀静态缩放。目标配对节点须能写入 TRS，静态祖先可含无剪切的变换矩阵。源骨架可以超过运行时的 256 关节蒙皮预算，目标仍须通过引擎预检。遇到 `retarget_joint` 时先看节点名和匹配个数，`retarget_clip` 会列出可用动作，`invalid_retarget` 会指出配对表字段或不兼容的父链。

设计借鉴 [Godot 对骨骼参考姿态和平移轨道的处理](https://docs.godotengine.org/en/stable/tutorials/assets_pipeline/retargeting_3d_skeletons.html) 和 [Unreal 的链映射与 IK 校准](https://dev.epicgames.com/documentation/en-us/unreal-engine/ik-rig-animation-retargeting-in-unreal-engine)。烘焙输出遵循 [glTF 2.0 动画通道规范](https://registry.khronos.org/glTF/specs/2.0/glTF-2.0.html#animations)。
