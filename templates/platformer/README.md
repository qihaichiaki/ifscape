# Lua 平台动作起步

按住右方向键或 D，长按空格跳上悬台。越过第二道缺口后，起跳到高处再按 X 向右冲刺，靠近灯台。左、右鼠标键也能跳跃和冲刺。R 重来，先松开旧方向和动作键再出发。

- [game.json](game.json) 的 `config.motion` 调速度、跳高、宽限与冲刺。`platforms` 是地形，后续加平台时每块要有独立 ID。这个起点按固定高度、水平卷轴布置。
- [main.lua](assets/scripts/main.lua) 每步只采集一次输入。角色完整状态保存在 `state.entities.pilot`，先结算移动、动画和事件，再更新镜头和可点选范围。`draw` 只读状态。用 F8 点选角色或灯台需要从 Studio 或共创宿主打开。
- [finish.json](tests/finish.json) 按三次跳跃、一次冲刺点亮灯台。[retry.json](tests/retry.json) 检查落空后按住方向重试。[last.json](tests/last.json) 与 [late.json](tests/late.json) 检查离台跳跃的边界。

## 试改一步

在工作包目录打开 PowerShell，把 `$game` 设为这个新工程所在目录。使用源码时从仓库根运行，把 `.\Ifscape.Cli.exe` 换成 `python -B ifscape.py`。

```powershell
.\Ifscape.Cli.exe test "$game" -p windows --json
.\Ifscape.Cli.exe test "$game" -p web --json
.\Ifscape.Cli.exe timing "$game" --script last.json --key SPACE --at 57 --select /state/jumps --json
.\Ifscape.Cli.exe timing "$game" --script last.json --key SPACE --at 57 --set /config/motion/coyote=7 --select /state/jumps --json
.\Ifscape.Cli.exe inspect "$game" --script late.json --trace-start 49 --trace /state/entities/pilot/grace --trace /state/entities/pilot/reason --trace /state/input/jump/pressed --json
```

默认在第 49 步离台，宽限 6 步。第 55 步按跳得到 `grace`，第 56 步按跳得到 `queued`。加一步后，成功窗口的末步也跟着后移。两次 `timing` 只影响各自的模拟。如要保留改动，编辑游戏配置并给新旧边界各留一条适用的断言。

飞行员图集与星夜图来自若境自带的二维起步示例。两张原图已放入本项目，可直接换图。重建原图的脚本位于引擎的 `templates/2d/art/rebuild.py`。
