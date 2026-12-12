# 开发状态 · v0.1.0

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
- MSVC 编译发现 ReactPhysics3D 对 chrono 的隐式依赖。已补显示声明和非法顶点类型在 Release 下的返回路径。第三方更改均有 Ifscape 注释。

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
