# Windows 原生帧分析

先用操作录制把游戏带到需要测量的位置。下面的调用在现有场景中预热 60 步，再额外执行 360 步。每步都更新一次逻辑并完成一帧绘制。

```powershell
python ifscape.py benchmark ../MyGame --platform windows --profile --script .\approach.json --warmup 60 --frames 360 --report .\harbor.json --timeline .\harbor.html --budget-ms 16.667 --json
```

不需要初始路线时可以省略 `--script`。只要使用了 `--profile`、`--timeline` 或 `--budget-ms`，就会启用 Windows 渲染采样。最多记录 12000 帧。默认只做普通基准，Web 和无画面测试也可用普通基准。

- 双击新建的 HTML 文件即可离线查看。拖动滑块，或者用左右方向键逐帧检查。选择阶段可叠加曲线。最慢帧保留场景路径、入场次数与场景模拟步，采样序号从 1 开始。HTML 不包含任意游戏状态、日志或外部脚本。
- CLI 的 `benchmark.breakdown` 返回设备、视口、最慢帧、更新、CPU 提交、GPU 时间线与各阶段统计。某阶段未执行的帧不参与其均值和分位数。支持的计时器位数与每帧明细在完整报告的 `frameProfile` 中。每阶段的两列单位均为毫秒，顺序见 `phaseColumns`。驱动没有可用计数器或时间跨度过大时 GPU 项为 `null`。
- 设定 `--budget-ms` 后，整帧 P95 超出该值会留下报告并以非零退出码结束。另看 `budget.overFrames` 与 P99，避免遗漏少量卡顿。HTML 里调整帧率用于比较，原始数据保持不变。

## D3D12 显存诊断

点「显存曲线」查看引擎默认堆、进程本地用量与上传堆。点「分配峰值」定位采样期间帧末默认堆用量最高的第一帧。「最大增量」定位默认堆相邻帧的最大净增长，右侧列出各类资源的变化。没有增长时隐藏此按钮。用方向键查看前后帧，对照场景切换、预取和离场回收。

- 每帧的 `memory` 和普通快照的 `resources.gpu.memory` 均以字节为单位。按设备[分配布局](https://learn.microsoft.com/en-us/windows/win32/api/d3d12/nf-d3d12-id3d12device-getresourceallocationinfo)计入对齐。默认堆 `defaultBytes` 包括渲染目标、纹理、缓冲区和光追加速结构。构建工作区属于缓冲区。上传和回读另外列出，交换链、描述符及驱动内部开销未计入。等待 GPU 完成的资源仍占用内存。快照中的 `pendingReleases` 是等待释放的引用数，可能有多个引用指向同一资源。
- `benchmark.breakdown.memory.peak` 标出帧末最高分配。`growth` 给出最大增长帧及其分类增减。`devicePeakBytes` 包括预热前和两次采样之间的分配峰值。工作台换场时，新旧画面短暂并存也会提高此值。
- 采样时另向 [DXGI](https://learn.microsoft.com/en-us/windows/win32/api/dxgi1_4/nf-dxgi1_4-idxgiadapter3-queryvideomemoryinfo) 查询进程在本地内存段的用量和系统预算。`pressure` 对应占预算比例最高的帧。系统预算会随其他应用而变。统一内存设备上的本地用量可能来自共享内存。未取得预算时省略这组数据。

## Web 普通基准

Web 可重复测量相同的预热与采样步数。不要传 `--profile`、`--timeline`、`--budget-ms` 或 `--renderer`，它们依赖 Windows 原生绘制。下面的渲染基准需要可运行的浏览器环境。

```powershell
python ifscape.py benchmark ../MyGame --platform web --render --warmup 60 --frames 360 --json
```

## 解读

对固定输入分别指定 `--renderer gl43` 和 `--renderer d3d12`，用不同报告路径收集同一相机位置下的[分区照明](lighting.md)耗时。驱动显示的 OpenGL 版本可能高于程序请求版本，具体执行路径见实绘报告 `final.resources.gpu.device.path`。超过灯光预算时请同时对照截图，两次采样的实际照明复杂度可能不同。

每帧使用一次同步，沿用 `benchmark --render` 的测量方式。整帧包含逻辑、游戏提交、渲染器、同步等待及回读费用，省略交换链呈现、窗口与帧率限制。测得的吞吐率不能直接视为玩家的屏幕刷新率。

CPU 提交统计渲染器各段的主线程时间，不含脚本生成 UI 与调试层之前的准备。GPU 时间线用 D3D12 队列时间戳或 [OpenGL 时间戳](https://registry.khronos.org/OpenGL/extensions/ARB/ARB_timer_query.txt) 测相邻标记的间隔。它可能包含 GPU 等待主线程的空档，也可能包含并行进程竞争。两个时钟的时间会重叠。若某段 GPU 突增，请一并查看相邻 CPU 提交、同步等待和同一场景的多轮结果。基准开销和交互帧节奏不同，追踪结论要在实机复查。

观察 3D 场景成本时，可从 `shadows`、`planarReflection`、`oceanReflection`、`opaque`、`scattering`、`depthOfField` 等段开始，再对照 `final.resources.gpu.stage` 的三角形、可见绘制、阴影绘制和目标内存。2D 工程可以直接比较 `canvas` 与逻辑更新。生产播放器不启动这些计时查询。
