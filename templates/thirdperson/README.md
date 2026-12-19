# 云桥信使 · Sky Courier

操纵邮差机器人，穿过升降闸，搭渡舟去海上邮局。这个单关卡工程用 Lua 编写，
支持 Windows 和桌面浏览器，配好了键鼠、手柄和回放。

在若境中心选「新建工程 → 示例工程 → 云桥信使」，用自己的名称创建副本。
进入 Studio 后按 **F5**，点击游戏画面开始。**F8** 可暂停并标记，**Shift + F5** 停止。

![云桥信使起点实机图](cover.png)

## 第一趟投递

沿台阶向前收取第一封飞信。跑到金线时**按住跳跃**，越过潮沟。
走近左侧金铃，敲铃升闸，在门后收取第二封。踩上青色渡舟的罗盘，
它会自动起航，靠岸后继续前进。收完第三封，站在红色邮筒的正面投递。
落水会回到最近的停靠点，保留已收的信和开启的闸门，松开方向和跳跃后可再次助跑。

| 操作 | 键鼠 | 标准手柄 |
| --- | --- | --- |
| 跟随视角移动 | WASD 或方向键 | 左摇杆 |
| 跳跃，提前松开可小跳 | 空格 | A |
| 敲铃、投信 | F | X |
| 转动镜头 | 鼠标左键拖动，Q / E 水平转动 | 右摇杆，LB / RB 水平转动 |
| 镜头朝向航线 | C | 按下右摇杆 |
| 按住隐藏界面 | H | BACK |
| 从头开始 | R | START |
| 投递完成后再来一趟 | 空格 | A |

## 第一次修改

先在 `game.json` 把 `config.crossing.ferryTicks` 从 150 改为 210，重新运行。
世界每秒推进 60 步，渡舟会从 2.5 秒一趟变成 3.5 秒。角色跟随平台，
镜头的侧移和界面进度环都读取同一个 `voyage`。恢复 150 后再运行原回放。

| 想改什么 | 从哪里开始 |
| --- | --- |
| 跑速、刹车、空中转向 | `game.json` 的 `config.motion` 下调节 `speed`、`brake` 和 `airAccel` |
| 跳跃容错 | `jump` 是向上的初速，`cut` 控制松键截断，`coyote` 设置走出边缘后还可起跳的步数，`buffer` 设置着陆前可提前按键的步数 |
| 跟随镜头 | `config.view` 下的 `distance`、`pitch`、`turnSpeed` 和 `recovery` 控制臂长、俯角、转速和避障后恢复 |
| 双脚贴合台阶 | `assets/scripts/pilot.lua` 中的 `boot` 声明关节名和鞋底尺寸，`landFeet` 调用 `c.footing3D` 计算姿势。观察 `footCount`、`drop` 和 `actor.feet` 区分视觉补偿与碰撞位置 |
| 岛屿、灯塔和光照 | 在 Studio 移动 `scenes/main.json` 中的实体。低配置可先把 `environment.samples` 从 4 调成 1 |
| 渡舟路线和复活点 | `ferry` 和 `dock` 是起点与终点，`islandSpawn` 和 `harbourSpawn` 要放在对应平台表面 |
| 输入和声音 | `assets/scripts/main.lua` 绑定操作，`pilot.lua` 管步声和镜头，`course.lua` 管交互反馈，`config.music` 调音乐音量 |
| 流程与提示 | `course.lua` 的 `progress` 决定阶段和下个目标，`hud.lua` 负责指路和操作提示 |

场景以米为单位，Y 向上，初始路线朝负 Z。模型缩放和 `body3d.size` 分别设置，
改平台尺寸时请一起改碰撞体。实体类别使用位值 1、2、4，依次表示实体障碍、
只阻挡相机的物件、飞信感应区。角色查询掩码为 5，镜头为 3。

每步先在 `update` 移动闸门和渡舟，再在 `afterPhysics` 用 `c.character3D`
查询更新后的世界，检查 `actor.sensors`，混合骨骼动作，并用 `c.cameraBoom` 避障。
`c.state` 保存可观察的角色、镜头和关卡进度。收信、升闸、开航、救援和投递
会分别发出 `collected`、`gateOpened`、`departed`、`rescued`、`delivered` 事件。

## 运行与验证

在工作包目录打开 PowerShell，令 `$game` 指向新工程目录。源码开发时可在引擎根目录把
`.\Ifscape.Cli.exe` 换为 `python ifscape.py`。

```powershell
$game = 'D:\dev\ifscape_games\Projects\我的邮局'
.\Ifscape.Cli.exe run $game
.\Ifscape.Cli.exe run $game --platform web
.\Ifscape.Cli.exe test $game
.\Ifscape.Cli.exe test $game --platform web
.\Ifscape.Cli.exe inspect $game --script finish.json --select /state/letters --select /state/phase
```

`tests/finish.json` 沿默认路线投递，最后应得到 3 封信和 `won`。
`retry.json` 演示手柄落水重试及通关重开，`orbit.json` 检查绕转、闸门遮挡与镜头恢复。
调整关卡或手感后，先观察 `/state/actor/floorId`、`/state/stage`、`/state/view/length`，
再按新的步数更新输入和断言。下面的命令可对比早跳和晚跳的落脚点。

```powershell
.\Ifscape.Cli.exe timing $game --script finish.json --key SPACE --early 12 --late 12 --at 185 --select /state/actor/floorId
```

## 重做模型、动作或音乐

工程自带生成好的 22 个 GLB 和 7 个 WAV，运行时无需制作工具。
`art/courier.py` 生成机器人骨架、足部轨迹和六段动作，`station.py` 生成建筑与道具，
`sky.py` 生成飞艇和海鸥，`chimes.py` 合成原创船歌《Letters on the Wind》和音效。
修改制作源后用工作包内的 Python 核对资源。

```powershell
.\Runtime\python.exe -B "$game\art\bake.py" --engine .\Engine --check
```

也可在源码根目录运行 `python "$game\art\bake.py" --engine . --check`。
去掉 `--check` 会覆盖脚本列出的同名模型和声音。请先备份手工修改过的成品。
场景、玩法、回放和封面独立维护。`cover.png` 来自起点隐藏界面的实机画面。

角色、场景、动作与声音均为若境原创，供本地体验，其他用途由项目所有者授权。
界面沿用引擎内的 Noto Sans SC，字体声明见引擎 `licenses/NotoSansSC.txt`。
