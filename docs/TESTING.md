# 测试与本地发行

在仓库根目录打开 PowerShell，按 [快速开始](../README.md) 准备工具。日常输出放 `reports/local/`。使用脚本串联命令时逐条检查 `$LASTEXITCODE`，失败后停止，保留当前报告与复现输入。

开发报告与独立验收报告分别留在本地 `reports/`、`reviews/`，不提交新报告。需要跨会话保留的结论按[交接规则](../AGENTS.md)提炼到文字记忆。已有 v0.2.0 文件可直接做[离线核对](EXPORT.md)。文末的 v0.1.1 归档导出适用于旧标签。

## v0.3.0 路径与双端基线

先按[文件位置](LOCATIONS.md)隔离设置与玩家数据。使用干净的工程副本，双端都运行一遍。以下示例的 `$example` 指向《云笺驿站》副本，`$old` 指向只读的 v0.2.0 发行目录。

```powershell
$env:IFSCAPE_HOME = (New-Item -ItemType Directory "$job/profile").FullName
python -B -m unittest discover -s tests/cli -v
$w = python -B ifscape.py build $example -p windows --dev --json | ConvertFrom-Json
if (!$w.ok) { throw $w.error.message }
$b = python -B ifscape.py build $example -p web --dev --json | ConvertFrom-Json
if (!$b.ok) { throw $b.error.message }
python -B tests/path_players.py --bin $w.bin --web $b.bin --project $example --old $old --report "$reports/paths.json"
```

用原标签随附工具复测旧录制和合成反馈，见[玩家边界](PLAYER_BOUNDARIES.md)。比较模拟时，先在旧版隔离源码目录运行 `test $example -p web --report "$reports/paired/skyway/web/before.json"`。再在新版本下换成 `after.json`。另测 windows。用 `python tests/project_parity.py "$reports/paired" --project skyway --report "$reports/parity.json"` 核对各用例的版本、断言、全部快照和终局。可重复传 `--project`，名称对应配对目录。两个同 ID 副本应分别命名。

## v0.2.0 共创

按 [AGENTS](../AGENTS.md) 初始化本次 `$job`、`$reports` 和临时环境。只想复测现成发行包时，用下列命令检查两款游戏的普通版与开发版、四条旧录制和协作流程。各个脚本先校验清单，解压到临时目录。反馈测试会编译独立副本并替换其中的规则，副本不用于发行。

```powershell
$dist = 'dist/v0.2.0'
python -B tests/script_packages.py --dist $dist --reports "$reports/examples"
python -B tests/legacy_inputs.py --old dist/v0.1.1 --dist $dist --reports $reports
python -B tests/playtest.py --dist $dist --work "$job/proposals" --reports "$reports/beta" --jobs 8
python -B tests/playtest_boundaries.py --dist $dist --reports "$reports/beta"
```

没有旧包时可以跳过 `legacy_inputs.py`，该次复测便不包含旧录制的跨版本结论。小模板脚本改动和故障回退见[脚本指南](SCRIPTING.md)，反馈转交见[玩家操作](FEEDBACK.md)与[命令行复现](FEEDBACK_CLI.md)。单独复测实验时用 `tests/experiments.py`。实验只说明从开局重放与两个实例对照的代价。

倒带与双实例实验默认要求同端重复画面的 RGBA 逐像素相同。发行批次显式传入 `--allow-rounding`，沿用脚本示例的边缘采样容差。透明度必须相同，每个 RGB 通道最多差 1，整帧平均通道差不超过 0.0001 / 255。报告分开记录逐像素相等次数、变化像素数和最大差值。两种模式下模拟状态都须精确相同，原始图片和包清单仍按 SHA-256 逐一核对。

### 长局与累计步数

本机的[长局补测](../reports/v0.2.0/SUPPLEMENT.md)与主批次共用同一批开发体验包和普通玩家。以下为附加检查，不计入构建性能测量。脚本中的 `client`、`Driver` 和 `cli` 见[反馈测试](../tests/playtest.py)与[玩家操作](../tests/playtest_driver.py)。从源码复测时用独立目录重新构建，给每条路线使用新的玩家、反馈目录和临时存档。

