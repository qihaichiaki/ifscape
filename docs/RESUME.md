# 若境 0.5 研发接续 · 2026-12-19

namica 因额度要求暂停。下次从这里恢复，先读根目录 AGENTS.md、README.md、VISION.md 及目标目录的局部规范。总体目标仍是以真实可玩作品检验高品质 3D 引擎，并交付可独立使用的创作工作包。没有发布、推送或通知验收。

## 本地恢复点

| 仓库或分支 | 已保存位置 | 状态 |
| --- | --- | --- |
| 若境 `D:\dev\ifscape` | `codex/formation-3d`，原基线 `466c51e` | `3c313bd` 为透明表面对焦修复。后续 `b4ad04b` 为 Studio 输入轨道在研快照 |
| 《浮光纪》 `D:\dev\ifscape_games\Projects\aerolith` | `codex/first-flight` · `2cde1d2` | 飞行、观潮、拍照。已交给创作者的 Windows 预览包保留原样，源码另有拍照焦距改进 |
| 《第十三声》 `D:\dev\ifscape_games\Projects\chime` | `codex/clocktower` · `354a16d` | `0563d36` 具备三幕观演。新片头和菜单在 `9e1f251`，实机封面、试玩说明和采样来源已入库。已给创作者一份 Windows 本地预览 |
| 引擎声学分支 | `codex/acoustic-scenes` · `ced8ad2` | 未合入。声源筛选、声学区、回退混响、研读和示例，独立测试已过 |
| 引擎形态键分支 | `codex/morph-3d` · `34c0f4b` | 未合入。glTF 稀疏形态键、导出及互动样例《咕噜》，独立测试已过 |

均为本地 Git。按表中路径独立进入，严禁枚举游戏根目录、访问 LittleSol 或其别名。不要覆盖 `dist\v0.5.0-preview`。新临时文件在 `D:\dev\agent\codex\temp\Ifscape` 下另建本轮目录。禁止推远端、对外发布和使用付费服务。

## 第一步

在引擎根目录执行。运行游戏会启动交互窗口。两作标题按 Tab、Enter 可观演，直接 Enter 自己玩。F11 全屏，F10 截图。先核对工作树和存档隔离，回归走测试播放器。

```powershell
$a = 'D:\dev\ifscape_games\Projects\aerolith'
$c = 'D:\dev\ifscape_games\Projects\chime'
git status -sb
git -C $a status -sb
git -C $c status -sb
python ifscape.py validate $c --json
python ifscape.py run $c --platform windows
python ifscape.py test $c --headless -j 5 --json
python ifscape.py test $c --headless --platform web -j 5 --json
```

本地试玩在引擎目录 `dist\v0.5.0-chime-preview\chime-windows\chime.exe`。已从同级 ZIP 的独立解压副本验证标题、观演、进入沉钟厅、暂停和恢复。勿覆盖该目录或其中的 userdata。完整三幕仍需从新菜单在双端复测。

相对 `dist\v0.5.0-chime-preview\review` 的 `wake05\index.html` 是最新序幕，`full01\index.html` 是加入标题前的整场观演，`duet02\index.html` 是钟冠决斗，`lens.json` 是景深对照。HANDOFF.md 中的时间、临时路径和会话脚本仅属历史。旧临时目录 `formation-20261219-0546` 已交由创作者清理。两个临时 Git worktree 已正常移除，分支提交仍在，恢复工作不依赖该临时目录。

## 恢复顺序

1. **先补最新片头验证。** 《第十三声》新默认场景为 `scenes/title.json`，已过项目校验，Windows 实际从标题进入沉钟厅。原有八组用例明确指定场景，绕过标题。给标题到观演、暂停及恢复、章节续玩、辅助难度、观演不覆盖存档、终幕与返回添加用例。检查暂停时世界时间、输入轨道与音乐。全程原观演约 118 秒，三钟、27 次命中、4 次弹反、零死亡。确认结尾自动出现，并在两端复测。主动体验操作后再打正式交付包。
2. **收束 Studio 在研快照。** 原生 initial 和 slice 与双端 Lua 输入回归已通过，基础提取和试播已看过。补齐 `apps/studio/tests/controllers.py` 执行用例及登记。验证保存、覆盖冲突、F8 暂存、外部导入，以及序列和动作面板共用路径。更新 [手柄与录制](gamepads.md)、[Studio](studio-3d.md)，重建前端锁并检查格式。
3. **分别合入声学和形态键。** 先逐个检查 `git diff --stat HEAD...分支名`，保留双方的脚本接口、核心测试和测试路由。重点看 stage.cpp 透明对焦队列与形态顶点绑定、script.cpp、world.cpp、CMake、Studio 前端锁。两个分支独立通过不代表集成通过。用 `python -B -m tests --list` 选择相关套件，复跑两款作品、咕噜、声场及 2D 样例。避免同时抢同一构建目录。
4. **生产及交付。** 继续评估静态三角网格碰撞、复杂场景预算与角色动作生产。以实机画面、操控、声音和帧耗选择优先级。检查 Hub、Studio、CLI、模板、资源及依赖授权的工作包导出链，含 Recast。目标另建 `dist\v0.5.0`，从解压后的干净目录验证创作、构建、运行和发行。未验证实体手柄、低配机、移动端或最终 SDK。完成正式交付后才通过 Codex 向龙娘会话 `01a26916-8365-7570-9dd1-061c6b8554e8` 发送一次交付通知，授权其独立验收。本轮未发送。

## 能力入口

保留 C++ 运行时、Lua 玩法、Windows OpenGL 与 WebGL2 双端，共用场景语义和固定步长回放。按需读 [光照](lighting.md)、[材质](materials.md)、[镜头与动作](motion3d.md)、[角色碰撞](character3d.md)、[落脚](footing3d.md)、[导航](navigation3d.md)、[重定向](retarget.md)、[Blender](blender.md)、[音频](audio.md)、[声音事件](soundbank.md)、[跨场景](scenes.md)、[画面研读](study.md)。优先用 study 记录少量关键帧、选定状态、事件与混音，缩短复现和评价路径。
