# 声音事件库与分层配乐

角色踏上格栅时，可以让地面的材质决定脚步音色。进入大厅后，让同一段打击乐在战斗中渐强，探索时回到静音，始终跟着旋律走。把素材、变体和混音参数写进一个 `.sound.json` 文件，游戏只需发出动作和场景信号。

## 做一个能听出材质的房间

在工程的 `assets/hall.sound.json` 保存下列内容，按项目中的实际文件名替换路径。准备两组干声脚步、一声清亮提示和两段同速、同长、首尾衔接的音乐。把库路径加入 `game.json` 的 `preload`。引擎会按路径去重并一同加载库引用的音频。

```json
{
  "version": 1,
  "events": {
    "step": {
      "files": ["assets/stone1.wav", "assets/stone2.wav", "assets/stone3.wav"],
      "gain": [0.28, 0.37], "rate": [0.95, 1.05], "send": 0.42, "cooldown": 3,
      "surfaces": {
        "grate": {"files": ["assets/metal1.wav", "assets/metal2.wav"], "send": 0.32}
      }
    },
    "guide": {
      "files": "assets/glass.wav", "bus": "dialogue", "gain": 0.42,
      "range": 24, "panScale": 0.68, "send": 0.25, "cooldown": 60
    }
  },
  "scenes": {
    "hall": {
      "fade": 0.5,
      "layers": {
        "melody": {"slot": 0, "file": "assets/hall.ogg", "gain": [0.55, 0.4]},
        "drums": {"slot": 1, "file": "assets/drums.ogg", "gain": [0, 0.42]}
      }
    },
    "landing": {
      "layers": {"melody": {"slot": 0, "file": "assets/hall.ogg", "gain": 0.3}}
    }
  }
}
```

把过道实体的属性设成 `"properties": {"surface": "grate"}`。下面的 Lua 脚本用按键模拟落脚和战斗变化。制作角色时，把 F 的处理移到落脚标记处，将 `"bridge"` 换成[角色控制器](character3d.md)返回的 `floorId`。

```lua
return {
    start = function(c)
        c.soundBank("assets/hall.sound.json")
        c.reverb({gain=.6, decay=2.8})
        c.prepareSoundScene("hall")
    end,
    update = function(c)
        if c.pressed("F") then c.cue("step", {floor="bridge", emitter="hero"}) end
        if c.pressed("G") then
            local wall = c.soundOcclusion(2, 1, -4, .15)
            c.cue("guide", {position={2, 1, -4}, occlusion=.3*wall})
        end
        if c.pressed("H") then
            c.soundScene("hall", 0)
            c.soundLayer("drums", .12, .3)
        end
        if c.pressed("C") then c.soundScene("hall", 1, .4) end
        if c.pressed("L") then c.soundScene("landing") end
        if c.pressed("X") then c.stopSoundScene(.6) end
        if c.pressed("I") then c.state.audioCheck = c.soundInfo() end
    end
}
```

首次按 H 可听见旋律。按 C 加入鼓点，再按 L 走出大厅。旋律在原位置继续，鼓点淡出。F 由地面决定脚步，G 从世界坐标发出一次带遮挡的提示。按 I 把当前选择和跳过原因存进可观察状态。浏览器需要玩家先按键或点击才能输出声音。

## C++ 游戏接入

将 `ifscape::SoundBank` 作为游戏实例成员。C++ 可以建立多个库，Lua 每个脚本会话有一个当前库。各库独立保存选样与冷却状态，共享会话的音频资源和 16 个循环槽。给同时播放的系统分配互不重叠的槽位。

```cpp
#include <ifscape/soundbank.hpp>

struct HallAudio {
    ifscape::SoundBank bank;

    void start(ifscape::Context& c) {
        bank.load(c, "assets/hall.sound.json");
        bank.prepare(c, "hall");
    }

    void contact(ifscape::Context& c, const std::string& floor, bool right) {
        bank.play(c, "step", {.floor=floor, .emitter="hero", .pan=right ? .12f : -.12f});
    }

    void guide(ifscape::Context& c, ifscape::Vec3 where) {
        if (bank.play(c, "guide", {.position=where, .occlusion=.3f*c.soundOcclusion(where)}))
            c.state["guideGain"] = bank.lastGain();
    }
};
```

| Lua 调用 | C++ 调用 | 用途 |
| --- | --- | --- |
| `c.soundBank(file)` | `bank.load(c, file)` | 按当前场景种子载入库并重置选样历史 |
| `c.cue(id, opts)` | `bank.play(c, id, opts)` | 播放一次，返回是否已向音频后端提交 |
| `c.prepareSoundScene(name)` | `bank.prepare(c, name)` | 每条不同的音轨预热一次 |
| `c.soundScene(name, intensity, fade)` | `bank.scene(c, name, intensity, fade)` | 切换场景或调整强度 |
| `c.soundLayer(name, gain, fade)` | `bank.layer(c, name, gain, fade)` | 单独改变当前场景一层的目标增益 |
| `c.stopSoundScene(fade)` | `bank.stop(c, fade)` | 淡出当前场景占用的循环槽 |
| `c.soundInfo()` | `bank.inspect()` | 按需构造当前库的摘要 |

