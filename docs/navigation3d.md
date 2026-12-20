# 3D 地面导航、追逐和避让

让守卫追上玩家，需要知道脚下是哪一层、哪扇门可以通过，以及同伴下一步会往哪里走。若境用 Recast 生成分层地面，用 Detour 搜寻多边形走廊、收窄转角并采样局部速度。`NavAgent3D` 给出移动意图，实际位移交给[角色控制器](character3d.md)。Windows 与 Web 使用相同的 C++ 实现。

## 从一个房间开始

给地面、墙和台阶设置静态 `body3d`。模型和角色根实体的原点放在脚底。给可开关的门设置 `type="kinematic"`，让游戏同时控制门的碰撞和导航通行状态。假设工程位于 `.\MyGame`，在引擎目录执行以下命令。

```powershell
python ifscape.py inspect .\MyGame --scene scenes/hall.json --nav-out hall.nav.json
```

命令生成 `MyGame/assets/hall.nav.json`，并显示层块数、面片数、网格占用和校验值。`--nav-out` 只接受工程 `assets` 下的新 `.nav.json` 文件。重新设计静态关卡或修改角色规格后，烘到新文件，比较路线后再切换引用。新资产要经过下一次正常构建才会进入玩家包。

下面的 Lua 示例假定 `hero`、`keeper` 是脚底原点的展示实体，`gate` 是中心位于 `{0,4.5,0}`、尺寸为 `{.5,2.6,2.5}` 的升降门。按 E 落门，守卫有侧道就绕行，完全受阻时走到最后可达位置。再次按 E 升门，守卫重新规划。

```lua
local function start(c)
    c.navLoad3D("hall", "assets/hall.nav.json")
    c.state.guard = {feet=c.entity("keeper").position}
    c.state.closed = false
end

local function update(c)
    if not c.pressed("E") then return end
    local s = c.state
    s.closed = not s.closed
    local gate = {center={0,1.3,0}, size={.5,2.6,2.5}, yaw=0}
    c.set("gate", {position=s.closed and gate.center or {0,4.5,0}})
    c.navBlock3D("hall", "gate", s.closed and gate or nil)
end

local function afterPhysics(c)
    if c.frozen then return end
    local s = c.state
    -- 玩家跳起时保留上一次可达的地面目标。
    local feet = c.entity("hero").position
    s.goal = c.navNearest3D("hall", feet) or s.goal or s.guard.feet
    local nextStep = c.navSteer3D("hall", "keeper", s.guard, s.goal, {
        speed=4.5, stopDistance=.9, repathDistance=.4
    })
    s.navigation = nextStep.status
    s.guard = c.character3D(s.guard, {move=nextStep.move}, {speed=4.5})
    c.set("keeper", {position=s.guard.feet})
end

return {start=start, update=update, afterPhysics=afterPhysics}
```

原型期可把加载语句换成 `c.navBake3D("hall")`。烘焙直接访问场景实体，`start` 中即可调用。大地图建议提前烘焙，避免玩家进入房间时重复栅格化。若场景在 `update` 里生成，可在命令行加 `--frames 1`，也可把烘焙操作插在回放的指定步骤。

## 选对地面

- 按脚底位置寻路，Y 轴向上，移动量为世界 X、Z。桥面和桥下可占据相同的 X、Z。不要把目标的 Y 统一设为零。
- 只烘焙 `static`、非传感器且 `category & mask` 非零的碰撞体。盒、球和胶囊使用碰撞尺寸、偏移及旋转，曲面会近似为三角面。[静态网格](mesh3d.md)复用物理系统的实际三角面，包括节点变换、实体缩放和镜像。隐藏实体仍参与烘焙。
- `radius=.35`、`height=1.8`、`stepHeight=.32`、`slope=48` 度、`mask=65535` 应与角色的通行能力一致。不同体型或通行权限可以使用不同地图。
- 水平分辨率 `cell=.125`，垂直分辨率 `cellHeight=.04`。每个块为 32×32 个格子，默认覆盖 4×4 米。角色半径和净高向上取整，跨阶高度向下取整。窄门、台阶边缘和低矮屋檐需要留出量化余量。减小格子能保留更多细节，同样的面积需要更多内存。
- `c.navNearest3D(name, feet, horizontal, vertical)` 查最近的可行走点。默认水平半径 .7，垂直容差 .65。找不到时返回 `nil`。这项查询只做投影。两点之间是否连通要查路线。
- 可追加世界坐标三角网格。顶面采用叉积法线指向 +Y 的绕序。C++ 和回放 JSON 从 0 编号，Lua 表从 1 编号。外部三角形只提供导航表面，`character3D` 仍需要实际碰撞几何。

