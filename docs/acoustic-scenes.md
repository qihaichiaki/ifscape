# 给场景放置声音

让相机走进钟楼，听到远处的钟声渐近、立柱后的高频变暗、室外的混响消退。持续发声的对象用 `emitter3d`，房间用 `acousticZone`。两者都可以放进实体或预制体。脚步、对白和乐曲切换继续用[声音库](soundbank.md)或[手动混音](audio.md)。

## 试听《回音踏廊》

在引擎源码根目录用装有 NumPy 的 Python 生成一个新工程。网格和三条原创循环均在本地合成。生成器拒绝覆盖已有目录。

```powershell
$game = '..\EchoWalk'
python tests/fixtures/acoustic_scenes/make_chamber.py --out $game
python ifscape.py validate $game --json
python ifscape.py run $game
python ifscape.py study $game --script walk.json --at 0,6,63,126,192,333,640,738,985,1320 --wav
```

戴耳机沿海台走一圈约 22 秒。金色长段表示回廊，青色短段表示侧龛。A / D 移动，空格切换漫游。按 1、2、3 可直接到达长廊、侧龛、海台。Windows 默认在这个示例里启用[耳机空间声](audio.md#用耳机辨别方位)，B 切换立体声。试着定点后按住 Q / E 转头，听钟与飞灯的相对方位。M 关闭混响，R 重启并恢复自动声场。Web 首次点击或按键后出声。

## 声源与房间

```json
{
  "name": "arcade",
  "camera3d": {"eye": [0, 1.7, 4], "target": [0, 2, -2]},
  "entities": [
    {"id": "carrier", "position": [0, 2, -2]},
    {"id": "bell", "parent": "carrier",
     "emitter3d": {"file": "assets/sound/bell.wav", "range": 24, "gain": 0.5,
                   "send": 0.8, "radius": 0.4, "mask": 1}},
    {"id": "pier", "position": [2, 2, 1], "body3d": {"size": [1, 4, 1], "category": 1}},
    {"id": "hall", "position": [0, 2, 2],
     "acousticZone": {"size": [16, 8, 10], "fade": 2, "dry": 0.75,
                      "reverb": {"gain": 0.7, "decay": 3.5, "hfRatio": 0.48, "preDelay": 0.03}}}
  ]
}
```

| 字段 | 默认值与含义 |
| --- | --- |
| 两种组件的 `enabled`、`priority` | 默认启用、优先级 0。整数 −32768 到 32767，越大越优先。可见性独立于发声。 |
| 声源 `file`、`range` | 必填工程内 `assets/` 下的 WAV 或 Ogg Vorbis。默认半径 18 米，距离衰减平滑降到零。父级可带动位置，缩放不改变衰减半径。 |
| `gain`、`rate`、`send` | 音量 .35，速率 1，向共享房间发送 .25。音量和发送量取 0 到 1，速率 .25 到 4。 |
| `mask`、`radius` | 默认选中全部 16 位碰撞层，向声源中心和两侧各 .22 米探测。掩码 0 关闭遮挡，半径 0 只发中心射线。 |
| 房间 `size`、`fade` | 局部盒子的完整边长，默认各 10。盒子随实体平移、旋转和缩放。从边界向内默认 1 个局部单位平滑渐入，0 为硬边。最短边小于两倍渐入距离时，中心也达不到满权重。 |
| `dry`、`reverb` | 环境声直达增益默认 1，混响返回 `gain` 默认 .55，均取 0 到 1。其余参数沿用[房间混响](audio.md)。 |

听者位于 `camera3d.eye`。遮挡采用实体物理碰撞体，忽略传感器和声源所在层级的根实体。中心射线权重为一半，两侧各占四分之一。受阻时直达声逐渐减弱并滤去高频，混响发送保持。纯视觉模型没有遮挡效果。建议为建筑和地形单独划分碰撞层。

重叠区域从最高优先级开始分配，同级按权重比例分享，剩余部分交给下一级。室外剩余权重按直达 1、混响 0 计算。各区加权混合直达与混响返回增益。整个场景只运行一套混响。衰减和预延迟取贡献最大的区域，当前主区域以 1.15 倍权重参与下次比较，减少边界反复切换。

声源参数用 100 毫秒过渡，混响返回用 180 毫秒。离场淡出未结束就回到相同房间时，原来的混响仍在运行。返回归零后再次入场会从空的延迟线开始。浏览器卷积后备模式切换衰减或预延迟时，会将上一个房间的输入断开并淡出尾音。在两个相邻房间之间折返可复用处理器。

## 与玩法配合

```lua
-- update(c)
c.set("carrier", {position={math.sin(c.time)*4, 2, -2}})
if c.pressed("Q") then
    local e = c.emitter3D("bell")
    if e then c.emitter3D("bell", {enabled=not e.enabled}) end
end
if c.pressed("H") then
    c.acousticZone("hall", {reverb={decay=4.2}})
    c.state.sound = c.acousticInfo()
end
```

Lua 省略第二参数读取，传表创建或局部更新，传 `false` 删除。C++ 读取副本后整体替换，传 `std::nullopt` 删除。删除实体也会释放组件。

```cpp
auto voice = c.world.emitters3D().at("bell");
voice.radius = .5f;
c.world.setEmitter3D("bell", voice);
auto room = c.world.acousticZones().at("hall");
room.reverb.decay = 4.2f;
c.world.setAcousticZone("hall", room);
auto observed = c.acousticInfo();
```

手动 `c.reverb(...)` 或 `c.audio.reverb(...)` 接管当前会话的共享混响，设置返回为零也会接管。场景更换、重置或成功重载后释放。区域仍控制环境声直达增益。手动声音可通过 `send` 使用同一个房间，直达电平由自己的 `dry` 控制。环境声走音效总线，与手动循环槽 0 至 15 分离。

## 开销与诊断

- 每场景最多 256 个声源、64 个区域。进入时检查全部已声明媒体，含远处和关闭的声源。脚本运行中新增且未预载的声音每次扫描最多同步读两个新文件。建议用短循环，常用文件提前列入 `preload`。
- 每 3 个固定步扫描一次位置和房间。最多 8 个环境声同时活动，优先级相同按衰减后的音量排序，已有声源获 12% 保留权重，完全平局按实体 ID。活动声源保留播放相位，淘汰后再进入从头播放。活动增益之和超过 .75 时整体缩小，仍须检查全场混音峰值。
- 每步最多对两个声源发出合计 6 条射线，每个声源采样间隔至少 6 步。新声源在首次采样前暂按受阻处理。`afterPhysics` 之后更新，玩法内的查询看到最近完成的结果。
- 活动声源按文件去重，按 Web 立体声浮点缓冲折算共 48 MiB。超额时跳过放不下的候选，单文件超过此值无法通过场景检查。淡出尾音每槽至多一份，另占播放缓冲。受全局 192 MiB 上限约束。预热、解码器和源文件开销见[声音与回放](audio.md)。
- `validate --json` 的 `acousticScenes` 估计最大的八份缓冲。`study --wav` 可听取 Windows 离线混音，`moments[].audio.acoustics` 与运行快照 `final.audio.acoustics` 中的 `voices` 给出声源、距离、声像与遮挡。`weights` 给出各区域实际权重。`bufferBytes` 为活动环境声预算用量，实际 Web 播放缓冲见上级 `audio.bufferBytes`。`deferred`、`overBudget` 和 `lastError` 分别帮助定位等待读取、超额和媒体故障。

### Web 卷积回退的预算

`audio.reverb.backend` 显示 `convolution` 时，首次遇到新的衰减或预延迟会在主线程生成冲激响应并建立卷积器。在本轮 Windows 无头 Chromium 测量中，1.2 秒与 4.9 秒的房间首次切换约 15 和 48 毫秒，随后往返约 0 到 0.2 毫秒。设备、采样率和浏览器会影响耗时。默认的 `worklet` 路径在音频线程更新延迟网络，无需生成冲激响应。若目标浏览器只能回退，优先让相邻区域共享 `decay`、`hfRatio` 和 `preDelay`，仅改变返回量、直达量和各声源发送量。`prepareAudio` 只预热媒体。

冲激响应另占 `8 × ceil((1.1 × decay + preDelay + 0.1) × 采样率)` 字节。48 kHz 时，每份最长约 2.50 MiB。每张声音图最多保留当前处理器和上一个处理器。若上一个房间的响应超过 3 MiB，就直接释放。48 kHz 下两份合计约 5 MiB，新旧场景交接时两张图至多约 10 MiB。以上只计算图内保留的响应，另计预备响应、浏览器的 FFT 工作区、分配暂态及等待回收的内存。它们不在播放缓冲计数中。
