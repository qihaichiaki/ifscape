# 固定步二维角色与动画 · v0.4.0 候选

[平台动作模板](../templates/platformer/README.md) · [C++ 定义和默认值](../engine/include/ifscape/platform2d.hpp) · [源码边界用例](../tests/core_tests.cpp)

## 用工作包从零开始

在新建工程中选择「平台动作 · Lua」，或用同包 CLI 执行以下命令。换一个未占用的工程 ID。通过 `list` 查看新目录，项目里的 `README.md` 给出修改宽限的两组对照命令。

```powershell
.\Ifscape.Cli.exe new starlight --template platformer --title "星港"
.\Ifscape.Cli.exe test starlight -p windows --json
.\Ifscape.Cli.exe inspect starlight --script finish.json --trace /events --select /state/phase --json
```

源码用户用 `python -B ifscape.py` 代替 `.\Ifscape.Cli.exe`。模板展示真实角色与灯台，默认第 55 步仍可跳，第 56 步只能排队。下节的[独立小工程](../tests/platform2d/assets/scripts/main.lua)用于源码回归，场地、参数和时间点另设。

## 复现一次没跳起来

从引擎根运行。示例不需要外置游戏，命令可以分别加 `-p web`。

```powershell
$probe = (Resolve-Path tests/platform2d).Path
python -B ifscape.py inspect $probe --script last.json --select /state/hero --select /state/pressedAt --json
python -B ifscape.py inspect $probe --script late.json --select /state/hero --select /state/pressedAt --json
python -B ifscape.py test $probe --json
```

按右移动时，第 4 步结束已失去支撑。示例设 `coyote=3`，第 5、6、7 步仍可跳。第 8 步按下时，`jumped=false`、`reason="queued"`，等待落地。让第 8 步也能起跳，可以直接更改启动参数并重放。下例只提交操作，保持原用例及断言不变。

```powershell
'{"steps":[{"op":"key","key":"RIGHT","down":true},{"op":"advance","frames":7},{"op":"key","key":"SPACE","down":true},{"op":"advance","frames":1}]}' |
  python -B ifscape.py inspect $probe --set /config/coyote=4 --script - --select /state/hero/reason --json
```

这组比较只测输入进入模拟后的固定步。设备、浏览器与显示器延迟另测。运行时每秒 60 步，距离单位为逻辑像素，速度为像素/秒，加速度为像素/秒²。左上角为原点，向右、向下为正。

## 一个角色每步做什么

```lua
local bindings = {left={"A","LEFT"}, right={"D","RIGHT"}, jump={"SPACE","MOUSE:LEFT"},
                  dash={"X"}, up={"W","UP"}, down={"S","DOWN"}}
local ground = {{id="dock", x=0, y=140, w=500, h=20}}
local run = {first=0,frames=6,steps=4,loop=true,events={{step=4,name="foot"}}}
return {
    start=function(c)
        c.state={p={x=20,y=120,w=12,h=20}}
    end,
    update=function(c)
        local s=c.state
        local a=c.actions(bindings)
        s.p=c.platformer(s.p,a,ground,{speed=175,jump=410,dashSpeed=540})
        local p=s.p
        local moving=p.grounded and p.vx~=0
        s.anim=c.clip(s.anim,moving and "run" or "idle",moving and run or {first=6})
        for _,cue in ipairs(s.anim.events) do c.post(cue,{id="runner",step=c.frame}) end
        s.view=c.follow2D(s.view,p.x+6,p.y+10,{x=0,y=0,w=500,h=180},{deadX=16})
    end
}
```

### 键鼠动作与取消

- `ctx.actions(bindings[,cancel])` 将动作名映射到非空字符串数组，键名沿用回放格式，鼠标用 `MOUSE:LEFT` 等。返回每项的 `held/pressed/released` 布尔值。一个动作的首个绑定按下和最后一个绑定松开才产生边缘。一步内按下再松开会同时报两种边缘。重复查询不消费输入。
- `a.cancelled` 是保留名。失焦等产生的 `clear` 或显式传 `true` 时，本步三个标志都为假，控制器清除预输入、宽限、冲刺与蹬墙锁定。显式取消不改物理键，下一步按住仍可移动，不会产生新的按下边缘。重试请新建角色状态。如需全松才开始，在游戏侧等所有动作松开。暂停玩法时自行决定是否推进控制器。用同一份动作快照只结算一次。
- C++ 用 `input.action({"SPACE","MOUSE:LEFT"})` 取得 `Action`，`input.cancelled()` 查询当前步的取消状态。原有原始键鼠接口保留。

