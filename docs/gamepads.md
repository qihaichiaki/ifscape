# 手柄输入与回放

按 **F5** 运行游戏。在 Windows 工作台中，请让独立的游戏窗口获得焦点，手柄输入由原生播放器采集。使用 Web 工作台时，请点击游戏视口再拨动摇杆，只有正在播放且聚焦的游戏视口会采样。浏览器建议使用 HTTPS 或 localhost，有些浏览器要等第一次手柄操作才向页面提供设备。Web 音频还需要键盘或鼠标操作来激活。参见 [MDN 手柄接入指南](https://developer.mozilla.org/en-US/docs/Web/API/Gamepad_API/Using_the_Gamepad_API)。

## 虚拟控制器

用 `InputTrack` 可以把一次操作交给演示角色、教学伙伴或关卡中的第二个人物。作品只需打包控制器事件，正式播放器里也可使用。它不会替换玩家的输入、修改世界、写入存档或自动切场。演示中的伤害、计分、存档策略、暂停和退出均由游戏决定。若想复现相同结果，需同时固定初始场景、配置、随机种子及每一步更新的先后顺序。

下面的 `assets/inputs/demo.json` 让角色按住 W 向前，40 步时按下 E，下一步松开。前后共 60 步。也可从 [Studio 试玩中剪出一段操作](studio-3d.md#剪出一段可重用的输入)。

```json
[
  {"op":"key","key":"W","down":true},
  {"op":"advance","frames":39},
  {"op":"tap","key":"E"},
  {"op":"advance","frames":18},
  {"op":"key","key":"W","down":false},
  {"op":"advance","frames":1}
]
```

```lua
return {
  start=function(c)
    c.state.duration=c.inputTrack("guide",c.readJson("assets/inputs/demo.json"))
  end,
  update=function(c)
    if c.held("P") then return end
    local a=c.playInput("guide")
    if a.ended then return end
    c.state.t=a.frame
    c.state.forward=a.held.W or false
    if a.pressed.E then c.post("reach") end
  end
}
```

每次 `c.playInput("guide")` 前进一个模拟步。传第二个参数可直接取指定步，例如 `c.playInput("guide",0)` 恢复未开始状态。第 1 步开始时接收首批按键。最后一步之后再前进会返回 `ended=true` 和中立输入。只在需要推进控制器时调用一次，暂停期间跳过。返回字段包括 `held`、`pressed`、`released`（按键名、`PAD:A`、`MOUSE:LEFT` 等作键）、`mouse`、`delta`、`drag`、`wheel`、`gamepads["1"]`、`frame`、`duration`、`cancelled` 和 `ended`。布尔表只写入值为真的键。

C++ 引入 `<ifscape/input_track.hpp>`，在开始时用 `InputTrack(c.readJson("assets/inputs/demo.json"))` 构造并保存对象。每次 `track.step()` 成功后从 `track.input()` 读取同一个 `Input` 接口，也可以调用 `track.seek(frame)` 只移动输入游标。硬件始终从 `c.input` 读取。

### 剪辑时保留按住状态

`track.slice(39, 41)` 返回独立 JSON，取上例第 40、41 步。此时 W 早已按住，片段开头应保持前进，但不能凭空触发一次起跑。因此剪辑结果将起点状态放入 `initial`，按顺序保留 E 的按下与松开。

```json
{
  "initial": [{"op":"key","key":"W","down":true}],
  "steps": [
    {"op":"key","key":"E","down":true},
    {"op":"advance","frames":1},
    {"op":"key","key":"E","down":false},
    {"op":"advance","frames":1}
  ]
}
```

`initial` 可以省略，只接受 `key`、`mouse`、`pad` 和 `clear`。第 0 步读取到按住状态及指针位置，按下、松开、位移、滚轮和清除标记均为空。剪在拖拽中途时，首步拖拽量只计算起点之后的移动。若扳机从高位回落到按下和松开阈值之间，可能连续出现两条同一玩家的 `pad` 指令，先建立按住状态再恢复真实轴值。不要合并这两条指令。

支持数组或带 `steps` 数组的录制文件。仅接受 `key`、`pad`、`mouse`、`clear`、`tap`、`advance` 和 `step`。两种推进操作等价，末尾没有推进的按键不会多算一步。带断言、改状态或切场命令的开发脚本需要先提取操作。每条轨道最多 1000 万步时长和 12 万条指令，Lua 每场景所有轨道共用 8192 条指令额度，计入 `initial`。剪辑会展开 `tap`，需按结果重新计数。重复移动到很早的步数需要从头应用事件，运行时顺序播放只处理当步的变化。完整双控制器示例见 `tests/regression/input_tracks.py`。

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

Windows 使用 [GLFW 的标准映射](https://www.glfw.org/docs/3.4/input_guide.html#gamepad)，支持 XInput 和有映射的设备。Web 玩家只接受 [W3C 标准布局](https://www.w3.org/TR/gamepad/#remapping)。若境将摇杆中心半径 0.2、扳机前段 0.08 视为静止，线性展开剩余行程，每轴取到 1/1024。失焦时输入取消，回到游戏后，仍按住或拨动的控件分别等松开或回中才恢复。蓄力等动作应在取消时主动清空，避免切回窗口就发射。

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
