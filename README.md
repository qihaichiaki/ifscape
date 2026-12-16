# Ifscape Engine · 若境引擎

**v0.4.0 开发候选　·　Windows x64 / WebGL 2　·　C++20 / Lua 5.5.1**

若境让玩家在游戏中指出想改的地方，让开发者用同一段输入核对修改。两端共用代码、脚本和素材。工程可以只写 C++、只写 Lua，或把两者用在同一场景里。

**第一次和 AI 做游戏，或刚换了新对话？** 先读[《和 AI 一起用若境做游戏》](docs/COLLABORATION.md)。从新建和续做，到试玩反馈、验收与出包，附可直接使用的对话示例。

**从若境中心开始**　[工作包](tools/desktop/README.md)双击 Ifscape.exe。选择「新建工程」，用名称和父目录创建 2D 或 3D 场景，自动进入 Studio。源码可用 `python ifscape.py hub create "月落 星港"`。管理旧工程前核对[工作区与本机排除范围](docs/WORKSPACE.md)。网页试玩与退出见[会话指南](docs/SESSIONS.md)。

**从平台动作开始**　选择「新建工程 → 示例工程 → 平台动作」，或运行 `python ifscape.py new starlight --template platformer`。按住空格跳上悬台，最后在高处按 X 冲刺。四条按键回放覆盖离台宽限、失误重试和通关。见[模板说明](templates/platformer/README.md)、[二维接口](docs/PLATFORM_2D.md)和[两个外置工程的实践结果](docs/BENCHMARKS.md#practice-040)。

**了解若境的发展方向**　[长期愿景与设计原则](VISION.md) · [引擎成长路线图](ROADMAP.md#milestones) · [下一里程碑 v0.5.0「流光」](ROADMAP.md#engine-050)。

**当前进度**　[v0.4.0 候选](ROADMAP.md#engine-040)独立技术验收有条件通过，创作者已试玩两款游戏。正式发行仍待复查，上一批完整发行物为 v0.3.0。[第五批任务书](plans/v0.4.0.md)保留当时的范围与时间安排。

**从 GitHub 克隆后**　请按[从源码开始](#从源码开始)准备工具链。没有离线依赖包时，选择「在线安装」。文档中指向 `dist/`、`reports/` 和 `reviews/` 的链接需要相应的本地归档，包括早期版本的报告和截图。

早期版本的源码可按标签查看。初次推送前已从历史中移除本地报告，旧文档中的提交号请查[提交号对照表](docs/HISTORY.md)。

[玩家批注指南](docs/FEEDBACK.md)　·　[接手一条反馈](docs/FEEDBACK_CLI.md)　·　[脚本热重载](docs/SCRIPTING.md)　·　[开发与交接](AGENTS.md)

## 打开工作台

在准备好[本机工具链](#从源码开始)的引擎根目录，双击 [Studio.cmd](Studio.cmd) 或运行一条命令。首次编译会慢一些。工作台使用本机浏览器，关闭时在「文件」中选「关闭工作台」。

```powershell
python ifscape.py studio open skyway
```

- **先试一次**　点层级树里的飞邮艇，按 F 聚焦。选择「游戏」，按 F5 后点击画面，按住右方向键。穿过风环后按 F8，回看前几秒。用 I、O、K 指定起点、终点和重点。试着画箭头，再改选目标。操作、缩放、声音和双路复验见 [Studio 使用指南](studio/README.md)。
- **逛 3D 场景**　在场景视口按 V 或点「飞行」，拖动左键转向，WASD 移动，Q 降 E 升，Shift 加速，Esc 退出。通过「编辑 → 快捷键」[调整按键和鼠标操作](studio/README.md#navigation)。
- **换工程**　把工程目录拖到 Studio.cmd，或在「文件」中打开可信工程。若要保留原件，请先生成试玩副本。`python studio/examples.py --dest "新练习目录" --ash "已持有的龙醒工程目录"` 可生成 `Skyway.cmd` 与 `Dragon.cmd`。外置的《灰烬长桥》由项目所有者保管，单独使用内置示例时省略 `--ash`。
- **让 AI 接续**　在右上方启用本机协作，按会话和副本进行[结构化操作](studio/README.md#连接本地-agent)。也能只交付工程、版本和[反馈编号](docs/FEEDBACK_CLI.md)。检查提案时用 `python ifscape.py studio open 原工程目录 --feedback 编号 --proposal 提案工程目录`。
- **找回资料**　「设置 → 文件位置」和 `python ifscape.py paths --json` 共用配置。关联引擎默认使用 `userdata/feedback`、`userdata/saves` 与 `userdata/studio`。换目录不搬旧文件。升级时保留原件和匹配的旧程序，详见[路径说明](docs/LOCATIONS.md)。

## 直接试玩共创

下表链接到本机交付目录。使用 ZIP 时，先完整解压后打开游戏。Windows 需要 x64 和 OpenGL 3.3 Core 驱动。开发体验版使用临时存档，退出时清空。正式游戏不含工作台、反馈采集、录制与控制接口。共创体验版用于 F8 反馈，命令行自动回放使用独立测试宿主。

| 游戏 | 开发体验版 | 正式游戏 | 第一次可以这样玩 |
|---|---|---|---|
| [云笺驿站](games/skyway/README.md) · 2D 纯 Lua | [启动飞艇](dist/v0.3.0/skyway-dev-windows/skyway.exe) | [送信](dist/v0.3.0/skyway-windows/skyway.exe) | 按住右方向键穿过风环，观察第一封信的投递。用 WASD 转向，R 重飞 |
| [潮汐花园](games/tidal/README.md) · 3D 混合玩法 | [启动花园](dist/v0.3.0/tidal-dev-windows/tidal.exe) | [解谜](dist/v0.3.0/tidal-windows/tidal.exe) | 按 1 或点花，观察相邻莲花的变化。H 提示，Z 撤销，五朵全开后按 Enter |

按 **F8** 停在想改的时刻。点一下对象，画框或箭头，写下想法，再点「保存反馈并继续」。**F7** 单步，**F6** 慢放或恢复常速。Windows 默认保存在关联引擎根目录或独立 EXE 旁的 `userdata/feedback`，浏览器下载一个 `.iffeedback.json` 文件。意见只留在本机。转交反馈时保留匹配的引擎和工程。

**浏览器**　从引擎根目录选一条命令。使用桌面 Chrome 或 Edge，首次点击或按键后启声。保持终端开启，用 Ctrl+C 停止服务。正式游戏目录去掉 `-dev`。

```powershell
python ifscape.py serve dist/v0.3.0/skyway-dev-web
python ifscape.py serve dist/v0.3.0/tidal-dev-web
```

只有源码时，准备下文的开发依赖后执行 `python ifscape.py run skyway --dev` 或 `python ifscape.py run tidal -p web --dev`。已有项目保持原 ID，各平台先去掉 `--no-build` 构建一次。升级说明见[更新记录](CHANGELOG.md)。

## 经典合集和外部项目

双击 [Windows 合集](dist/v0.3.0/Ifscape-v0.3.0-Windows/Ifscape.exe) 或 [Play-Web.cmd](Play-Web.cmd)。另一台电脑可取 [Windows ZIP](dist/v0.3.0/Ifscape-v0.3.0-Windows.zip) 或 [Web ZIP](dist/v0.3.0/Ifscape-v0.3.0-Web.zip)。完整保留文件层次。网页游戏通过 HTTP 打开，Wasm 的 MIME 为 `application/wasm`。浏览器存档按来源隔离，换端口也会切换存档。

| 游戏 | 玩法和操作 |
|---|---|
| [汐光游记](games/tide/README.md) | 找回九颗汐光珠，开启海月门。Enter 开始，WASD、方向键或按住左键游动，空格或右键冲刺 |
| [风铃谷](games/vale/README.md) | 拜访三座风塔，奏响云门旋律。Enter 开始，WASD 移动，空格滑翔，E 交互，右键环视，C 回正，数字 1 到 3 奏铃 |
| 星灯回路 · [Windows 单包](dist/v0.3.0/lumenrelay-windows.zip) · [Web 单包](dist/v0.3.0/lumenrelay-web.zip) | 左键转镜，右键撤回，H 提示，数字 1 至 6 选关。由独立验收方制作，源码留在外部，本版用副本重建 |

## 本机交付和复查

- [工作台与游戏实测](reports/v0.3.0/index.html)可离线切换关键帧，查看操作耗时与两端正式包原图。[开发复测说明](reports/v0.3.0/STUDIO.md)、[共创复现](reports/v0.3.0/COCREATION.html)与[双端实机对照](reports/v0.3.0/games.html)附原始数据。独立验收和用户试玩另行记录。
- [Studio 组件](dist/v0.3.0/Ifscape-v0.3.0-Studio.zip)、[源码 ZIP](dist/v0.3.0/Ifscape-v0.3.0-Source.zip)、[离线报告 ZIP](dist/v0.3.0/Ifscape-v0.3.0-Review.zip)、[SHA-256 清单](dist/v0.3.0/SHA256SUMS.txt)与平台包在 `dist/v0.3.0/`。解压离线报告后打开 `COCREATION.html` 或 `index.html`。同一工具链复用下方已校验的开发依赖。
- 发行目录和本版报告仅随本机交付保留。Git 克隆或解压源码后可按[测试流程](docs/TESTING.md)复测。核对完整交付或另行导出见[离线复查](docs/EXPORT.md)。

## 从源码开始

开发主机使用 Windows x64。需要 Visual Studio 的 C++ 桌面开发工作负载、Windows SDK、CMake 3.22+、Ninja、带 pip 的 Python。此版本实测标准 CPython 3.14.3 x64。脚本通过 vswhere 查找 MSVC 和 VS 附带的 CMake / Ninja。浏览器自动化使用本机 Chrome 或 Edge。

**离线安装**　使用 [开发依赖包](dist/v0.1.1/Ifscape-v0.1.1-DevKit-win64-py314.zip) 和 [离线指南](docs/DEVKIT.md)，适合标准 Python 3.14 x64。新解压的源码可直接指向依赖 ZIP 的绝对路径。

```powershell
python tools/devkit.py install dist/v0.1.1/Ifscape-v0.1.1-DevKit-win64-py314.zip
```

**在线安装**　若没有离线包，在源码根执行以下命令。仅做原生开发可省略 `--web`。已安装 Emscripten 时可设置当前终端的 `IFSCAPE_EMSDK`。本机默认代理不可用时可在命令末加 `--direct`，仅影响该次安装。

```powershell
python tools/bootstrap.py --python --web
```

**运行与验证**　可选择任意示例。命令会自动增量构建，在当前终端中执行 `.\ifscape.cmd` 等效于 `python ifscape.py`。

```powershell
python ifscape.py list --json
python ifscape.py build tide --tests --json
python ifscape.py run tide
python ifscape.py run vale -p web --port 8174
```

停止交互运行后，可用以下命令直接检查一次通关。

```powershell
python ifscape.py inspect vale --script feathers.json --select /state/phase --select /state/feathers --json
python ifscape.py screenshot vale -p web --script feathers.json --out reports/local/finish.png
python ifscape.py new firefly --template 2d --title "萤火"
python ifscape.py test firefly --json
```

## 按需阅读

| 目标 | 入口 |
|---|---|
| AI 接手、新建和修改游戏 | [AGENTS](AGENTS.md) · [共同记忆](memory/PROJECT.md) · [CLI](docs/CLI.md) · [C++ API](docs/API.md) |
| 改数据、实时查看或录制 | [场景与回放](docs/CONTRACT.md) · [实时调试](docs/LIVE.md) |
| 编写玩法与核对反馈 | [Lua 接口](docs/SCRIPT_API.md) · [反馈文件与复验](docs/FEEDBACK_CLI.md) · [构建测量](docs/ITERATION.md) |
| 制作模型、动画、图集和声音 | [美术指南与钟摆教程](docs/ASSETS.md) · [实际教程截图](reports/v0.3.0/tutorial/windows-clicked.png) |
| 了解内核和选型 | [架构](ARCHITECTURE.md) · [决策](DECISIONS.md) · [依赖及许可](LICENSES/README.md) |
| 跑测试、重建发布包 | [验证流程](docs/TESTING.md) · [正式导出](docs/EXPORT.md) · [玩法手册](tools/showcase/PLAY.md) |
| 了解版本范围 | [更新记录](CHANGELOG.md) · [已知限制](KNOWN_ISSUES.md) · [开发状态](DEVELOPMENT_STATUS.md) · [后续计划](ROADMAP.md) |

第三方依赖的许可见[来源与许可](LICENSES/README.md)。引擎、示例及其原创内容的对外许可由所有者决定。


* 山水有相逢，若境亦有期