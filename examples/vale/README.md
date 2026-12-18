# 风铃谷 · Bells of the Vale

穿过云海，把失落的风声带回山谷。你是背着邮包的小狐狸阿栎，沿木桥拜访三座风塔，也可以张开纸翼，从浮岛边缘抄近路。

## 第一次出发

Windows 包解压后，保持 `vale.exe` 和 `data` 文件夹相邻，双击 `vale.exe` 即可出发。Web 包解压后通过静态 HTTP 服务器访问 `index.html`，首次点击或按键后开启声音。

在源码仓库中，运行 `python ifscape.py run vale` 启动 Windows 版，或用 `python ifscape.py run vale -p web` 在浏览器体验。

1. 按 Enter 启程。沿路走到中央圆形广场，沿三条木桥分别去往西侧的枫铃、北侧的雪铃和东侧的潮铃。
2. 在塔前按 E 敲铃，次序由你决定。小地图上的勾表示风声已收集。重复敲同一座塔可以再听一次。
3. 回到中央岛北侧的云门，靠近发光圆环按 E。按你敲铃的顺序奏响三音。上方显示顺序，按数字 1、2、3 或点击对应的铃。奏错后可以原地重试。
4. 选做挑战是找到全部九片金羽。小地图上的金点会指路。每片金羽补满风力，集齐后滑翔时间增加四分之一。

| 操作 | 键鼠 |
| --- | --- |
| 移动 | WASD 或方向键，方向随镜头变化 |
| 滑翔 | 移动时按住空格或 Shift。风力耗尽后松开，落地恢复后再按 |
| 环视与缩放 | 右键拖动或按 Z / X 转向，滚轮缩放，C 回正 |
| 交互 | E 或点击下方操作提示 |
| 暂停与继续 | Esc 或 P。暂停时按 R 返回标题 |
| 旅人手册 | 标题界面按 H |
| 界面与声音 | Tab 显隐游玩界面，M 切换静音 |
| 结算 | Enter 或 R 再次启程，Esc 返回标题 |

滑翔时只要往前飞就能跨过岛间的短距离。掉出岛缘后，云朵会把你送回上次安全落脚的位置，已收集的风声和金羽都会保留。游戏在本机记录最快用时和静音选项。

## 快速验证

```powershell
python ifscape.py validate vale --json
python ifscape.py test vale --headless --json
python ifscape.py test vale -p web --json
python ifscape.py test vale --script visual/album.json --json
python ifscape.py test vale -p web --script visual/album.json --json
python ifscape.py inspect vale --script feathers.json --select /state --json
python ifscape.py screenshot vale --script shortcut.json --out .local/reports/local/vale-landing.png
```

普通测试遍历 `tests/*.json`。图像回放要单独指定脚本，使用真正的 OpenGL 或 WebGL 2 绘制。查看测试报告的 `cases[].report` 和 `cases[].captures` 定位详情与截图。改动资源后请等待增量构建完成，再使用 `--no-build`。

| 回放 | 核心检查 |
| --- | --- |
| [journey](tests/journey.json) | 潮、枫、雪，验证实体碰撞、鼠标敲铃、错音重试、胜利、重开及存档 |
| [feathers](tests/feathers.json) | 枫、潮、雪，全九羽，零救援通关 |
| [shortcut](tests/shortcut.json) | 离桥滑翔，飞越空隙并落在东岛 |
| [lookout](tests/lookout.json) | 桥头镜距、贴塔环视、回正、低垂松枝 |
| [wind](tests/wind.json) | 鼠标菜单、暂停冻结、隐藏按钮、滑翔恢复、静音、云朵救援 |
| [drag](tests/drag.json) | 同一逻辑帧内完成右键按下、转向和松开，检查镜头角度 |
| [visual/album](tests/visual/album.json) | 骨骼和阴影绘制统计、六种界面和场景截图。`vale_vista` 展示无界面的雪岛航线 |
| [stress](tests/stress.py) | 生成长时间操作、跌落、救援和重开的回放。发行验收脚本会自动执行 |

`/state` 提供阶段、用时、铃序、金羽、风力、救援、动画等游戏数据。`/entities/player` 是物理主体，`/entities/courier` 是子级蒙皮角色，`/camera3d` 记录相机，`/contacts` 记录碰撞，`/resources/gpu/stage` 记录有图形环境时的网格与骨骼统计。摄影机状态和塔前互动可从 [lookout](tests/lookout.json) 的两个命名快照比较。

## 改动入口

- [game.json](game.json) 控制行走与滑翔速度、风力恢复、互动距离、镜距和音量。试调参数可运行 `python ifscape.py inspect vale --set /config/glideSeconds=2.5 --select /config`。
- [src/vale.cpp](src/vale.cpp) 组织流程、合奏、存档及状态输出。[movement.cpp](src/movement.cpp) 处理第三人称移动、跟拍、碰撞后检查与骨骼切换。[scenery.cpp](src/scenery.cpp) 驱动鸟群、气球、铃和粒子。[interface.cpp](src/interface.cpp) 负责界面、定位标记和小地图。
- [art/layout.py](art/layout.py) 是岛屿、桥梁、塔、树和金羽的共同坐标源。[art/scene.py](art/scene.py) 生成 [scenes/main.json](scenes/main.json)。长期调整地图时应改生成器，同步重建几何、碰撞和场景。
- 角色由 [courier.py](art/courier.py) 建模和绑定，五段动画为 `idle`、`run`、`glide`、`chime`、`celebrate`。模型使用右手坐标系，Y 向上，朝向 −Z，单位为米。[mesh.py](art/mesh.py) 和 [gltf.py](art/gltf.py) 可独立复用。
- [landscape.py](art/landscape.py)、[trees.py](art/trees.py)、[architecture.py](art/architecture.py)、[bells.py](art/bells.py)、[horizon.py](art/horizon.py) 生成地形、植被、建筑、乐器、远景和纸翼。[ornaments.py](art/ornaments.py) 绘制 UI 与粒子贴图。[sound.py](art/sound.py) 以振荡器和滤波噪声合成 40 秒循环曲和音效。

## 再生成素材

游戏自带可直接构建的 GLB、PNG 与 WAV。重新创作时使用 Python、NumPy、Pillow。复现测试使用 Python 3.14.3、NumPy 2.4.4、Pillow 12.2.0。几何、美术、乐曲及音效由本项目生成。标题字形使用仓库中的 Noto Sans SC，授权见 [SIL OFL 1.1](../../licenses/NotoSansSC.txt)。

```powershell
python examples/vale/art/generate.py --check --scene
python examples/vale/art/generate.py --output .local/build/vale/art-preview --scene
python examples/vale/art/generate.py --scene
```

第一条命令在临时目录重建并逐文件比较 SHA-256。第二条写入独立空目录。第三条直接更新项目资源和场景，会覆盖对生成文件的手工修改。只重建某一类素材可直接运行对应脚本，例如 `python examples/vale/art/courier.py`。库版本与字体变化可能改变文件字节。

## 边界

此示例面向桌面键鼠。岛面和桥面用平面足迹判断支撑，角色刚体关闭重力，飞行和坠落由游戏规则控制。树干、灯柱、护栏和塔体有碰撞，小石块与花草仅作装饰。贴近障碍时相机会缩短距离，极近处可能短暂俯视或被枝叶遮挡，可按 C 回正。关卡约定三座风塔，合奏和小地图逻辑属于本游戏。

更多构建、部署和回放参数见 [命令行指南](../../docs/reference/cli.md) 与 [数据契约](../../docs/reference/contract.md)。
