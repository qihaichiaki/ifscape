# 开发状态 · v0.1.0

## 2026-12-12 · M0 环境盘点

- D:\dev\ifscape 初始为空，已建立本地 main 分支。
- Windows 11 x64 10.0.28000，Ryzen 7 9800X3D（8 核 16 线程），约 32 GB 内存，系统枚举 Radeon Graphics 和 RTX 5080。实际渲染适配器由运行时记录。
- vswhere 发现 Visual Studio Community 18.6.2，MSVC 14.51.36231，随附 CMake 4.2.3 与 Ninja。Python 3.14.3、Pillow 12.2.0、NumPy 2.4.4、Git 2.53.0，Chrome 与 Edge 158。
- 初始 PATH 缺少 CMake 和 Emscripten。使用局部开发环境，下载依赖，建立同源原型。网络默认代理不可用，直接访问部分源可用。
- 下一步验证工具链和实际图形输出。各里程碑在结果可重现时更新。