C++ 还可以用 `bank.define(c, manifest)` 从内存中的 `ifscape::Json` 建库。`bank.lastGain()` 返回上一次 `play` 提交给总线前的增益，含位置衰减、随机变化和调用者倍率。跳过时为 0。这个值适合在对话响起时压低伴奏，实际波形峰值需查看混音报告。需要在同一会话中丢弃或移动覆盖一个正在播放的库时，先调用 `stop`。

## 设计事件

* 每个事件的 `files` 是一条音频路径或 1 至 64 条互异路径组成的数组。默认 `mode` 为 `"shuffle"`，洗牌后逐个播放。多于一条素材时，下一轮的第一条也会避开上一轮的最后一条。`"sequence"` 按数组顺序循环，适合成对的呼唤与回应。
* `gain` 是 0 至 1 的增益，`rate` 是 0.25 至 4 的速度和音高倍率，默认都为 1。可以给一个常量或递增区间。每个事件和材质分支独立抽取，选样顺序和音色变化分开计数。修改增益、插入其他事件或跳过一次请求都不会打乱下一步的素材，也不消耗游戏随机数。
* `surfaces` 中每个材质分支要写自己的 `files`，其余字段默认继承基础事件。调用时的 `surface` 优先于 `floor` 实体上的 `properties.surface`。没有匹配的材质时播放基础组。未知的非空材质会在报告中标记 `fallback`。
* `cooldown` 是 0 至 36,000 个模拟步，默认 0。相同事件与 `emitter` 共用冷却，不同角色可同时发声。省略 `emitter` 时按事件全局计算。每库最多保存 1,024 组同时生效的冷却。
* 调用参数 `position` 是一次性的世界坐标。空间距离在 `range` 米内平滑衰减，默认 18，可设 0.001 至 1,000,000。`panScale` 为 0 至 1，默认 1，减小它可以让远侧耳朵仍听到重要提示。[耳机模式](audio.md#用耳机辨别方位)下它还会收窄左右方位。设为 0 或省略位置时按普通立体声播放。
* 调用参数 `gain` 为 0 至 4 的乘数，`rate` 为 0.25 至 4 的乘数，`pan` 是 −1 至 1 的声像偏移。最终增益限制在 0 至 1，最终速度在 0.25 至 4。`occlusion` 是 0 至 1 的遮挡量，由游戏按需采样。`bus` 与 `send` 在库内控制总线和房间发送量，参见[声音与回放](audio.md)。

## 设计音乐与环境

每个声层有一个独立的 `slot`，取 0 至 15。默认事件送入 `effects`，声层送入 `music`。可改用 `dialogue` 或 `ui`。声层的 `gain` 既可固定，也可写成 `[平静时, 紧张时]`，强度在 0 至 1 之间线性插值，允许递减。`rate` 在声层中是固定数值。把增益调到零仍然消耗声部并保持进度。

切换时，同槽同文件保留播放位置。需要重起时在新层写 `"restart": true`。同槽不同文件交叉淡变，下一场景没有的槽淡出。`fade` 单位为秒，范围 0 至 60。进入场景默认使用库中配置，未配置则为 0.4 秒。强度变化与单层调整默认 0.08 秒，停止默认 0.18 秒。单独调层后，下一次 `soundScene` 会重新计算该场景各层。相同目标不会每帧重置渐变。

每槽最多保留一条淡出尾音。退出时已从前一场景移除的声层会完成先前的淡出。需要保留节拍时，导出同起点、同长度、同采样率的声部，提前预热后同一模拟步启动。引擎按控制指令推进，浏览器没有跨声层采样级起拍保证。

## 验收和修复

```powershell
python ifscape.py validate .\MyGame
python ifscape.py inspect .\MyGame --script walk.json --track-audio --mix-audio
python ifscape.py study .\MyGame --script walk.json --at 0,60,120 --wav
```

1. `validate` 在 `soundBanks` 下列出每个库、事件的变体和材质数、场景的槽位、去重媒体及源文件字节数。`webBufferBytes` 估算播放时的立体声缓冲，`prepareBytes` 统计要预热的分页曲目。超过 32 MiB 时检查该场景的 `warnings`。静态检查读取容器头和末页，完整解码与校验在玩家中执行。
2. `audioEvents` 保留原始 `play`、`loop`、`stopLoop` 和 `prepare` 指令，库发出的指令还携带 `soundBank`、`cue`、从 1 开始的 `variant`，或 `soundScene` 与 `soundLayer`。`soundInfo().skipped` 统计静音、距离、冷却和容量跳过次数。`last.reason` 给出最近请求的结果。`study --wav` 可在 Windows 听取实际混音。
3. 先修改增益或材质配置，再运行数据重载。媒体路径和字节不变时可以复用已解码片段。换文件会重新比较整个预载集合。错误的库、音频或冲突槽位会拒绝候选会话，旧会话仍可使用。修改库文件后要重载会话，同一会话的文档读取有缓存。

文件路径必须位于工程 `assets/`，以斜杠分隔并保持磁盘大小写。每条路径最多 240 个 UTF-8 字节。库后缀固定为 `.sound.json`，只允许直接引用 WAV 或 Ogg Vorbis。单库文件上限 1 MiB，最多 512 个事件、每事件 64 种材质、128 个场景、合计 4,096 处媒体引用。名称最长 96 个 UTF-8 字节。未知字段、重复键、同组重复变体和同场景循环槽冲突均会报错。
