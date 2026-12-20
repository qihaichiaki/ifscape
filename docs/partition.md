# 分区场景

在保留玩家、任务状态、物理世界和声音会话的同时，沿路线加载附近的建筑或地形。每个分区引用一份普通场景，多处可以复用同一文件。适合长街、街区、轨道、连续房间和静态景观。整幕玩法、入口和重置条件发生变化时用[场景切换](scenes.md)。

## 从现有工程开始

在工程副本上练习。第三人称运动模板中角色名为 `actor`。第一条命令只给出计划。第二条在原场景旁创建一组文件，原场景、脚本、测试和 `game.json` 都保持原样。

```powershell
python ifscape.py asset partition $p --grid 16 --padding 4 --follow actor --full --json
python ifscape.py asset partition $p --grid 16 --padding 4 --follow actor --out scenes/arena --full --json
python ifscape.py validate $p --json
python ifscape.py asset partition $p --scene scenes/arena/main.json --at 0 0 0 --json
python ifscape.py inspect $p --scene scenes/arena/main.json --select /partition --json
```

* `--grid` 按根实体的位置在 XZ 平面划格。默认只移动包含 3D 内容且无动画、动态刚体、2D 组件或自定义属性的静态层级。跟随对象及其整个上级层级常驻。可多次指定 `--keep ID` 留下脚本依赖的对象。可用多个 `--root ID` 精确选择静态层级，显式选择允许自定义属性。选中子节点时带上整个根层级。
* 自动生成的高度范围取各根的最低和最高位置。用 `--padding` 向六面扩展。大模型、横跨多块的碰撞地形和墙体需要按实际尺寸检查范围，必要时手工扩展或设为常驻。默认保持原坐标。若想将分区当作局部模块重复放置，可加 `--rebase` 将根坐标改为相对格子中心的偏移，此时浮点运算可能有微小偏差。切分不切割几何体。过小的格子会增加调度次数。
* `--out scenes/arena` 必须指向新的一级场景子目录。保留每个层级的预制件引用、覆盖值和原有局部父子关系。新入口是 `scenes/arena/main.json`。用 `--full` 取得 `idMap`，检查脚本、测试、属性字符串和存档里的旧 ID。工具不会自动修改这些引用。确认新场景可玩后再更新游戏入口。
* `--at X Y Z` 可多次给出。每个包围盒取到所有点的最小距离，输出最近的 24 个相关分区及四个区间的计数。位于 `keep` 的实例仅在此前加载过时保留。用 `--cell ID` 查单个实例，用 `--full` 展开全部。静态预测不含运行时常驻请求。

## 手工组织

以下为主场景。可以将 `scenes/bridge.json` 当作普通场景单独制作、打开和验证。它自身不能再有 `partition` 字段。

```json
{
  "name": "river",
  "entities": [{ "id": "boat", "position": [0, 0, 4] }],
  "partition": {
    "follow": "boat",
    "loadDistance": 24,
    "keepDistance": 32,
    "prepareDistance": 48,
    "prefetchMiB": 64,
    "cells": [
      {"id":"west","scene":"scenes/bridge.json","origin":[-40,0,0],"center":[0,2,0],"size":[40,12,20]},
      {"id":"east","scene":"scenes/bridge.json","origin":[40,0,0],"center":[0,2,0],"size":[40,12,20]}
    ]
  }
}
```

* `origin` 是加到子场景各根节点的世界平移。局部包围盒的中心为 `center`，全宽、高、深为 `size`。三个字段默认均为零向量。零宽可表示点、线或面。按到轴对齐盒的欧氏距离筛选，边界计入范围。
* 默认跟随 `camera3d.eye`。指定 `follow` 时取主场景中此实体的世界位置，支持预制件子级。这个实体从加载场景时起必须存在。默认进入距离为 32 米，保留距离为进入距离加 8 米，准备距离为保留距离加 16 米。三者非负且依次不减。
* 一座桥内的 `deck` 在主世界中叫 `west/deck` 或 `east/deck`。本地父节点、[预制件](prefabs.md)后代、灯、碰撞、声源、声区均使用各自实例的命名空间。分区名非空，不能是 `.`、`..` 或含斜杠、反斜杠和空字符。主场景不要占用 `分区名/` 前缀。
* 加入主世界的是实体，子场景的相机、环境、重力、全局属性、预制件名字和游戏入口都不会接管主场景。运行时在分区前缀下创建的对象也随该实例离开。跨区父子关系需在卸载前解除。角色、多人共享物品、任务记录等长期状态放在主场景、玩法数据或存档里。离开后再进入会从原始内容重新生成，实例身份随之更新。
* 导航网格沿用项目自己的烘焙和加载策略。增删碰撞物不会自动重新烘焙导航，也不会替换常驻角色的寻路目标。

