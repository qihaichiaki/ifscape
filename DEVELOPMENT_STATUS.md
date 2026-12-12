# 开发状态 · v0.1.0

## 2026-12-12 · 当前交接

M0 至 M10 已完成本机验收。发布标签为本地 `v0.1.0`，可核查 [16 项验收](ACCEPTANCE.md)、[当前边界](KNOWN_ISSUES.md) 和 [后续方向](ROADMAP.md)。本地 `dist/` 存放两个合集、四个独立游戏、源码、离线报告、开发依赖与 SHA-256 清单。没有向外部托管平台推送。若手中只有 Git 或源码 ZIP，请见 [重建步骤](README.md)。

- 体验从 `dist/Ifscape-v0.1.0-Windows/Ifscape.exe` 或 `Play-Web.cmd` 开始。直接打开 [对照页](reports/v0.1.0/index.html) 可检查两个游戏的 22 对原图。
- 开发从 [AGENTS.md](AGENTS.md) 开始。先执行 `git status --short`、`python ifscape.py list --json`，再重放待改项目的用例。新结果写入 `reports/local/`，保留 `reports/v0.1.0/` 作为对照。
- 原生使用 VS C++ 和随附 CMake / Ninja。Web SDK 位于 `.tools/emsdk-4.0.16`，Python 包位于 `.tools/python`。若丢失，可按 [开发依赖指南](docs/DEVKIT.md) 从本地 ZIP 恢复。机器层面的依赖见同一文档。
- 原生和 Web 玩家发行时的代码为 `096a4da`。此后补充的离线重建、工具与文档改进未改变玩家二进制所用的引擎、玩法、场景和美术。历史阶段中的待办与检查数量仅表示当时情况。

## 2026-12-12 · M0 环境盘点

- D:\dev\ifscape 初始为空，已建立本地 main 分支。
- Windows 11 x64 10.0.28000，Ryzen 7 9800X3D（8 核 16 线程），约 32 GB 内存，系统枚举 Radeon Graphics 和 RTX 5080。实际渲染适配器由运行时记录。
- vswhere 发现 Visual Studio Community 18.6.2，MSVC 14.51.36231，随附 CMake 4.2.3 与 Ninja。Python 3.14.3、Pillow 12.2.0、NumPy 2.4.4、Git 2.53.0，Chrome 与 Edge 158。
- 初始 PATH 缺少 CMake 和 Emscripten。使用局部开发环境，下载依赖，建立同源原型。网络默认代理不可用，直接访问部分源可用。
- 下一步验证工具链和实际图形输出。各里程碑在结果可重现时更新。

## M1 · 原生探针

- `python tools/toolchain.py windows` 用 MSVC 19.51 构建成功。运行 `build/probe/windows/probe.exe` 正常退出。RTX 5080 的 3.3 Core 上位置为 40，像素为 [64,191,255,255]，见 [报告](reports/platform/windows.json)。
- 下载 Emscripten 4.0.16 的单连接停滞。改为分段下载并校验，期间并行实现无窗口模块，浏览器尚待对照。

## M2 与 M4 物理 · 第一轮核心测试

- `build/core/core_tests.exe` 以 Release 配置运行。37 项检查通过，见 [结果](reports/platform/core-m2.json)。覆盖变换、循环检测、模板、序列化、输入边沿、固定步长、Box2D、ReactPhysics3D 接触和射线。此处未包含图形与完整游戏运行。
- MSVC 编译发现 ReactPhysics3D 对 chrono 的隐式依赖。已补显式声明和非法顶点类型在 Release 下的返回路径。第三方更改均有 Ifscape 注释。

## M1 双端对照与 M3/M5/M7 第一轮联调

- Emscripten 4.0.16 已用项目局部 SDK 安装，工具包完整散列校验通过。执行 python tools/test_probe.py，Chrome 158 和原生探针同一份 C++ 逻辑的 x 及 RGBA 结果相同。[Chrome 结果](reports/platform/web.json)。
- 共享文件缓存、存档隔离、游戏会话、场景重载、渲染资源生命周期、音频解码及回放接口已联调。游戏数据非法时 F5 可退回上一个正常场景。水母移动穿过静止角色曾漏触发，先复现后以唤醒移动传感器修正。原生核心 67 项检查通过。
- 汐光游记第一轮 Windows 与 Chrome/WebGL2 均通过 5 个剧本、108 条断言。原生菜单、游动、开门、暂停等 6 张实际捕获正常。以同批素材比较第 48 帧原生与 WebGL2 菜单，平均 RGBA 绝对差为 0.148/255，99 分位 2。美术与剧本仍在迭代，最终以发布验收报告为准。
- 下一阶段集成 glTF、骨骼、光影与 3D 游戏，完成动态输入、存档、打包和外部项目验证。

