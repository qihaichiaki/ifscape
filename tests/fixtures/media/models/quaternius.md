# Quaternius 人形动作样本

角色、骨骼和动作均由 Quaternius 制作。原作 [Universal Animation Library](https://quaternius.com/packs/universalanimationlibrary.html) 使用 [CC0 1.0 Universal](https://creativecommons.org/publicdomain/zero/1.0/) 授权。作者也提供 [itch.io 下载页](https://quaternius.itch.io/universal-animation-library)。本仓只保留带根运动的通用人形模型和六段原始动作，用于预检、动画和渲染回归。

- 取得自 [tilakpatell/tilakverse-assets 公开镜像上的 UAL1_RM.glb](https://github.com/tilakpatell/tilakverse-assets/blob/85064399bbdacc0e8cc50807179490314bc4ff1c/quaternius/universal-animation-library/Unreal-Godot/UAL1_RM.glb)，同目录附有 [Quaternius 的授权文件](https://github.com/tilakpatell/tilakverse-assets/blob/85064399bbdacc0e8cc50807179490314bc4ff1c/quaternius/universal-animation-library/License.txt)。
- 实际下载使用 [GitHub Git blob API](https://api.github.com/repos/tilakpatell/tilakverse-assets/git/blobs/ab91ec49405f65e3fef096de3a0cf2773cf56549)，请求头为 `Accept: application/vnd.github.raw+json`。
- 原件共 21,405,544 字节，SHA-256 为 `9caacb49bc1bf22457d9152288f2e5c37ff52e6546706bdf7755102108c55a53`。
- [样本](quaternius.glb)共 1,591,688 字节，SHA-256 为 `b15f754a6342dbcba23971f1b0fc5b4b11a89d18b73d3ebe78814d470eb1966e`。

[裁剪脚本](../../dcc/quaternius.py)核对原件摘要，保留 65 个关节与全部网格、材质、蒙皮、逆绑定矩阵，以及 Idle_Loop、Walk_Loop、Jog_Fwd_Loop、Sprint_Loop、Turn90_L、Sword_Attack。脚本将原作者与许可写入模型元数据，去掉其他动画和失去引用的二进制片段，重排索引和偏移。保留的顶点、时间、动作关键帧均逐字节复制。

从引擎源目录运行下列命令可复现。将参数替换为原件和新文件的路径，脚本不会覆盖已有文件。

```powershell
python tests/fixtures/dcc/quaternius.py UAL1_RM.glb rebuilt.glb
python ifscape.py asset preflight rebuilt.glb
```
