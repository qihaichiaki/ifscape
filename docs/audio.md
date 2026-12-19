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
* Web 用 Web Audio 输出，播放中的素材各有一份完整的立体声 `AudioBuffer`，同文件多个声部共享。按源采样率播放的 24 kHz 音乐每分钟约 11 MiB。播放缓冲总计上限 192 MiB。分页素材的最后一个声部结束后即解除引用，短音效另保留至多 4 MiB 闲置缓冲。回收时间由浏览器决定。
* Web 的 `prepareAudio` 把分页素材加入单独的 32 MiB 预热队列，满时淘汰最早入队的曲目。每个显示帧至多填充 12 页，约 1 毫秒后会在下一页边界让出执行。创建缓冲和单页解码可能超过这一目标。超过队列容量的单曲不会预热。播放时同步补齐尚未准备的部分，冷启动长曲仍可能产生一帧停顿。对更长的音乐可按乐段分文件。
* 每个 Ogg 文件至多 64 MiB，WAV 至多 128 MiB。分页素材至多 16,777,216 个源帧，其他 WAV 至多同样数量的 48 kHz 输出帧。Ogg 只支持单路、非串接的 Vorbis，拒绝 Opus、校验错误、异常页序与越界长度。循环点位于整个文件的首尾，导出时应消除空白与接缝。

## 让声音跟随动作

例如，飞行速度控制风噪的音量和音高，瀑布在镜头转身后换到耳机另一侧。在 Lua `update(c)` 中更新两个独立槽位。这里的 `speed01` 由游戏更新，取值 0 到 1。

```lua
local speed = c.state.speed01
c.loop(0, "assets/wind.wav", .1 + speed * .2, 0, .75 + speed * .6, .08)
c.spatialLoop(1, "assets/falls.wav", 25, 4, -30, .5, 40)
if c.pressed("E") then c.spatial("assets/bell.wav", 10, 3, -8, .6, 18) end
```

同一槽位反复提交相同路径会保留播放位置。增益、左右平衡和倍率连续过渡。换文件时旧声淡出，新声淡入。每槽最多保留一份淡出尾音。将增益调为零会继续走时，`c.stopLoop(0, .25)` 会用四分之一秒结束并释放这个声源。传入零会立即停掉该槽和尾音。槽位属于当前场景会话，重置或切场时重建。

| Lua 调用与缺省值 | C++ 对应方法 |
| --- | --- |
| `c.prepareAudio(file)` | `c.audio.prepare(file)` |
| `c.play(file, 1, 0, 1)` | `c.audio.play(file, gain, pan, rate)` |
| `c.playOnce(group, file, 1, 0, 1)` | `c.playOnce(group, file, gain, pan, rate)`，每组每步最多一次 |
| `c.spatial(file, x, y, z, 1, 18, 1)` | `c.audio.spatialFromCamera(file, position, c.world.camera3d, gain, range, rate)` |
| `c.loop(slot, file, 1, 0, 1, .04)` | `c.audio.loop(slot, file, gain, pan, rate, rampSeconds)` |
| `c.spatialLoop(slot, file, x, y, z, 1, 18, 1, .04)` | `c.audio.loopFromCamera(slot, file, position, c.world.camera3d, gain, range, rate, rampSeconds)` |
| `c.stopLoop(slot, .12)` | `c.audio.stopLoop(slot, fadeSeconds)` |
| `c.music(file, .5, true, 0)` | `c.audio.music(file, gain, repeat, fadeSeconds)` |
| `c.stopMusic(0)` | `c.audio.stopMusic(fadeSeconds)` |
| `c.volume(gain)` | `c.audio.volume(gain)` |

槽位为 0 至 15，与 32 个短音声部及独立音乐轨分开。声音增益和总音量的范围为 0 至 1。声像从 −1 到 +1，仅衰减另一声道。倍率 0.25 至 4 同时改变音高和速度。渐变时间为 0 至 60 秒。从镜头计算声像时，右方由视线与上方向的叉积确定，音量在正的 `range` 半径内平滑降至零。持续声源的位置和镜头需要随动作重新提交。空间声音采用双声道平衡和距离衰减，前后同距离的音源没有耳廓或遮挡模拟。

## 找到问题发生的那一步

```powershell
python ifscape.py inspect vale --script journey.json --track-audio --mix-audio --report "$env:TEMP\vale-mix.json"
```

Windows 离线混音每步推进 800 个立体声采样帧。`audioMix` 中的 `channelPeaks` 保留截幅前的峰值，`clippedSamples` 统计超限的声道采样数，`overloads` 给出最早 16 个超限步骤。`audioEvents` 记录游戏发出的控制指令，`final.audio.loops` 列出仍在运行的槽位和目标值。重复的相同循环参数会合并。回放最多记录 65,536 条声音指令，长时间采样可降低连续参数的更新频率并采用适度渐变。

Windows 和 Web 的定时回放及 Studio 的跳转都会累积变速段中的进度。Windows 使用分数采样滤波，Web 播放交给 Web Audio。检查事件与起始位置可以跨端对照，设备时钟、采样率和滤波差异仍会影响最终波形。浏览器的定时监测读到的是间歇采样的峰值。

`prepare` 事件也会在无设备回放中记录。它没有声音，Studio 回看不会把预热当作播放。`final.audio` 中 `pagedClips`、`decodedBytes` 和 `decoderBytes` 可以帮助估算常驻内存。`pageFaults` 记录解码失败后输出静音的页数，正常应为 0。Web 还可检查 `bufferBytes`、`idleBufferBytes`、`pendingBufferBytes` 和 `preparedClips`。这些统计反映真实播放环境，自动化跨端比对请使用 `audioEvents` 和 `pace.audioStart` 的 48 kHz 逻辑游标。
