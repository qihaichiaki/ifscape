# 测试与本地发行

在仓库根目录打开 PowerShell，按 [快速开始](../README.md) 准备工具。日常输出放 `reports/local/`。使用脚本串联命令时逐条检查 `$LASTEXITCODE`，失败后停止，保留当前报告与复现输入。

## 改一个游戏时

```powershell
python ifscape.py validate tide --json
python ifscape.py test tide --headless --json
python ifscape.py test tide -p web --json
python ifscape.py screenshot tide --script visual/reef.json --out reports/local/windows.png
python ifscape.py screenshot tide -p web --script visual/reef.json --out reports/local/web.png
python ifscape.py compare reports/local/windows.png reports/local/web.png --mean-rgb 3
python ifscape.py benchmark tide --script visual/reef.json --render --warmup 120 --frames 900
```

用 `test` 检查玩法，用 `inspect --select /state` 读取关键结果。测试按文件名扫描项目 `tests/*.json`，嵌套的视觉用例需显式指定。默认 Windows 纯逻辑脚本不创建窗口。带 `capture` 的脚本执行真实渲染。Web 自动化运行真实无头浏览器与 WebGL 2。截图 PNG 从实际帧缓冲读出。字节相同可用 SHA-256 验证，跨后端建议同时看状态和原图。

- 设计输入序列、初始场景与种子。让回放通过正常操作达到目标，在关键帧添加 `snapshot` 和 `assert`。用 `tap` 时记入按下与释放两帧。参考 [九珠通关](../games/tide/tests/win.json)、[九羽通关](../games/vale/tests/feathers.json)。
- 保存一份基线和改动后的 `--report`，用 `compare` 限定路径、误差与输出条数。不要用 `--set /state` 直接设置通关结果。实际游玩可录制，见 [实时指南](LIVE.md)。
- `test` 的套件报告给出用例摘要和各个 `cases[].report` 的完整路径。检查 `ok`、`errors`、失败断言的实际值、脚本位置和最终帧。`released` 应在会话关闭后归零。资源计数衡量引擎持有的文件、PCM 和图形对象，不能替代系统内存分析。
- 一次性修改配置可以用 `--set /config/...`，场景与资源改动可在原生开发玩家按 F5 或使用 Web 的 `patch` 验证。C++、字形集合或 Web 预加载内容持久化变更需重新构建。

## 改引擎或工具时

```powershell
python ifscape.py build tide --tests --json
python -m unittest discover -s tests/cli -v
python tests/cli/integration.py --jobs 8 --summary-dir reports/local/templates
python tests/tutorial.py --jobs 8 --reports reports/local/tutorial
python tests/tooling.py --reports reports/local/tooling
```

`build --tests` 运行 C++ 断言。故意损坏候选场景的负例会向 stderr 输出保留旧场景的诊断，最终应按退出码和 `checks` 判定。`integration.py` 从两个模板在仓库外生成独立项目，测试中文路径、错误码、标准输入、即时查询、录制、关闭后重新链接和解压后图像与状态。`tutorial.py` 编译开发指南中的 C++ 和程序化模型。`tooling.py` 包括 CLI 单测与两款游戏的美术复现。

### 渲染和重载回归

```powershell
$work = Join-Path $env:TEMP ("render-" + [guid]::NewGuid().ToString("N"))
python tests/render/fixture.py $work --jobs 8
python tests/render/check.py $work --report reports/local/renderer/verification.json --screens reports/local/renderer/screenshots
```

`fixture.py` 创建独立工程，包括同一模型的 GLB、外部 glTF、内嵌 glTF、正交投影及其他变体。`check.py` 逐像素验证转换，检查光影、骨骼、材质、图集与排序的实际变化。在可丢弃的副本中注入坏配置、缺失实体、坏图像、坏模型与着色器编译错误，要求原会话继续接受输入、保留 GPU 对象数和图像。编辑引擎后可在同一工作目录加 `--reuse` 重编译。该目录包含测试构建和截图。

### 基础探针

`python tools/toolchain.py windows` 和 `python tools/toolchain.py web` 构建同源最小程序。`python tools/test_probe.py` 比较实际像素和逻辑位置，会更新 `reports/platform` 下的探针证据。

## 发行两个示例和合集

以下命令相互依赖，按顺序运行。每次选择空的工作目录。`$dist` 和 `$reports` 使用同一个批次，避免将旧授权清单或过期截图装入新包。

