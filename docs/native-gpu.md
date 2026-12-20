# Windows 高性能绘制实验

Direct3D 12 当前供单独选用。用同一份工程、同一条输入回放检查画面和耗时。设备需支持 D3D12 特性级别 12_0、资源绑定层级 3 和 Shader Model 6.6。构建时会[用 Windows SDK 的 DXC 编译着色器](build.md)，玩家端无需安装开发工具。

```powershell
$p = "templates/locomotion"
python ifscape.py inspect $p --renderer d3d12 --frames 1 --select /resources/gpu/device --json
python ifscape.py study $p --renderer d3d12 --script "$p/tests/course.json" --at 1,60,121,160 --out "artifacts/dx-course"
python ifscape.py benchmark $p --renderer d3d12 --profile --warmup 36 --frames 180
python ifscape.py run $p --renderer d3d12
```

固定交付路径可在 `game.json` 的 `player` 中设置 `"windowsRenderer": "d3d12"`。显式选择后设备不足会报错。`auto` 仍走 OpenGL。Web 独立选择 WebGL 2。

## 看懂运行数据

模型解码、动作求值、地形、实例文件、光照探针、文字排版和截图编码由引擎共用。D3D12 将几何和实例留在显存，使用[动态资源索引](https://microsoft.github.io/DirectX-Specs/d3d/HLSL_SM_6_6_DynamicResources.html)、反向深度和线性 HDR。显卡按视锥和距离筛选每个实例，再[生成并执行绘制参数](https://learn.microsoft.com/en-us/windows/win32/direct3d12/indirect-drawing)。半透明物件先按远近排序。

在 `/resources/gpu/stage` 中，`drawCandidates` 是分组前的图元提交数，`placementCandidates` 是待筛选的实例数，`placements` 是实际通过的实例数，`triangles` 是提交光栅化的三角形数。`indirectPasses` 统计命令列表调用，不能直接和其他后端的逐项绘制次数相比。交互时使用最近完成的可见性计数，可能滞后几帧。帧剖析的 `visibility` 包括实例剔除和间接指令生成。

在装有 Windows 图形工具的机器上，可仅为调试进程设置 `IFSCAPE_D3D12_DEBUG=1`，设为 `2` 再启用 GPU 验证。若出现 `device.validationLimit`，表示调试层在间接指令修改索引缓冲或根绑定后只能部分跟踪资源状态。其他验证错误仍会中止本次运行。正式包忽略该变量。

## 当前边界

已接入静态和蒙皮模型、形态目标、地形、点光和带纹理的聚光灯、局部和全局环境贴图、调色、2D 画面和界面。光影、镜头后处理、水面、特效和 Studio 拾取仍在开发，依赖这些能力的工程请先使用 `auto`。正式交付前需在目标显卡、分辨率和实际窗口中复查画面与帧耗。
