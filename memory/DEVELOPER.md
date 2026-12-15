# 若境 · 开发交接

2026-12-15 · [第五批 v0.4.0](../plans/v0.4.0.md) 开发中。起点 `1100763`，已安装工作包 v0.3.0 来自 `4a3e322`，用于核对位置和新建工程。候选源码的自测与稳定包、独立验收和用户试玩分别记录。先读[共同记忆](PROJECT.md)。

## 已验证

- 脚本绘制对象可以用 [ctx.region](../docs/PLATFORM_2D.md) 登记屏幕区域。已在空场景实测 Studio 标注、人工改选、保存重开与双端反馈重放，入口见 [regions.py](../studio/tests/regions.py)。选区是游戏给定的矩形，可能包含透明区。
- 四款内置游戏已保存改前双端输入基线。新增[二维角色与动画](../docs/PLATFORM_2D.md)及 [Lua 小工程](../tests/platform2d/)。候选源码下，原生核心测试、离台最后一步及过期一步、按键取消和薄墙冲刺均已实测。四条回放的 Windows 与 Web 模拟值一致。双端图集过滤、翻转、重复绘制和重载恢复由 [render 测试](../tests/platform2d_render.py)复验。
- [位置设置](../docs/LOCATIONS.md)两项遗留已修复。活动会话沿用启动地址，独立登记与协作开关联动。预览及提交检查跟随目录。用模拟库在真实 Studio 双会话、关联 Windows 双玩家验证，覆盖草稿、快速保存、切换与还原。系统目录选择器只做模拟。入口见 [location_switch.py](../studio/tests/location_switch.py) 和 [path_players.py](../tests/path_players.py)。
- 候选[发行检查](../docs/TESTING.md)已纳入位置切换、飞行与改键。专项批次跑通三项，删除报告或替换原图均被拒绝，完整升级和发行验收另做。

## 继续执行

两份新外置工程为 `motion_lab` 和 `action_lab`。先用源码实际运行，再从同一提交导出独立候选工作包，分别验证两个工程的纯输入 `tests/finish.json`、失败与重试、关键画面和参数调整。普通游戏另从最终包启动。双端成品、发行回归、独立技术验收与人类体验尚待完成。

保留 v0.3.0 原发行物、v0.2.0 完整基线、私人数据和已安装工作包。旧里程碑见[路线图](../ROADMAP.md#post-studio-030)，发行证据沿用[本地归档](../AGENTS.md)规则。
