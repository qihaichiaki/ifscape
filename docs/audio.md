# 声音与回放

把声音放在 `assets/` 下。脚步、按钮和打击声适合用短 PCM WAV，长曲目和环境底噪可用 Ogg Vorbis。推荐单声道或立体声，采样率 8 至 48 kHz。所有播放接口都接受 `.wav` 或 `.ogg`。把常用路径写入 `game.json` 的 `preload`，免去首次播放时的同步文件读取与格式检查。Web 玩家首次按键或点击后才有声音。

## 给下一段音乐留出准备时间

在进门前、展示标题或读取章节时预热即将用到的曲目。发出一次请求即可。开始战斗时再启动声部，两个同长的循环可以同时起拍，随后只调整音量。

```lua
-- 进入走廊时
c.prepareAudio("assets/hall.ogg")
c.prepareAudio("assets/drums.ogg")

-- 进入大厅后持续更新
c.loop(0, "assets/hall.ogg", .5, 0, 1, .55)
c.loop(1, "assets/drums.ogg", c.state.inCombat and .42 or 0, 0, 1, .35)
```

`preload` 和 `prepareAudio` 都会加载完整的源文件。引擎在内存中按需解码，播放期间不访问磁盘，也不按网络分片下载。两者都不会创建声部。Windows 播放和离线混音共用分页解码器，Web 还会按下面的策略准备浏览器缓冲。

* Ogg Vorbis 和至少 8 秒的标准 PCM16 WAV 在源采样率下各保留 4 页，每页 2,048 个立体声浮点帧，共 64 KiB。Vorbis 另有每条至多 2 MiB 的预分配工作区。短 WAV 及其他可解码的 WAV 走 48 kHz 浮点立体声路径，每秒约 375 KiB。同一会话的音频页面、常驻 PCM 与解码工作区合计至多 192 MiB，另计资产源文件。
* Web 用 Web Audio 输出，播放中的素材各有一份完整的立体声 `AudioBuffer`，同文件多个声部共享。按源采样率播放的 24 kHz 音乐每分钟约 11 MiB。每个会话的播放缓冲总计上限 192 MiB。分页素材的最后一个声部结束后即解除引用，短音效另保留至多 4 MiB 闲置缓冲。回收时间由浏览器决定。
* Web 的 `prepareAudio` 把分页素材加入单独的 32 MiB 预热队列，满时淘汰最早入队的曲目。每个显示帧至多填充 12 页，约 1 毫秒后会在下一页边界让出执行。创建缓冲和单页解码可能超过这一目标。超过队列容量的单曲不会预热。播放时同步补齐尚未准备的部分，冷启动长曲仍可能产生一帧停顿。对更长的音乐可按乐段分文件。
* 每个 Ogg 文件至多 64 MiB，WAV 至多 128 MiB。分页素材至多 16,777,216 个源帧，其他 WAV 至多同样数量的 48 kHz 输出帧。Ogg 只支持单路、非串接的 Vorbis，拒绝 Opus、校验错误、异常页序与越界长度。循环点位于整个文件的首尾，导出时应消除空白与接缝。

## 在 Web 中切换场景

在走廊请求 `c.prepareAudio("assets/hall.ogg")`，进入大厅后在 `start(c)` 中调用 `c.music("assets/hall.ogg", .5)`。解锁声音后，在切场、重置和热更新时，若路径相同且音频内容一致，新会话可直接借用旧会话的播放缓冲或完整预热缓冲。尚未完成的跨场景预热不会复用。新声部仍从头播放。要保持音乐拍点连续，可以在一个场景内控制多层循环。

玩家解锁声音后，新场景的 `start` 可以直接播放一次入场音。首次按键或点击之前触发的短音效不会积压到解锁时补播。换场会先核算所有启动声部，再建立新声音图。播放缓冲超限或分配失败时，旧场景继续运行，候选声音不会发出。在新图就绪前，旧图持续播放。随后两图按音频时钟用 8 毫秒交接，静音计量回放省去这段交接。浏览器音频时钟暂停时，交接也暂停。