1. **连续试玩**　在四个开发玩家中分别完成一次操作，暂停、单步、输入中文、保存并继续。按现实时间运行五分钟，每 30 秒观察一次逻辑帧、绘制、音频和资源，再次保存。用相同工程在另一端按 ID 依次重放两条反馈。确认两条记录各自独立，运行中逻辑帧和渲染帧不断增加，资源计数稳定，退出后引擎资源归零。
2. **快速推进**　从暂停状态以 `step` 送入固定步。以下每段按下指定键，步进后松开。《云笺驿站》依次向右 62 步，空走 5,958 步，R 一步，向上 33 步，空走 4,902 步，R 一步，向右 57 步。《潮汐花园》依次按 1 一步，空走 6,100 步，Z 一步，空走 4,301 步，按 2 一步。在空走段不按任何键。
3. **跨端核对**　余下的时间以每段至多 5,000 步空走到累计 36,017 步或 215,999 步。按 F8 打开面板，按 F7 单步一次，输入中文并保存。对端的 `feedback replay` 应复现原始版本、场景帧和累计步数。两次重开后，飞艇的两个场景帧分别为 25,061 和 205,043。后者再继续超过 216,000 步，检查新反馈不能保存、已保存的原件未变、草稿仍可读。此法只考察加速后的逻辑步和交接，不等同于连续运行一小时。

### 全新候选批次

[批次入口](../tests/release_batch.py)会在另一个目录复制外置游戏，按固定顺序执行下方的构建、回放、性能测量、离线恢复和导出。需要干净的 Git 提交、v0.1.1 标签和本地六个旧单包、共享开发依赖、原版独立验收输入与外置工程。v0.1.2 性能原始资料默认取 `reports/v0.1.2/iteration`，缺少时可按[测量方法](ITERATION.md)重建并用 `--iteration` 指向该目录。用新的批次，不能在已交付目录重做。

```powershell
$subject = 'D:\dev\ifscape_games\LumenRelay'  # 本机示例，路径由使用者指定
$options = @('--project', $subject, '--work', "$job/candidate", '--dest', "$job/candidate/dist",
             '--reports', "$reports/candidate", '--jobs', '8')
python -B tests/release_batch.py @options --list
python -B tests/release_batch.py @options
```

