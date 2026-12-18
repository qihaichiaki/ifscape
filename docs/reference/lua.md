# Lua 游戏接口

可从[二维角色与动画](../tutorials/platformer.md)的小工程学习 `ctx.actions`、`ctx.move2D`、`ctx.platformer`、`ctx.clip`、`ctx.follow2D`、`ctx.sprite`、`ctx.glow`、[`ctx.light2D`](../tutorials/platformer.md#给已经画好的场景布光)、`ctx.region` 与背景音乐。

入口是 `assets/scripts/main.lua`。所有脚本用 UTF-8 文本，路径区分大小写。入口返回回调表，只有 `update` 必填。用点号调用 `ctx` 的函数。每个回调都接收 `(ctx, dt)`，其中 `dt` 为固定步长 1/60 秒。

```lua
-- assets/scripts/rules.lua
return { speed = 140 }
```

```lua
-- assets/scripts/main.lua
local rules = require("rules")
return {
    start = function(ctx)
        ctx.state = { x = 24, score = 0 }
    end,
    update = function(ctx, dt)
        local s = ctx.state
        if ctx.held("RIGHT") then
            s.x = math.min(ctx.width - 32, s.x + rules.speed * dt)
        end
        if ctx.clicked(s.x, 64, 32, 32) then s.score = s.score + 1 end
    end,
    draw = function(ctx)
        ctx.rect(ctx.state.x, 64, 32, 32, "#ffc660", 8)
        ctx.text(tostring(ctx.state.score), 24, 16, 20, "#ffffff")
    end
}
```

| 回调 | 用途 |
|---|---|
| `start` | 新会话中设置初值、读取配置与存档 |
| `update` | 每个模拟步在物理前处理输入、实体与游戏规则 |
| `afterPhysics` | 读取本步接触并结算结果 |
| `draw` | 按提交顺序绘制屏幕 UI，可以重复或跳过 |
| `stop` | 会话结束时执行收尾逻辑 |

## 模块与绘制隔离

`require("rules.sub")` 在**入口文件所在目录**读取 `rules/sub.lua`，模块自身的依赖也用这一基准。名称各段由英文字母、数字和下划线组成，不含扩展名。只允许在加载期间调用。模块须返回一个非 `nil` 值，重复引用复用同一个结果，循环依赖会报错。入口各回调必须是 Lua 函数。使用 `local` 定义变量和辅助函数，标准库和全局环境只读。

定义了 `draw` 时，加载器会在同一 VM 中单独初始化绘制用的入口与模块。模拟和绘制各执行一遍顶层代码，彼此不共享脚本闭包。将两者需要的数据写入 `ctx.state` 或实体。不要靠局部变量累积绘制次数，动画可根据 `ctx.time` 计算。跳过绘制或多次绘制同一帧都应得到相同模拟结果。

`draw` 可读取快照、查询输入和实体、投影坐标并提交 UI。写入状态或配置、改实体、推进随机数、读写存档、读文件、发事件、切场景、重置、播放声音和写日志都会报错。其余回调不能提交 UI。

## 状态与数据

| 值 | 说明 |
|---|---|
| `ctx.frame`、`ctx.time`、`ctx.seed` | 模拟帧号、模拟时间（秒）和种子 |
| `ctx.width`、`ctx.height` | 设计分辨率，坐标以逻辑像素为单位 |
| `ctx.mouse.x`、`ctx.mouse.y`、`ctx.wheel` | 最近鼠标位置及滚轮值，位置也可用 `ctx.mouse[1]`、`ctx.mouse[2]` |
| `ctx.config` | 当前参数的只读快照，嵌套表也只读 |
| `ctx.state` | 游戏状态对象。除 `draw` 外，回调成功返回后校验并写回，允许修改字段或替换整个对象 |
| `ctx.null`、`ctx.array()` | JSON 的 `null` 和空数组。赋 `nil` 会删除字段 |

每次回调都有新快照，跨回调持有旧表无法更新引擎。脚本与 C++ 可在各自回调之间通过同一份 JSON 状态交换数据。Lua 的局部变量和闭包不会被导出为游戏状态。需要回放、调试或迁移的进度请显式保存在状态里。

字符串键的表映射为 JSON 对象，从 1 起连续的整数键表映射为数组。空表 `{}` 默认是对象。从 JSON 读入的数组清空后仍是数组。禁止混合键、数组空洞、循环引用、函数、非 UTF-8 字符串以及非有限数值。跨语言数值绝对值上限为 9,007,199,254,740,991。对象字段重复引用的同一子表在回写后会变成互相独立的值。

## 输入、随机与坐标

- `ctx.held(key)`、`ctx.pressed(key)`、`ctx.released(key)` 返回按住、按下和松开状态。
- `ctx.mouseHeld([button])`、`ctx.mousePressed([button])`、`ctx.mouseReleased([button])` 类似。鼠标按钮默认 `"LEFT"`。下文方括号表示可选参数。
- `ctx.clicked(x,y,w,h[,button])` 对本步的按下位置做命中判断。`ctx.drag([button])` 返回拖动数组 `{dx,dy}`。
- `ctx.random([low,high])` 用引擎的种子序列生成浮点值，默认范围为 0 到 1。要求 `low <= high`。
- `ctx.touching(a,b)` 查询两个实体 ID 的接触。物理步完成后可读取新接触。
- `ctx.screenToWorld(x,y)` 与 `ctx.worldToScreen(x,y)` 返回二维坐标数组。`ctx.project(x,y,z)` 返回 `{屏幕 x, 屏幕 y, 深度}`，深度在 0 到 1 之间表示位于前后裁剪面之间。

## 实体

`ctx.entity(id)` 返回实体快照，找不到时返回 `nil`。`ctx.create(id[,prefab])` 创建空实体或按场景中的预制体创建并返回快照。`ctx.destroy(id)` 删除实体和子孙。修改快照本身不会更新实体。用 `ctx.set(id, patch)` 一次修改多个字段。

```lua
local hero = ctx.entity("hero")
if hero then
    ctx.set("hero", {
        position = { hero.position[1] + 1, hero.position[2] },
        rotation = { 0, 0, 15 },
        visible = true
    })
end
```

| 字段 | 可写格式 |
|---|---|
| `position` | `{x,y,z}` 或保留原 z 的 `{x,y}` |
| `rotation`、`scale` | 三维数字数组，旋转用度 |
| `visible`、`properties` | 布尔值、完整对象。设置属性会替换整份属性 |
| `velocity` | 对应刚体的二维或三维速度数组 |
| `color` | 精灵或网格写 `"#RRGGBB"` 或 `"#RRGGBBAA"`，读取为 0 到 1 的 RGBA 四维数组 |
| `flipX`、`flipY`、`frame` | 精灵翻转布尔值、从 0 开始的有效帧号 |
| `flash` | 精灵闪白强度 0～1，保留透明度，默认 0。[图集绘制](../tutorials/platformer.md#镜头动作与演出)也支持同一参数 |
| `emissive` | 网格的自发光强度 |

快照另含只读的 `id`、`parent`，并按组件提供 `texture`、`size`、`model`、`animation`。写入未知字段或不适用的组件会报错。

## 事件、存档与资源

- `ctx.reset()` 重置会话，`ctx.scene("scenes/next.json")` 请求切换场景。
- `ctx.post(type[,data])` 发事件。数据为 JSON 值，默认 `null`。
- `ctx.save(key,value)` 保存 JSON 值。`ctx.load(key[,fallback])` 无存档时返回默认值，未提供则返回 `nil`。已保存的 JSON 空值读为 `ctx.null`。
- `ctx.readJson("assets/rules.json")` 读取资源副本。`ctx.play("assets/click.wav"[,volume,pan,rate])` 播放音效，音量默认 1，左右声像默认 0。[播放倍率](../tutorials/platformer.md#短音效的变化)为 0.25～4，默认 1。加快播放会升高音调并缩短时长。
- `ctx.playOnce("bell","assets/chime.wav"[,volume,pan,rate])` 只提交本步内该组的第一次请求。首次提交返回 true，再次调用返回 false。组名可以按接触对象指定，例如 `"landing:"..actor.id`。语义见[短音效与同一步内的分组](../tutorials/platformer.md#短音效的变化)。
- `ctx.log(message)`、`ctx.warn(message)` 记录 UTF-8 消息。

## 屏幕绘制

坐标使用屏幕左上角为原点，向右和向下为正。颜色格式同实体。透明度 `opacity` 默认为 1，与颜色自身的透明度相乘。

- `ctx.rect(x,y,w,h,color[,radius,opacity])` 绘制矩形，圆角半径默认 0。
- `ctx.text(text,x,y,size,color[,align,opacity])` 绘制文字。y 表示行顶，x 按 `"left"`、`"center"` 或 `"right"` 对齐，默认左对齐。
- `ctx.image(path,x,y,w,h[,color,angle,opacity,uv])` 绘制 `assets/` 下的图片，默认白色、绕中心旋转 0 度。跳过中间的可选参数时传 `nil`。可选 `uv` 为归一化的 `{u,v,w,h}`。

## 执行范围

支持 `assert`、`error`、`ipairs`、`pairs`、`select`、`tonumber`、`tostring`、`type`、`require` 和受限标准库。`pairs` 开始时取键快照，先按整数升序，再按 UTF-8 字节序遍历字符串键。数组优先用 `ipairs`。不提供 `next`、动态代码加载、文件系统、系统调用、调试库、协程、原始表访问、元表修改和脚本内的异常捕获。

- `math` 不提供 `random` 和 `randomseed`。避免用浮点超越函数的最后几位决定游戏分支。
- `table` 支持 `concat`、`create`、`insert`、`remove`、`pack`、`unpack`。
- `string` 支持 `byte`、`char`、`format`、`len`、`lower`、`rep`、`reverse`、`sub`、`upper`。格式化禁止指针转换，参数限字符串、数字和布尔值。`tostring` 还接受 `nil`。提供 `utf8` 库。

每个 VM 的 Lua 堆上限为 16 MiB。入口和模块合计最多 2,048 个文件、8 MiB 源码，单文件不超过 1 MiB，加载深度至多 32 层。加载期共约 500 万条 Lua 指令，每个回调约 100 万条，按千条检查。每次最多 16,384 次上下文调用，跨语言转换和键遍历共享 65,536 项、2 MiB 字符串的预算，JSON 嵌套深度至多 32。配额用于定位意外死循环和过量数据，原生函数耗时与引擎资源开销另计。仅运行可信项目。