同时最多保留一张旧图和一张新图。若前后使用不同的大型素材，播放缓冲短时可达 384 MiB，另计 32 MiB 预热、源文件、解码器、浏览器内部副本与尚未回收的内存。预算按每张图单独核算。对移动设备请给总内存留余量。冷切长曲仍会同步解码，可能拖慢画面和输入。预热和分段能降低这一开销。

## 让声音跟随动作

场景里的风车、喷泉或跟随列车移动的引擎声可直接用 [`emitter3d` 与 `acousticZone`](acoustic-scenes.md)。引擎自动处理镜头距离、遮挡和房间过渡，保留全部手动循环槽。调用 `c.reverb` 会接管当前会话的共享混响，直到切换场景、重置或成功重载。

例如，飞行速度控制风噪的音量和音高，瀑布在镜头转身后换到耳机另一侧。在 Lua `update(c)` 中更新两个独立槽位。这里的 `speed01` 由游戏更新，取值 0 到 1。

```lua
local speed = c.state.speed01
c.loop(0, "assets/wind.wav", .1 + speed * .2, 0, .75 + speed * .6, .08)
c.spatialLoop(1, "assets/falls.wav", 25, 4, -30, .5, 40)
if c.pressed("E") then c.spatial("assets/bell.wav", 10, 3, -8, .6, 18) end
```

同一槽位反复提交相同路径会保留播放位置。增益、左右平衡和倍率连续过渡。换文件时旧声淡出，新声淡入。每槽最多保留一份淡出尾音。将增益调为零会继续走时，`c.stopLoop(0, .25)` 会用四分之一秒结束并释放这个声源。传入零会立即停掉该槽和尾音。槽位属于当前场景会话，重置或切场时重建。

给离开关卡的动作加一声提示。在 `update` 响应离开事件时调用，随后停止向槽 0 提交循环。`playOnce` 限制同一模拟步中同组重复触发。

```lua
c.playOnce("exit", "assets/bell.wav", .6, 0, 1)
c.stopLoop(0, .25)
c.stopMusic(.5)
```

| Lua 调用与缺省值 | C++ 对应方法 |
| --- | --- |
| `c.prepareAudio(file)` | `c.audio.prepare(file)` |
| `c.headphones(true, 4)` 或 `c.headphones()` | `c.audio.headphones(true, 4)` 或 `c.audio.headphones()` |
| `c.bus(name, gain, .06)` | `c.audio.bus(bus, gain, rampSeconds)` |
| `c.reverb(settings, .18)` | `c.audio.reverb(room, rampSeconds)` |
| `c.soundOcclusion(x, y, z, .28, "", 65535)` | `c.soundOcclusion(position, radius, ignore, mask)` |
| `c.play(file, 1, 0, 1)` | `c.audio.play(file, gain, pan, rate)` |
| `c.playOnce(group, file, 1, 0, 1)` | `c.playOnce(group, file, gain, pan, rate)`，每组每步最多一次 |
| `c.spatial(file, x, y, z, 1, 18, 1)` | `c.audio.spatialFromCamera(file, position, c.world.camera3d, gain, range, rate)` |
| `c.loop(slot, file, 1, 0, 1, .04)` | `c.audio.loop(slot, file, gain, pan, rate, rampSeconds)` |
| `c.spatialLoop(slot, file, x, y, z, 1, 18, 1, .04)` | `c.audio.loopFromCamera(slot, file, position, c.world.camera3d, gain, range, rate, rampSeconds)` |
| `c.stopLoop(slot, .12)` | `c.audio.stopLoop(slot, fadeSeconds)` |
| `c.music(file, .5, true, 0)` | `c.audio.music(file, gain, repeat, fadeSeconds)` |
| `c.stopMusic(0)` | `c.audio.stopMusic(fadeSeconds)` |
| `c.volume(gain)` | `c.audio.volume(gain)` |

