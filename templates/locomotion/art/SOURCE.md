# Quaternius 人形动作样本

角色、骨骼和动作均由 Quaternius 制作。原作 [Universal Animation Library](https://quaternius.com/packs/universalanimationlibrary.html) 使用 [CC0 1.0 Universal](https://creativecommons.org/publicdomain/zero/1.0/) 授权。作者也提供 [itch.io 下载页](https://quaternius.itch.io/universal-animation-library)。第三人称模板和引擎的动作回归共用这份模型。

- 取得自 [tilakpatell/tilakverse-assets 公开镜像上的 UAL1_RM.glb](https://github.com/tilakpatell/tilakverse-assets/blob/85064399bbdacc0e8cc50807179490314bc4ff1c/quaternius/universal-animation-library/Unreal-Godot/UAL1_RM.glb)，同目录附有 [Quaternius 的授权文件](https://github.com/tilakpatell/tilakverse-assets/blob/85064399bbdacc0e8cc50807179490314bc4ff1c/quaternius/universal-animation-library/License.txt)。
- 实际下载使用 [GitHub Git blob API](https://api.github.com/repos/tilakpatell/tilakverse-assets/git/blobs/ab91ec49405f65e3fef096de3a0cf2773cf56549)，请求头为 `Accept: application/vnd.github.raw+json`。
- 原件共 21,405,544 字节，SHA-256 为 `9caacb49bc1bf22457d9152288f2e5c37ff52e6546706bdf7755102108c55a53`。
- [模板中的角色](../assets/models/actor.glb)共 2,004,664 字节，SHA-256 为 `40310948ea1f1ce28b3c9ec292f9def66839c9d6532846db9b1aa81337e5e977`。

[裁剪脚本](rebuild.py)核对原件摘要，保留 65 个关节与全部网格、材质、蒙皮、逆绑定矩阵，以及 Idle_Loop、Walk_Loop、Jog_Fwd_Loop、Sprint_Loop、Turn90_L、Sword_Attack、Jump_Loop、Punch_Jab。脚本将原作者与许可写入模型元数据，去掉其他动画和失去引用的二进制片段，重排索引和偏移。保留的顶点、时间、动作关键帧均逐字节复制。

另附 Walk、Jog、Sprint 三个原地循环，复用同名步态的原始采样数据，仅去掉直线水平移动的根节点平移通道。此简化只适用于上述三段。处理其他动作时，使用若境的 `asset root-motion` 保留上下起伏和可供玩法消费的轨迹。

可在工程目录运行下列命令。将第一条命令的参数换为原件和新文件路径。后两条命令调用若境 CLI，将 `ifscape` 换成本机入口。脚本和分析器都只写新文件。

```powershell
python art/rebuild.py UAL1_RM.glb rebuilt.glb
ifscape asset preflight rebuilt.glb
ifscape asset gait rebuilt.glb --clip Walk --clip Jog --clip Sprint --idle Idle_Loop --left ball_l --right ball_r --out rebuilt.motion.json --json
```