### 接触与角色

`ctx.move2D(box,dx,dy,solids)` 扫掠轴对齐矩形，碰到障碍后沿切线滑动。角色和平台都使用 `{x=...,y=...,w=...,h=...}`，尺寸为正。每个平台还要有非空唯一字符串 `id`。平台 `x,y` 是本步结束的位置，`dx,dy` 为这一步的位移，默认零。可设 `oneWay=true` 只阻挡从上向下的相对运动。低层接口的位移由调用方提供，含需跟随的平台位移。

结果含新矩形、最终接触 `grounded/left/right/ceiling`、`floorId/leftId/rightId/ceilingId`（无则空串）和沿途受阻 `blockedX/blockedY`。单点擦角不算支撑。相同表面按 ID 取稳定结果。`stuck` 表示最终有实体重叠或多重挤压超过求解上限。出生点应留空，遇挤压由项目决定退回或重试。适用于小型场景的平移矩形，逐个检测。未处理旋转、斜坡、动态刚体互推，不改已有 Box2D 行为。

两个移动接口都可读本步各方向首次阻挡的 `hitFloorId/hitCeilingId/hitLeftId/hitRightId`。没有阻挡时对应字段省略，C++ 读 `hits.floorId` 等空字符串。滑过矮墙后可能仍有 `hitRightId`，最终的 `rightId` 已为空。缓存跳跃在落地步立即触发时可查 `hitFloorId`。上升台顶住脚不会触发顶头擦角修正。

相对平台从下方穿出并且刚好平齐时，`passing` 记录这些单向台的 ID，平时省略。下一步开始时它们不给角色跳跃、恢复冲刺或带动角色，但本步运动仍会扫过它们。平台掉头时能立即接住角色。保留控制器返回的完整状态，见[交错升降台](../tests/platform2d/tests/lift_boundary.json)。

`p=ctx.platformer(p,a,solids[,tuning])` 在同一求解器上增加角色规则。初始传矩形和可选 `vx,vy,face`，之后将返回值整体传回。自有字段放在外层。读取 `left/right/up/down` 的按住，`jump` 的按下及按住，`dash` 的按下，缺项视为未按。支持参数如下。

| 参数及默认值 | 用途 |
| --- | --- |
| `speed=240, accel=2400, brake=3000, airAccel=1600, airBrake=900` | 横移速度与地面、空中的加减速 |
| `gravity=1500, fall=700, jump=500, cut=0.45` | 重力、最大下落速度、起跳速度、松键后上升速度的保留比例，只截一次 |
| `coyote=6, buffer=6` | 离台后与按下后的额外有效步数，包含最后一步。落地步消费缓存并赋起跳速度，下一步开始上升 |
| `wallSlide=0, wallJump=0, wallLock=6` | 按向墙时限速、蹬离的水平速度和暂时锁定方向的步数。前两项各自为零时关闭 |
| `wallGrace=0, wallReach=0` | 脱离侧墙后可蹬离的额外步数与最大水平间隙（0～16 像素）。两者都为正且已开启墙跳时启用 |
| `dashSpeed=0, dashSteps=9, dashEnd=0.35` | 启用时优先八向冲刺，无方向取朝向。结束后保留速度比例，落地恢复。零速度禁用 |
| `dashBuffer=0` | 已恢复次数、上次冲刺尚未结束时，额外接受下一次按下的步数。零表示只接收当前可执行的按键 |
| `dropSpeed=0` | 下穿时重力施加前的初始向下速度，仍受 `fall` 限制。两者均为正才可下穿 |
| `corner=0, inherit=0` | 向上擦角最多横移 0～16 像素，两段路径都要畅通。起跳时按比例继承平台水平与向上速度 |

返回矩形、速度、朝向 `face`（±1）、最终接触及 ID、`stuck`、带符号 `correction`、本步 `jumped/landed/dashed/canceled`、`grace/queued/dashLeft/lockLeft` 剩余步数、`dashReady/cutting`。无新决策时 `reason="none"`。起跳来源为 `ground/grace/wall/buffer`，其他包括 `queued/expired/no_support/dash/dash_locked/canceled`。用 `ctx.frame` 记录输入和消费步，可用 `ctx.post` 附对象标识。C++ 直接使用 `Platformer::step`、`move2D`、`Platform2D` 和 `PlatformTuning`。