槽位为 0 至 15，与 32 个短音声部及独立音乐轨分开。声音增益和总音量的范围为 0 至 1。声像从 −1 到 +1，仅衰减另一声道。倍率 0.25 至 4 同时改变音高和速度。渐变时间为 0 至 60 秒。从镜头计算声像时，右方由视线与上方向的叉积确定，音量在正的 `range` 半径内平滑降至零。持续声源的位置和镜头需要随动作重新提交。默认按双声道平衡播放。

## 用耳机辨别方位

在游戏的音频设置里让玩家选择耳机。Windows 使用 [系统 HRTF](https://learn.microsoft.com/en-us/windows/win32/api/hrtfapoapi/nf-hrtfapoapi-createhrtfapo) 表现左右、前后和高低差。个人听感会有差异。普通扬声器或已使用另一套虚拟环绕声处理时可关闭。

```lua
-- 在加载时启用。返回值是实际模式，Web 保持立体声。
local on = c.headphones(true, 8)
c.spatial("assets/bell.wav", 3, 2, -5, .45, 18)
-- c.headphones() 查询，c.headphones(false) 关闭
```

带位置的声音库事件、`spatial`、`spatialLoop` 和[场景发声体](acoustic-scenes.md)以单点发声。建议使用单声道素材，立体声会先取两声道平均。音乐、界面和普通 `play`、`loop` 保留立体声。房间混响在头部滤波前取信号。切换模式会保留循环位置，已触发的短音按原模式播放到结束。

系统每次处理 1,024 个 48 kHz 采样帧。移动声源转向或变速时最多有约 21 毫秒的已算音频，增益和停止渐变按实际输出进度执行。首次启用可能花几十至上百毫秒。第二个参数为下一批新声源预备 1 至 56 个处理器，默认 4。大量声音同时入场前可再调用一次预备。预备数不限制声部数，已用的处理器会随声源退出释放。在开发机上每个处理器约占 0.6 MiB，具体取决于系统。

用 `inspect --mix-audio --track-audio` 查看 `final.audio.headphones`。其中 `ready` 是待用数，`active` 是在播数，`retained` 还包括等待游戏线程回收的实例，`failures` 是当前实例中的处理错误数。带方向的事件采用听者局部坐标，右、上、前分别为 +X、+Y、−Z。Windows 的 `study --wav` 可直接比较最终混音。浏览器中的事件试听采用立体声。

## 区分音乐、对白、音效和界面

`play`、`playOnce`、`spatial`、`loop`、`spatialLoop`、`music` 及对应的 C++ 方法在表中参数之后还接受一份混音设置。Lua 用 `{bus="dialogue", send=.3, occlusion=.25}`，C++ 用 `ifscape::AudioMix{ifscape::AudioBus::Dialogue, .3f, .25f}`。省略时，`music` 使用音乐总线，其他声源走音效总线。初始总线增益均为 1，混响发送与遮挡均为零。

| Lua 总线 | C++ 枚举 | 推荐内容 |
| --- | --- | --- |
| `"effects"` | `AudioBus::Effects` | 脚步、环境和机关 |
| `"music"` | `AudioBus::Music` | `music` 以及用 `loop` 同步的音乐声部 |
| `"dialogue"` | `AudioBus::Dialogue` | 对白、旁白和重要声音提示 |
| `"ui"` | `AudioBus::UI` | 菜单反馈和界面提示 |

例如，在角色开口时压低背景音乐，话音落下后平缓恢复。只在对应状态变化时调用总线推子。

```lua
c.bus("music", .35, .12)
c.play("assets/line.ogg", .8, 0, 1, {bus="dialogue", send=.17})
-- 对白结束后
c.bus("music", 1, .55)
```

## 走过门廊时听见墙后的机械声

每个会话有一个共享的立体声混响器。进入大厅时调用 `c.reverb({gain=.76, decay=3.2, hfRatio=.42, preDelay=.019}, .28)`。接近机关时在 `afterPhysics` 更新它的空间位置，并让物理系统每 6 步采样一次遮挡。

```lua
local x, y, z = 2, 3, -8
local s = c.state
if s.wall == nil or c.frame % 6 == 0 then
    s.wall = c.soundOcclusion(x, y, z, .28, "pendulum", 1)
end
c.spatialLoop(3, "assets/clock.ogg", x, y, z, .52, 35, 1, .11,
              {send=.43, occlusion=s.wall})
```

`soundOcclusion` 从镜头位置向声源中心和两侧发射三条射线，中心占一半权重。半径为零时只取中心。传感器、`ignore` 指定的实体和 `mask` 未选中的碰撞层不参与。示例用第 1 层表示建筑。若未划分碰撞层可省略 `mask`。持续声源复用槽位并平滑过渡。短声只需在触发时取一次样。镜头和声源之间的实体厚度、材质、绕射路径不会自动改变结果。

声音先经自身的增益和左右平衡，再按 `send` 将一份信号送往房间。直达声按 `occlusion` 从原声过渡到经 1,100 Hz 低通、增益 .38 的声音。`AudioMix` 末尾的 `dry` 及 Lua 的同名参数只调节直达声，取 0 到 1，默认 1。例如 `{dry=0, send=1}` 只听房间的返回。两条路径都受该总线推子控制，所以遮挡只会压暗直达声，关小总线则同时减少后续送入房间的能量。已激发的尾音自然衰减。总音量同时控制干湿两路。

```cpp
using namespace ifscape;
c.audio.reverb({.gain=.61f, .decay=1.4f, .hfRatio=.77f, .preDelay=.005f}, .3f);
c.audio.loop(0, "assets/strings.ogg", .48f, 0, 1, .3f, {AudioBus::Music});
c.audio.play("assets/gear.wav", .5f, .4f, 1, {AudioBus::Effects, .35f, .5f});
```

| 声场起点 | `gain` 返回增益 | `decay` 低频衰减 60 dB 的秒数 | `hfRatio` 高频衰减时间比例 | `preDelay` 扩散前等待秒数 |
| --- | --- | --- | --- | --- |
| 范围 | 0–1 | 0.2–6 | 0.1–1 | 0–0.12 |
| 沉钟厅 | .76 | 3.2 | .42 | .019 |
| 机芯塔 | .61 | 1.4 | .77 | .005 |
| 天台 | .29 | .58 | .50 | .021 |

返回增益默认为零，其他参数默认取沉钟厅一行。初次反射还包含约 15.48 ms 的最短延迟线。`send` 取 0 至 1，可从脚步 .45、衣物 .22、钟声 .25 开始试听。已经带有室内混响的录音宜降低发送量。`c.reverb({gain=0}, .3)` 在 .3 秒内淡出整个房间。将总线或总音量设为零不会冻结播放位置。游戏暂停时可主动压低音乐和音效总线，保留界面音。若要让房间也静音，应一并淡出返回。

Windows 实时和离线混音使用同一组四级全通扩散与八路反馈延迟网络。Web 和 Studio 复用相同结构，优先在 [AudioWorklet](https://developer.mozilla.org/en-US/docs/Web/API/AudioWorkletNode) 中运行。非安全源或浏览器策略限制工作线程时，会用同一模型的有限时长冲激响应进行卷积。建议在场景开始时指定房间，便于浏览器提前准备。场景内可连续调整发送量与返回增益。卷积模式首次改变衰减或预延迟时会同步建立响应，宜在切换空间时调用。渐变切换时可额外保留上一个房间的处理器，便于原路折返。其冲激响应上限为 3 MiB，浏览器内部工作区另计。

## 找到问题发生的那一步

```powershell
python ifscape.py inspect vale --script journey.json --track-audio --mix-audio --report "$env:TEMP\vale-mix.json"
```

Windows 离线混音每步推进 800 个立体声采样帧。`audioMix` 中的 `channelPeaks` 保留截幅前的峰值，`clippedSamples` 统计超限的声道采样数，`overloads` 给出最早 16 个超限步骤。`audioEvents` 记录游戏发出的控制指令，`final.audio.loops` 列出仍在运行的槽位和目标值。重复的相同循环参数会合并。回放最多记录 65,536 条声音指令，长时间采样可降低连续参数的更新频率并采用适度渐变。

Windows 上可用 `inspect --pace 1:180 --report run.json` 让设备按实际节奏静音回放，脚本须覆盖该区间。若 `pace.audio.activated` 为真，检查 `pace.audio.callback`。每次回调的预算为请求的采样帧数除以 48,000 秒。耗时含等待混音锁的时间。整个设备会话的 `overBudget` 为超时次数，`worst.fraction` 为最高预算占比，超过 1 表示混音花的时间多于该块音频时长。它提示有断音风险，无法直接推断设备缓冲是否耗尽。`p95Ms` 使用最近至多 256 次回调。发给玩家的发行包省去该计时。

Windows 和 Web 的定时回放及 Studio 的跳转都会累积变速段中的进度。Windows 使用分数采样滤波，Web 播放交给 Web Audio。检查事件与起始位置可以跨端对照，设备时钟、采样率和滤波差异仍会影响最终波形。浏览器的定时监测读到的是间歇采样的峰值。

`prepare` 事件也会在无设备回放中记录。它没有声音，Studio 回看不会把预热当作播放。`final.audio` 中 `pagedClips`、`decodedBytes` 和 `decoderBytes` 可以帮助估算常驻内存。`pageFaults` 记录解码失败后输出静音的页数，正常应为 0。Web 还可检查 `bufferBytes`、`idleBufferBytes`、`pendingBufferBytes` 和 `preparedClips`。这些统计反映真实播放环境，自动化跨端比对请使用 `audioEvents` 和 `pace.audioStart` 的 48 kHz 逻辑游标。

已激活的 Web 调试播放器还可读取 `final.audio.handoff`。下表只统计播放器持有的 `AudioBuffer` 数据。无设备回放只验证逻辑事件，不会模拟浏览器缓冲或内存不足。

| 想查什么 | 字段 |
| --- | --- |
| 是否还在交接 | `active` 为真表示旧图仍在。旧图独占的 `outgoingBytes` 加上当前 `bufferBytes` 得到 `combinedBytes`。 |
| 本次切场花了多少内存和时间 | `previousBytes`、`startupBytes` 分别为原播放图和新启动声部所需字节。两图去重后合计为 `stagedBytes`，再计入旧图已分配预热量 `previousPreparedBytes` 并去重得到 `stagedTotalBytes`。`stageMs` 记录音频准备时间。 |
| 有多少素材可复用 | `borrowedClips` 为借用数量。`sharedBytes` 来自旧播放缓冲，`preparedBytes` 来自旧预热队列。 |
| 启动失败后是否仍在原场景 | `retained` 记录本会话因候选音频失败而保留的次数。`rejectedBytes` 给出最近一次失败所需的启动播放缓冲。结合 `generation` 和错误记录定位。 |

启用混音设置后，`final.audio.buses` 给出各路的目标增益，`final.audio.reverb` 给出房间设置。Windows 的 `peak` 与 Web 静音监测的 `sampledPeak` 分别表示逐采样和间歇测量的总线、混响返回峰值，均在总音量之前。`reverb.backend` 在 Web 上可区分 `loading`、`worklet`、`convolution` 和 `off`。回放跳转会恢复控制事件、当前渐变进度和声部位置。快速跳过的区间没有实际混音，滤波记忆和此前的混响尾音不会跨跳转恢复。需要精确判断尾音时请从声源触发前开始连续回放或从头离线混音。