```lua
local terrain = {
    vertices={{-6,-2,-3},{-6,-2,3},{6,2,3},{6,2,-3}},
    indices={1,2,3, 3,4,1}
}
c.navBake3D("hill", {mask=0}, {}, terrain)
local route = c.navPath3D("hill", {-5,-1.67,0}, {5,1.67,0})
```

## 追逐、动态障碍和同伴

`c.navPath3D(name, from, to)` 返回 `status`、`points`、`length`、`cost` 和 `revision`。每个转角含 `position`。`length` 是转角折线长度，坡面起伏与角色制动会改变实际行程。`cost` 还计入自定义渡越代价。

`c.navSteer3D(name, agentId, actor, goal, options, neighbors)` 每个模拟步调用一次。它保留走廊，地面修订、目标移动到阈值或角色偏离时重算。返回 `move`、`target`、`status`、`link` 和 `replanned`。`move` 在单位圆内，可直接传给角色。速度 `speed=6` 要和角色一致。`stopDistance=.15` 控制最终停靠距离，`repathDistance=.5` 控制立即重算的距离，小幅目标移动会合并更新。角色传送、离场或完成特殊动作后用 `c.navReset3D(name, agentId)` 释放缓存。

角色在转角附近被挤开时，导航会检查当前位置到下一段的直线是否留在可行走地面内，并核对终点所在楼层。看得见下一段时可以越过普通转角。停在拐角背面且路线已被遮断时会重新寻路。最终停靠点和渡台入口仍需亲自抵达。

| 状态 | 玩法可采取的动作 |
| --- | --- |
| `ready` | 沿地面继续移动 |
| `partial` | 有些路段可走。只走到可达边缘，等待开门、搜索或换目标 |
| `offMesh` | 起点或终点未投影到地面。检查高度、半径和掩码 |
| `limit` | 走廊或查询预算耗尽。拆成较近的目标，检查过碎的几何 |
| `arrived` | 已到停靠距离内。可转身、交互或攻击 |
| `link` | 在渡越入口等待。由玩法接管移动，`target` 是出口 |

`navBlock3D` 的盒子使用世界中心、完整尺寸和绕 Y 的角度。相同 ID 更新现有盒子，传 `nil` 移除。障碍会按角色半径和站立净高扩展。只重建占用格发生改变的块。门动画和碰撞由游戏控制，可在门净高足够时解除阻断。

频繁移动的同伴用局部避让。最后一个参数传入附近角色的 `{feet,velocity,radius,height}` 数组，省略半径和高度时 Lua 使用地图配置。给所有人读取同一时刻的姿势，再统一推进物理步。`horizon=1.25` 秒为速度预测时间。计算优先看同高度范围内最近的 24 人和附近的不可过边缘。采样避让不会施加物理推力。单人窄桥会车、排队和平台容量仍应由玩法仲裁。

### 一组角色共享位置快照

角色共用一张导航图时，Lua 可以每帧调用一次 `c.navSteer3D(name, requests)`。引擎读完整组后才推进寻路，每人各自保留走廊。所有成员使用地图上配置的半径和高度。数组从 1 开始、索引连续，结果与输入一一对应。并列时按输入顺序决定，建议保持角色顺序稳定。

整组接口联合预测交会，结合附近的墙面、每对角色的相对速度和标准地面控制器每帧可改变的速度，修正各自的 `move`。它会从导航边缘估计单列窄口，让队首先行并给反向来人留出出口。`target` 仍显示原路线的下一处转角。请传入实际 `velocity`，用同一帧的结果统一移动，不要把 `move` 再归一化。单独调用的邻居采样和联合求解可能给出不同的避让方向。

