# 工程、场景与回放格式

工程文本用 UTF-8，无 BOM。路径用 `/` 分隔，保持大小写。工程根目录含 `game.json`、`scenes/*.json`、`assets/`、`tests/*.json`，可用 `art/` 保存素材源文件。用 `src/*.cpp` 实现玩法，或在 `game.json` 指定 `"script": "assets/scripts/main.lua"`。两者可共存。开发模式直接读取工程数据和 `engine/shaders/`，构建时将配置、场景、资产和引擎资源暂存到 `data/`。资源路径不得指向工程外的脚本。

Lua 入口、模块和调用顺序见[脚本指南](../tutorials/scripting.md)。脚本项目的观测结果另含 `script.language`、`script.entry`、`script.files`（相对路径到 SHA-256）及运行时故障字段 `script.fault`。资源统计 `resources.lua` 衡量本进程内所有脚本会话，退出时检查 `released.luaVMs` 与 `released.luaBytes` 归零。

## game.json

```json
{
  "id": "meadow",
  "title": "草甸",
  "width": 1280,
  "height": 720,
  "scene": "scenes/main.json",
  "seed": 42,
  "config": {"speed": 3.5},
  "preload": ["assets/day.png"]
}
```

`id` 匹配 `[a-z][a-z0-9_]{0,47}`，排除 Windows 设备名。宽高为设计尺寸。`config`、`preload`、`seed` 可选。场景按相对路径标识。可额外放自定义字段。

顶层布尔值 `pixelArt` 默认关闭。开启后游戏的二维图集使用最近邻过滤。采样选项变更会在重载时重建渲染器。见[二维图集和镜头](../tutorials/platformer.md)。

## 场景格式

```json
{
  "name": "meadow",
  "gravity2d": [0, 0],
  "gravity3d": [0, -9.81, 0],
  "camera2d": {"center":[640,360],"zoom":1},
  "camera3d": {"eye":[0,4,8],"target":[0,1,0],"fov":55,"ortho":false,"height":12,"near":0.1,"far":150},
  "environment": {
    "sky":"#73abe1","horizon":"#fff3de","ground":"#afbad2","sun":"#fff1d6",
    "direction":[-0.5,0.85,0.45],"ambient":"#b6cae5","intensity":2.2,
    "fogStart":28,"fogEnd":85,"shadowSize":34,"shadows":true
  },
  "prefabs": {
    "bird":{"sprite":{"texture":"assets/bird.png","size":[64,48],"columns":4,"rows":1,"frames":4,"fps":8}}
  },
  "entities": [
    {"id":"hero","prefab":"bird","position":[100,300,0],"properties":{"hp":10},
     "body2d":{"type":"dynamic","shape":"box","size":[40,32],"gravityScale":0}},
    {"id":"temple","position":[0,0,0],"rotation":[0,30,0],"scale":[1,1,1],
     "mesh":{"model":"assets/temple.glb","color":"#ffffff","metallic":0,"roughness":0.8},
     "body3d":{"type":"static","shape":"box","size":[3,4,3],"offset":[0,2,0]}}
  ],
  "properties": {}
}
```

仅 name 与 entities 必需。世界按组件自动绘制，3D 在前、粒子、2D 世界及 UI 随后。3D 材质支持 glTF 默认 metallic/roughness、baseColorFactor/Texture、COLOR_0、EMISSIVE、skin、动画。也可指定 "model":"@cube"（边长1）或 "@sphere"（半径0.5）。实体可有 parent（父 id，物理体限根）、visible、position、rotation（XYZ 欧拉角，度）、scale（均为数组 3）、properties、sprite、mesh、body2d、body3d。prefabs 在场景内通过 JSON merge patch 继承。组件字段见头文件，JSON 与字段用同名。颜色 #RRGGBB 或 #RRGGBBAA，数值向量为数组。sprite 的 position 默认是中心，anchor 为 [0,0] 时左上，按 layer 升序。相机投影到设计坐标。

