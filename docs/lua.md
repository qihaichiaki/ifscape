# 第一个 Lua 操作

在新建的 2D 基础场景（`basic2d`）副本里，打开 `game.json` 的 `script` 指向的 `assets/scripts/main.lua`。用下面的完整脚本替换副本里的示范代码后按 F5。拖动鼠标左键，菱形会跟随指针。松开时记录位置，松开 R 会回到上次记录的位置。独立回放使用隔离存档。

```lua
local function place(c, p)
    c.set("tile", {position={p[1], p[2], 0}})
end

local function restore(c)
    local p = c.load("marker", {640, 360})
    if type(p) ~= "table" or type(p[1]) ~= "number" or type(p[2]) ~= "number" then
        c.warn("Invalid marker. Resetting to center.")
        p = {640, 360}
    end
    place(c, p)
end

return {
    start = restore,
    update = function(c)
        if c.mousePressed("LEFT") then c.state.dragging = true end
        if c.state.dragging then
            local p = c.screenToWorld(c.mouse.x, c.mouse.y)
            place(c, p)
            if c.mouseReleased("LEFT") then
                c.save("marker", p)
                c.state.dragging = false
            elseif not c.mouseHeld("LEFT") then
                c.state.dragging = false
            end
        end
        if c.released("R") then restore(c) end
    end,
    draw = function(c)
        local p = c.entity("tile").position
        local cursor = c.worldToScreen(p[1], p[2])
        c.text("R", cursor[1], cursor[2]-10, 20, "#163858", "center")
    end
}
```

入口脚本返回一个表，必须提供 `update`。可选的回调是 `start`、`afterPhysics`、`draw` 和 `stop`。第一个参数是本步上下文，第二个参数是时间步长。将跨步状态写到 `c.state`，它的根必须是 JSON 对象。`draw` 里只读游戏状态并发出绘制命令。鼠标和界面使用逻辑画布坐标。角色位置使用世界坐标，示例在两个空间之间转换。

`c.load` 没有记录时返回第二个参数，省略则得到 `nil`。存档来自本次运行之外，读取后应检查结构。下面展示如何让空集合序列化为 JSON 数组。普通空表 `{}` 表示对象。

```lua
c.state.checkpoints = c.array()
```

## 检查二维移动

`c.move2D` 接受矩形、横纵两个位移量和带 ID 的平台数组。把下段放在 `update` 中，检查返回的 `x`、`y` 和 `floorId`。此查询不会自动更新实体。

```lua
local body = {x=10, y=10, w=18, h=12}
local floor = {id="platform", x=0, y=48, w=100, h=8}
local moved = c.move2D(body, 8, 60, {floor})
c.state.onPlatform = moved.floorId == floor.id
```

## 检查三维指针

在 3D 场景的 `afterPhysics` 中，`c.cameraRay` 根据鼠标生成世界射线，`c.raycast` 查询 50 米内的实体碰撞。纯渲染网格没有碰撞体。`c.waterAt` 给出水面高度、速度、法向量和水池编号，没有海面时返回空值。用 [`c.windAt`、`c.brush3D`、`c.plantPoint3D` 和 `c.ripple3D`](native-gpu.md#风与植被接触) 查询阵风与花朵的位置，让植物和水面回应运动。

承载角色的浮动平台可在 `update` 中用 [`c.buoyancy3D`](buoyancy3d.md) 计算受力后的姿态，在 `afterPhysics` 中读取随动量、采集下一步使用的载荷。

按下位置可能与最新光标位置不同。需要处理快速拖动或一次模拟步中的多次按下时，见[点击与 3D 拾取](pointer.md)。

```lua
local ray = c.cameraRay(c.mouse.x, c.mouse.y)
local hit = c.raycast(ray.origin, ray.direction, 50)
local water = c.waterAt(2, -3)
c.state.hover = hit and hit.id or ""
c.state.waterHeight = water and water.height or 0
```

探针形状由两端球心和半径给出。下面在 `afterPhysics` 里沿一段轨迹查询所有命中，包括传感器。`c.traceAll3D` 返回数组，未命中时数组为空。

```lua
local from = {a={0,1,0}, b={1,1,0}, radius=.08}
local to = {a={0,1,-2}, b={1,1,-2}, radius=.08}
local hits = c.traceAll3D(from, to, {mode="all"})
c.state.hitCount = #hits
```
