# 声音与回放

把可循环的单声道或立体声 PCM WAV 放在 `assets/` 下，将常用路径加入 `game.json` 的 `preload`。首次播放也会同步加载。每份素材解码成一份 48 kHz 立体声浮点 PCM，每分钟约 22 MiB，另计源文件和浏览器缓冲。长曲目需预留内存，当前整段解码。Web 玩家首次按键或点击后才有声音。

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