- `body2d.size` 表示完整宽高，单位为像素，每米 64 像素。`circle` 半径取 `size.x / 2`。`body3d.size` 表示完整尺寸，单位为米。`sphere` 半径取 `size.x / 2`，`capsule` 的 `size.y` 包含两端。
- 碰撞体尺寸不随 `scale` 改变，中心为实体位置加 `offset`。建议物理根保持零旋转，用子实体控制角色朝向。动态体使用 `velocity` 控制速度，也可直接传送。静态和运动学刚体直接写入变换。`sensor` 只检测重叠。设 `lockRotation` 可固定转动。
- 每个实体至多一种刚体。位置、旋转、速度、重力、材质和尺寸须为有限数值，尺寸与密度须为正。同步前统一检查两个维度。游戏在 `update` 中的有效编辑在本步同步，在 `afterPhysics` 中的编辑等下个非冻结物理步。2D 重力变化或静态碰撞体变更会唤醒受影响的动态体。销毁再创建同 ID 实体时重新创建物理对象。`Entity::instance` 仅由当前世界分配，不能写入、跨场景引用或作为存档标识。
- 每帧先 Game::update 再引擎物理、动画、粒子和 Game::afterPhysics。contacts 在 afterPhysics 可用。游戏自定义暂停可设置 ctx.frozen=true 让物理与动画停止，仍调用 update。渲染时 Game::draw 提交屏幕 UI。跨帧状态应只在 update 或 afterPhysics 改变。逻辑无窗口时不调用 draw。
- 3D 光照 direction 为指向太阳的向量，shadowSize 是相机目标附近正交阴影的总宽度。颜色输入为 sRGB。平面贴花请垫高避免共面。glTF / GLB 支持三角形、PNG/JPEG、skin ≤64 根骨、LINEAR / STEP / CUBICSPLINE 的 TRS 动画。坐标为 glTF 右手系，地面 XZ，向上 +Y，顶点逆时针。
- UI 坐标、鼠标坐标均用设计像素。按键采用大写英文，如 A、LEFT、SPACE、ENTER、ESCAPE、SHIFT、TAB、E、R、M、F1，数字用 0 至 9，鼠标 LEFT/RIGHT/MIDDLE。工具按回放脚本顺序执行，不依赖系统输入。

输入状态 `/input` 提供 `keys`、`buttons`（当前按下的名称）、`mouse`、`delta`、`drag` 和 `wheel`。移动增量、拖动和滚轮在逻辑帧末归零。拖动按按钮分别累加，只统计按住期间的移动。`ctx.screen()` 返回设计区域，`Rect::inset/anchor/column/row` 可组合布局。按下时记录设计坐标，随后移动或抬起不会改写命中位置。

`ctx.clicked(rect)` 等价于 `input.mousePressedIn(rect, "LEFT")`。同一逻辑步中可有多次按下，任一次落入矩形即为真，查询不消费事件。UI 区域重叠时由游戏决定响应顺序。`mouse` 仍为最新坐标。若有待处理的按下，快照包含 `/input/presses`，例如 `[{"button":"LEFT","position":[485,410]}]`。步末或 `clear` 后省略此字段。

左右 Shift、Ctrl、Alt 和主键盘／数字键盘 Enter 各自共享逻辑名称。首个物理来源按下才触发 `pressed`，最后一个松开才触发 `released`。按住重复通知不产生新边沿。脚本与录制仍使用 `SHIFT`、`CTRL`、`ALT`、`ENTER` 的逻辑边沿，不保存左右来源。

## JSON 回放

```json
{
  "scene":"scenes/main.json","seed":42,
  "steps":[
    {"op":"assert","path":"/state/phase","eq":"menu"},
    {"op":"key","key":"ENTER","down":true},
    {"op":"advance","frames":1},
    {"op":"key","key":"ENTER","down":false},
    {"op":"mouse","x":320,"y":200,"button":"LEFT","down":true},
    {"op":"advance","frames":2},
    {"op":"mouse","x":320,"y":200,"button":"LEFT","down":false},
    {"op":"pause","value":true},
    {"op":"step","frames":1},
    {"op":"capture","name":"paused"},
    {"op":"pause","value":false},
    {"op":"advance","frames":30},
    {"op":"snapshot","name":"played"},
    {"op":"assert","path":"/frame","eq":34},
    {"op":"assert","path":"/entities/hero/position/0","gte":0},
    {"op":"reset"},
    {"op":"assert","path":"/frame","eq":0}
  ]
}
```

