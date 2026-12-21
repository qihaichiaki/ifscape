# Ifscape Engine · 第三方来源与许可

本目录与各发行包一同保留。各版权声明和条件见相邻文本。目录覆盖两个平台和示例游戏的依赖合集，部分库只用于其中一端。引擎及游戏自身的代码、音效和场景没有在本清单中另行授予开源许可。

| 来源与版本 | 使用方式 | 许可文本 |
|---|---|---|
| [Jolt Physics 5.7.0](https://github.com/jrouwe/JoltPhysics/tree/cf16769bb0ede9c45d57d06068ff0689e9702f5c) | Windows 角色衣片使用原生软体、蒙皮约束、二面角、杆与接触。保留上游 Jolt 源码和 Build/CMakeLists.txt | [MIT](Jolt.txt) |
| [Motion Matching 57b7250e](https://github.com/orangeduck/Motion-Matching/tree/57b7250e0d34a4e456a34d47e24c2f05fdcc711e) | Daniel Holden 的四元数弹簧与角速度，用于分层动画合成后的惯性过渡。仅保留 common、vec、quat、spring 四个头文件，统一换行和行尾空白 | [MIT](motion-matching.txt) |
| [meshoptimizer 1.3](https://github.com/zeux/meshoptimizer/tree/v1.3) | 静态资产离线分块和分级简化，Windows 读取分块索引。保留 [clusterlod.h](https://github.com/zeux/meshoptimizer/blob/v1.3/demo/clusterlod.h) 和依赖的源码子集，未改动上游文件 | [MIT](meshoptimizer.txt) |
| [Lua 5.5.1](https://www.lua.org/ftp/lua-5.5.1.tar.gz) | 玩法虚拟机与受限标准库。源压缩包 SHA-256 为 `1c4b4068d67061f2a2231ad2b5422e77acea1487ea9890f6320af614f4373dce` | [MIT](Lua.txt) |
| [GLFW 3.4](https://github.com/glfw/glfw/tree/3.4) | Windows 窗口、输入和原生上下文 | [zlib/libpng](glfw.txt) |
| [GLAD 2.0.8](https://github.com/Dav1dde/glad/tree/v2.0.8) | 生成桌面 OpenGL 3.3 Core 加载器 | [生成器及生成代码](glad.txt) · [Khronos](Khronos.txt) |
| [GLM 1.0.1](https://github.com/g-truc/glm/tree/1.0.1) | 矩阵、四元数、向量。源码取自 [Debian 源归档](https://deb.debian.org/debian/pool/main/g/glm/glm_1.0.1+ds.orig.tar.xz) | [MIT 选项](glm.txt) |
| [nlohmann/json 3.12.0](https://github.com/nlohmann/json/tree/v3.12.0) | 场景、命令、报告、存档 | [MIT](json.txt) |
| [Box2D 2.4.1](https://github.com/erincatto/box2d/tree/v2.4.1) | 2D 刚体和触发器 | [MIT](box2d.txt) |
| [ReactPhysics3D 0.10.2](https://github.com/DanielChappuis/reactphysics3d/tree/v0.10.2) | 3D 刚体、接触和射线 | [zlib](reactphysics3d.txt) |
| [Recast Navigation 1.6.0](https://github.com/recastnavigation/recastnavigation/tree/6dc1667f580357e8a2154c28b7867bea7e8ad3a7) | 分层导航烘焙、寻路、动态障碍和局部避让 | [zlib](recastnavigation.txt) |
| [cgltf 1.15](https://github.com/jkuhlmann/cgltf/tree/v1.15) | glTF 和 GLB 解析 | [MIT](cgltf.h.txt) |
| [stb f58f558c](https://github.com/nothings/stb/tree/f58f558c120e9b32c217290b80bad1a0729fbb2c) | 图片解码 2.30 与 PNG 写入 1.16 | [读取](stb_image.h.txt) · [写入](stb_image_write.h.txt) 采用 MIT 选项 |
| [stb_vorbis 1.25](https://github.com/nothings/stb/blob/033efa1bcb750136ac98e997d53833b758e0089b/stb_vorbis.c) | Ogg Vorbis 分页解码。若境加了使用只读 CRC 表的编译选项，避免并发打开与跳转时写共享表 | [MIT 选项](stb_vorbis.c.txt) |
| [miniaudio 0.11.22](https://github.com/mackron/miniaudio/tree/0.11.22) | WAV 解码与 Windows 设备回调 | [MIT-0 选项](miniaudio.txt) |
| [Noto Sans SC](https://github.com/google/fonts/tree/main/ofl/notosanssc) | 运行时字形图集、《风铃谷》部分静态文字 | [SIL OFL 1.1](NotoSansSC.txt) |
| [Ma Shan Zheng](https://github.com/google/fonts/tree/main/ofl/mashanzheng) | 《汐光游记》标题，制作源里保留重命名的 TidekeeperDisplay 子集 | [SIL OFL 1.1](MaShanZheng.txt) |

第三方目录仅保留构建或运行所需的文件。ReactPhysics3D 的本地改动均标有 Ifscape。DefaultLogger.h 显式包含 chrono，TriangleVertexArray.cpp 在未识别的顶点类型分支提供确定的返回值，AABB.h 对平行于边界的射线显式检查闭区间，避免格点和地块边缘漏检。SolveHingeJointSystem.cpp 使电机约束的相对角速度方向与施加冲量的方向一致，避免电机反向加速。HingeJoint.cpp 与 SolveHingeJointSystem.cpp 在刚体局部坐标记录铰链初始相对旋转，避免两体一起转向时误触发限位。GLAD 可用 `python -m glad --api gl:core=3.3 --extensions="" --out-path third_party/glad --reproducible c` 重新生成。

Recast Navigation 取自 v1.6.0 的修订 `6dc1667f580357e8a2154c28b7867bea7e8ad3a7`。随附 Recast 栅格化与分层、Detour、DetourTileCacheBuilder 和 DetourObstacleAvoidance 所需源码。DetourTileCacheBuilder.cpp 内标有 Ifscape 的改动为固定长度的相邻区域表添加了容量检查。

NotoSansSC.ttf 原始文件的 SHA-256 为 `a3041811a78c361b1de50f953c805e0244951c21c5bd412f7232ef0d899af0da`。MaShanZheng-Regular.ttf 原始文件的 SHA-256 为 `6d2546bb189c732a8ca29af9e22457b152387d158aa459e4ac2ce1e51788b7fb`。生成脚本和字体子集的来源位于相应示例的 art 目录。

## 模板、示例与测试样本

「第三人称运动」模板使用 Quaternius 制作的 [Universal Animation Library](https://quaternius.com/packs/universalanimationlibrary.html) 人物、骨骼和动作，原作标注 [CC0 1.0 Universal](https://creativecommons.org/publicdomain/zero/1.0/)。模板提取了八个动作，并增加三段原地步态。来源及转换步骤见模板内的 `NOTICE.txt` 和 `art/SOURCE.md`。各游戏自行选用的素材请参阅随游戏提供的署名和许可文件。

若境的示例游戏与模板中的原创素材供本地体验，其他用途由项目所有者授权。《汐光游记》的静态标题使用重命名字形子集 `TidekeeperDisplay.ttf`。原字体版权归 The Ma Shan Zheng Project Authors（2018）所有，子集保留 [SIL OFL 1.1 声明](MaShanZheng.txt)。

`tests/fixtures/media` 的模型和图标取自《风铃谷》和《汐光游记》（提交 `d799c43`）。`tests/fixtures/motion` 的两段短音取自《云笺驿站》。这些样本保留原有权利，未另行授予分发许可。

## 工具链

Web 包用 [Emscripten 4.0.16](https://github.com/emscripten-core/emscripten/tree/4.0.16) 构建。保留 [Emscripten](Emscripten.txt)、[emsdk](emsdk.txt)、[musl](musl.txt) 与 LLVM 项目中 [libc++](libcxx.txt)、[libc++abi](libcxxabi.txt)、[libunwind](libunwind.txt)、[compiler-rt](compiler-rt.txt)、[libc](llvm-libc.txt) 的声明。SDK 版本和 Windows 下载校验值固定在 scripts/bootstrap.py。

Windows 游戏发行包使用 MSVC 的静态运行库和系统图形、窗口及音频 API，不分发编译器、完整 SDK、Python、CMake、Ninja、Pillow、NumPy、Playwright、FontTools 和浏览器。

Windows 创作工作包另附 CPython 和资源制作工具。解释器的声明见 `Runtime/LICENSE.txt`，Pillow、NumPy 等依赖的声明见 `Engine/.local/tools/python` 中各自的 `.dist-info/licenses` 目录。
