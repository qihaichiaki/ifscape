# 设计决策记录

## 001 · 单源内核和独立游戏

选择 C++20、CMake、MSVC 和 Emscripten。原生使用 GLFW，Web 直接接 HTML5 回调，从而控制浏览器焦点、画布定位、音频激活与本地存储。共用 GLSL 主体，WebGL 2 为基础渲染能力下限。

## 002 · 数据与扩展

采用有稳定字符串 ID 的实体与可选组件、JSON 属性和 C++ Game 生命周期。小项目可以只改数据和脚本参数。稳定 ID 便于诊断、断言和版本差异检查。引擎暂不引入通用脚本虚拟机或复杂 ECS 调度。

## 003 · 底层库

计划使用 GLM、GLAD、stb、cgltf、nlohmann/json、Box2D 和 ReactPhysics3D。3D 刚体首选 ReactPhysics3D 以降低构建体积和单线程 Web 的集成成本。素材采用可重跑的生成代码，允许使用外部 DCC 按相同格式导出。工具链依赖保留在项目内，无需修改机器全局配置。
