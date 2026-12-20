# 点击与 3D 拾取

按下左键再移到另一个物体上，两个动作可能发生在同一模拟步。`c.mouse` 是最新光标位置。`c.mousePresses()` 给出本步每次按下的 `button, x, y`，按发生顺序排列。`c.mousePresses("LEFT")` 只保留左键。按住不会重复，抬起不会清掉已经收到的按下，下一步和失焦会清空记录。请在 `update` 中读取。

## 用鼠标自由环视

相对鼠标模式还会在游戏窗口中停用[输入法组字](https://learn.microsoft.com/en-us/windows/win32/api/imm/nf-imm-immassociatecontext)。字母键可直接控制角色，系统输入法和其他窗口的键盘布局保持原样。

在 `game.json` 的 `player` 对象中设置 `"relativeMouse": true`，Windows 游戏获得焦点后会隐藏并锁定指针，可以连续转身。按 **Esc** 释放，单击游戏区左键重新锁定。失焦会解除锁定。解锁时会结束正在进行的鼠标拖拽，避免把系统光标恢复原位算入拖动距离。隐藏试玩、暂停的工作台和 F8 反馈面板都保留系统光标。开关默认关闭。

`c.mouseDelta()` 返回本模拟步的累计位移 `{dx, dy}`，向右、向下为正。锁定时，`c.held("POINTER_LOCK")` 为真，位移使用设备计数，不受窗口缩放影响。此时 `c.mouse` 累加虚拟坐标，可超出画布范围。重新锁定的第一步可能包括此前的光标移动，应跳过。未锁定时，位移采用画布逻辑像素。以下写法保留左键拖拽作为后备，适合第三人称相机。

```lua
local function update(c)
    local d = c.drag("LEFT")
    if c.held("POINTER_LOCK") then
        if c.pressed("POINTER_LOCK") then return end
        d = c.mouseDelta()
    end
    c.state.yaw = ((c.state.yaw or 0) - d[1] * .10) % 360
end
return {update = update}
```

C++ 可读取 `c.input.delta` 和 `c.input.held("POINTER_LOCK")`。录制用普通 `key` 和 `mouse` 事件保存锁定状态与轨迹。回放中的按键只会改变游戏读到的输入，不会锁定桌面光标。

## 对准一个球

`c.pointerRay3D(x, y)` 接受游戏逻辑像素，原点在左上角。窗口缩放和 DPI 已由玩家处理。黑边和画布外返回 `nil`。透视与正交相机都从近裁剪面开始，沿 `direction` 前进 `distance` 米抵达远裁剪面。需要穿过画布外的无限射线时仍可用 `c.cameraRay`。

`c.hitSphere3D(ray, center, radius)` 返回射线进入世界坐标球体的距离，起点在球内时为零，落空时为 `nil`。示例统计《三盏灯》左灯还在初始位置时的命中次数。`@sphere` 默认直径 1 米，统一缩放到 1.25 后半径是 0.625 米。

```lua
local function update(c)
    for _, press in ipairs(c.mousePresses("LEFT")) do
        local ray = c.pointerRay3D(press.x, press.y)
        if ray and c.hitSphere3D(ray, {-3, 1.7, 0}, 0.625) then
            c.state.hits = (c.state.hits or 0) + 1
        end
    end
end
```

C++ 的 `Input::mousePresses()` 直接引用输入记录。请在本步内使用。以下函数放到 `src/game.cpp`，由 `update` 调用。

```cpp
#include <ifscape/motion3d.hpp>

int hits(const ifscape::Context& ctx) {
    int count = 0;
    for (const auto& press : ctx.input.mousePresses()) {
        if (press.button != "LEFT") continue;
        auto ray = ifscape::pointerRay3D(ctx, press.position);
        if (ray && ray->hitSphere({-3, 1.7f, 0}, .625f)) ++count;
    }
    return count;
}
```

多个球重叠时选择距离最小者，见 `templates/3d/src/game.cpp`。球体查询只检查给出的球。要处理遮挡和复杂碰撞体，可以在 `afterPhysics` 中使用 `c.raycast(ray.origin, ray.direction, ray.distance)` 检查物理场景。纯渲染网格不会自动阻挡这条射线。二维按钮可直接用 `c.clicked(x, y, width, height)` 判断本步是否按中过矩形。

## 复现点击错位

在默认 1280 × 720 的 C++ 模板《三盏灯》中，把下面内容保存为 `tests/click.json`。按下左灯，把光标移至中灯再抬起。`lit` 是灯的位掩码，`hover` 是光标所在灯号，0 表示空白处。

```json
{
  "steps": [
    {"op": "mouse", "x": 347, "y": 341, "button": "LEFT", "down": true},
    {"op": "mouse", "x": 640, "y": 341, "button": "LEFT", "down": false},
    {"op": "advance", "frames": 1},
    {"op": "assert", "path": "/state/lit", "eq": 1},
    {"op": "assert", "path": "/state/hover", "eq": 2}
  ]
}
```

用 `$p` 表示项目目录。修改 C++ 后运行第一条命令。只改回放时加 `--no-build`。工作包中将 `python ifscape.py` 换成 `.\Ifscape.Cli.exe`。

```powershell
python ifscape.py inspect $p --dev --script click.json --select /state --trace /state/lit --json
python ifscape.py screenshot $p --dev --no-build --script click.json --out click.png
```

检查失败时，`assertions` 会给出首个失败帧、字段和实际值。要查看按下和移动的原始顺序，可在暂停的开发玩家中送入 `mouse` 操作，在 `step` 之前检查 `/input/presses`。会话接口见[原生调试会话](studio-3d.md)。
