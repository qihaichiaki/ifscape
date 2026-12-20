# Quaternius 人形动作样本

角色、骨骼和动作均由 Quaternius 制作。原作 [Universal Animation Library](https://quaternius.com/packs/universalanimationlibrary.html) 使用 [CC0 1.0 Universal](https://creativecommons.org/publicdomain/zero/1.0/) 授权。作者也提供 [itch.io 下载页](https://quaternius.itch.io/universal-animation-library)。第三人称模板和引擎的动作回归共用这份模型。

- 取得自 [tilakpatell/tilakverse-assets 公开镜像上的 UAL1_RM.glb](https://github.com/tilakpatell/tilakverse-assets/blob/85064399bbdacc0e8cc50807179490314bc4ff1c/quaternius/universal-animation-library/Unreal-Godot/UAL1_RM.glb)，同目录附有 [Quaternius 的授权文件](https://github.com/tilakpatell/tilakverse-assets/blob/85064399bbdacc0e8cc50807179490314bc4ff1c/quaternius/universal-animation-library/License.txt)。
- 实际下载使用 [GitHub Git blob API](https://api.github.com/repos/tilakpatell/tilakverse-assets/git/blobs/ab91ec49405f65e3fef096de3a0cf2773cf56549)，请求头为 `Accept: application/vnd.github.raw+json`。
- 原件共 21,405,544 字节，SHA-256 为 `9caacb49bc1bf22457d9152288f2e5c37ff52e6546706bdf7755102108c55a53`。
- [模板中的角色](../assets/models/actor.glb)共 3,204,728 字节，SHA-256 为 `afaa4dbe8def54197c5de6b27810b319d4c99ca0134d8f6a203cce7273e893a2`。

[裁剪脚本](rebuild.py)核对原件摘要，保留 65 个关节与全部网格、材质、蒙皮、逆绑定矩阵，以及 Idle_Loop、Walk_Loop、Jog_Fwd_Loop、Sprint_Loop、Turn90_L、Turn90_R、Sword_Attack、Jump_Loop、Punch_Jab、Crawl_Exit、GroundSit_Exit、Counter_Give、Interact。Idle_Loop 排在首位，便于默认预览。脚本将原作者与许可写入模型元数据，去掉其他动画和失去引用的二进制片段，重排索引和偏移。保留的顶点、时间、动作关键帧均逐字节复制。

另附 Walk、Jog、Sprint 三个原地循环，复用同名步态的原始采样数据，仅去掉直线水平移动的根节点平移通道。此简化只适用于上述三段。处理其他动作时，使用若境的 `asset root-motion` 保留上下起伏和可供玩法消费的轨迹。

可在工程目录运行下列命令。将第一条命令的参数换为原件和新文件路径。后两条命令调用若境 CLI，将 `ifscape` 换成本机入口。脚本和分析器都只写新文件。

```powershell
python art/rebuild.py UAL1_RM.glb rebuilt.glb
ifscape asset preflight rebuilt.glb
ifscape asset gait rebuilt.glb --clip Walk --clip Jog --clip Sprint --idle Idle_Loop --left ball_l --right ball_r --out rebuilt.motion.json --json
```

## 可选的动作匹配实验

默认脚本使用动画图，包含跳跃和脚步标记。要单独试验按目标速度及姿势检索待机、前进与左右转身动作，可在工程根目录运行下面的命令。模型与索引一一对应，重新导出模型后请重建索引。命令只写到新文件。

```powershell
ifscape asset root-motion assets/models/actor.glb --root root --origin bind --yaw --clip Turn90_L --clip Turn90_R --out assets/models/turns.glb
ifscape asset motion-index assets/models/turns.glb --profile art/motion-index.json --out assets/moves.match.json --json
```

试验时先把 `assets/actor.prefab.json` 的 `mesh.model` 改为 `assets/models/turns.glb`。用 `c.motionMatch3D("actor","assets/moves.match.json",{velocity={0,3},goal={velocity={0,5.86}}})` 更新地面姿势。速度用角色局部 XZ 坐标，正 Z 向前。控制器已移动角色时不要再叠加返回的 `rootDelta`。在同一个角色上调用会接管原有动画图，建议先在副本中试验。

两份配方都以 `feet` 绑定左右踝，支撑转换时自动调整脚掌位置。传 `contactWeight=0` 可对比原始动作。此调整不检测地形。需要实际贴坡时，先在 `afterPhysics` 中调用匹配，再用返回的 `support` 更新脚掌 `plant`，按需启用 `nearPlant` 并调用 `c.footing3D`。

这套素材缺少常规后退走路。步行循环设置 `stance` 和 `bidirectional` 后，可用站姿缩短步幅并沿同一相位倒播。索引采样数保持不变。自有角色若具备真正的后退步态，优先选择该片段，检查脚尖、脚跟和持物手的连贯性。

若要扩展到八向跑步，把上面记录的 CC0 原件放到临时目录，将以下命令中的原件路径换成实际位置。目标文件使用新名称，动作匹配调用中同时换成新模型和新索引。横移两脚的反向速度不对称，配方取每秒 2.25 米，烘焙报告保留 `travelMismatch` 以便后续校准。

```powershell
$recipe = Get-Content -LiteralPath art/ual1.motion-index.json -Raw | ConvertFrom-Json
$clips = @($recipe.clips | ForEach-Object { "--clip"; $_.clip })
ifscape asset root-motion D:\path\UAL1_RM.glb --root root --origin bind --yaw @clips --out assets/models/ual1.glb
ifscape asset motion-index assets/models/ual1.glb --profile art/ual1.motion-index.json --out assets/ual1.match.json --json
```
