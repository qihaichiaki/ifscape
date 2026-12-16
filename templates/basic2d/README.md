# 2D 基础场景

这是可直接编辑的静态场景。选中 `tile` 方块，试着移动它或修改颜色。画面中心是 (640, 360)，向右和向下为正方向。在 Studio 按 F5 运行，用 Shift + F5 停止。场景没有预设玩法。

- 入口场景在 `scenes/main.json`，使用内置图形，无需外部素材。
- 在 `assets/scripts/main.lua` 的 `update` 里编写规则。每秒 60 个模拟步，预览帧率可另外设置。
- 初始检查在 `tests/initial.json`。添加玩法时，把动作和预期结果一起写入回放。用工作包的 `Ifscape.Cli.exe test "工程目录"` 验证。

改显示名时只改 `game.json` 的 `title`。保留 `id` 可继续使用同一存档。