可选顶层字段 `"trace":{"paths":["/state/hero/reason","/events"],"start":1,"end":90,"every":1,"changes":true,"limit":2048}` 在每次实际推进后读取指定字段。仅 `paths` 必填。另可指定布尔值 `trackAudio`。参数、上限与结果格式见[追踪一段操作](cli.md#追踪一段操作)。

仅 steps 必需。op 还支持 tap（key，按一帧并释放再一帧共两帧）、reload、scene（path，重启并清空输入）、set（path 为 /config/xxx 或 /state/xxx JSON Pointer，value）、benchmark（frames，warmup，render 布尔值）。advance 在 pause 时不前进。step 忽略 pause。reset 保留脚本种子。assert 使用 JSON Pointer，支持 eq/ne/gt/gte/lt/lte/exists 或 near 配合 tolerance。检验失败 ok=false，进程退出码非零。无窗口脚本禁止 capture 或 render=true。capture name 是文件主名，限英文数字下划线连字符。同一批次忽略大小写后须唯一，禁用 Windows 保留名。CLI 在执行前检查报告、回放源和全部截图的最终路径，冲突返回 `overlap`。回放就是再次运行同一文件。无需截图的通关用例建议独立存放。

`clear` 用于窗口失焦，清除按键、按钮及帧内滚动与移动，保留指针坐标。`reset` 重建本场游戏及物理世界，复用已载入的数据、解码和 GPU 资源。天空与阴影由当前世界中是否存在 mesh 组件决定。仅隐藏网格仍保留三维环境，移除最后一个网格后下一次绘制即跳过该阶段。`reload` 重新读取工程、场景、资源和着色器，成功后才替换原会话。交互时也可按 F5。`reloadData` 重读数据，检查当前预加载列表与已使用的媒体内容，媒体变化时自动改用全量加载。两种重载都从当前场景的第 0 帧重新开始，保留种子与调试暂停状态，清空输入。控制回复 `reload` 中的 `mode`、`reusedGraphics`、`reusedClips` 和 `elapsedMs` 可用于定位工作量。

`scene` 切换到指定场景文件。每次成功建立新会话，`/generation` 增一，同页再次运行回放也会变化。比较模拟结果可用 `compare --simulation`，检查回退与重载应保留默认比较。`set` 在启动之后执行，对启动时已复制的数值需要修改源数据再重载。

Windows 启动参数 `--script FILE --report FILE --out DIR [--headless]`，不传脚本则正常游玩。直接调用 EXE 时，回放源、报告与截图须为不同文件。输入读取或文件预检失败返回 2，诊断进入标准错误，避免把错误报告写到冲突位置。Web 在静态页面加载就绪后暴露 `window.ifscape.run(script)` 和 `window.ifscape.inspect()`（同步返回普通对象），URL 加 ?test=1 阻止自动推进帧。报告顶层 `{ok,version,assertions:[],snapshots:[],captures:[],errors:[],final:{...},benchmark?:{...}}`。capture 项含 name、frame、file（Web 为 dataUrl）。final 和 snapshot.state 的结构统一，示例见下。state 是游戏 ctx.state，entities 键是稳定 id。时间单位秒、性能毫秒。离线玩家退出时的 `released` 记录 `liveFiles`、`liveBytes`、`decodedBytes`、`gpuObjects` 和 `sessionActive`。更多命令见 [实时调试与录制](../manual/live.md)。

```json
{"scene":"scenes/main.json","frame":0,"time":0.0,"paused":false,"seed":42,
 "entities":{"hero":{"position":[0,0,0],"rotation":[0,0,0],"scale":[1,1,1],"properties":{}}},
 "state":{"phase":"menu"},"config":{},"camera2d":{},"camera3d":{},"contacts":[],
 "performance":{},"resources":{},"warnings":[],"errors":[]}
```
