# 若境 0.5 研发接续 · 2026-12-20

先读根目录 AGENTS.md、README.md、VISION.md 与目标目录的局部规范。当前处于成型期。namica 指定以专业游戏生产能力为长期目标，优先 Windows 高品质原生 3D，Web 是可选平台，两端技术和预算可不同。Studio、AI 工具与游戏宿主分别演进。验证作品服务于引擎与工程建设，人物模型和动作优先采用来源清晰的成熟素材。

## 本地恢复点

| 仓库 | 分支和进展 |
| --- | --- |
| `D:\dev\ifscape` | `codex/formation-3d`，起始 `466c51e`。集成点 `6735926` 含原生工作台、原生分区照明、预编译播放器与动作模板。预制件命令和来源定位 `77e1cc5`，原生回看 HUD 修复 `259d138` |
| `D:\dev\ifscape_games\Projects\aerolith` | `codex/first-flight` · `2cde1d2`，飞行、观潮与拍照 |
| `D:\dev\ifscape_games\Projects\chime` | `codex/clocktower` · `8bc0863`，标题、观演、辅助难度、续玩与三幕战斗 |

只访问明确授权的工程路径，不枚举独立游戏根目录，严格避开 LittleSol 及别名。保护用户存档及原件。无远程推送或外部发布。已交给创作者的两个预览及其用户数据都需保留。

- `dist\v0.5.0-chime-preview\chime-windows\chime.exe` 为《第十三声》历史 Windows 预览，旁边 `review` 下可查看历史实机画面与混音。
- `dist\v0.5.0-preview\aerolith-windows\aerolith.exe` 为《浮光纪》历史 Windows 预览。两作从标题按 Tab、Enter 可观演，直接 Enter 自己玩。F11 全屏，F10 截图。

## 接续检查

```powershell
git status -sb
git log -6 --oneline
git worktree list
python ifscape.py hub templates --json
python ifscape.py studio open templates/locomotion
python -B -m tests --list
```

- 当前集成通过原生核心、GL 4.3 与 GL 3.3 灯光边界、CLI、会话、预制件 Windows/Web 运行及卸载。角色示例用 Quaternius CC0。手动启动时保护模板，改动前用 `new` 创建独立副本。当前已有 Windows 真机验证，实体手柄、其他显卡、移动平台未验证。
- 入场及三幕已经在两端演完。《第十三声》10 组和《浮光纪》5 组用例在本阶段早期通过，两作应在交付前以最新版本重跑。双端精简工作包已在中间版本解压验证创建、Hub、Studio、回放和出包，交付版还需重建。
- 正在推进原生画质与性能、可复用动画状态、Studio 的外部预制件和生产工作包。查看各分支最新提交，避免重复工作。研发临时根为 `D:\dev\agent\codex\temp\Ifscape\production-20261220-0327`，其中临时 Git 工作树在使用时不可删除，必要的本轮工作记录见 `HANDOFF.md`。新一轮另建隔离目录并显式设置 TEMP、TMP、IFSCAPE_HOME 和 IFSCAPE_TEST_ROOT。
- 最终工作包和两作另置 `dist\v0.5.0`。验明来源、许可、离线新建、玩法、回放、独立包、原生窗口及声音后再交付。交付完成后才通过 Codex 向龙娘会话 `01a26916-8365-7570-9dd1-061c6b8554e8` 发送一次通知，授权其独立验收。尚未发送。

按工作需要查阅 [构建与交付](build.md)、[预制件](prefabs.md)、[帧分析](frame-profile.md)、[研读](study.md)、[工作台](studio-3d.md) 和 [工作包](../apps/hub/WORKSHOP.md)。其他入口见根 README。
