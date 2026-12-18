# 汐光游记 · Tidekeeper

带领一只佩玉的小鳐鱼沿海底古城东行，收回九颗汐光珠。初潮湾、鸣珊街和海月庭各有三颗。收齐本章的珠子后，游入海月门的发光圆心。漏掉的珠子可以回头取，屏幕边缘的金色箭头会指向画面外的目标。

## 直接游玩

Windows 包解压后，保持 `data` 文件夹和 `tide.exe` 相邻，双击启动。Web 包将解压目录放到静态 HTTP 服务器，通过浏览器访问 `index.html`。进入后按 Enter 或点击“开始旅程”。浏览器在首次交互后播放声音。

| 操作 | 按键或鼠标 |
|---|---|
| 游动 | WASD 或方向键，也可以按住鼠标左键跟随指针 |
| 冲刺 | 空格、Shift、右键或右下角的冲刺按钮 |
| 暂停和继续 | Esc、P，或点击右上角暂停图标 |
| 静音和恢复 | M 或点击扬声器 |
| 隐藏或恢复界面 | 游玩时按 Tab |
| 再试 | 失败后按 Enter 重试本章，通关后按 Enter 再游一次 |
| 从头开始 | 游玩、暂停或结算时按 R |

避开粉色水母的发光伞盖。冲刺能穿过水母，遇到石柱仍会停下。右下角的能量条亮满后可以再次冲刺。受伤后会短暂无敌，通过海月门最多回复一颗心。没有倒计时。重试本章保留已用时间并重置本章珠子，暂停不计时。

最快通关用时和静音偏好会保存在本机。浏览器记录按来源隔离，域名、协议或端口改变后可能看不到之前的数据。

## 在引擎源码中开发

以下命令在若境引擎根目录执行。构建和依赖准备方法见引擎快速开始。

```powershell
python ifscape.py run tide
python ifscape.py run tide -p web --port 8174
python ifscape.py validate tide --json
python ifscape.py test tide --headless --json
python ifscape.py test tide -p web --json
python examples/tide/tests/browser_input.py .local/build/tide/web/bin
python examples/tide/tests/stress.py | python ifscape.py run tide --script - --headless
python ifscape.py inspect tide --script visual/reef.json --select /state --select /entities/player/position
python ifscape.py run tide --script visual/gallery.json --render
python ifscape.py screenshot tide --script win.json --name tide_victory
python ifscape.py benchmark tide --script visual/reef.json --render --frames 600
```

- `game.json` 控制游速、冲刺时长与冷却、受伤保护和音量。时长参数按每秒 60 个逻辑帧计。改动速度或关卡后需要复核操作回放。
- `scenes/sea.json` 定义预制体、关卡、障碍和巡游轨迹。每章列出三颗汐光珠和一扇门。水母位移是 `travel × sin(phase + rate × 秒)`，全局 `jellyRate` 可调整巡游速度。
- `src/journey.cpp` 处理输入、通关条件、碰撞反馈、记录和状态导出。`scenery.cpp` 处理视差、镜头、动画与特效。`hud.cpp` 负责界面。
- `art/README.md` 记录生成脚本与字形许可。游戏随附全部成品图像及 WAV，无需在打包前重新生成。

检查时先看 `/state/phase`、`/state/target`、`/state/pearls`、`/state/hearts` 和 `/state/ticks`。碰撞根在 `/entities/player`，动画姿态在 `/entities/ray/sprite/frame`。目标与阶段由玩法实时计算。调整游速可在命令中加入 `--set /config/speed=240`。

`tests/win.json` 只用键盘输入完成三章，保留胜利画面。`tests/pointer.json` 全程使用鼠标通关，随后验证重开、返回菜单和最快纪录。另四组测试覆盖暂停、单步、石柱阻挡、冷却、回头取珠、受伤和失败重试。画面回放放在 `tests/visual/` 中，按需单独执行。

`tests/browser_input.py` 通过临时 HTTP 服务和 Playwright 打开普通游玩页面，直接发送浏览器键鼠事件。它验证左右键同时按下、按住 Ctrl 时松开方向键、缩放后的按钮、声音激活和跨刷新偏好。可传入解压后的 Web 目录，用 `--browser` 指定 Chrome 或 Edge 可执行文件，用 `--report` 保存检查明细。测试使用独立浏览器上下文。

`tests/stress.py` 生成 960 段可重复的随机按键，混合急转、冲刺、暂停与重开。每 30 段检查角色位置、生命、珠子数和粒子数。生成端用 `--seed` 切换按键序列，运行端用 `--seed` 切换游戏随机种子。
