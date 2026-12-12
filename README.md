# Ifscape Engine · 若境引擎

**v0.1.2 开发里程碑　·　Windows x64 / WebGL 2　·　C++20**

本次更新包括[增量构建、资源同步和数据重载](docs/ITERATION.md)。本页中的已发行合集与旧版验收资料仍为 v0.1.1，下一次正式本地导出为 v0.2.0。

若境是面向 AI 开发者的游戏引擎。游戏用 C++ 写玩法、JSON 描述场景与配置、标准格式存放素材。Windows 原生程序和浏览器里的 WebAssembly 运行同一套逻辑。修改前后可以重放同一段输入，查看游戏状态和实际画面差异。

[开始开发](AGENTS.md)　·　[操作指南](tools/showcase/PLAY.md)　·　[离线实机对照](reports/v0.1.1/index.html)　·　[验收报告](reports/v0.1.1/ACCEPTANCE.md)　·　[性能与资源](reports/v0.1.1/PERFORMANCE.md)

![Windows 合集启动器，两张封面均来自游戏实机帧](reports/v0.1.1/launcher-windows.png)

本次维护修复独立验收确认的六项缺陷。已有游戏先去掉 `--no-build`，各平台重新构建一次。游戏源码、场景和存档格式无需迁移。见 [缺陷与回归证据](reports/v0.1.1/FIXES.md) 和 [旧版验收](ACCEPTANCE.md)。

## 直接游玩

**Windows**　在本机交付目录双击 [Ifscape.exe](dist/v0.1.1/Ifscape-v0.1.1-Windows/Ifscape.exe)。换电脑时，复制 [Windows 合集 ZIP](dist/v0.1.1/Ifscape-v0.1.1-Windows.zip) 并完整解压，保留 `covers`、`tide` 和 `vale`。需要 Windows x64 与支持 OpenGL 3.3 Core 的驱动。启动器可用鼠标、方向键与 Enter，或直接按 1、2。玩家不需要安装开发工具。

**浏览器**　在已配好 Python 的本机双击 [Play-Web.cmd](Play-Web.cmd)。保持终端开启，Ctrl+C 停止。也可解压 [Web 合集 ZIP](dist/v0.1.1/Ifscape-v0.1.1-Web.zip)，把含 `index.html` 的整个目录放在静态 HTTP 服务器。首次按键或点击后启声。推荐桌面 Chrome 或 Edge、键盘和鼠标。

```powershell
python -m http.server 8174 --bind 127.0.0.1 --directory dist/v0.1.1/Ifscape-v0.1.1-Web
```

打开 [本机体验页](http://127.0.0.1:8174/)。保留子目录层次与大小写，配置 `.wasm` 的 MIME 为 `application/wasm`。直接双击 HTML 游戏页可能被浏览器的本地文件策略拦截。浏览器存档按来源隔离，换端口也会切换存档。

`dist/v0.1.1/` 是本版的本地发布目录。v0.1.0 原包仍在 `dist/`，两个版本的文件分开存放。源码 ZIP 和 Git 仓库不重复内嵌二进制发行包。只有源码时，请使用下面的构建命令，或将单独交付的合集 ZIP 解压到上面的同名目录。

**转交项目**　开发者可取 [完整源码 ZIP](dist/v0.1.1/Ifscape-v0.1.1-Source.zip) 和可选的 [开发依赖 ZIP](dist/v0.1.1/Ifscape-v0.1.1-DevKit-win64-py314.zip)。只想看结果时，解压 [离线实机报告 ZIP](dist/v0.1.1/Ifscape-v0.1.1-Review.zip) 并打开 `index.html`。用 [SHA-256 清单](dist/v0.1.1/SHA256SUMS.txt) 核对全部十一份归档。

| 游戏 | 玩法 | 键鼠 |
|---|---|---|
| [汐光游记 · Tidekeeper](games/tide/README.md) | 带小鳐鱼游过三片海域，找回九颗汐光珠，开启海月门 | WASD、方向键或按住左键游动。空格或右键冲刺，可穿过水母 |
| [风铃谷 · Bells of the Vale](games/vale/README.md) | 帮狐狸信使拜访三座风塔，在云门按敲铃次序奏出旋律。另可寻找九片金羽 | WASD 移动，空格滑翔，E 交互，右键拖动环视，C 回正，数字 1 到 3 奏铃 |

两款游戏均可按 Enter 开始、Esc 暂停、M 静音、Tab 显隐界面。更多操作见 [玩家手册](tools/showcase/PLAY.md)。

**外部兼容性项目**　《星灯回路》由独立验收方制作，新版提供[独立 Windows 包](dist/v0.1.1/lumenrelay-windows.zip)和[独立 Web 包](dist/v0.1.1/lumenrelay-web.zip)。两个合集继续包含汐光游记和风铃谷。星灯回路的源码留在外部项目，随包的原始说明保留创作时的版本号。双击 `lumenrelay.exe` 或执行 `python ifscape.py serve dist/v0.1.1/lumenrelay-web`。左键转镜，右键撤回，H 提示，数字 1 至 6 选关。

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
| 制作模型、动画、图集和声音 | [美术指南与钟摆教程](docs/ASSETS.md) · [实际教程截图](reports/v0.1.1/tutorial/windows-clicked.png) |
| 了解内核和选型 | [架构](ARCHITECTURE.md) · [决策](DECISIONS.md) · [依赖及许可](LICENSES/README.md) |
| 跑测试、重建发布包 | [验证流程](docs/TESTING.md) · [验收报告](reports/v0.1.1/ACCEPTANCE.md) · [截图与测量](reports/v0.1.1/index.html) |
| 了解版本范围 | [更新记录](CHANGELOG.md) · [已知限制](KNOWN_ISSUES.md) · [开发状态](DEVELOPMENT_STATUS.md) · [后续计划](ROADMAP.md) |

引擎、示例及其原创内容保留在本地。本次没有公开发布，项目自身的对外许可由所有者决定。