这项局部预测无法保证物理间距或必然抵达。弯曲或斜向窄口、相邻的多个入口、低加速度控制器和过密终点需要实测。已抵达者不会被主动推开。终点排成多行时给后来者预留至少两个角色直径加停靠余量的通道。严格单向、先来先行或限载需求仍由玩法仲裁。

```lua
local requests = {}
for i, u in ipairs(team) do
    requests[i] = {
        id=u.id, feet=u.body.feet, velocity=u.body.velocity, goal=u.goal,
        speed=u.speed, stopDistance=.2
    }
end
local steps = c.navSteer3D("hall", requests)
for i, u in ipairs(team) do
    u.body = c.character3D(u.body, {move=steps[i].move}, {speed=u.speed})
    c.set(u.id, {position=u.body.feet})
end
```

请求必填 `id`、`feet` 和 `goal`。可选 `velocity` 及单人接口的四个导航参数。ID 在组内必须唯一，单人与整组共用每张地图 256 个代理的上限。同一步每个 ID 只推进一次。离开组的角色不会继续参与避让，需要释放走廊时调用 `c.navReset3D`。接口只计算移动意图，批量执行时仍由玩法处理 `status`、渡台和控制器。

附近还有其他阵营或需要自定义避让范围时，可按游戏的空间索引筛选候选，再给单人接口传邻居。重复传递整张角色状态会消耗脚本数据预算，优先传 `{feet,velocity}`。

```lua
local a = c.navSteer3D("hall", "red", red, redGoal, {speed=4}, {blue})
local b = c.navSteer3D("hall", "blue", blue, blueGoal, {speed=4}, {red})
red = c.character3D(red, {move=a.move}, {speed=4})
blue = c.character3D(blue, {move=b.move}, {speed=4})
```

## 渡船、升降台和单向通道

用两个位于**静态地面**的候车点声明连接。`bidirectional`、`enabled` 默认开启。`cost=0` 使用两端直线距离，正数表示包括等待时间在内的等效米数。落点被障碍覆盖时连接暂时不可用。`c.navLink3D("hall","ferry",false)` 可以在平台停运时禁用连接。

```lua
local ferry = {id="ferry", from={11.75,2,0}, to={19.25,4.5,0},
               bidirectional=false, cost=11}
c.navBake3D("hall", {mask=1}, {ferry})
```

调试渡船停运时，可先保存原来的导航数据，再停用连接、释放乘客的旧路线并检查首批多边形。这里的 `hall` 需已成功烘焙并包含 `ferry`。

```lua
local backup = c.navSave3D("hall")
c.navLink3D("hall", "ferry", false)
c.navReset3D("hall", "red")
local page = c.navInspect3D("hall", 0, 16)
```

路径在入口标注 `link="ferry",exit=false`，出口为 `exit=true`。当转向返回 `link` 状态时，让角色走上停稳的运动学平台，继续逐步调用 `character3D` 保持脚底支撑，到站后走上静态地面，调用 `navReset3D` 再继续追逐。登船、启动、行驶和下船期间由游戏状态机给移动量。这样可按真实的时刻表、动画事件和玩家操作决定何时渡越。

## 用回放检查关卡

以下坐标取自文末回归场景，换成自己关卡的候车点和门位置后，可存为工程下的 `tests/doors.json`。`navBake3D` 在指定步用当时的静态世界建立一张独立地图，一次回放允许一个烘焙步骤。`blockers` 只影响本次检查的面片和路线。导出文件始终保存静态地面与初始连接，运行时的开门状态由游戏保存。

```json
{"steps":[
  {"op":"navBake3D",
   "settings":{"radius":0.35,"height":1.8,"mask":1},
   "links":[{"id":"ferry","from":[11.75,2,0],"to":[19.25,4.5,0],"bidirectional":false}],
   "blockers":[{"id":"gate","center":[-2.5,1.3,0],"size":[0.5,2.6,2.5]}],
   "routes":[{"from":[-11,0,0],"to":[22,4.5,0]}],
   "inspect":{"first":0,"limit":256}}
]}
```