```powershell
$batch = "qa-" + (Get-Date -Format "yyyyMMdd-HHmmss")
$work = "build/$batch"
$dist = "dist/$batch"
$reports = "reports/local/$batch"
python tools/release.py build --fresh --work $work --dest $dist --reports $reports --jobs 8
python tests/acceptance.py --dist $dist --reports $reports
python tools/release.py collect --work $work --dest $dist --reports $reports
python tests/showcase.py --dist $dist --reports $reports
python tests/recording.py --dist $dist --reports $reports
python tests/realtime.py --dist $dist --reports $reports
python tests/benchmark.py --dist $dist --reports $reports --runs 3
python tests/repeatability.py --dist $dist --reports $reports --runs 10
python tests/live_cycle.py --build $work --reports $reports
python tests/tooling.py --reports $reports
python tools/review.py --reports $reports
python tests/review.py --reports $reports
```

| 阶段 | 运行证据 |
|---|---|
| build | 四次独立构建、原生启动器、静态校验、C++ 测试、耗时和散列 |
| acceptance | 解压四包，检查原生直接依赖，正常回放、长序列、通关与失败画面、释放计数、跨端状态和图像 |
| collect | 用上述实际捕获的两幅远景图作封面，组合 Windows / Web 两个入口，再次核对包内容 |
| showcase | 限定 PATH、临时存档、正常桌面窗口的打开和关闭，Web 导航、页面宽度与离线资源引用。短暂可见的游戏窗口属于测试子进程 |
| recording / realtime | 双向录制回放、大输入、实时键鼠、缩放、存档隔离和音频信号。支持重复传入 `--browser` 指定浏览器 |
| benchmark | 固定回放进入游玩阶段后预热。计时期间避免其他并行构建。表格口径见 [性能说明](../reports/v0.1.0/PERFORMANCE.md) |
| repeatability | 同一发布包多次独立通关。每次在同一逻辑帧连续画三次，检查同端状态完全一致，再逐对比较不同 PNG 的解码 RGB。默认平均通道差上限 0.001 / 255 |
| live_cycle / tooling | 重复启停、录制与进程退出，CLI 及美术工具测试 |
| review | 交叉核对散列和独立 RGB 计算，生成可直接双击的 `index.html`，检查各帧链接、对照滑块及响应式布局 |

整套发行检查需要 Windows 桌面、OpenGL 3.3、可用音频设备、Chrome 或 Edge、VS 工具和本地 Web SDK。`tests/offline.py --kit 依赖包路径 --reports 输出目录` 另行验证从当前 Git HEAD 导出的源码。可用 `--source 文件.zip` 指定源码包。脚本在临时目录中恢复依赖、清空继承的 SDK 变量、关闭 pip 索引并设置子进程不可用代理，随后重建四个目标并通关。详见 [离线工具](DEVKIT.md)。

单项目交付用 `python ifscape.py package <id> -p windows` 和 `-p web`。需要独立输出位置时传 `--dest`。保留 ZIP、旁边的清单、README 与许可声明。Web 站点部署说明见 [玩家指南](../tools/showcase/PLAY.md)。本地生成文件不会对外发布。

## 如何判断两次截图的差别

文件传递和解压用原始 SHA-256。新渲染的画面即使输入和状态相同，也可能在少量像素上相差一个颜色级。先检查种子、帧号与 `compare A.json B.json`，再用 `compare A.png B.png --mean-rgb 0.001` 查看平均通道差、最大通道差、变化像素数和差异包围盒。重点核对交互物、按钮和字符，避免整图平均值掩盖局部错误。Windows 与 Web 分属不同图形后端，跨端验收另用 `--mean-rgb 3`。阈值以两款样例和本机实测为依据，新增项目应自行选取基线。

## 导出或核对已归档版本

在干净的 Git 工作区检出本地标签 `v0.1.0` 的提交。若在原目录中新建了游戏，可在临时目录单独克隆该标签进行导出，保留原工作区。`dist/` 中应已有和该版本的测试记录逐字节相同的四个独立游戏包、两个合集包与可选开发依赖包。下面命令会检查归档 CRC、SHA-256 和原始 PNG，导出源码与离线对照页，生成 `SHA256SUMS.txt`。如已有同名不同内容的文件，导出会停止。另选 `--dest` 时先把待核对 ZIP 放入该目录。

```powershell
python tools/export.py --ref v0.1.0 --devkit
python tests/offline.py --kit dist/Ifscape-v0.1.0-DevKit-win64-py314.zip --source dist/Ifscape-v0.1.0-Source.zip --reports reports/local/source-check --jobs 8
```

第二条命令直接从刚导出的源码 ZIP 复测，报告中的 `source.sourceSha256` 对应交付清单。归档内置的 `devkit.json` 记录封版前的 Git 导出测试。若仅持有源码 ZIP，从开发依赖安装步骤或普通构建开始，无需 Git 导出。