## 玩法与观察

第一次挂载发生在 `start` 前，启动钩子结束后再次核对。正常步进在 `update` 之后、物理步之前检查位置。进入和离开列表是相对本步开始的净变化，可以在 `afterPhysics` 中读取。以下 Lua 示意手动接管和恢复。独立的手动指定会立即更新实体，运行中同步碰撞查询。

```lua
-- 两个观察位置，加上任务常驻实例
c.stream3D({{0, 0, 5}, {110, 0, 5}}, {"west"})
local cells = c.cells3D()
for _, id in ipairs(cells.entered) do c.log("进入 " .. id) end
c.stream3D(nil, {"east"})  -- 跟随默认目标，保留 east
c.stream3D()               -- 清除手动点和固定项
```

C++ 对应 `c.stream3D({{0,0,5}, {110,0,5}}, {"west"})`、`c.cells3D()`。每次指定会整体替换手动点和固定项。没有分区的场景查询返回空值。不要在绘制钩子中改变世界。保存实体引用时留意它所属的分区，已销毁的 C++ 实体引用失效。

| 检查位置 | 能看到的证据 |
| --- | --- |
| `/partition` | `active`、`entered`、`left`、`sources`、`pinned` 和活动实例到来源文件的映射 |
| `/entities/west~1deck/cell` | 分区 ID、源场景及局部 ID。JSON Pointer 用 `~1` 表示名称里的斜杠 |
| `/resources/partition` | 实际检查的盒数、场景文档、已准备数量、读取次数、等候毫秒、回收次数和释放的源文件字节 |
| `/resources/prefetch` | Windows 后台读入、解码、命中、未命中、失效和超预算次数，当前、待释放和峰值字节数 |
| `/resources/gpu/stream` | 原生纹理按帧上传次数、传送字节、完成命中、临时补齐、撤销和估算峰值 |
| `/resources/gpu` | 贴图数和估算字节，`stage` 内有模型、探针和三角形统计 |

用 [study](study.md) 的 `--entity west/deck` 追溯实例、场景和外部预制件。源码与构建的摘要不符时省略相应声明。用 [asset audit](asset-audit.md) 的 `--scene` 比较常驻与分区独占的原文件体积。它统计整个关卡可能用到的内容，实际运行时通常只会加载其中一部分。

## 编辑时观察远处的分区

[Windows 工作台](studio-3d.md)的场景视口可临时显示玩家尚未装载的分区。原生开发播放器通过 `session describe` 的 `observe` 列表声明 `cells` 和 `clearFog`。可在暂停后直接请求以下观察。

```json
{"op":"session","action":"observe","query":{"cells":"camera","camera3d":{"eye":[32,2.24,8],"target":[32,2.24,0],"fov":43},"point":[640,360],"clearFog":true}}
```

`cells:"camera"` 依据 `origin + center` 和 `size` 与观察视锥的重叠选择分区，按目标点到范围盒的距离排序。零宽的轴两侧以 `loadDistance` 作余量。也能用 `cells:["远","北.1"]` 指定宿主内已有的分区 ID。玩家已加载的分区沿用当前姿态。额外对象从子场景读取，只参加观察画面的绘制和拾取。省略 `point` 返回画面，省略 `cells` 只观察玩家已经加载的对象。`clearFog:true` 临时移除距离雾和体积雾。

结果的 `cells.extra` 按分区 ID 列出 `scene`、`origin` 和实体数。`cells.skipped` 是未补入的候选数量，`cells.issues` 最多列出 4 个失败来源。`pick.cell` 给出本地对象和来源，`preview:true` 表示观察临时加入。观察不会新增玩法对象、碰撞体、音区和加载事件，下一次游戏步进前释放观察专用缓存。

单帧最多补入 64 个分区、4096 个实体。额外场景与模板等文档合计限 16 MiB，直接引用的媒体按路径去重，最多 256 份、128 MiB。`mediaBytes` 为直接引用文件的字节总数，不包括 glTF 旁文件、解码后资源或显卡实际用量。飞览时会分批回收离开取景范围的额外资源。这里的限制独立于玩家的 `prefetchMiB` 设置。

## 设置原生预取

`prefetchMiB` 可填 0–512 的整数，默认 64。预算分别作用于待用的源文件和解码图像合计、显卡上尚未启用的纹理。设为 64 时二者各可占约 64 MiB。已入场的资源、场景文档、解码器临时空间和驱动的额外分配另计。设为 0 关闭媒体预取，保留场景文档预读。Studio 的分区面板可以修改这项设置。