## M3/M4/M8 · 三维联调与浏览器真实输入

- Windows 和 Web 来自相同 C++、GLB 与 GLSL 主体，加载 glTF 场景、骨骼与材质，支持正交/透视、方向光、2048² 阴影、环境、雾和粒子。风铃谷第一版相册实测双端各 11 张，4 个输入用例各 83 条断言。另有菜单 UI、滑翔、木桥、风塔、演奏、结算截帧。
- 双端图像像素差主要位于边缘抗锯齿与随机落叶。发现多次 random 作为圆括号构造实参在两个编译器的求值顺序不同，转向花括号顺序初始化。
- 浏览器多键修正。Pointer Events 中持续按左键并按右键会产生移动事件，现按 buttons 位图发边沿。Ctrl 组合释放也会清除已按键。汐光游记真实 Chrome 与 Edge 各通过 18 项交互检查，更新后的双端套件各 6 组、127 断言。
- CLI 已从中文路径独立构建两个模板的两平台发布包并解压测试。首轮四组截图与解压截图逐一同哈希。接下来进行可重复的最终干净构建、兼容与性能评估。

## M5/M6 · 交互开发和素材工作流

- CLI 实现新建、验证、构建、运行、测试、观察、截图、比较、性能、发布、实时控制、素材和本机托管。两套模板在中文路径外部工程通过 4 组构建、错误断言、重放、重链接与解包测试。可核查 [模板](reports/templates/summary.json) 和 [跨端录制](reports/v0.1.0/recording.json)。
- 发布前发现 Windows 短时锁住实时调试结果，关闭命令也可能早于进程退出返回。对共享冲突限时重试并等待目标进程退出。用独占文件句柄复现，随后两款游戏各 20 次实际启停无失败，见 [进程记录](reports/v0.1.0/live-cycles.json)。
- 自制工具生成角色、骨架、动画、静态模型、贴图、音乐与音效。搬出两款游戏可复用的程序化网格和 GLB 工具。重建 96 份游戏资源哈希全相同。照文档示例另建钟摆项目，双端各通过键盘与点击测试，132 个状态值相同。见 [工具](reports/v0.1.0/tooling.json) 和 [教程](reports/tutorial/summary.json)。

## M7/M8 · 两款游戏定版

- 《汐光游记》以键盘和指针分别完成三段海域，覆盖伤害、失败、重试与九珠通关。每平台 10 次回放、496 条断言，长回放 31,818 步。
- 《风铃谷》完成角色动作、相机遮挡、风塔交互、不同旋律与九羽路线。修复逻辑步之间发生整次右键拖放时丢失位移的问题，增加对应输入回放。每平台 8 次回放、505 条断言，长回放 31,914 步。
- 两款游戏的最终数据来自 [实际解压包](reports/v0.1.0/games.json)。双端共 2,002 条断言通过，35 对状态检查点和 22 对画面均在容差内。

## M9/M10 · 性能、兼容性与交付

- 同场重开复用不可变图形与 PCM 数据及设备，F5 完整加载时继续隔离候选资源。原生各 25 次连续重开保持对象和音频数据用量。双端各 5 种坏输入均保留旧画面，7 种有效编辑生效。[渲染专项](reports/renderer/verification.json)
- 完成 [实机循环](reports/v0.1.0/realtime.json)、[性能测试](reports/v0.1.0/PERFORMANCE.md) 和 [原生与 Web 合集](reports/v0.1.0/showcase.json) 复测。桌面实际窗口和 Chrome、Edge 无头浏览器均可运行。下一步优先扩大硬件覆盖。
- 干净构建 4 个游戏目标和 1 个原生启动器，两个原生目标各通过 87 项核心检查。41 个 Python 工具测试通过。从 Git 导出的源码重新安装本地依赖，在关闭 pip 索引、限制外部代理的子进程中重建四个目标，以正常输入全部通关。[构建](reports/v0.1.0/build.json) · [恢复](reports/v0.1.0/devkit.json)
- [复测手册](docs/TESTING.md) 包含独立验证流程。`tools/export.py` 根据提交校验 72 张原始 PNG 和已经过实测的 ZIP，生成源码、离线报告和散列清单。
- 归档复检发现 Git 单独导出报告子树时，Windows 自动换行使四份录制 JSON 比原记录长，重新核验离线报告时被拒绝。导出命令现局部关闭该转换，并逐文件比对两份 ZIP 内的发行证据。系统与仓库的 Git 设置保持不变。