- `--list` 逐条显示实际命令。可另传 `--old`、`--review` 和 `--kit`，指定旧版发行目录、v0.1.0 复测输入与工具链依赖。默认实时采样 1,200 秒，每分钟一次。改用 `--seconds 15 --interval 5` 仅检查启停。
- 在同一提交上可用 `--start` 和 `--end` 限定连续阶段。恢复批次时保留原来的并发数、采样时长、间隔和各输入输出目录。运行失败时检查批次 `logs/` 中对应日志，按阶段输入要求重试。构建步骤需要空目录，源码有变化时创建新批次。构建、打包、测量期间不要修改受测文件，性能测量期间避免其他构建。
- `tools/release.py examples` 独立构建两款游戏的八个程序和 ZIP。`alpha`、`rules` 记录同一进程改动前后。`playtest` 捕获真实面板、原图、修改与模拟决定。`offline` 在没有 Git 的新目录仅用 ZIP 恢复工具、重建八个内置目标，并读回四个开发包生成的跨端反馈。
- `report` 和 `gallery` 生成两页离线对照。`review` 检查键盘操作、原图链接和布局。`export` 与 `verify` 分别组装和独立解压校验。只有核验完成后才将本批发行与报告保留到 `dist/v0.2.0` 和 `reports/v0.2.0`，再次执行[完整交付核对](EXPORT.md)。批次脚本不改动已有发行目录和标签。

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
python tests/runtime_edges.py --reports reports/local/runtime --jobs 8
```

`build --tests` 运行 C++ 断言。故意损坏候选场景的负例会向 stderr 输出保留旧场景的诊断，最终应按退出码和 `checks` 判定。`integration.py` 从两个模板在仓库外生成独立项目，测试中文路径、错误码、标准输入、即时查询、录制、关闭后重新链接和解压后图像与状态。`tutorial.py` 编译开发指南中的 C++ 和程序化模型。`tooling.py` 包括 CLI 单测与四款游戏的美术复现。`runtime_edges.py` 编译独立小项目，检查双端休眠体、传感器、混合场景残影、错误回退、20 次重置与释放。

改构建系统时，重点看 `templates/summary.json` 中 `incremental` 的文件名、父目录大小写和丢失的 Web 链接产物。改输入系统时，生成单包后运行下方 `input_edges.py`。Windows 测试只给本次创建的隐藏窗口发送消息，浏览器使用真实页面的键盘和指针事件。输入测试还会直接调用 EXE，检查同批次报告、回放与 PNG 的冲突拒绝行为。

### 渲染和重载回归

```powershell
$work = Join-Path $env:TEMP ("render-" + [guid]::NewGuid().ToString("N"))
python tests/render/fixture.py $work --jobs 8
python tests/render/check.py $work --report reports/local/renderer/verification.json --screens reports/local/renderer/screenshots
```

`fixture.py` 创建独立工程，包括同一模型的 GLB、外部 glTF、内嵌 glTF、正交投影及其他变体。`check.py` 逐像素验证转换，检查光影、骨骼、材质、图集与排序的实际变化。在可丢弃的副本中注入坏配置、缺失实体、坏图像、坏模型与着色器编译错误，要求原会话继续接受输入、保留 GPU 对象数和图像。编辑引擎后可在同一工作目录加 `--reuse` 重编译。该目录包含测试构建和截图。

### 基础探针

`python tools/toolchain.py windows` 和 `python tools/toolchain.py web` 构建同源最小程序。`python tools/test_probe.py` 比较实际像素和逻辑位置，默认写入 `reports/local/platform`。可用 `--reports` 另选输出目录。

## 发行两个示例和合集

以下命令相互依赖，按顺序运行。每次选择空的工作目录。`$dist` 和 `$reports` 使用同一个批次，避免将旧授权清单或过期截图装入新包。

```powershell
$batch = "qa-" + (Get-Date -Format "yyyyMMdd-HHmmss")
$work = "$job/build"
$dist = "$job/dist"
$reports = "reports/local/$batch"
python tools/release.py build --fresh --work $work --dest $dist --reports $reports --jobs 8
python tests/acceptance.py --dist $dist --reports $reports
python tools/release.py collect --work $work --dest $dist --reports $reports
python tests/showcase.py --dist $dist --reports $reports
python tests/input_edges.py --dist $dist --reports $reports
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
| input_edges | 按下后移动、左右组合键、两种释放顺序、滑翔和动画、失焦清除、同页面回放比较与原生文件预检 |
| recording / realtime | 双向录制回放、大输入、实时键鼠、缩放、存档隔离和音频信号。支持重复传入 `--browser` 指定浏览器 |
| benchmark | 固定回放进入游玩阶段后预热。计时期间避免其他并行构建。表格口径见 [性能说明](../reports/v0.1.1/PERFORMANCE.md) |
| repeatability | 同一发布包多次独立通关。每次在同一逻辑帧连续画三次，检查同端状态完全一致，再逐对比较不同 PNG 的解码 RGB。默认平均通道差上限 0.001 / 255 |
| live_cycle / tooling | 重复启停、录制与进程退出，CLI 及美术工具测试 |
| review | 交叉核对散列和独立 RGB 计算，生成可直接双击的 `index.html`，检查各帧链接、对照滑块及响应式布局 |

整套发行检查需要 Windows 桌面、OpenGL 3.3、可用音频设备、Chrome 或 Edge、VS 工具和本地 Web SDK。`tests/offline.py --kit 依赖包路径 --reports 输出目录` 另行验证从当前 Git HEAD 导出的源码。可用 `--source 文件.zip` 指定源码包。脚本在临时目录中恢复依赖、清空继承的 SDK 变量、关闭 pip 索引并设置子进程不可用代理，随后重建四款内置游戏的八个目标并通关。详见 [离线工具](DEVKIT.md)。

单项目交付用 `python ifscape.py package <id> -p windows` 和 `-p web`。需要独立输出位置时传 `--dest`。保留 ZIP、旁边的清单、README 与许可声明。Web 站点部署说明见 [玩家指南](../tools/showcase/PLAY.md)。本地生成文件不会对外发布。

## v0.1.1 三款游戏升级回归

需要原有 `dist/` 下的 v0.1.0 单包和清单、外部项目及独立验收资料。将下面的命令插入上方脚本的 `benchmark.py` 所在处，**替换**两款游戏的基准命令，最后再生成对照页。`$dist`、`$reports` 和 `$work` 仍为本次新建批次。完整长测期间不要同时跑其他测试或构建。

