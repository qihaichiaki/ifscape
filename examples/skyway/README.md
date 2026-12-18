# 云笺驿站 · Skyway

晨间邮路开放了。给灯塔港、花信村和麦风坡各送一封信，顺序由你选。靠近驿站即可投递。三封全送到，就能看见这一趟的邮戳和用时。

**第一次飞，按住右方向键。** 飞邮艇会穿过风环，加速冲向灯塔港。之后往右上去看花，或向右下去找风车。没有倒计时，也可以掉头。

- 用方向键或 WASD 飞行，斜向与直线速度相同。
- 点击驿站或风环会飞到它的中心，途中按方向键就能接管。自动导航走直线，想借风可先点风环再点驿站。
- 顺风时会亮起金色尾迹和剩余风力条。风力耗尽前送达可盖金戳，每次投递都会用掉余下风力。每座驿站只收一次信。
- 使用后的风环会变暗。等 2.5 秒恢复后，离开再穿入便可再次借风。
- 按 R、点击右下方的「重飞」或结算明信片上的「再飞一趟」即可重来。用时从首次起飞开始计算，重开时清零。本例不写玩家存档。

## 运行和复测

Windows 解压后保留 `skyway.exe` 和相邻的 `data` 目录，双击程序。Web 解压后通过本地静态 HTTP 服务打开 `index.html`。首次按键或点击后浏览器才会播放声音。

源码版在若境引擎根目录运行下列命令。

```powershell
python ifscape.py run skyway
python ifscape.py run skyway -p web
python ifscape.py test skyway --headless --json
python ifscape.py test skyway -p web --json
python ifscape.py inspect skyway --script gust.json --select /state/entities/wind1 --select /state/entities/cape --json
```

| 回放 | 关注点 |
| --- | --- |
| `gust.json` | 从开局按住 RIGHT 70 步。保留进入首环、首次加速、位置分歧与送达的快照 |
| `win.json` | 用方向键依次送往灯塔港、花信村、麦风坡。默认规则下预期第 348 步收到三枚金戳 |
| `guide.json` | 点击灯塔港，键盘接管并折返。核对风环冷却、再次提速与避免重复送信 |
| `restart.json` | 绕开风环普通送达，停留后用 R 重开 |
| `speed.json` | 飞行中把 `/config/speed` 从每秒 240 像素调到 300，下一步即生效 |

## 试改一处规则

玩法完全由 Lua 驱动。入口 `assets/scripts/main.lua` 负责导航、借风和投递。布景与实体位置在 `scenes/postroad.json`，`assets/scripts/panel.lua` 负责绘制。查看 `/state/entities/pilot`、`/state/entities/wind1` 和 `/state/entities/cape` 可分别看到飞邮艇、首个风环和灯塔港的玩法状态。

1. 先用默认规则执行 `gust.json`。记录第 62 步的 `postmark` 快照，或在开局暂停后按住 RIGHT 单步推进。
2. 在开发副本的 `assets/scripts/rules.lua` 中，把 `boostTicks = 75` 改为 `boostTicks = 18`。重载脚本后从第 0 步重放同一份输入。Web 若改的是磁盘上的文件，先构建更新资源包，再在原页调用 `await ifscape.refresh()`。
3. 对照下表的预期结果。风环从穿入后的下一步开始加速，最后一次加速移动仍有资格盖金戳。送达会消耗剩余风力。
4. 把数值改回 75，重载并重跑完整套件。`win.json` 和 `guide.json` 按默认时长断言，改规则时只需用 `gust.json` 比较两版。

| 快照与帧号 | 75 步 | 18 步 |
| --- | --- | --- |
| `gust` · 36 | x = 296，获得 75 步风力 | x = 296，获得 18 步风力 |
| `firstDifference` · 55 | x = 448 | x = 444 |
| `postmark` · 62 | x = 504，灯塔港收到金戳 | x = 472，尚未到站 |
| `received` · 70 | x = 536，共一枚金戳 | x = 504，刚完成普通投递 |

`/config/speed` 每步读取。运行时临时调整不会回写 `game.json`。重开会重建游戏进度，修改脚本后要重载才能采用新规则。

## 原创素材与许可

所有 PNG、四帧飞邮艇动画和四段提示音均由本项目代码生成，未使用外部插画、模型或采样。原创内容留作若境本地示例，对外授权由项目所有者决定。游戏文字由引擎以 Noto Sans SC 绘制，字体按 SIL Open Font License 1.1 授权，许可见引擎的 `licenses/NotoSansSC.txt`。

`art/clouds.py` 绘制晨光、云海和航线，`art/stations.py` 绘制驿站与风车，`art/post.py` 绘制飞邮艇、风环和邮票，`art/inks.py` 提供共用图元。`art/generate.py` 用谐波、包络和固定种子的滤波噪声合成 22,050 Hz 单声道 PCM16 音效。运行游戏无需重新制作素材。

在引擎根目录使用 Python 3.14.3 和 Pillow 12.2.0 可逐字节复核 17 份成品。带 `--check` 时在内存里比较，去掉该参数会更新缺失或不一致的成品。

```powershell
python -B examples/skyway/art/generate.py --check
```
