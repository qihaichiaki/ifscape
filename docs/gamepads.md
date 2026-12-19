# 手柄输入与回放

按 **F5** 运行游戏，点击游戏画面，再拨动摇杆。Studio 只在游戏视口聚焦且正在播放时采样。浏览器建议使用 HTTPS 或 localhost，有些浏览器要等第一次手柄操作才向页面提供设备。Web 音频还需要键盘或鼠标操作来激活。参见 [MDN 手柄接入指南](https://developer.mozilla.org/en-US/docs/Web/API/Gamepad_API/Using_the_Gamepad_API)。

## 用同一套动作支持多种输入

在 Lua 的 `update(c)` 中，左摇杆决定转向，右扳机控制推力。空格与手柄下方的面键都能触发冲刺。长按其中一个再按另一个，冲刺只触发一次。

```lua
local p = c.gamepad()
local a = c.actions({boost = {"SPACE", "PAD:A"}})
c.state.steer = p.left[1]
c.state.throttle = p.rt
c.state.startBoost = a.boost.pressed
if a.cancelled then c.state.charging = false end
```

在 C++ 的固定更新里读取同一组值。

```cpp
const auto& p = c.input.gamepad();
const float steer = p.left.x, throttle = p.rt;
const auto boost = c.input.action({"SPACE", "PAD:A"});
if (boost.cancelled) charging = false;
if (boost.pressed) startBoost();
```

玩家编号为 1 至 4，默认读取 1。按键名依次用 `PAD:`、`PAD2:`、`PAD3:`、`PAD4:` 开头，例如 `c.pressed("PAD:START")`、`c.input.held("PAD2:RB")`。没有手柄时 `p.connected` 为假，各轴为零。新设备占用首个空位，拔出一只会释放它的按键，其余玩家编号保持不变。

| 输入 | 读取方式 |
| --- | --- |
| 面键 | `A` 下、`B` 右、`X` 左、`Y` 上，按标准位置命名 |
| 十字键 | `UP`、`DOWN`、`LEFT`、`RIGHT` |
| 肩键与摇杆按下 | `LB`、`RB`、`LS`、`RS` |
| 系统键 | `BACK`、`START`、`GUIDE`，系统可能截获部分按键 |
| 摇杆 | `p.left`、`p.right`，右和下为正，长度最大为 1。Lua 用下标 1、2，C++ 用 x、y |
| 扳机 | `p.lt`、`p.rt` 为 0 至 1。达到 0.55 时按下 `LT`、`RT`，低于 0.45 时松开 |

Windows 使用 [GLFW 的标准映射](https://www.glfw.org/docs/3.4/input_guide.html#gamepad)，支持 XInput 和有映射的设备。Web 与 Studio 只接受 [W3C 标准布局](https://www.w3.org/TR/gamepad/#remapping)。若境将摇杆中心半径 0.2、扳机前段 0.08 视为静止，线性展开剩余行程，每轴取到 1/1024。失焦时输入取消，回到游戏后，仍按住或拨动的控件分别等松开或回中才恢复。蓄力等动作应在取消时主动清空，避免切回窗口就发射。

## 让 AI 复现同一段操作

以下脚本让一号玩家向右推半程、按下 A 和右扳机，保持 12 次固定更新，再回中、拔出手柄。可以放进工程的 `tests/` 目录。

```json
{
  "steps": [
    {"op":"pad","left":[0.5,0],"rt":0.8,"buttons":["A"]},
    {"op":"advance","frames":12},
    {"op":"assert","path":"/input/gamepads/1/left/0","eq":0.5},
    {"op":"pad"},
    {"op":"advance","frames":1},
    {"op":"pad","connected":false},
    {"op":"advance","frames":1},
    {"op":"assert","path":"/input/gamepads/1","exists":false}
  ]
}
```

- 每条 `pad` 都完整替换该玩家的状态。默认 `player` 为 1，`connected` 为真。未写的轴和按键归零，直到下一次变化前保持。拔出时只写 `op`、`connected` 和可选的 `player`。
- 输入轴写过滤后的数值。回放保留微小位移，超出单位圆的对角输入会缩短到边界。`buttons` 内写 `"RT"` 等同于 `"rt":1`，同一扳机只能指定一次。
- 只需触发按键时可以用 `{"op":"tap","key":"PAD:A"}`。这会改变按键和动作，手柄的连接状态和轴值保持原样。测试设备状态时用 `pad`。
- 录制和 **F8** 反馈只保存变化后的标准状态，省去设备标识。检查快照时，`/input/gamepads` 只列出已连接的手柄，`/input/keys` 包含按住的手柄键。自动回放只使用记录的输入。

源码回归测试 `python -m tests.regression.gamepads --work 新临时目录 --reports 报告目录` 会构建两端开发玩家，模拟设备并检查 Windows、Web、Studio 的录制、反馈和重放。不同型号的实体手柄、操作系统快捷键以及浏览器权限仍需在目标环境验收。当前不提供震动。