```powershell
$g = 'D:\dev\ifscape_games\LumenRelay'  # 本机示例，可替换为实际外置项目路径
$audit = Join-Path (Get-Location).Path 'reviews/Ifscape-v0.1.0-review'
python tests/compatibility.py --project $g --review $audit --work "$work/lumenrelay" --dist $dist --reports $reports --jobs 8
python tests/upgrade_build.py --project $g --reports $reports --jobs 6
python tests/upgrade_parity.py --old dist --lumen-old "$g/dist" --lumen $g --dist $dist --review $audit --reports $reports
python tests/benchmark.py --dist $dist --reports $reports --runs 3 --lumen $g
python tests/soak.py --dist $dist --reports $reports --progress "${reports}-progress" --lumen --seconds 15 --interval 5
```

- `compatibility.py` 读取外部源文件并在临时副本中构建。两端都检查六关、原版录制、画面、进度和音频，再核对构建前后的源文件散列。`--verify-only` 可复用已有单包，证据输出应另选目录。
- `upgrade_build.py` 需本地 Git 标签 `v0.1.0`。从标签导出旧引擎，对临时副本先构建旧版，再用新引擎在两个旧目录直接构建。检查错误复用被拒、目录保留、CMake 指向当前引擎以及升级前后六关结果。
- `upgrade_parity.py` 从 ZIP 独立解压，两版分别重放同一脚本。按序逐一比较所有快照、最终状态、断言、截图名称与帧号。状态采用 `--simulation` 的字段范围，数值容差为零。颜色情况见下节。原版和新版故意表现不同的六个用例，单独查阅 [修复对照](../reports/v0.1.1/FIXES.md)。
- `soak.py` 使用正常时钟，同时运行三组 Windows / Chrome 进程。按设定间隔检查帧号、渲染次数、会话代次、音频激活、玩法状态、诊断与资源计数，结束时截取真实画面并检查释放。上方命令复测启停。运行观察可另选报告目录，用 `--seconds 1200 --interval 60` 采样 20 分钟。无外部包时去掉 `--lumen`，仍可对两个内置游戏长测。
- 完整归档还汇集 `platform/`、`runtime/`、`renderer/`、`templates/`、`tutorial/`、`devkit.json` 及首轮复现证据。已交付的 `reports/v0.1.1/` 和旧版历史只作参照，日常复测请另选目录。

## 如何判断两次截图的差别

文件传递和解压用原始 SHA-256。新渲染的画面即使输入和状态相同，也可能在少量像素上相差一个颜色级。先检查种子、帧号与 `compare A.json B.json`，再用 `compare A.png B.png --mean-rgb 0.001` 查看平均通道差、最大通道差、变化像素数和差异包围盒。重点核对交互物、按钮和字符，避免整图平均值掩盖局部错误。Windows 与 Web 分属不同图形后端，跨端验收另用 `--mean-rgb 3`。阈值以两款样例和本机实测为依据，新增项目应自行选取基线。

## 导出或核对已归档版本

在干净的 Git 工作区检出本地标签 `v0.1.1` 的提交。若在原目录中新建了游戏，可在临时目录单独克隆该标签进行导出，保留原工作区。`dist/v0.1.1/` 中应已有和该版本的测试记录逐字节相同的六个独立游戏包、两个合集包与可选开发依赖包。下面命令会检查归档 CRC、SHA-256 和原始 PNG，导出源码与离线对照页，生成 `SHA256SUMS.txt`。如已有同名不同内容的文件，导出会停止。另选 `--dest` 时先把待核对 ZIP 放入该目录。

```powershell
python tools/export.py --ref v0.1.1 --dest dist/v0.1.1 --devkit
python tests/offline.py --kit dist/v0.1.1/Ifscape-v0.1.1-DevKit-win64-py314.zip --source dist/v0.1.1/Ifscape-v0.1.1-Source.zip --reports reports/local/source-check --jobs 8
```

第二条命令直接从刚导出的源码 ZIP 复测，报告中的 `source.sourceSha256` 对应交付清单。归档内置的 `devkit.json` 记录封版前的 Git 导出测试。若仅持有源码 ZIP，从开发依赖安装步骤或普通构建开始，无需 Git 导出。
