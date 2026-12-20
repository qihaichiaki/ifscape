# 若境 0.5.0 基础成型与交付 · 2026-12-21

先读根目录 AGENTS.md、README.md、VISION.md 与目标目录的局部规范。当前处于成型期。namica 指定以专业游戏生产能力为长期目标，优先 Windows 高品质原生 3D，Web 是可选平台，两端技术和预算可不同。Studio、AI 工具与游戏宿主分别演进。验证作品服务于引擎与工程建设，人物模型和动作优先采用来源清晰的成熟素材。

## 下一次从哪里开始

- **开发引擎**用 `main` 作为集成基线。核对工作区和远端进度后，从最新主干新建 `codex/<任务名>`。验收合入后，确认提交已保留、工作树不再使用该分支，再清理临时分支。旧任务分支无需恢复。
- **制作游戏**用已安装的工作包，按实际游戏需求补足引擎能力。体验中遇到的问题记入[问题清单](issues.md)，一条一句，是否处理和何时处理由后续讨论决定。
- **复现交付**以标签 `v0.5.0`（`4b70c09`）为准。标签对应引擎、Studio 和 Windows 工作包的发行源码。日常开发继续沿用主干。

## 本机工作目录

| 位置 | 用途 |
| --- | --- |
| `D:\dev\ifscape` | 引擎源码仓库，默认分支为 `main` |
| `D:\dev\ifscape_games\Ifscape` | 日常使用的 Windows 工作包，启动 `Ifscape.exe`，自动化用 `Ifscape.Cli.exe`。本次从 `201a5ad` 安装，与发行提交仅交接文档有差异 |
| `D:\dev\ifscape_games\Projects` | 默认游戏工程库，工程独立于引擎仓库和安装目录 |
| `D:\dev\ifscape_games\Projects\aerolith` | `codex/first-flight` · `93e6c55`，原生大气、飞行、观潮与拍照 |
| `D:\dev\ifscape_games\Projects\chime` | `codex/clocktower` · `df02f00`，标题、观演、辅助难度、续玩、三幕战斗和精致档混合抗锯齿 |

只访问明确授权的工程路径，不枚举独立游戏根目录，严格避开 LittleSol 及别名。保护工程原件、存档、反馈和设置。推送和对外发布按当次授权范围执行。

## 本机发行与验收

发行目录为引擎仓库下的 `dist\v0.5.0`。先看 `index.html` 和 `README.md`，再按需查看 `release.json` 和 `SHA256SUMS.txt`。独立验收通过了 Windows 创作、反馈重开、导出与玩家包启动抽检，详情见本机 `.local\reviews\Ifscape-v0.5.0-review\README.md`。新检出的仓库不含这些本地文件，重新组装可参考[工作包构建说明](../apps/hub/README.md)。

- 运行 `Ifscape\Ifscape.exe`。Lua 可直接创作与导出。C++ 需要外置 MSVC、Windows SDK 与 DXC、CMake、Ninja。Studio 使用本机浏览器。
- `aerolith-windows\aerolith.exe` 为《浮光纪》，`chime-windows\chime.exe` 为《第十三声》。按 Tab 再按 Enter 观演，直接按 Enter 自己玩。F11 全屏，F10 截图。操作说明在各自源码的 `PLAY.md`，导出后在程序旁的 `README.md`。
- `orrery-windows\orrery.exe` 为《星仪陈列室》。按 T 巡展，3 近看玻璃，C 比较焦散。可从 `templates/optics` 新建可修改的工程。星仪与这版浮光纪选用 D3D12。

交付前通过 Windows 核心测试。解压工作包副本，在子进程屏蔽编译器发现后完成 6 个示例的 13 条回放、5 次导出、Studio F5/F8、运行时观察与音画采样。另在两个独立工程通过 5 + 10 条回放。三份试玩均从各自 ZIP 的隔离副本实际启动并截图。最终包按启动及交互抽检，完整流程曾在开发版验证。此次未做 Web 验收。

## 接续检查

先确认当前分支、工作区和工作树。联网时可先运行 `git fetch origin` 更新远端记录。下列最后一条命令依次显示本地和远端各自独有的提交数，离线时仅反映上次同步的状态。

