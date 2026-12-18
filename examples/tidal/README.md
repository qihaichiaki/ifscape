# 潮汐花园 · Tidal Garden

五朵莲花连在同一条潮渠上。轻点任意一朵，它和左右两朵会同时开合。每潮的目标都是让五朵花一起盛开。试着先把鼠标移到花上，看哪些池子泛起金色光环。

| 操作 | 效果 |
| --- | --- |
| 点击花或编号，或按 1 到 5 | 让潮水从这朵花出发。编号从最上方开始，顺时针排列 |
| 点击中央晶石或按 H | 高亮一条最短解的下一步 |
| Z | 撤销一步。每潮保留最近 32 步，盛开后也能撤销 |
| Enter | 满开后进入下一潮。第三潮结束后重新游玩 |
| R | 回到第一潮并重置场景 |
| M | 开关音乐与音效 |

游戏面向桌面鼠标与键盘。三潮没有倒计时，随时可以重来。关闭后不保留进度。

## 开发与复测

以下命令从支持混合玩法脚本的若境引擎根目录运行。项目在仓库外时，把 `tidal` 换成项目目录。外置项目继续使用自己的 `game.json` 与测试。

```powershell
python ifscape.py run tidal
python ifscape.py run tidal -p web
python ifscape.py test tidal --headless --json
python ifscape.py test tidal -p web --json
python ifscape.py inspect tidal --script visual/pulse.json --select /state --json
```

`tests/controls.json` 覆盖指针按下后移开、提示、撤销、静音与重开。`tests/win.json` 用数字键打通三潮。三条解法依次为 1、2、3，接着 2、4、5，最后 1、2、3、4。每潮之间用回车继续。

`src/game.cpp` 根据正交相机投影处理点击与数字键，把本步操作写入 `state.command`。`assets/scripts/main.lua` 接收操作并更新谜题，再由 C++ 的 `afterPhysics` 驱动 16 片独立花瓣、光点、风车、小船和音乐。`draw` 只绘制界面。每个莲池对应的玩法状态在 `/state/entities/lotus1` 到 `/state/entities/lotus5`。关卡、开花数、步数及最近一次传播掩码分别在 `/state/tide`、`/state/opened`、`/state/moves` 和 `/state/lastPulse`。

## 把一条潮渠改成单向

在独立项目副本中找到 `assets/scripts/rules.lua` 的条件分支。

```lua
if source == 1 and target == 5 then return true end
```

把这一行的 `true` 改成 `false`，让 1 号池只带动自己与 2 号池，5 号仍能带动 1 号。用脚本重载读入改动，或重新运行项目。回到第一潮，从场景第 0 帧按一次 1，观察第一步。

| 第 1 帧状态 | 原规则 | 单向潮渠 |
| --- | --- | --- |
| `/state/lastPulse` | 19 | 3 |
| `/state/board` | 22 | 6 |
| `/state/opened` | 3 | 2 |
| `/state/entities/lotus5/open` | true | false |
| 从开局使五朵满开的解法 | 1、2、3 | 1、5 |

`board` 的最低五位对应 1 到 5 号池，开花为 1。初始值 5 表示 1 与 3 已开。两版都能用 `tests/visual/pulse.json` 在相同种子下保存第 1 帧的 `pulse` 快照并看到第 30 帧的花瓣。改动后单独运行 `python ifscape.py test tidal --script visual/short-channel.json --json` 验证单向传播，再恢复原规则运行普通套件。默认回放对原规则有精确断言。

`game.json` 的 `config.opening` 是第一潮开局位图，在游戏启动时读取。`flowerFrames` 是花瓣开合的步数，范围 2 到 150。`volume` 是主音量，范围 0 到 1。后两项修改运行时配置后从下一步生效。修改花瓣快慢不改变逻辑上的开花时刻。

## 原创素材与许可

`art/lagoon.py` 生成浅海、分层小岛、灯塔、风车和帆船。`art/bloom.py` 生成莲花骨骼、承露池和潮泉。`art/media.py` 绘制图标，用振荡器、包络和滤波噪声合成 24 秒循环音乐与音效。所有造型、美术和音乐均为本项目程序化创作，未引入外部模型、贴图或录音采样。项目自身内容沿用若境项目的许可安排，未另授开源许可。界面字形使用引擎提供的 Noto Sans SC，适用 SIL OFL 1.1。第三方声明见引擎的 `licenses/` 和玩家包的 `LICENSES/`。

游戏成品素材已就绪。重制时从引擎根目录运行下列命令，依赖项目内的 `toolchain/assets`、NumPy 和 Pillow。外置项目可把命令中的脚本路径换成实际位置。

```powershell
python examples/tidal/art/generate.py --check
python examples/tidal/art/generate.py
```

第一条在内存里重建并对比 SHA-256，第二条会覆盖自动生成的场景及资源，保留手写的 Lua、C++ 与回放。也可加 `--output 新目录` 单独导出素材。