若启用离墙宽限，必须实际贴过同一面墙。检查起跳步开始时的间距、垂直交叠和中间有无其他障碍。单向平台、仅靠近但没贴过的墙、消失或改 ID 的墙不能提供宽限。仅对蹬离起效，滑墙仍要真实接触。观察 `wallId,wallSide,wallLeft` 可知最近可用墙、方向（左 −1、右 1）与剩余步数。成功时 `reason="wall"`，靠宽限触发的那一步另有 `wallAssisted=true`。起跳、冲刺、着地或取消清除历史。参见[两像素间隙、最后一步](../tests/platform2d/tests/wall.json)。

冲刺会解除蹬墙锁定。有水平分量时立即按冲刺方向更新朝向，纯竖直冲刺保留原朝向。参见[墙跳后反向冲刺及无方向接力](../tests/platform2d/tests/dash_facing.json)。

如果拾取物在冲刺中恢复次数，由游戏在返回的角色上设置 `dashReady=true`。启用 `dashBuffer` 后，尚在上一段冲刺时可缓存一次这之后的按下。`reason="dash_queued"` 时记下按键方向或缺省朝向 `queuedDashX/Y`，`dashQueued` 表示剩余步数。到期前第一个可执行步自动使用原方向，`dashBuffered` 仅此步为真。新鲜按下优先。清除输入、失去次数或重试会丢弃缓存，过期报告 `dash_expired`。没有次数时按下仍报告 `dash_locked`，无法借用将来的补充。见[模拟恢复次数的边界用例](../tests/platform2d/tests/dash_buffer.json)。

### 下穿单向平台

```lua
local a = ctx.actions({down={"S","DOWN"},jump={"SPACE"}})
a.drop = {pressed=a.down.held and a.jump.pressed}
p = ctx.platformer(p,a,solids,{dropSpeed=130})
```

只在脚下所有支撑都是单向平台时允许下穿，查询结果的 `oneWayFloor` 会标明这一点。混合接缝保留正常跳跃，已触发的冲刺优先。已消费的下穿会清空跳跃缓存和旧宽限。本步返回 `dropped=true`、`reason="drop"` 以及原支撑的 `dropId`，其余步返回空串。C++ 对应 `Controls2D::drop`、`PlatformTuning::dropSpeed` 和 `Contacts2D::oneWayFloor`。

本步只跳过脚下与角色相接的单向顶面。平台下降时增加它在这一帧的向下位移，仍扫掠下方障碍。相邻平台不需要命名约定，也不用延迟若干步恢复碰撞。示例 [drop.json](../tests/platform2d/tests/drop.json) 能连续下穿两层、在实地上正常起跳。

由下方穿出时，即使脚底在某一步结束时恰好与平台顶面齐平，也不会落地、补充冲刺或得到离台宽限。方向按最后一段移动相对于平台的速度判断。两块移动平台交错时，缓存跳跃只继承实际支撑面的动量。用 [underside.json](../tests/platform2d/tests/underside.json) 重放穿出后立即按跳的情形，第二步应为 `queued`。

## 镜头、动作与演出

