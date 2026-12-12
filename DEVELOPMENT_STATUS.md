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
