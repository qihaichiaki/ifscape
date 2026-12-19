# 测试与复验

在仓库根目录打开 PowerShell，[准备开发环境](../getting-started/source.md)。日常修改从[现有测试](#checks)或[游戏回放](#改一个游戏时)选起。完整发行还需要外置工程与已有归档，见[完整批次](#batch)。

<a id="checks"></a>

## 先找现成的验证办法

改引擎时，从仓库根目录运行 `python -B -m tests`。这个入口自动准备独立目录，**不需要**预先设置 `$job`。只想查找时，用标准 Python 即可。改某一款游戏时，用下文的 [`ifscape.py test`](#改一个游戏时)。

```powershell
python -B -m tests --find jump
python -B -m tests --find feathers
python -B -m tests --list --for toolchain/workspace/locations.py
python -B -m tests --changed
python -B -m tests cli.locations studio.active_paths --json
python -B -m tests
```

| 场景 | 行为 |
| --- | --- |
| 找同类检查 | `--find TEXT` 搜索路径、ID、说明和正文，包括脚本、辅助工具和回放中的断言。结果标出首个命中行、相关 Python 用例或 C++ 测试函数，JSON 中的 `line` 从 1 起算。左列是可运行的 ID。`-` 表示按文件自己的用法执行或引用。 |
| 先看计划 | `--list` 显示 ID、环境和源文件。结合 `--for 路径…` 或 `--changed [提交]` 查看这次会跑哪些检查。查找和列计划都不会创建报告、编译或启动玩家。 |
| 按改动验证 | `--changed` 合并基线到索引的差异、本次暂存、未暂存和未跟踪文件，包含移除及重命名两端。默认基线为 HEAD，提交后可传上一个提交。匹配项取并集，附带结构检查。未映射路径或没有差异时回到全套 Python 测试。无 Git 时用 `--for`。 |
| 指定范围 | 直接传一个或多个 ID。也可以传 `cli`、`studio`、`integration`、`e2e`、`performance` 选择该目录的 Python 单测。`unit` 或省略所有参数运行全套单测。 |
| 交给 Agent | `--json` 输出一个 JSON 文档。看 `ok`、`checks`、`skipped`、`unmatched` 和 `suggested`。路径规则给出起点，跨模块调用、用户体验与漏测风险仍需开发者判断。 |

**测试运行工作区代码。** `testTarget` 为 `worktree`，不会切换到基线或检出暂存区。若同一路径既有暂存改动又有未暂存改动，`--list --changed` 会列出 `unverifiedStaged`。即使把工作区文件恢复到 HEAD，待提交的改动也会参与选测。实际运行 `--changed` 时，`checksPassed` 记录检查结果，有这类未测试的暂存版本则整体 `ok` 为假，退出码为 1。可用 `git diff --cached` 和 `git diff` 核对两份内容，保留需要的改动后再验。只想测试工作区的特定功能可用 ID 或 `--for`。[风格检查](style.md)另行核对暂存源码。

在移除可选 Studio 的源码副本里，`--list` 和路径建议会省略依赖 Studio 的任务。直接指定这些 ID 会提示安装 Studio。`--find` 仍能找到源码中保留的专项脚本和辅助工具。`tooling` 要求全部 CLI 用例执行，包括 Studio 的打包测试。请在原始源码树中运行，安装独立 Studio 组件后可用 `cli` 检查可执行的用例。

单独运行 `python -B -m tests tooling` 或发行脚本时，`tooling.json` 包含完整 CLI 结果与素材摘要。与任意 CLI 单测合跑时，例如 `python -B -m tests unit tooling`，计划会补齐全部 CLI 模块，每个只执行一次，跳过也判为失败。此时 `tooling` 的 `artOnly` 为真，单测记录在 `summary.json` 和各模块日志中，素材单独写入 `tooling/art.json`。

**需要编译、浏览器或额外工具的项目按 ID 显式运行。** 按路径选出的 `suggested` 仅列为建议。先按[源码入门](../getting-started/source.md)准备依赖。`python` 单测包含使用 Pillow、NumPy 等库的用例，无需 C++ 编译器。`python+art` 还会重建示例资源。`windows` 和 `web` 分别使用本机编译与 Web 工具链，`both` 同时需要两端。Web 检查要有可用浏览器。`git+lint` 见[源码风格](style.md)。`--jobs` 控制每次构建的并发数。

```powershell
python -B -m tests core
python -B -m tests replay.platform2d
python -B -m tests audio_balance music_fades audio_changes --jobs 4
python -B -m tests locations navigation shortcuts
```

- 对 `examples/`、`templates/`、`tests/fixtures/` 下有 `game.json` 和 `tests/*.json` 的工程，按目录名自动生成 `replay.<目录名>`，不扫描个人游戏库。ID 重名时列出两处来源并停止，避免误跑另一套回放。Windows 路径选测忽略大小写。检索和单测发现跳过重定向文件。例如 `--find feathers` 能找到现成的 `examples/vale/tests/feathers.json`，运行 `python -B -m tests replay.vale` 会验证它所在的整套回放。只跑某一条见下文的[游戏测试](#改一个游戏时)。
- 双端回放调用原 CLI，在 `parity.json` 核对断言、资源释放、快照和末态。`replay.tide` 和 `replay.vale` 沿用[双端验收](../../tests/integration/acceptance.py)的模拟数值绝对容差 0.0001，记录最大偏差和字段路径。其他套件用零容差。断言记录须一致。视觉子目录、压力脚本、听感与真实时序另验。
- 结果在 `.local/reports/check-*/summary.json`，每项保留独立日志，失败时另含末尾诊断。一次失败不会掩盖后续项目。退出码 0 表示所选检查通过，1 表示检查失败、全未执行或存在上述未验暂存版本，2 表示参数或启动错误。总测试数和跳过数只统计单测。发生跳过时看具体原因。
- 每轮使用独立设置、游戏库与临时文件，子进程不继承个人 `IFSCAPE_HUB_CONFIG`。实际检查通过后清理本轮临时目录，包括仅因暂存版本不同而未完成的情况。检查失败或传 `--keep` 时保留并返回 `work`。耗时对照、完整发行与需要原始资料的检查仍按各自的流程执行。

### 补一项可复用的测试

1. 先用 `--find` 查相似行为。能用固定输入表达的玩法，优先补游戏回放。要验证模块边界时，在对应的 `tests/<分类>/test_*.py` 或 `apps/studio/tests/test_*.py` 里写标准 `unittest`，下次列计划就能发现。长任务、真实窗口或依赖历史样本的脚本保留显式入口。
2. 复用[单行 JSON 与退出码检查](../../tests/support/cli.py)、[临时工程库](../../tests/support/workspace.py)、[合成反馈与截图](../../tests/support/feedback.py)、[玩家宿主和资源释放](../../tests/support/host.py)、[包清单核对](../../tests/support/package_support.py)或 [Studio 浏览器操作](../../apps/studio/tests/browser.py)。跨端运行已有回放可直接用 [replays.py](../../tests/integration/replays.py)。不要导入另一个 `test_*.py` 的私有辅助函数。

   复测 Windows 文件占用时，用 [`block_reads(path)`](../../tests/support/workspace.py) 持有真实句柄。在 `with` 中可提前释放，`allow_rename=True` 还能模拟[请求改名后暂时无法读取](../../tests/integration/live_cycle.py)的情况。

   验证界面时序时，等具体的请求或可见状态。例如 [自由飞行测试](../../apps/studio/tests/navigation.py)用 `freeze_with_pending(page, "view")` 暂缓相机写入，让输入焦点先进入 F8 反馈框，收到回复后再检查焦点和正文。

3. 为新的跨模块关系补充[路径建议](../../tests/catalog.py)和适用的正反例。只有可用仓库自带输入独立运行的专项脚本才适合加成 ID。运行 `python -B -m tests integration.checks integration.layout` 核对发现、隔离、引用和依赖方向。
4. 复验时记录提交、命令、目标平台和失败条件。开发自测、独立验收与创作者的体验判断[分开记录](../design/vision.md#acceptance)。

<a id="scratch"></a>

## 准备测试目录

直接调用下方脚本时，先按[源码入门的临时目录示例](../getting-started/source.md#scratch)设置 `$job`、`$reports`、`IFSCAPE_HOME` 与进程临时目录。开发报告和独立验收资料分别放在 `.local/reports/` 与 `.local/reviews/`。工作树只保留可复用的结论、测试及方法。

## 改一个游戏时

```powershell
python ifscape.py validate tide --json
python ifscape.py test tide --headless --json
python ifscape.py test tide -p web --json
python ifscape.py screenshot tide --script visual/reef.json --out "$reports/windows.png"
python ifscape.py screenshot tide -p web --script visual/reef.json --out "$reports/web.png"
python ifscape.py compare "$reports/windows.png" "$reports/web.png" --mean-rgb 3
python ifscape.py benchmark tide --script visual/reef.json --render --warmup 120 --frames 900
```

用 `test` 检查玩法，用 `inspect --select /state` 读取关键结果。测试按文件名扫描项目 `tests/*.json`，嵌套的视觉用例需显式指定。整套测试和 `--script` 都会在读取回放前拒绝链接或联接。默认 Windows 纯逻辑脚本不创建窗口。带 `capture` 的脚本执行真实渲染。Web 自动化运行真实无头浏览器与 WebGL 2。截图 PNG 从实际帧缓冲读出。字节相同可用 SHA-256 验证，跨后端建议同时看状态和原图。

- 设计输入序列、初始场景与种子。让回放通过正常操作达到目标，在关键帧添加 `snapshot` 和 `assert`。用 `tap` 时记入按下与释放两帧。参考 [九珠通关](../../examples/tide/tests/win.json)、[九羽通关](../../examples/vale/tests/feathers.json)。
- 保存一份基线和改动后的 `--report`，用 `compare` 限定路径、误差与输出条数。不要用 `--set /state` 直接设置通关结果。实际游玩可录制，见 [实时指南](../manual/live.md)。
- `test` 的套件报告给出用例摘要和各个 `cases[].report` 的完整路径。检查 `ok`、`errors`、失败断言的实际值、脚本位置和最终帧。`released` 应在会话关闭后归零。资源计数衡量引擎持有的文件、PCM 和图形对象，不能替代系统内存分析。
- 一次性修改配置可以用 `--set /config/...`，场景与资源改动可在原生开发玩家按 F5 或使用 Web 的 `patch` 验证。C++、字形集合或 Web 预加载内容持久化变更需重新构建。

## 改引擎或工具时

修改约定和按行检查见[源码风格](style.md)。下列命令便于单独复现底层脚本，常规验证直接用[日常入口](#checks)。

下方的 `test_layout` 检查文档中的本地链接、发行批次使用的脚本路径和最小 Python 环境下的命令行入口。检查链接前，先把要提交的新文档和代码加入 Git 索引。

修改若境标志时，编辑[矢量原稿](../../apps/hub/branding/ifscape.svg)，运行 `python apps/hub/branding/icon.py` 同步浅底版、单色版、Windows 图标、工作台、网页和[首页横幅](../assets/ifscape.svg)。加上 `--check` 可只检查差异。生成图标使用开发环境里的 Playwright 和桌面浏览器。

| 改动范围 | 从哪里选测试 |
|---|---|
| C++ 内核、命令行和 Studio | [内核测试](../../engine/tests)、[命令行测试](../../tests/cli)、[工作台测试](../../apps/studio/tests) |
| 跨模块行为、已有故障、画面差异 | [集成测试](../../tests/integration)、[回归测试](../../tests/regression)、[画面测试](../../tests/visual) |
| 工作包和玩家操作、版本升级、性能 | [端到端测试](../../tests/e2e)、[版本兼容](../../tests/compatibility)、[性能测量](../../tests/performance) |
| 复用测试数据或宿主 | [专用小工程](../../tests/fixtures)、[测试辅助工具](../../tests/support) |

```powershell
python ifscape.py build tide --tests --json
python -m unittest tests.integration.test_layout -v
python -m unittest discover -s tests/cli -v
python -m unittest discover -s apps/studio/tests -v
python tests/cli/integration.py --jobs 8 --summary-dir "$reports/templates"
python tests/integration/tutorial.py --jobs 8 --reports "$reports/tutorial"
python tests/integration/tooling.py --reports "$reports/tooling"
python tests/regression/runtime_edges.py --reports "$reports/runtime" --jobs 8
```

`build --tests` 运行 C++ 断言。故意损坏候选场景的负例会向 stderr 输出保留旧场景的诊断，最终应按退出码和 `checks` 判定。`integration.py` 从两个模板在仓库外生成独立项目，测试中文路径、错误码、标准输入、即时查询、录制、关闭后重新链接和解压后图像与状态。[tutorial.py](../../tests/integration/tutorial.py) 直接读取 [C++ 计数器](../reference/cpp.md)和[钟摆教程](../tutorials/assets.md)的代码块，生成模型并在两端检查输入与截图。`tooling.py` 包括 CLI 单测与四款游戏的美术复现。`runtime_edges.py` 编译独立小项目，检查双端休眠体、传感器、混合场景残影、错误回退、20 次重置与释放。

改构建系统时，重点看 `templates/summary.json` 中 `incremental` 的文件名、父目录大小写和丢失的 Web 链接产物。改输入系统时，生成单包后对测试宿主目录运行 `python tests/regression/input_edges.py --dist "$hosts" --reports "$reports"`。Windows 测试只给本次创建的隐藏窗口发送消息，浏览器使用真实页面的键盘和指针事件。输入测试还会直接调用 EXE，检查同批次报告、回放与 PNG 的冲突拒绝行为。

### 渲染和重载回归

```powershell
$work = Join-Path $env:TEMP ("render-" + [guid]::NewGuid().ToString("N"))
python tests/visual/fixture.py $work --jobs 8
python tests/visual/check.py $work --report "$reports/renderer/verification.json" --screens "$reports/renderer/screenshots"
```

`fixture.py` 创建独立工程，包括同一模型的 GLB、外部 glTF、内嵌 glTF、正交投影及其他变体。`check.py` 逐像素验证转换，检查光影、骨骼、材质、图集与排序的实际变化。在可丢弃的副本中注入坏配置、缺失实体、坏图像、坏模型与着色器编译错误，要求原会话继续接受输入、保留 GPU 对象数和图像。编辑引擎后可在同一工作目录加 `--reuse` 重编译。该目录包含测试构建和截图。

### 基础探针

`python toolchain/build/toolchain.py windows` 和 `python toolchain/build/toolchain.py web` 构建同源最小程序。`python scripts/test_probe.py` 比较实际像素和逻辑位置，默认写入当前报告根的 `local/platform`。可用 `--reports` 另选输出目录。

## 如何判断两次截图的差别

文件传递和解压用原始 SHA-256。新渲染的画面即使输入和状态相同，也可能在少量像素上相差一个颜色级。先检查种子、帧号与 `compare A.json B.json`，再用 `compare A.png B.png --mean-rgb 0.001` 查看平均通道差、最大通道差、变化像素数和差异包围盒。重点核对交互物、按钮和字符，避免整图平均值掩盖局部错误。Windows 与 Web 分属不同图形后端，跨端验收另用 `--mean-rgb 3`。阈值以两款样例和本机实测为依据，新增项目应自行选取基线。

## 二维动作与普通玩家

[平台动作教程](../tutorials/platformer.md#验证)列出各项测试的运行方法。

- 引擎自带的 [Lua 小工程](../../tests/fixtures/platform2d/assets/scripts/main.lua)和[边界回放](../../tests/fixtures/platform2d/tests)，含宽限边界、离墙、缓存冲刺、下穿、误落地和图集。原生核心用 `build skyway --tests`。用 [timing](../reference/cli.md#比较按键时点)观察前后两步，用 [常速区间](../reference/cli.md#常速检查一段回放)检查实际展示、声音请求和首次加载。
- [平台动作模板](../../templates/platformer/README.md)提供一份能调参的通关例子。双端分别跑 `python -B ifscape.py test templates/platformer -p windows` 和 `python -B ifscape.py test templates/platformer -p web`。两份外置工程另见[实践记录](../design/benchmarks.md#practice-040)。
- 已有同版本的两套 `test --report` 时，可用 `python -B tests/support/paired_reports.py "$reports/windows/tests.json" "$reports/web/tests.json" --report "$reports/parity.json"` 一次核对全部用例、断言、资源释放、快照和末态。摘要文件与同名的 `-cases` 目录一起保留。对应版本、项目、平台与用例集合必须匹配，结果写入新文件。模拟采用 `compare --simulation` 的字段，默认数值零容差，明确传 `--tolerance` 时只放宽模拟数值。脚本内容与构建身份须单独核对，图像、声音与实际帧间隔另验。
- 根据改动选择下表的专题检查。先[准备测试目录](#scratch)。每项使用未占用的子目录，例如 `python -B tests/regression/music_fades.py --work "$job/music" --reports "$reports/music"`。

| 脚本 | 检查内容 |
|---|---|
| [trace_coverage.py](../../tests/regression/trace_coverage.py) | 区分字段缺失、显式空值、没有样本和结果被截断 |
| [platform2d_render.py](../../tests/visual/platform2d_render.py) | 实际帧的图集、透明闪白、局部光照、离屏裁切和重载 |
| [paced_replay.py](../../tests/regression/paced_replay.py) | 指定区间按常速播放，核对前后模拟、跨重置和抓帧 |
| [music_fades.py](../../tests/regression/music_fades.py) | 短音倍率、曲目切换、渐变与快进后的声源位置 |
| [audio_balance.py](../../tests/regression/audio_balance.py) | 同步触发分组、立体声平衡、离线超限步号与两端的声道峰值 |
| [audio_changes.py](../../apps/studio/tests/audio_changes.py) | 反馈对照中的声音差异定位、区间标记和两侧试听 |

### 截取带声音的短片

源码侧可选的[预览脚本](../../tests/regression/replay_preview.py)给动作评审用。需要已构建的 Windows 测试宿主、匹配的 Studio、Chromium 和开发机上的 PyAV（本机使用 18.1.1，需能编码 libx264 和 AAC）。PyAV 不随工作包与游戏分发。先[隔离临时目录](#scratch)，再选新的输出目录。下面的 `$game` 是连续输入的外置工程。省略 `--cli "$cli"` 时使用当前源码和 Studio 服务的静态目录。指定工作包 CLI 时，从同包 `Engine/Studio.json` 定位并核对监听模块。工作包有 `package.json` 时还会核对其中的 Studio 清单摘要。缺件或内容不匹配时停止。

```powershell
python -B tests/regression/replay_preview.py "$game" --cli "$cli" --build-dir "$b" --script finish.json --ticks 1 180 --out "$reports/opening"
```

- 取首尾都包含的 1～900 步，每秒 60 帧。使用偶数宽高，最多 1920 × 1080 个像素。保留原来的按键、鼠标、种子和前缀断言，用 `inspect` 的采样逻辑生成临时输入，替换原有快照与抓帧。拒绝改状态、暂停、重启和切场景命令。每步从游戏帧缓冲取一次图。长片段临时 PNG 可能需要数 GiB，正常结束即清理。
- `preview.json` 记下输入和视频散列、原图按步排列的 SHA-256、音频帧数与编码前峰值。可与另一次 `inspect --capture-at` 的 `captures[].sha256` 对照。MP4 有损压缩，精确像素检查仍用原图。
- 声音取自同次 `--track-audio` 的事件，用 Studio 的监听器和浏览器离线音频上下文重建，接续截入点前的乐曲。调度受浏览器音频块大小影响。首尾各最多 10 毫秒淡入淡出。没有录制桌面、麦克风或系统音频。此片用于观察动作先后和节奏，真实帧间隔用 `--pace` 测，原生削波另用 `--mix-audio` 查。
- 输出目录供本地评审。项目含 `NOTICE.txt` 时一同复制。对外使用前另查游戏和资源的授权范围。

### 普通玩家的真实按键

- Windows 与 Web 的普通游戏 ZIP 可用 [retail_route.py](../../tests/e2e/retail_route.py)复查。只在可信的本轮产物上运行，使用匹配的引擎与游戏源码。`$game` 是外置工程，`$dest` 是包括 ZIP 与清单的同一打包目录。先[隔离数据](#scratch)。下面用外置《风栖小狐》首段示例，键位与存档字段按实际工程调整。

```powershell
$route = @($game, '--dist', $dest, '--script', 'firstlight.json', '--until', '288',
           '--expect', '/windroost_v1/unlocked=2', '--resume-key', 'C')
python -B tests/support/isolated_desktop.py --timeout 100 tests/e2e/retail_route.py @route -p windows --reports "$reports/first-win"
python -B tests/e2e/retail_route.py @route -p web --reports "$reports/first-web"
```

脚本核对内容身份、压缩包和清单，在空目录解压，检查正式玩家边界。按真实时钟发送键盘操作，再核对首次存档与关闭重开的内容。时间单位是 1/60 秒，`--until` 指输入时长，之后释放还按着的键。限开头连续的纯键盘操作，不能中途改状态。略过原断言、抓图和快照。可多次传 `--expect` 检查存档内的 JSON 字段。结果不能代替固定步回归。

Windows 要求隔离桌面，仅对已核验进程的窗口发消息，不抓桌面图。Web 在独立浏览器上下文用 HTTP 启动，保留页面首屏、到达、重开和可选继续按键后的图。检查 `player.json` 里的输入时刻、`openMs` 与 Web 的 `firstKey`，后者记录 DOM 事件处理区间与下一次动画回调，不等于设备到屏幕延迟。再次按键后的实际房间需结合图或另一处存档核对。

## 长局与累计步数

使用[反馈测试](../../tests/integration/playtest.py)与[玩家操作](../../tests/support/playtest_driver.py)检查重开后的累计步数。每条路线用新的共创体验版副本、反馈目录和临时存档。

1. **连续试玩**　在四个开发玩家中分别完成一次操作，暂停、单步、输入中文、保存并继续。按现实时间运行五分钟，每 30 秒观察一次逻辑帧、绘制、音频和资源，再次保存。用相同工程在另一端按 ID 依次重放两条反馈。确认两条记录各自独立，运行中逻辑帧和渲染帧不断增加，资源计数稳定，退出后引擎资源归零。
2. **快速推进**　从暂停状态以 `step` 送入固定步。以下每段按下指定键，步进后松开。《云笺驿站》依次向右 62 步，空走 5,958 步，R 一步，向上 33 步，空走 4,902 步，R 一步，向右 57 步。《潮汐花园》依次按 1 一步，空走 6,100 步，Z 一步，空走 4,301 步，按 2 一步。在空走段不按任何键。
3. **跨端核对**　余下的时间以每段至多 5,000 步空走到累计 36,017 步或 215,999 步。按 F8 打开面板，按 F7 单步一次，输入中文并保存。对端的 `feedback replay` 应复现原始版本、场景帧和累计步数。两次重开后，飞艇的两个场景帧分别为 25,061 和 205,043。后者再继续超过 216,000 步，检查新反馈不能保存、已保存的原件未变、草稿仍可读。此法只考察加速后的逻辑步和交接，不等同于连续运行一小时。

<a id="batch"></a>

## 完整批次

在 Windows 桌面准备 OpenGL 3.3、音频设备、Chrome 或 Edge、开发与 Web 工具链。使用干净的提交，确认已备齐下方的历史材料，注意正式玩家的[窗口截图条件](#windows-隔离运行)。设置 `$lumen`、`$dragon`、`$earlier` 分别指向《星灯回路》《灰烬长桥》龙醒版与上一版的可信副本。

**发行批次单独准备目录。** 在仓库根目录新开 PowerShell。工作目录与发行物必须在仓库外，以下示例使用仓库旁的新目录，可换到有足够空间的短路径。报告放在独立的 `.local/reports/local/<批次>` 或仓库外。三处输出都要避开原工程和历史资料。不要沿用日常测试的 `$job` 和 `$reports`。

```powershell
$tag = 'ifs-' + [guid]::NewGuid().ToString('N').Substring(0, 8)
$job = Join-Path (Split-Path -Parent $PWD.Path) $tag
$reports = Join-Path $PWD ".local/reports/local/$tag"
$env:IFSCAPE_HOME = (New-Item -ItemType Directory -Path "$job/home" -ErrorAction Stop).FullName
$env:TMPDIR = $env:TEMP = $env:TMP = (New-Item -ItemType Directory -Path "$job/temp" -ErrorAction Stop).FullName
$options = @('--project', $lumen, '--ash', $dragon, '--ash-old', $earlier,
             '--work', "$job/run", '--dest', "$job/dist", '--reports', $reports, '--jobs', 8, '--desktop')
python -B tests/e2e/release_batch.py @options --list
if ($LASTEXITCODE) { throw 'Check the batch directories' }
python -B tests/e2e/release_batch.py @options --check
if ($LASTEXITCODE) { throw 'Check the batch inputs' }
python -B tests/e2e/release_batch.py @options
```

`--list` 检查路径关系并列出命令，`--check` 另查初始空目录或已有批次记录、工程清单和历史材料入口，并按 `lumen/results.json` 核对 Windows 与 Web 各 12 张参考原图的 SHA-256。`--project` 的 ID 必须是 `lumenrelay`。`--ash` 和 `--ash-old` 要指向同一工程 ID 的两个不同副本，版本与玩法仍需复验。两种预检都不创建批次或启动玩家。实际运行时才核对工作树、包内文件和游戏行为，并对照原图比较像素。

[批次入口](../../tests/e2e/release_batch.py)核对同一提交和工程身份，创建七份副本。原生窗口消息仅发往测试启动的子进程。`--desktop` 在 Windows 检查真实显示区域。连接两块屏幕时会打开临时的可见 Chromium，把工作台与拆出的面板放到不同屏幕，测试选择联动、跨窗口编辑、撤销和找回。只捕获自身网页内容。单屏时记录跳过。需要全程无头运行 Studio 测试时去掉此选项。

完整运行需要下列对照数据。原始材料未随 Git 分发，缺少输入时仍可运行本页的日常测试。不要用新生成的画面替代旧原图。

| 默认位置 | 用途 | 另选位置 |
| --- | --- | --- |
| `dist/v0.1.1/`、`dist/v0.2.0/`、`dist/v0.3.0/` | 校验之前的玩家和录制。原始输入直接读取各版 Review ZIP。 | `--old`、`--previous`、`--studio-previous` |
| `.local/reviews/Ifscape-v0.1.0-review/` | `lumen/` 中的输入、结果与两端原图，以及 `release/*-double.json` 回放 | `--review` |
| `.local/reports/v0.1.2/iteration/` | 比较同一批次的构建耗时 | `--iteration` |
| `dist/v0.1.1/Ifscape-v0.1.1-DevKit-win64-py314.zip` | 离线安装依赖 | `--kit` |

每条命令单独记录到工作目录的 `logs`。失败先核对输出。`--start` 和 `--end` 选择闭区间，适合已具备全部前置输入的同批复测。已有输出要求空目录的步骤须用新批次。版本、输入或提交改变时换新位置。性能测量期间避免其他编译与图形任务。持续运行默认 1200 秒，每 60 秒采样。缩短的试跑不能替代完整交付。

| 步骤 | 复查目标 |
| --- | --- |
| build 至 showcase | 回放宿主、共创、正式 ZIP 和合集的独立启动、通关、开发入口边界、原图与包内容 |
| paths 至 boundaries | 临时用户根、历史数据读取与旧版配套复现、七个工程双端回放、旧录制、共创转交 |
| alpha 至 soak | 脚本错误与热改、增量构建、升级、模板、渲染、资源释放、实时输入与长期运行 |
| documents 至 launch | 文档模型、实际窗口交互、同 ID 副本、换根、飞行与改键、观察编辑、回看、定位、提案对照、性能和可试玩入口 |
| source 至 verify | 无工作台离线恢复、安装组件、交互报告与[最终校验](release.md) |

### 升级与数据保护

`upgrade030` 需要本批 `players` 生成的正式包、共创包和测试宿主。前版 `--previous` 参数沿用 v0.2.0，保留既有旧录制和同目录升级检查。单独执行[本次升级](../../tests/compatibility/upgrade_studio.py)时，直接给脚本的 `--previous` 指向 v0.3.0。

```powershell
python -B tests/e2e/release_batch.py @options --start upgrade030 --end upgrade030
# 或单独指定已建好的包，报告放新目录
python -B tests/compatibility/upgrade_studio.py --previous dist/v0.3.0 --hosts "$job/run/hosts" --dist "$job/dist" --reports "$($reports)-standalone/v030" --jobs 3
```

- 依据 [v0.3.0 清单](../../scripts/evidence.py)核对 SHA256SUMS、Source、Studio、Review 和使用的玩家包。脚本自动在临时 Win32 桌面运行，使用独立源文件副本、构建目录和玩家数据。
- 《汐光游记》两端分别在原版正式包用普通按键通关。Windows 两份解包副本关联同一临时数据根，Web 在同一临时来源切换页面。新版正式包重开，按 M 应反转旧偏好并保留成绩。
- 《云笺驿站》在原版工作台保存布局，新版第一次启动时检查无个人键位文件、默认 V 和旧布局。两个 Windows 共创包各保存一份模拟意见。CLI 和工作台按旧编号读回原件，错版复现必须被拒。同一工程、同一构建目录升级后，用匹配版本在双端重放各自的意见。
- 《汐光游记》和《风铃谷》的四份旧录制只交给双端测试宿主，各版本各跑一次。同端升级精确比较，跨端容差 0.0001。旧宿主从原 Source 重建，必须匹配原始内容身份。程序字节另与原 Review 的散列对照。批次只保存最小结果和校验数据，入口为 `studio/v030/upgrade.json`。

### Windows 隔离运行

`python -B tests/support/isolated_desktop.py --check` 检查 Python 及子进程是否进入独立 Win32 桌面。运行可信的测试脚本时，用 `python -B tests/support/isolated_desktop.py --timeout 180 路径/脚本.py 参数`。脚本启动后只向自己创建的游戏窗口发送消息。包装器不会切换输入桌面，按 250 毫秒间隔检查输入桌面，超时会停止本次测试进程组。文件、网络和音频仍共享，继续使用独立玩家副本与进程级 `IFSCAPE_HOME`。

包装器调用 [CreateDesktopW](https://learn.microsoft.com/zh-cn/windows/win32/api/winuser/nf-winuser-createdesktopw) 创建临时桌面，通过 [STARTUPINFOW.lpDesktop](https://learn.microsoft.com/zh-cn/windows/win32/api/processthreadsapi/ns-processthreadsapi-startupinfow) 指定测试进程的桌面。正式开始前再启动一个普通子进程，分别比较线程所属桌面和 [OpenInputDesktop](https://learn.microsoft.com/zh-cn/windows/win32/api/winuser/nf-winuser-openinputdesktop) 返回的输入桌面。未通过时不启动游戏。

此模式适用于启动、按键、存档和退出检查。Windows 的窗口截图可能读取输入桌面的同一区域，因此 `retail.py` 和 `showcase.py` 在非输入桌面拒绝截图。需要正式包画面时，由使用者主动在输入桌面运行，并保持目标窗口完整可见。采集前后检查归属、前台、位置和上层遮挡，失败的帧不落盘。测试宿主从自己的渲染结果抓帧，其画面不能充当正式包的原图。

### 《风铃谷》实时路线

[固定步基准](../../examples/vale/tests/journey.json)保留经过塔柱的碰撞、鼠标操作和错误演奏。普通包的[实时路线](../../tests/e2e/vale_route.py)按 W、D、A、D、W、S 依次移动，计划按住 84、240、480、240、240、162 步。每次松开留 21 步减速，在可交互距离内停下，避开塔柱。依次敲响潮铃、枫铃、雪铃，再回到云门用数字键 3、1、2 完成合奏。

已有本批的普通包和测试宿主时，可在完整报告目录之外分别诊断。`timing` 只向匹配的 Windows 测试宿主发送回放。取固定步基准到 `end` 的原输入段和实时路线，分别将首次 W 的松开时间从提前 9 步到延后 9 步逐步改变，另加四组多键扰动。记录两条路线各个样本的结局、敲铃顺序、救援和附近交互点。

```powershell
foreach ($mode in 'timing', 'solo', 'parallel') {
    python -B tests/e2e/vale_route.py --mode $mode --hosts "$job/run/hosts" --dist "$job/dist" --reports "$($reports)-vale/$mode"
    if ($LASTEXITCODE -ne 0) { throw "Vale $mode failed" }
}
```

`solo` 依次运行两端普通包，`parallel` 在独立临时目录并行运行，`schedule.json` 给出进程重叠时长。Windows 诊断调用 `tests/e2e/retail.py --game vale --platform windows --input-only`，验证普通按键、成绩、重开和静音，参考帧仅由测试宿主产生。Web 验证普通包的实际画面。完整批次的 `retail` 仍需两端普通包的原图和分别生成的参考帧。

`retail/vale-{windows,web}/play.json` 逐键记录计划步、发送时刻及累计抓图开销。无按键按住时采图，采图时间从下一段输入计时中扣除。三次敲铃检查左上角已完成图标和未敲响的铃。云门检查合奏面板和顺序，结局另查通关画面、参考帧和存档。能识别的错误阶段记为 `route`，画面不可读或与参考不符记为 `image`，存档不符记为 `save`。无画面的诊断若缺少通关记录，只能记作 `unconfirmed`。检查失败后不重复按键或更换成功帧。若画面可安全采集，保留操作前、失败时和稍后的诊断帧，便于查找延迟显示。

### 工作台位置、飞行和个人键位

带齐上文批次输入后可在新批次单跑 `python -B tests/e2e/release_batch.py @options --start locations --end shortcuts`。这三步自行构建所需的 Web 开发玩家，使用无头浏览器和一次性个人设置。日常的 `python -B -m tests locations navigation shortcuts` 使用内置《云笺驿站》和《风铃谷》。核对发行所用的外置 3D 工程时，可直接运行以下脚本。

```powershell
python -B apps/studio/tests/location_switch.py --project examples/skyway --build-dir "$job/skyway/web-dev" --reports "$reports/standalone/locations" --jobs 3
python -B apps/studio/tests/navigation.py --project $dragon --build-dir "$job/ash/web-dev" --reports "$reports/standalone/navigation" --jobs 3
python -B apps/studio/tests/shortcut_panel.py --project $dragon --build-dir "$job/ash/web-dev" --reports "$reports/standalone/shortcuts" --jobs 3
```

- `locations` 切换模拟游戏库后尝试把存档设到旧工程场景目录，确认被拒且旧工程仍可校验。另查运行中的会话、未保存文字、切换时机、跟随位置冲突和恢复。关联玩家另见 `paths`。
- `navigation` 在 3D 副本上按 V 飞行，W 前进，左键拖动转向。验证失焦、切换面板和 F8 会清除按住的输入。游戏录制和编辑镜头分别核对。
- `shortcuts` 检查默认右拖无效、冲突禁止保存、重开后键鼠操作生效、传统方案和恢复默认。

批次逐项登记五张原图的 SHA-256，在 `shortcuts` 结束时和离线核验时核对报告、内容身份、行为及原图归属。单跑脚本只产出各自的结果，不补记批次截图。缺报告、错图和换版的负例见 [test_studio_evidence.py](../../tests/cli/test_studio_evidence.py)。

`apps/studio/tests/handoff.py` 让工作台内的作者操作与独立提案进程通过模拟意见编号交接。提案进程执行两个可重复的预设改动，便于核对修改范围、不同分支与声音。用户认可和创作判断留给真人。`apps/studio/tests/compare.py` 复测对照、切换、决定和按编号重开。交付之外需要可持续试玩的入口时，指定新目录重新生成，保留其独立测试数据。

```powershell
python -B apps/studio/examples.py --skyway "$job/run/games/skyway" --ash "$job/run/games/ash" --work "$job/run/handoff" --reports "$reports/studio/motion" --dest $playgrounds
python -B apps/studio/tests/launch.py --examples $playgrounds --reports "$job/launch-check"
```