- `ctx.follow2D(previous,x,y,room[,options])` 以目标中心和房间矩形计算镜头，写入世界相机。返回视口世界左上角 `x,y` 与 `zoom`，传回下一步。初次传 `nil` 或 `snap=true` 直接定位。默认 `smooth=0.14` 为每步追赶比例，`deadX/deadY` 是死区半宽与半高，`leadX/leadY` 是有符号提前量，均默认零，`zoom=1`。小房间居中。UI 可用 `ctx.worldToScreen` 投影，远景可用视口位置乘视差系数。C++ 的 `follow2D` 直接输入、返回以中心表示的 `Camera2D`。
- `ctx.clip(previous,name,definition[,advance[,restart]])` 由调用方保存游标。命名片段默认 `{first=0,frames=1,steps=1,loop=true,events={}}`。步长和帧数为正整数。事件 `{step=0,name="enter"}` 按片段内模拟步从零计，范围小于 `frames*steps`。同一步按定义顺序返回，跨循环逐次派发。`advance` 默认 1，可为 0～4096。零步不派发，首次正步从第 0 步计。每次最多返回 4096 个事件。换名或 `restart=true` 立即丢弃旧进度和事件。返回 `name,frame,step,cycle,done,pending,events`，其中帧号是图集绝对序号，事件是本次穿过的名字数组。非循环最后一帧展示完整时长后才置 `done=true`。停顿期间调用零步清空当次事件，或跳过推进及事件处理。C++ 使用 `ClipPlayer::advance`。
- `ctx.sprite(path,x,y,w,h,frame,columns,rows[,flipX,color,opacity,angle,flipY,flash])` 只在 `draw` 调用。等格图集从左向右、从上向下，序号从零开始。缺省不翻转、白色、透明度 1、旋转 0 度。非等格图片可给 `ctx.image` 传第九项 `{u,v,w,h}` 归一化 UV，负宽高可翻转。`ctx.glow(x,y,w,h,color[,opacity])` 提交软边椭圆，使用普通透明度混合。C++ 对应 `ui.sprite/image/glow`。
- `ctx.sprite` 第 14 项和 `ctx.image` 第 10 项 `flash` 在着色器中把已着色的 RGB 混向白色，范围 0～1，默认 0。保留贴图和着色的不透明度，单次绘制即可让深色轮廓闪白。实体精灵可通过 `sprite.flash` 或 `ctx.set("runner",{flash=.55})` 设置，结束时由游戏归零。未启用时旧版场景快照省略这一字段。拾取仍按原像素覆盖。
- `game.json` 顶层 `"pixelArt":true` 对游戏的非重复二维纹理用最近邻采样，保留引擎字体和三维重复材质过滤。改动后数据重载会重建渲染器。默认沿用线性过滤。规则、动画与音频放在更新中，重复绘制不触发事件。
- `ctx.music("assets/music.wav"[,volume,loop,fadeSeconds])` 开始或替换背景音乐，默认 0.5、循环、瞬间切换。可传 0～60 秒，让原曲从当前音量线性淡出，新曲同步淡入。用 `ctx.stopMusic([fadeSeconds])` 淡出当前曲目，省略时间立即停掉所有背景音乐。短音效仍用 `ctx.play`。同一首曲子只在需要重新开始时调用。Web 需用户手势。

例如房间切换时调用一次 `ctx.music("assets/dusk.wav",.35,true,.45)`。同会话里可同时保留两首渐弱的旧曲，快速连续换曲时更早的曲子直接停止。场景重建会更换整套声音实例。实际播放按音频时间进行，与快进的模拟步分开。`--track-audio` 记录请求发生的步号和可选的 `fade` 秒数，Studio 按回看位置与倍速重建音量。

## 给已经画好的场景布光

在 `draw` 中先画背景与地面，再用 `ctx.light2D(ambient,lights[,amount])` 调整亮度，最后画角色、危险提示与界面。若要让角色也被照明，改在画完角色之后调用。以下坐标用设计屏幕像素，世界位置请先变换到屏幕。

```lua
local pos = ctx.worldToScreen(hero.x,hero.y)
ctx.light2D("#647fa5",{
    {x=pos[1],y=pos[2],r=260,ry=180,color="#ffe4aa",strength=1.4},
    {x=840,y=170,r=340,color="#daeaff"}
},.85)
```

C++ 中调用 `ctx.ui.light2D(hex("#647fa5",.85f), {{{360,400},{260,180},hex("#ffe4aa"),1.4f}})`。单个 `Light2D` 依次是中心、两个半径、颜色和强度。每次最多 12 盏灯。Lua 的 `x,y,r` 必填，`ry` 默认与 `r` 相同，半径范围 0.001～10⁹。灯色默认白，`strength` 为 0～4，默认 1。环境色的透明度乘以 `amount` 决定效果比重，默认为 1，取 0 可关闭效果。

按归一化椭圆距离 d 计算 `max(0,1-d²)²`，乘灯色、透明度和强度，逐通道求和并限制到 1。暗部乘以环境色，白灯照足的地方恢复原本纹理亮度。保留已有透明度，后续命令使用原混合方式。需要发光的灯芯可在之后画 `glow` 或图片。这种屏幕合成不投影，不追踪遮挡，也没有法线和 HDR。不同渲染批次会在此处分开，一次合成提交一个全屏四边形。使用 [platform2d_render.py](../tests/platform2d_render.py) 核对椭圆边界、彩光重叠、半透明界面及损坏着色器的重载回退。

## 短音效的变化

用同一段 WAV 对应不同的动作力度。以下做法只在脚步事件发生时运行，步子连续时按固定顺序改变音高。

```lua
local speeds = {1, .96, 1.04, .98}
s.foot = (s.foot or 0) % #speeds + 1
ctx.play("assets/step.wav", .36, 0, speeds[s.foot])
```