```powershell
git status -sb
git log -6 --first-parent --oneline
git worktree list
git rev-list --left-right --count main...origin/main
```

用 `python -B -m tests --list` 查找已有测试，按改动选测。验证安装包时，在安装目录中用 `.\Ifscape.Cli.exe hub verify --json` 检查文件，用 `.\Ifscape.Cli.exe paths get --json` 核对实际路径。更新安装前先确认个人数据和当前运行的会话。

## 技术记录（按需查阅）

- Windows `auto` 在支持 SM6.6、资源绑定层级 3 和 DXR1.1 的独显上优先使用 [D3D12](native-gpu.md)，其余使用 GL 4.3，已移除 GL 3.3。可显式选 `--renderer d3d12` 或 `--renderer gl43`。RTX 5080 上测过两条路径，另验证本机 AMD 核显的 D3D12 和自动选择逻辑，GL 实测仍在独显上。实体手柄和移动平台未验证。详见[布光](lighting.md)、[构建](build.md)和[帧分析](frame-profile.md)。
- D3D12 已接入 GPU 实例剔除、间接绘制、HDR 时序重建与 2/4 倍覆盖、分区灯光、DXR 阴影、烘焙和实时漫反射光场、体积光、间接光遮蔽、单次反射、海水折射、云体、软粒子、景深、调色、Studio 点选及共享画面。全局反射沿用强度值，字段名改成 `reflections`。原生验证见 `tests/visual/` 下的 `d3d12.py`、`water.py`、`horizon.py`、`reflections.py` 和 `temporal.py`。后端选项见各自帮助。
- [分区场景](partition.md)已在 Windows 和 Web 验证 4,096 格的实例、物理、往返、源定位和 Studio 单项编辑。独立素材回收核对过压缩图、原图、内嵌与外部文件。第三人称模板另制副本切成 18 区跑完三条回放，24 个采样时刻脚部轨迹相同，边缘仍有少量像素差异。角色示例使用 Quaternius CC0，另以 KayKit 实测[重定向与接触校准](retarget.md)。请用 `new` 新建独立副本练习。
- 日常验证默认选 Windows 原生，Web 专项、明确的跨平台风险及交付再按需验证。单独运行 `tests/regression/partition.py`、`residency.py`、`animation_residency.py` 等脚本可传 `--platform windows`。原生分批上传、共享动画库、支撑脚锁定、斜坡贴合、阵列布景和调色已经合入。独立工作包中间版完成 Hub、Studio、回放与分发试验。
- [静态实例](instances.md)的 65,536 棵树在相同相机下仅 1 像素相差 3 色阶。960×540 无阴影测试中位帧从 68.47 降到 0.62 ms。需要独立逻辑和物理的物体保留实体。原生光场见[布光](lighting.md)，用 `python -B -m tests cli.irradiance irradiance` 复验。在《第十三声》副本对照过两个反弹轮次，原作沿用手工布光。
- [地形制作](terrain.md)支持高度图、分层外观、地块自动细分和渐变、碰撞表面及跨块植被。Windows 上 16 块地形与单块基准的俯视无光照截图一致，另测过抗锯齿与阴影。Studio 已能布置全向点光阴影、烘焙漫反射与跨地块散布，层级和局部编辑已用 65,536 个实体测过。
- [刚体动力学](dynamics3d.md)支持子步、力、冲量、阻尼、接触速率、四种关节、电机、限位与断开。[骨骼物理](ragdoll3d.md)可接管全身和局部关节。更新 ReactPhysics3D 时需复核本地电机方向、铰链局部参考和平行射线处理。详见[第三方改动](../licenses/README.md)。
- [Blender 导入](blender.md)已支持可信 FBX 文件、纯动作、外置贴图与批量增量再导入。用本机 Blender 5.3.1 验证 Quaternius 角色单位、轴、时长、根运动和 Windows 回放。Studio 支持父级拖接、世界坐标编组、挂接骨骼、对象表面移动、俯视图和指向布光。
- [资源移动](asset-audit.md)支持预演、精确改写引用与撤销。需人工核对脚本和自定义数据。曾移动被 1,024 份 GLB 引用的纹理并验证撤销，Windows 32 块地形副本的移动前后截图一致。先在副本练习。硬中断的恢复边界见文档。
- D3D12 已支持[清漆、拉丝、折射率和材质库](materials.md)。预取分区时可提前编译图形管线、分批构建静态模型加速结构。几何和骨骼姿势的相同内容可共享。用 [study --surfaces / --pixel](study.md) 查材质、光照及位置，`benchmark --profile --timeline` 查 GPU 分段耗时与显存。相关独立用例为 `tests/visual/material_layers.py`、`surfaces.py`、`tests/regression/model_stream.py`。
- [角色制作](studio-3d.md)可配置上身层、生成和试用角色、重做及撤销。楼梯和起跳过渡有 [inspect --pose](pose_trace.md) 与 `tests/regression/stairs3d.py`。连续坡面已验证，下行台阶仍有少数脚步时刻未贴合。
- 玻璃折射、介质吸收和太阳焦散见 [原生渲染](native-gpu.md)。`templates/optics` 有可重建的资产、控制和回放。用 `asset swatch`、Studio 材质库和 `material.compare` 试材质，`pixel.searchSun` 比较焦散。实时反弹支持[随镜头移动和分帧采光](lighting.md#沿街道和地形移动)。可用 `tests/visual/irradiance.py --renderer d3d12` 的隔墙、跳转和分帧场景检查。
- D3D12 的 `environment.renderScale` 可在 0.5 至 1 调节，降低内部渲染像素，时域输出回到显示分辨率。Windows [耳机空间声](audio.md)用 `c.headphones(true,4)` 显式预热，UI 和音乐走原立体声。角色动作匹配可从预制件生成索引，和动画图交接时延续动作。第三人称模板按 M 体验[动态布料](cloth3d.md)，查看 `/cloth3d/mantle` 获取最坏边拉伸与挂点冲突。独立原生试验 `tests/visual/cloth.py` 核对模拟、可见面和光追阴影。
- Windows 新增快门运动模糊、自动曝光、当前帧遮挡剔除、[分簇几何](lod.md)与[绒面](materials.md)，原生回归入口为 `tests/visual/{shutter,exposure,visibility,clusters,material_layers}.py`。Studio 已支持分区地形雕刻、候选笔迹对比、跨骨架换装。角色骨链支持辅助节点，离线重定向可用 `--omit`。对第三人称模板运行 `inspect templates/locomotion --script art/fitting.json --cloth-fit mantle --headless --json` 可测蒙皮和显示布面的交线，5 个蒙皮凸体与 6 个胶囊共同约束披风。
- [投影贴花](materials.md#投影贴花)和[成组粒子](native-gpu.md#成组烟火和天气)走 D3D12。Studio 资源面板和 `placeInView` 都可按真实几何法线[贴图](studio-3d.md#把图片贴到表面)。点选与 `study` 能回查最上层贴花，批量粒子按世界时间求值。Studio 可基于回放轨迹生成跟拍镜头。
- [群体导航](navigation3d.md)可协调过门和避让。门后目标无空位时仍可能排队。布料在强烈挤压或倒地时仍可能穿插，流式资源突然远距离跳转仍有停顿风险。按具体作品的动作、场景规模、目标显卡和设备进行验收。

## 下一轮

保留引擎、工作台、工具链和独立工程的边界。标准工程数据、输入回放和原生会话串联了生成、试运行、观察、修订和打包。新渲染能力可以只面向特定平台。若后续频繁改动场景字段，优先防止 C++ 序列化、Python 静态校验、Lua 和工作台在字段及默认值上产生分歧。

namica 已将本轮收敛到集成交付。后续专门技术与质量投入由真实作品驱动。新一轮在 `D:\dev\agent\codex\temp\Ifscape` 下另建独立临时目录，设置 TEMP、TMP、IFSCAPE_HOME、IFSCAPE_TEST_ROOT。恢复无需旧轮临时文件。

按工作需要查阅 [构建与交付](build.md)、[预制件](prefabs.md)、[帧分析](frame-profile.md)、[研读](study.md)、[工作台](studio-3d.md) 和 [工作包](../apps/hub/WORKSHOP.md)。其他入口见根 README。
