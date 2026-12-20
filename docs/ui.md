# 画布与菜单

游戏的 `width`、`height` 确定逻辑画布。原点在左上，向右、向下为正。窗口调整大小后鼠标仍使用逻辑坐标。所有 UI 命令在 `draw` 中按提交顺序绘制，透明度用直通 alpha。颜色可写成 `#RRGGBB` 或 `#RRGGBBAA`。

需要按先后顺序处理多次点击，或用按下位置选择 3D 物体，见[点击与 3D 拾取](pointer.md)。

## 可操作的菜单

下面是一个完整的 Lua 入口，适合放入 `basic3d` 的 `assets/scripts/main.lua`。将「设置」启用后，按键、摇杆和鼠标都能选择它。主动关掉的菜单不再接收输入。

```lua
local items = {
  {id="play", x=78, y=180, w=280, h=56},
  {id="options", x=78, y=246, w=280, h=56, enabled=false},
  {id="volume", x=78, y=312, w=280, h=56}
}

local function show(c)
  for _,item in ipairs(items) do
    if item.enabled~=false then
      c.region("ui."..item.id,item.x,item.y,item.w,item.h,10)
    end
  end
end

return {
  start=function(c)
    c.state.menu={focus="play"}
    c.state.volume=8
    show(c)
  end,
  update=function(c)
    local s=c.state
    if s.playing then
      if not c.pressed("ESCAPE") then return end
      s.playing=false
    else
      local m=c.menu(s.menu,items)
      s.menu=m
      if m.focus=="play" and m.accepted then
        s.playing=true
        c.post("launch")
        return
      end
      if m.focus=="volume" then
        s.volume=math.max(0,math.min(10,s.volume+m.adjust))
        c.volume(s.volume*0.1)
      end
    end
    show(c)
  end,
  draw=function(c)
    local s=c.state
    if s.playing then return end
    local labels={play="开始",options="设置",volume="音量  "..s.volume}
    for _,r in ipairs(items) do
      if s.menu.focus==r.id then
        c.gradient(r.x,r.y,r.w,r.h,"#17314edd","#2c8db4cc",true,8)
        c.line(r.x,r.y+4,r.x,r.y+r.h-4,3,"#ffda89")
      end
      c.text(labels[r.id],r.x+28,r.y+13,24,"#fff7db","left",
             r.enabled==false and 0.35 or 1,2)
    end
    c.arc(108,110,23,-90,36*s.volume,4,"#ffda89")
  end
}
```

每个模拟步只对当前菜单调用一次 `c.menu(上次返回值或 nil, 条目数组)`。每行有唯一且稳定的 `id`，行顺序决定上下导航顺序。返回值可直接留在 `c.state`，让回放、AI 和 F8 看到选中状态。C++ 使用 `<ifscape/menu.hpp>`，持有一个 `MenuCursor`，从 `cursor.focus` 获取当前项，从 `cursor.poll(c.input, items)` 返回的 `MenuEvent` 获取动作。

| 字段 | 本步含义 |
| --- | --- |
| `focus` | 当前可用行的 ID。原选项消失或禁用时回到第一项。没有可用项时为空串。 |
| `changed` | 焦点发生变化。指针只有移动时才会主动更新焦点。 |
| `accepted` | 按下 Enter、空格、手柄 A 或鼠标左键命中可用项。 |
| `clicked` | 本次确认来自左键。即使指针同一步移走，仍用按下位置判断。 |
| `adjust` | 左右或 A、D、手柄方向键、左摇杆产生 −1、0、+1。 |
| `back` | 按下 Esc 或手柄 B。此步没有确认。 |
| `direction`、`delay` | 长按连选内部状态，保留到下一步。 |

上下、W/S、滚轮和手柄上下循环选择。长按等待 22 步后重复，之后每 6 步一次。失焦取消本步输入。指针重叠处以最后一项为先。点击进入游戏后若仍按着鼠标，可以等待释放再开始拖拽控制。需要其他绑定时也能直接使用 `c.actions`，参见[手柄与回放](gamepads.md)。

## 绘制细节

| Lua | C++ 的 `c.ui` | 约定 |
| --- | --- | --- |
| `c.gradient(x,y,w,h,a,b,horizontal,radius)` | `gradient(rect,a,b,horizontal,radius)` | 默认自上而下，水平为从左到右，半径默认零。 |
| `c.line(x1,y1,x2,y2,width,color,alpha)` | `line(from,to,width,color)` | 圆头线段。起终点相同得到实心圆点。 |
| `c.arc(x,y,r,start,sweep,width,color,alpha)` | `arc(center,r,start,sweep,width,color)` | 零度向右，正角顺时针，负角逆时针。扫角限制在一圈。 |
| `c.text(text,x,y,size,color,align,alpha,tracking)` | `text(text,p,size,color,align,tracking)` | 纵坐标为行顶，字距用逻辑像素，换行后逐行对齐。 |

`c.region` 只在开始、更新和物理后回调里注册，持续一个模拟步。ID 避开已有场景对象名。请确保切换面板的那一帧提交的是新画面的区域。

## 玩家全屏和截图

在 `game.json` 根对象加入 `"player": {"fullscreen": true, "screenshots": true}` 以启用。重新启动播放器后生效。两项默认关闭，关闭时 Windows 游戏仍可自行绑定 F11 和 F10。

- **F11** 在 Windows 切换当前显示器的无边框全屏，返回时恢复窗口位置与大小。不会改变显示器模式。Web 平台由浏览器处理全屏快捷键。
- **F10** 按画面当前尺寸保存 PNG，包含可见的游戏界面和黑边。若游戏提供隐藏界面的按键，请先隐藏。Windows 使用本机数据目录下的 `photos/<游戏 id>/`，默认在 `userdata` 中。保存由后台线程编码，文件名含毫秒和序号，不覆盖旧图。Web 调用浏览器下载，结果由下载偏好和浏览器权限决定。
- 截图由主机收到的玩家按键触发。输入回放中的模拟按键不会写玩家照片。自动验证与研究画面用 `screenshot` 或 `study`，它们支持明确指定输出路径和取样时刻。