最后一项为播放倍率，默认 1，范围 0.25～4。2 倍时长减半并升高八度。一个音效的倍率不影响后续调用、音乐或规则时钟。诊断的 `play` 事件仅在非原速时附 `rate`。Studio 会把音效倍率乘回放速度，并在定位时换算原音频中的起点。Windows 与浏览器的采样算法不同，波形可能有细微差异。

声像范围为 −1～1。单声道先复制到左右声道。声像为正时，左声道增益乘 `1-pan`，右声道不变。为负时，右声道增益乘 `1+pan`，左声道不变。Web 和 Studio 现在与 Windows 采用同样的平衡规则，旧的浏览器版试听可能有不同的响度。

同时接住数个物件时，可以分别结算并保留粒子，只播一次铃声。按接收者分组使相隔较远的两个角色仍能分别发声。

```lua
for _, item in ipairs(pickups) do
    score = score + item.value
    ctx.playOnce("collect:"..actor.id, "assets/bell.wav", .45, pan)
end
```

分组以区分大小写的字符串为键，长度为 1～256 字节。首次提交返回 true，同组其余调用返回 false，文件、音量和倍率不参与分组。启动和每个模拟步各有独立的组，`update` 与 `afterPhysics` 共用当步分组。按需使用，普通 `ctx.play` 保留所有请求。返回值只表示请求是否提交，无法判断扬声器是否发声。检查同一步多次发声可用[离线混音](CLI.md#定位音效叠加与削波)和 `--track-audio`。

## 在反馈里指向脚本绘制的角色

用 `ctx.region(id,x,y,w,h[,layer])` 在 `start/update/afterPhysics` 登记本步的设计屏幕矩形。C++ 对应 `ctx.region(id, Rect{x,y,w,h}, layer)`。先算镜头和实际画面位置，再登记。用相同坐标在 `draw` 绘制。区域在下一次固定步开始时清空，定格、检查或多次绘制都不会增加区域。

```lua
local pos = ctx.worldToScreen(hero.x, hero.y)
ctx.region("hero", pos[1], pos[2], hero.w * zoom, hero.h * zoom, 5)
ctx.state.entities = ctx.state.entities or {}
ctx.state.entities.hero = {action = name, contact = hero.floorId}
```

使用与场景实体不同的稳定 ID，长度 1～256 字节。宽高为正，超出屏幕的部分裁掉。每步最多 4096 个可见矩形，同一 ID 每步只提交一次。调试宿主通过 `/regions/hero` 提供 `bounds,layer,order`，关联状态从 `/state/entities/hero` 查。普通玩家包不保留这张表。

Studio 游戏视图点选与箭头落点优先取图层最高、同层最后登记的区域。框选按相交面积、图层、登记顺序推荐，允许人工改选。区域可能包含透明和被遮住的部分，面积与场景实体的可见像素数分列。区域不参与碰撞或按钮点击，也不投射到自由观察镜头。详见[反馈复查](FEEDBACK_CLI.md#studio-区间)。

## 验证

`python -B ifscape.py build skyway --tests` 包含独立原生检查。执行 `python -B tests/platform2d_render.py --work "$job/probe" --reports "$reports/probe"` 在两端分别检查图集取样、翻转、反向 UV、重复绘制和热重载。使用新的报告目录。测试条带为 4×2、两行相同的红绿蓝蓝四色 RGB 合成样本。另取一张 `clipped.png` 检查屏幕外光晕叠圆、四边裁切和翻转。未旋转的四边形在组成三角形前先裁切，保留原局部坐标与 UV，避免部分 WebGL 多重采样环境下叠出斜线。

`python -B studio/tests/regions.py --work "$job/probe" --reports "$reports/regions"` 通过真实 Studio 在空场景选择脚本对象，重新打开隔离的反馈文件，再用 Windows 和 Web 回放核对。

`python -B tests/music_fades.py --work "$job/music" --reports "$reports/music"` 在全新临时目录生成测试音，核对双端事件、浏览器混音频率和 Studio 跳入渐变与变速片段中段的信号。原生核心测试逐样本检查淡入、换曲、中途停止、变速、声像和高频抑制。

`python -B tests/audio_balance.py --work "$job/balance" --reports "$reports/balance"` 检查双端发声分组、左右声道、限幅前峰值和 Studio 的单声道、立体声试听。需可用音频设备，测试信号静音。