Windows 先准备视点附近场景直接声明的贴图、模型源文件和光照图文件。PNG、JPEG 有余量时在后台解码，普通材质若有可用的 [BC7](build.md) 则直接准备压缩图。连续绘制时每帧向显卡提交最多 1 MiB 的预取行数据，原图最后还需生成缩小层级。一次只推进一张图。按实际移动速度留出提前量，例如每秒 60 帧时，四张 2048×2048 的原图仅传输就要 64 帧。用[帧分析](frame-profile.md)查看 `streamUpload` 和过界帧的 `gather`，同时检查内存峰值和 `hits`。

离开准备范围会撤销未用的作业。尚未完成就到达时，播放器在使用点同步补齐所需内容，保持同一画面质量。计数 `partial` 表示用到了分批上传的部分成果。瞬移、超预算、外部缓冲、复杂碰撞、初次光追加速结构构建和首次着色器使用仍可能产生峰值。纯模拟和单帧取景不会专门补画预取帧。

Windows 的 D3D12 和 OpenGL 共用预取队列。D3D12 按[设备的复制布局](https://learn.microsoft.com/en-us/windows/win32/api/d3d12/nf-d3d12-id3d12device-getcopyablefootprints)写入行，BC7 按整块传输。统计值是有效数据量，不含上传缓冲对齐和等待 GPU 完成的旧资源。用 `tests/regression/prefetch.py --renderer d3d12 --textures source` 或 `--textures bc7` 对照，另指定 `--work`、`--reports` 两个临时目录。

### 模型提前量

D3D12 优先使用自包含的 GLB。预算允许时，后台提前解码模型顶点、索引、骨架、动作和内嵌贴图，准备好材质引用。几何和贴图共享每帧的上传额度。碰撞或挂点先请求同一份文件时，已准备好的绘制数据仍可用。引用独立缓冲的模型走常规解析，另文件贴图仍可能在入场时读取。预算统计包括顶点、索引、图像、动作关键帧和主要骨骼表的估算，不含解析器、容器与驱动的临时开销。

当前画面使用 DXR 时，最后一段顶点和索引上传后，播放器会在同一帧末为静态几何预建底层光追加速结构。预算里按独占新页和临时缓冲估算，实际显存看帧记录中的 `memory`。每个模型最多检查前 32 段，总计最多 131,072 个三角形。跳过整段超额、蒙皮、形变和半透明几何。实例风动、骨骼和场景顶层结构仍按真实姿态构建。模型会在所属分区激活前占用一部分显存。

在 `/resources/gpu/stage/dxr` 检查 `prefetched`（累计预建）、`prefetchPending`（尚待使用）、`prefetchHits`（首次使用）和 `prefetchDiscarded`（未用已回收）。这些计数的单位为几何段。掉头后，未使用的页会在最后一条相关 GPU 命令完成后回收。帧分析中 `rayPrefetch` 对应预建成本。

在 `/resources/prefetch` 对照 `models`（后台完成）和 `modelsUsed`（实际接收）。`/resources/gpu/stream` 的 `models` 计入全部接收的模型，`decodedOnly` 表示到达时仅完成解码。若抢先到达较多，先增加 `prepareDistance`。若峰值已接近预算，可拆小分区或改用 BC7。用 `tests/regression/model_stream.py` 对照有无预取的回程截图、角色手部挂点与光追几何复用。

## 实现与边界

分区索引按最长轴递归划分。候选项以最近观察点为准，活动集合按稳定 ID 顺序提交。Windows 工作线程在准备范围内读取、解析场景和外部预制件，同一来源复用配方。Web 进入时同步处理，打包的 Web 资源仍由虚拟文件系统持有。模拟不按后台作业完成顺序改变结果，准备不及时会在进入时等待。

待加入的场景在独立批次内构造，先检查引用、命名空间、网格碰撞和声区预算，再移除旧区域。该保证覆盖实体交接，后续的纹理、着色器和音频错误仍需独立验证。离开后按当前实体、粒子、显式预加载等引用回收不用的模型、纹理、探针、网格碰撞和常见源文件。手工注册的几何体、音频缓存与 GPU 渲染目标另有生命周期。原生后台加载设计参考 [Unreal Engine 的距离分区](https://dev.epicgames.com/documentation/en-us/unreal-engine/world-partition-in-unreal-engine) 和 [Godot 的资源后台读取](https://docs.godotengine.org/en/stable/tutorials/io/background_loading.html)。

回归入口为 `python -m tests cli.partition core partition residency animation_residency prefetch`。覆盖静态诊断、失败回滚、多观察点、动画数据共享、资源回收、原图和 BC7 的限额、折返与提前到达。