```powershell
python ifscape.py inspect .\MyGame --script doors.json --report .\reports\doors.json --nav-out locks.nav.json
```

省略 `--nav-out` 可以反复比较，只写报告。查看报告里的 `navigation.scene`、`frame`、`routes`、`inspection` 和 `map`。`inspection.polygons[]` 含所在块 `tile` 和边界顶点 `vertices`，`polygonCount` 是全部面片数，`meshBytes` 是 Detour 瓦片总字节数。默认只取统计，`inspect:true` 取前 1024 个面，按 `first` 从 0 分页，每页最多 2048 个。还可以传 `geometry` 追加零基三角形。Lua 用 `c.navInspect3D(name,first,limit)` 检查运行中地图，默认取前 1024 个面，大场景按较小的页分批取数。

## C++ 接入和数据边界

```cpp
#include <ifscape/navigation3d.hpp>

// 把地图和角色保存为游戏成员。以下函数分别在开始和物理步后调用。
ifscape::Navigation3D hall;
ifscape::NavAgent3D guard;
ifscape::Character3D actor;

void begin(ifscape::Context& c) {
    hall.load(c.readJson("assets/hall.nav.json"));
    guard.reset();
    actor = {};
    actor.feet = c.world.get("keeper").position;
}
void chase(ifscape::Context& c, ifscape::Vec3 target,
           std::span<const ifscape::NavNeighbor3D> crowd) {
    auto step = guard.steer(hall, actor, target, {.speed=4.5f, .stopDistance=.9f}, crowd);
    actor.step(c.collision3D(), {.move=step.move}, {.speed=4.5f});
    c.world.get("keeper").position = actor.feet;
}
```

C++ 用 `bake(world, settings, links, {vertices, indices})` 生成，`nearest`、`path`、`block`、`unblock`、`enable` 与 Lua 同义。用 `guard.route()` 观察缓存路径。查询复用地图的临时存储，同一张地图在一个线程上依次调用。

整组调用使用 `NavAgent3D::steerGroup(map, requests)`。`requests` 为 `std::span<const NavRequest3D>`，最多 256 人。每项依次填入持久的 `NavAgent3D*`、`feet`、`velocity`、`goal`、`options`，指针非空且不重复。返回值按请求顺序排列。

`save()` 与 `c.navSave3D(name)` 导出 `ifscape.nav3d` 版本 1 的 JSON。它记录原点、配置、连接、分层高度和相邻格可达性。`layers` 按 Z、X、层号排列。`runs` 每六个小写十六进制字符表示一段，依次为重复长度减一、相对高度、连接位。高度 `ff` 表示空格。校验值由规范化数据生成，文件不包含指针和本机内存布局。

- 支持最多 262144 个输入三角形、2048 个层块、每列 32 层、32 个命名连接、512 个阻断盒。单图 Detour 网格预算 24 MiB。走廊最多 2048 个面，查询节点 4096 个。远距离、稀疏大世界建议按区域拆分。
- Lua 每个沙箱最多 4 张地图，每图 256 个缓存代理。大地图直接用 `navLoad3D(name, "assets/…")`，避免把整张地图反复放进 `c.state`。
- `loadBytes` 与 Lua 文件加载限制为 16 MiB JSON，并限制解析深度、键、事件数量和字符串长度。C++ `load(Json)` 接受已解析的对象。两者均验证尺寸、索引、连接、游程和校验值。烘焙或加载失败会保留原图。

源码回归测试 `python -m tests.regression.navigation3d --work 新临时目录 --reports 报告目录` 会生成双人追逐、关门绕行、四级台阶、斜坡与移动渡台，比较 Windows 现场烘焙、Windows 离线加载和 Web 离线加载的 520 步轨迹。在 `offline` 目录看烘焙请求与报告，在 `windows` 和 `web` 目录看关键帧和逐步记录。
